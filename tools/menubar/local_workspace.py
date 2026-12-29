"""Build a Mac window app of its own on a bench's page: her window, beside any installed Viventium AI.

It opens only http://localhost:PORT/ (ViventiumLocalUI), and when that page is not there yet it asks the bench's own
starter (--bench, an executable) for "up". It never installs the app, replaces the menu bar host or changes an account.
For the normal product path use ./vx app, which builds the same Swift source.
"""
import argparse
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True)


def build(opts):
    destination = opts.output.resolve()
    if destination.suffix != ".app" or not 1024 <= opts.port <= 65535:
        raise SystemExit("Expected an .app destination and a local user port.")
    bundle = f"ai.viventium.light.bench.p{opts.port}"
    launcher = opts.bench
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        with (destination / "Contents/Info.plist").open("rb") as stream:
            if plistlib.load(stream).get("CFBundleIdentifier") != bundle:
                raise SystemExit("The destination belongs to another app.")
    if not os.access(launcher, os.X_OK):
        raise SystemExit("The bench starter must be executable.")
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp) / destination.name
        contents = stage / "Contents"
        (contents / "MacOS").mkdir(parents=True)
        resources = contents / "Resources"
        resources.mkdir()
        exe = contents / "MacOS/Viventium"
        if opts.binary:
            shutil.copy2(opts.binary, exe)
        else:
            run("swiftc", "-O", "-o", exe, ROOT / "tools/menubar/main.swift")
        if opts.icon:
            shutil.copyfile(opts.icon, resources / "V.icns")
        else:
            icons = Path(tmp) / "V.iconset"
            icons.mkdir()
            for n in [16, 32, 128, 256, 512]:
                for scale in (1, 2):
                    name = f"icon_{n}x{n}" + ("@2x" if scale == 2 else "") + ".png"
                    run(exe, ROOT, "--icon", icons / name, str(n * scale))
            run("iconutil", "-c", "icns", "-o", resources / "V.icns", icons)
        name = destination.stem
        with (contents / "Info.plist").open("wb") as stream:
            plistlib.dump(dict(
                CFBundleExecutable="Viventium", CFBundleName=name, CFBundleDisplayName=name,
                CFBundleIdentifier=bundle, CFBundlePackageType="APPL", CFBundleIconFile="V",
                CFBundleVersion="5", CFBundleShortVersionString="0.5", LSMinimumSystemVersion="14.0",
                NSPrincipalClass="NSApplication", NSHighResolutionCapable=True,
                NSMicrophoneUsageDescription="So you can talk with Viventium AI. It listens only while the microphone is on.",
                NSCameraUsageDescription="Record a video note to send in your conversation.",
                ViventiumRoot=str(ROOT), ViventiumLocalUI=f"http://localhost:{opts.port}/",
                ViventiumLocalStart=str(Path(launcher).resolve()),
            ), stream)
        run("codesign", "--sign", "-", "--force", stage)
        run("codesign", "--verify", "--strict", stage)
        if destination.exists():
            destination.rename(Path(tmp) / "previous.app")
        stage.rename(destination)
    print(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--bench", required=True, type=Path)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--icon", type=Path)
    build(parser.parse_args())

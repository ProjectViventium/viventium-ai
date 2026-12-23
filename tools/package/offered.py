"""Write core/offered.json: the models each program names by itself, with no one signed in, which a Mac shows until its own
programs have answered (core/offered.py). Run before a version is made; nothing in the file is written by hand.

    .venv/bin/python tools/package/offered.py claude-code=/path/to/claude claude-code=/path/to/the/one/before codex-cli=/path/to/codex grok-build=/path/to/grok
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from core import offered  # noqa: E402

with tempfile.TemporaryDirectory(prefix="vx-offered-") as folder:
    for given in sys.argv[1:]:  # (in this order: an older copy of a program adds the models it still names)
        said = subprocess.run(["/usr/bin/env", "-i", f"HOME={folder}", f"TMPDIR={folder}", "PATH=/usr/bin:/bin", sys.executable,
                               "-I", str(offered.ASKER), "--file", f"{folder}/list.json", "--program", given],
                              capture_output=True, text=True, check=True)
        answer = json.loads(said.stdout)
        if answer["reasons"] != {given.partition("=")[0]: ""}:
            raise SystemExit(f"not written: {answer['reasons']}")
for kept in answer["programs"].values():  # (never one a program hides)
    kept["models"] = [model for model in kept["models"] if not model.get("hidden")]
offered.FIRST.write_text(json.dumps({"programs": dict(sorted(answer["programs"].items()))}, indent=1) + "\n")
print({program: [m["id"] for m in kept["models"]] for program, kept in answer["programs"].items()})

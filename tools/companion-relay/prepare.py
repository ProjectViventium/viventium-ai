"""Assemble a clean standalone relay directory from the app and server sources."""
import argparse
from pathlib import Path
from shutil import copyfile


def prepare(target: Path):
    server = Path(__file__).resolve().parent
    shared = server.parents[1] / "call" / "relay"
    source = (shared / "connector.py").read_text()
    if source.count("from .wire import ") != 1:
        raise ValueError("Review the standalone connector imports before building")
    target.mkdir(mode=0o700)
    for name in ("broker.py", "quota.py", "requirements.txt", "test_service.py", "README.md"):
        copyfile(server / name, target / name)
    copyfile(shared / "wire.py", target / "wire.py")
    (target / "connector.py").write_text(source.replace("from .wire import ", "from wire import "))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("destination", type=Path, help="New directory outside the checkout")
    prepare(cli.parse_args().destination)

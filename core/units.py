"""Whether a running part of hers runs code that changed since it started (vx code_changed).

    python -I core/units.py ROOT COMMIT PID     exit 0: its code changed; 1: it did not, or it runs no code of ROOT

Its code: the files of ROOT its command line runs (python -m X, and scripts of ROOT), and every module of ROOT they
import, read from the files as they are now (ast: no import is run). Changed: any of them differs between COMMIT (the
commit its launch record names) and HEAD. Before, a part whose settings stayed the same kept running its old code
after a FINISH (the phone's doors ran code four days old, so a fix to them was not live). Standard library only, run
with -I: it never imports this checkout's own modules.
"""
import ast
import subprocess
import sys
from pathlib import Path

SKIP = {".venv", "node_modules", ".git", "logs", "state"}


def module_file(root: Path, dotted: str) -> Path | None:
    """The file of ROOT a dotted module name is (a.b: a/b.py or a/b/__init__.py), or None."""
    base = root.joinpath(*dotted.split("."))
    for path in (base.with_suffix(".py"), base / "__init__.py"):
        if path.is_file() and not SKIP & set(path.relative_to(root).parts):
            return path
    return None


def imported(root: Path, path: Path) -> set[Path]:
    """The files of ROOT this file imports by name (its own imports only)."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
    except (OSError, SyntaxError, ValueError):
        return set()
    package = path.parent.relative_to(root).parts
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                names += [".".join(parts[:i]) for i in range(1, len(parts) + 1)]
        elif isinstance(node, ast.ImportFrom):
            base = list(package[:len(package) - node.level + 1]) if node.level else []
            module = base + (node.module.split(".") if node.module else [])
            names += [".".join(module[:i]) for i in range(1, len(module) + 1)]
            names += [".".join(module + [alias.name]) for alias in node.names if alias.name != "*"]
    return {f for f in (module_file(root, n) for n in names if n) if f}


def programs(root: Path, pid: str) -> set[Path]:
    """The files of ROOT this process runs: python -m X, and each .py of ROOT on its command line (relative to its
    working folder), as a wrapper (core/processes.py) and the script it runs (call/agent.py) both are."""
    args = subprocess.run(["ps", "-ww", "-o", "args=", "-p", pid], capture_output=True, text=True).stdout.split()
    found = {module_file(root, args[i + 1]) for i, a in enumerate(args[:-1]) if a == "-m"}
    scripts = [a for a in args[1:] if a.endswith(".py")]
    if scripts:
        cwd = subprocess.run(["lsof", "-a", "-p", pid, "-d", "cwd", "-Fn"], capture_output=True, text=True).stdout
        folder = next((line[1:] for line in cwd.splitlines() if line.startswith("n")), "/")
        for script in scripts:
            path = (Path(folder) / script).resolve()
            found.add(path if path.is_file() and path.is_relative_to(root) else None)
    return {f for f in found if f}


def code(root: Path, starts: set[Path]) -> set[Path]:
    """STARTS and every file of ROOT they import, however deep."""
    seen, todo = set(), list(starts)
    while todo:
        path = todo.pop()
        if path not in seen:
            seen.add(path)
            todo += imported(root, path) - seen
    return seen


def main(argv: list[str]) -> int:
    root, commit, pid = Path(argv[1]).resolve(), argv[2], argv[3]
    starts = programs(root, pid)
    if not starts:
        return 1
    files = sorted(str(p.relative_to(root)) for p in code(root, starts))
    diff = subprocess.run(["git", "-C", str(root), "diff", "--quiet", commit, "HEAD", "--", *files],
                          capture_output=True)
    return 0 if diff.returncode == 1 else 1  # (2 or more: git could not tell, so it is not called changed)


if __name__ == "__main__":
    sys.exit(main(sys.argv))

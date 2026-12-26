"""A library that stands in front of her first word without being needed for it is loaded when something of it is first used.

On a new Mac macOS looks at every library file the first time a program loads it, one behind the other for the whole Mac.
Her voice program loaded 85 of them before she could say anything, and 64 were those of one library: PyAV, which there only
unpacks the first words her page kept (call/ears.py); LiveKit and her own files import it at their top. (An online voice that
sends MP3 needs it too, and gets it the moment it does.) On fresh copies of her parts, in turn: 18 to 22 s with it in front,
7 to 11 s without.

vx asks for it in the app's first setup alone (VX_LATER=av), for what loads her voice there; every other start loads as ever.
There macOS looks at those files behind the ones her voice needs and behind her hello (vx first_load), which then leaves its
mark. Who needs it before that does without: what her page kept of their first words is opened by Opus's own library file
(call/opus.py), so nobody ever waits for the look."""
import importlib
import importlib.util
import os
import sys
import threading
import types

PARTS = {"av": ("av", "av.container")}  # (what LiveKit imports of it by name, at the top of a file)
_standing: dict[str, dict[str, types.ModuleType]] = {}
_lock = threading.RLock()


class _Later(types.ModuleType):
    """Stands for the library until something of it is asked for; from then on it answers with the library's own."""

    def __getattr__(self, name: str):
        if name.startswith("__") and name not in ("__path__", "__version__"):  # (Python's own looks at a module ask nothing of it)
            raise AttributeError(name)
        return getattr(load(self.__name__.partition(".")[0])[self.__name__], name)


def _looked() -> bool:
    from core.state import logs
    return (logs() / ".first-loaded").exists()


def stands_back() -> None:
    """Before anything imports it: the libraries vx names wait until they are used. One already loaded, or not here, is left
    alone, and so are all of them once macOS has looked at them (a conversation that begins later)."""
    if not (names := os.environ.get("VX_LATER", "").split()) or _looked():
        return
    for name in names:
        if name not in PARTS or name in sys.modules or not (spec := importlib.util.find_spec(name)):
            continue
        _standing[name] = {}
        for part in PARTS[name]:
            module = sys.modules[part] = _standing[name][part] = _Later(part)
            if part == name:  # (who only looks whether it is here finds that it is)
                module.__spec__, module.__file__, module.__loader__ = spec, spec.origin, spec.loader


def load(name: str) -> dict[str, types.ModuleType]:
    """The library itself, loaded now if it was not."""
    with _lock:
        standing = _standing.get(name, {})
        for part, module in standing.items():
            if sys.modules.get(part) is module:
                del sys.modules[part]
        try:
            return {part: importlib.import_module(part) for part in PARTS[name]}
        except BaseException:
            sys.modules.update(standing)
            raise


def stands(name: str) -> bool:
    """Whether it stands back still: nothing of it was used here."""
    return name in _standing and sys.modules.get(name) is _standing[name][name]

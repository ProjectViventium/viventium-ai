"""Her connections trust what macOS trusts. By itself Python asks a file: python.org's has none until a script of theirs is run,
and no file knows the certificate that an antivirus or a company's network, looking into connections, has given this Mac. macOS
knows it, and still refuses what is expired, self-signed or for another name.

vx lays this beside her packages (trusts_macos), so it stands before any library makes its own context. Nothing is loaded for it
until something asks for ssl: most of her short looks never do. Only a connection she opens with no certificate of its own named
is asked about: her doors, which her phone calls, and the look at them keep Python's context and their own certificate.

A proxy named in macOS's Network settings leads out of this Mac. macOS never sends what stays on it there; Python does, so her
own parts asked the proxy for each other, and a first start ended at its last step. They ask each other directly."""
import sys


def _asks_macos(ssl):
    try:
        from truststore import SSLContext
    except ImportError:  # (not laid yet: Python's own file, as before)
        return
    plain = ssl.create_default_context

    def create_default_context(purpose=ssl.Purpose.SERVER_AUTH, *, cafile=None, capath=None, cadata=None):
        usual = sys.modules.get("certifi")  # (the file most libraries bring along: not somebody's choice)
        if purpose is not ssl.Purpose.SERVER_AUTH or capath or cadata or cafile and not (usual and cafile == usual.where()):
            return plain(purpose, cafile=cafile, capath=capath, cadata=cadata)
        return SSLContext(ssl.PROTOCOL_TLS_CLIENT)

    ssl.create_default_context = ssl._create_default_https_context = create_default_context


def _asks_itself(request):
    given, passes, here = request.getproxies, request.proxy_bypass, ("localhost", "127.0.0.1", "::1", "[::1]")

    def getproxies():  # (what most libraries ask, once: they know an exception by this name alone, never macOS's own list)
        found = given()
        return {**found, "no": ",".join(filter(None, (found.get("no"), *here[:3])))} if found else found

    def proxy_bypass(host, *more):  # (Python's own way asks this for each address, with its port)
        return host in here or host.rpartition(":")[0] in here or passes(host, *more)

    request.getproxies, request.proxy_bypass = getproxies, proxy_bypass


class _Then:
    waits = {"ssl": _asks_macos, "urllib.request": _asks_itself}

    @classmethod
    def find_spec(cls, name, path=None, target=None):
        if name not in cls.waits:
            return None
        from importlib.machinery import PathFinder
        spec = PathFinder.find_spec(name, path)
        if spec is None:
            return None
        loads = spec.loader.exec_module

        def exec_module(module):  # (a library may only ask whether ssl is there: this waits until one takes it)
            then = cls.waits.pop(name, None)
            loads(module)
            if then:
                then(module)

        spec.loader.exec_module = exec_module
        return spec


if "ssl" in sys.modules:
    del _Then.waits["ssl"]
if "urllib.request" in sys.modules:
    _Then.waits.pop("urllib.request")(sys.modules["urllib.request"])
if _Then.waits:
    sys.meta_path.insert(0, _Then)

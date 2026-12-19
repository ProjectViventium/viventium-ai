"""A part that what it is given can crash, started again at once in its own place: her hearing (whisper-server), which
a sound with no speech in it once killed (a segfault in its own answer), and nothing brought it back until the
keeper's next look, up to two minutes later, in the middle of a call. Only a crash (a segfault, an abort, a bus error:
CRASHES) is started again, after half a second, at most five times a minute; then it stays down and the keeper says so
("down: stt"). An exit of its own, or a stop (./vx down, a settings change: the part's whole group is signalled, and
a stop's signal is never a crash's), ends it as before. Run by vx inside the part's recorded session (core/processes.py
launch), so a stop reaches both.

usage: python3 core/again.py COMMAND...
"""
import signal
import subprocess
import sys
import time

PAUSE, TIMES, MINUTE = 0.5, 5, 60.0
CRASHES = {signal.SIGSEGV, signal.SIGBUS, signal.SIGABRT, signal.SIGILL, signal.SIGFPE, signal.SIGTRAP}


def run(command: list[str]) -> int:
    stopping = False
    child = None

    def stop(signum, _frame):
        nonlocal stopping
        stopping = True
        if child is not None and child.poll() is None:
            child.send_signal(signum)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    crashes: list[float] = []
    while True:
        child = subprocess.Popen(command)
        code = child.wait()
        if stopping or code >= 0 or -code not in CRASHES:
            return code if code >= 0 else 128 - code
        now = time.monotonic()
        crashes = [t for t in crashes if now - t < MINUTE] + [now]
        said = f"{time.strftime('%F %T')} {command[0].rsplit('/', 1)[-1]} ended by signal {-code}"
        if len(crashes) > TIMES:
            print(f"{said}, its {len(crashes)}th time in a minute: left down for the keeper", flush=True)
            return 128 - code
        print(f"{said}: started again", flush=True)
        time.sleep(PAUSE)
        if stopping:
            return 128 - code


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: python3 core/again.py COMMAND...")
    sys.exit(run(sys.argv[1:]))

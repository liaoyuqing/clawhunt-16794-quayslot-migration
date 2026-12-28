"""Launch the four target processes (reservation, quota, crane, cutover)."""
import os
import signal
import subprocess
import sys
import time

SERVICES = [
    ("reservation", 8101),
    ("quota", 8102),
    ("crane", 8103),
    ("cutover", 8104),
]


def main():
    procs = []
    env = dict(os.environ)
    env.setdefault("PYTHONUNBUFFERED", "1")
    for name, port in SERVICES:
        child_env = dict(env)
        child_env["PORT"] = str(port)
        procs.append(subprocess.Popen([sys.executable, "-m", f"quayslot.{name}"], env=child_env))

    def shutdown(*_args):
        for p in procs:
            if p.poll() is None:
                p.terminate()
        for p in procs:
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
        sys.exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    while True:
        for p in procs:
            if p.poll() is not None:
                shutdown()
        time.sleep(0.5)


if __name__ == "__main__":
    main()

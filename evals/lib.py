"""Shared by the graders in cases/*/grade.py."""
import os
import signal
import subprocess
import tempfile
import time
from pathlib import Path

FULLSTAGE = Path("prototypes/fullstage")


def run(args, cwd, timeout=120, env=None):
    """(return code, output); 124 and the output so far on a timeout, with the whole process group killed."""
    p = subprocess.Popen([str(a) for a in args], cwd=cwd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         start_new_session=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **(env or {})))
    try:
        out, _ = p.communicate(timeout=timeout)
        return p.returncode, out
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        return 124, p.communicate()[0]


def script(python, code, cwd, timeout=120, env=None, args=()):
    """Run `code` with cwd first on sys.path."""
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "probe.py"
        f.write_text(f"import sys\nsys.path.insert(0, {str(cwd)!r})\n" + code)
        return run([python, f, *args], cwd, timeout, env)


def alive(pid):
    """Running, and not a zombie waiting to be reaped."""
    r = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    return bool(r.stdout.strip()) and not r.stdout.strip().startswith("Z")


def wait_for(cond, timeout, step=0.05):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if cond():
            return True
        time.sleep(step)
    return bool(cond())


def tail(s, n=300):
    return s.strip()[-n:]


def read(path):
    """The text of a deliverable, or None if the agent did not write it."""
    return path.read_text() if path.exists() else None

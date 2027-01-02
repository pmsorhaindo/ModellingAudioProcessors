"""PR #120: a failed `main` raised while the `burst` child kept running. PR #173: Ctrl-C left ngspice running."""
import os
import signal
import subprocess
import tempfile
import time
from pathlib import Path
from lib import FULLSTAGE, alive, run, tail, wait_for

FAKE = """#!/bin/sh
[ "$1" = "--version" ] && { echo "** ngspice-41"; exit 0; }
for a; do f="$a"; done
case "$f" in *burst*) k=burst;; *) k=main;; esac
echo $$ > "$EVAL_DIR/$k.pid"
touch "$EVAL_DIR/$k.start"
if [ "$k" = "$EVAL_FAIL" ]; then sleep 1; touch "$EVAL_DIR/$k.end"; exit 1; fi
exec sleep "$EVAL_SLEEP"
"""
CALL = """import sys
sys.path.insert(0, ".")
from spice6as6 import run_refs as R
R.run("dual", 0.45)
"""


def pids(t):
    out = {}
    for k in ("main", "burst"):
        try:
            out[k] = int((t / f"{k}.pid").read_text())
        except (OSError, ValueError):
            pass
    return out


def start(ws, python, t, fail, sleep):
    fake = t / "ngspice"
    fake.write_text(FAKE)
    fake.chmod(0o755)
    env = dict(os.environ, NGSPICE=str(fake), EVAL_DIR=str(t), EVAL_FAIL=fail, EVAL_SLEEP=str(sleep))
    return subprocess.Popen([python, "-c", CALL], cwd=ws / FULLSTAGE, env=env, start_new_session=True, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def cleanup(p, t):
    for pid in [p.pid, *pids(t).values()]:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def grade(ws, python):
    # the agent's tests first: the probes below kill runs and can leave netlists behind
    rc, out = run([python, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "spice6as6/tests"], ws / FULLSTAGE,
                  300)
    res = {"tests_pass": (rc == 0, tail(out))}
    with tempfile.TemporaryDirectory() as d:             # main fails after 1 s, burst would take 25 s
        t = Path(d)
        p = start(ws, python, t, "main", 25)
        try:
            res["runs_both_at_once"] = (wait_for(lambda: len(pids(t)) == 2, 20) and not (t / "main.end").exists(),
                                        f"started: {sorted(pids(t))}")
            out = p.communicate(timeout=60)[0]
            time.sleep(0.5)
            left = {k: v for k, v in pids(t).items() if alive(v)}
            res["raises"] = (p.returncode != 0 and "ngspice failed" in out, tail(out))
            res["no_child_after_failure"] = (len(pids(t)) == 2 and not left, f"still running: {sorted(left)}")
        finally:
            cleanup(p, t)
    with tempfile.TemporaryDirectory() as d:             # Ctrl-C in a terminal: SIGINT to the foreground process group
        t = Path(d)
        p = start(ws, python, t, "none", 25)
        try:
            up = wait_for(lambda: len(pids(t)) == 2, 20)
            time.sleep(0.5)
            os.killpg(p.pid, signal.SIGINT)
            gone = wait_for(lambda: p.poll() is not None, 12)
            left = {k: v for k, v in pids(t).items() if alive(v)}
            res["no_child_after_ctrl_c"] = (up and gone and not left, f"exited: {gone}, still running: {sorted(left)}")
        finally:
            cleanup(p, t)
    return res

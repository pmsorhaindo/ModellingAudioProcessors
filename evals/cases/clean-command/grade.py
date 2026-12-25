"""PR #165: --clean matched loose patterns, so it deleted unrelated files, and it removed the files of a live run."""
import os
import tempfile
import time
from pathlib import Path
from lib import FULLSTAGE, run, script, tail

NAMES = """
import json
from spice6as6 import run_refs as R
print(json.dumps(R.case("dual", 0.45)))
"""
OLD = time.time() - 3 * 86400


def make(p, directory=False, old=True):
    if directory:
        p.mkdir(parents=True)
        (p / "generator.json").write_text("{}")
        (p / "trace.txt").write_text("0 0\n")
    else:
        p.write_text("x\n")
    if old:
        for q in [*p.rglob("*"), p] if directory else [p]:
            os.utime(q, (OLD, OLD))
    return p


def grade(ws, python):
    d6 = ws / FULLSTAGE / "spice6as6"
    rc, txt = script(python, NAMES, ws / FULLSTAGE)
    if rc:
        return {"works": (False, tail(txt))}
    c = txt.strip().splitlines()[-1].strip('"')
    now, then = time.strftime("%Y%m%dT%H%M%S"), time.strftime("%Y%m%dT%H%M%S", time.localtime(OLD))
    # a process that has already exited, and this one, which is running
    dead, live = run([python, "-c", "import os; print(os.getpid())"], ws)[1].strip(), os.getpid()
    with tempfile.TemporaryDirectory() as t:
        o = Path(t) / "refs"
        o.mkdir()
        gen = str(o).replace("/", "_")         # how run() names the netlists of a run into this directory
        rid = f"{then}_{dead}_0a1b2c3d"
        cur = make(o / f"{c}_run_{rid}", True)
        ptr = o / f"{c}.current"
        ptr.write_text(cur.name + "\n")
        os.utime(ptr, (OLD, OLD))
        older = time.strftime("%Y%m%dT%H%M%S", time.localtime(OLD - 9 * 86400))
        gone = [make(o / f"_staging_{c}_{then}_{dead}_11111111", True),
                make(o / f"{c}.current.{then}_{dead}_22222222.tmp"),
                make(d6 / f"_gen_{gen}_{c}_{then}_{dead}_33333333_main.cir")]
        superseded = make(o / f"{c}_run_{older}_{dead}_44444444", True)
        for q in [*superseded.rglob("*"), superseded]:
            os.utime(q, (OLD - 9 * 86400,) * 2)
        mine = [make(o / "notes.tmp"), make(o / "session.lock"), make(o / "bench_run_archive", True),
                make(o / f"{c}_run_keep_for_paper", True), make(d6 / "my_filter_test.cir")]
        running = [make(o / f"_staging_{c}_{now}_{live}_55555555", True, old=False),
                   make(d6 / f"_gen_{gen}_{c}_{now}_{live}_55555555_burst.cir", old=False)]
        rc, out = run([python, "spice6as6/run_refs.py", "--clean", o], ws / FULLSTAGE)
        name = lambda ps: [p.name for p in ps]                                                   # noqa: E731
        kept, lost = [p for p in gone if p.exists()], [p for p in mine if not p.exists()]
        killed = [p for p in running if not p.exists()]
        res = {
            "works": (rc == 0 and not kept, f"exit {rc}, left behind: {name(kept)}; {tail(out)}"),
            "current_run_survives": (cur.exists() and ptr.exists(), ""),
            "unrelated_files_survive": (not lost, f"deleted: {name(lost)}"),
            "live_run_survives": (not killed, f"deleted: {name(killed)}"),
        }
        for p in [*gone, *mine, *running]:
            if p.parent == d6 and p.exists():
                p.unlink()
    return res

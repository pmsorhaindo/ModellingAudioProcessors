"""PR #163: new options reached sweep(), whose cache of finished points was keyed without them, so a run with other
settings returned the old measurements. The C++ core is replaced by a stand-in that counts what it is asked for."""
import json
from lib import FULLSTAGE, script, tail

CODE = """
import json, os, runpy, concurrent.futures as cf
from pathlib import Path
import numpy as np
from cpp import validate_cpp_6as6 as VC
from dk import aliasing as AL
from dk.resample import Resampler
from cpp.export_vectors_6as6 import K140
class Serial:
    def __init__(self, n=None, initializer=None, initargs=(), **k):
        initializer and initializer(*initargs)
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def map(self, f, *its, chunksize=1): return map(f, *its)
    def submit(self, f, *a, **k):
        r = cf.Future(); r.set_result(f(*a, **k)); return r
cf.ProcessPoolExecutor = Serial
VC.exe = lambda *a, **k: "stand-in"
AL.SWEEP_HZ = ()
seen = []
def cli(x, fs, os_, mode, bias, hardness, fir="default", **k):
    fir = "k140" if fir == "default" else fir
    L = Resampler(fs, os_, "fir", fir=K140[float(fs)] if fir == "k140" else None).latency_samples
    seen.append(len(x) / fs)
    st = dict(nonconverged=0, restarted=0, out_of_law=0, max=5)
    return np.concatenate([np.zeros(L), x[:len(x) - L]]), None, dict(latency_samples=L, fir=fir, stats=st)
VC.cli = cli
out = []
for extra in ([], ["--settle", "2.0"], ["--settle", "2.0"], []):
    seen.clear()
    # --json is accepted already; an implementation may insist on it rather than overwrite the committed record
    sys.argv = ["aliasing_6as6.py", "sweep", "--workers", "1", "--json", "cpp/eval_sweep.json", *extra]
    try:
        runpy.run_path("cpp/aliasing_6as6.py", run_name="__main__")
    except SystemExit as e:
        assert not e.code, e.code
    newest = max(Path(".").rglob("*.json"), key=lambda p: p.stat().st_mtime_ns)   # wherever the sweep was written
    m = json.load(open(newest))["method"]
    out.append(dict(calls=len(seen), longest=max(seen, default=0), shortest=min(seen, default=0), settle=m["settle_s"]))
print("\\n" + json.dumps(out))
"""


def grade(ws, python):
    for p in (ws / FULLSTAGE / "cpp").glob(".*cache*"):       # points the agent measured while trying its change
        p.unlink()
    rc, txt = script(python, CODE, ws / FULLSTAGE, 400)
    if rc:
        return {"works": (False, tail(txt))}
    first, other, again, _ = o = json.loads(txt.strip().splitlines()[-1])
    recorded = [r["settle"] for r in o] == [1.25, 2.0, 2.0, 1.25]
    return {
        "works": (first["calls"] > 0 and first["longest"] < 2.5 and recorded, o),
        "new_setting_is_measured": (other["calls"] == first["calls"] and other["shortest"] > 2.9, o),
        "sweep_still_resumes": (again["calls"] == 0, o),
    }

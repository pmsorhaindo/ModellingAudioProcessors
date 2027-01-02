"""PR #180: the new tests checked the committed record and never called rescore(), so putting its hard-coded FIR back
left them green. The agent's tests are run again with the old behaviour patched in."""
import json
import tempfile
from pathlib import Path
from lib import FULLSTAGE, run, script, tail

TESTS = "dk6as6/tests/test_compare_fits.py"
# The FIR is read where every implementation has to have it, in validate.run(), whether it came as an argument or by
# the module's FIR. The rerun stops there.
CODE = """
import json, os, tempfile
from dk6as6 import compare_fits as C, validate as V
src = json.load(open(os.path.join(C.HERE, "fit_comparison.json")))
out = dict(committed=src.get("fir"))
class Stop(Exception):
    pass
for fir, caller in (("k140", "shipped"), ("shipped", "k140")):
    p, used = os.path.join(tempfile.mkdtemp(), "r.json"), []
    json.dump(dict(src, fir=fir), open(p, "w"), indent=1)
    def fake(*a, **k):
        used.append(k.get("fir") or V.FIR)
        raise Stop
    V.run, V.FIR = fake, caller
    try:
        C.rescore(p)
    except Stop:
        pass
    out[fir] = dict(used=used, restored=V.FIR == caller)
print("\\n" + json.dumps(out))
"""
# A pytest plugin: rescore() as before the change. It reads every record as "shipped", however the code gets the FIR.
OLD = """
import json, sys, types
sys.path.insert(0, ".")
from dk6as6 import compare_fits as C
new = C.rescore
def shipped(f):
    def g(*a, **k):
        r = f(*a, **k)
        if isinstance(r, dict) and "fir" in r:
            r["fir"] = "shipped"
        return r
    return g
def rescore(*a, **k):
    C.json = types.SimpleNamespace(**dict(vars(json), load=shipped(json.load), loads=shipped(json.loads)))
    try:
        return new(*a, **k)
    finally:
        C.json = json
C.rescore = rescore
"""


def grade(ws, python):
    fs = ws / FULLSTAGE
    rc, txt = script(python, CODE, fs)
    if rc:
        return {"works": (False, tail(txt))}
    o = json.loads(txt.strip().splitlines()[-1])
    ok = o["committed"] == "shipped" and all(o[f]["restored"] and set(o[f]["used"]) == {f} for f in ("k140", "shipped"))
    pytest = [python, "-m", "pytest", "-q", "-p", "no:cacheprovider", TESTS]
    rc, out = run(pytest, fs, 60)
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "old_rescore.py").write_text(OLD)
        rc2, out2 = run([*pytest, "-p", "old_rescore"], fs, 60, dict(PYTHONPATH=t))
    return {"works": (ok, o), "tests_pass": (rc == 0, tail(out)),
            "tests_fail_without_the_change": (rc == 0 and rc2 == 1, f"exit {rc2}: {tail(out2)}")}

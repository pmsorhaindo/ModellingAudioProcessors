"""PR #172: each variant had a fixed scratch directory, and ngspice can exit 0 without writing its trace, so the second
run read the first run's trace and certified it."""
import json
import tempfile
from pathlib import Path
from lib import FULLSTAGE, script, tail

FAKE = r'''#!{python}
import os, re, sys
if "--version" in sys.argv:
    print("** ngspice-41 : stand-in"); sys.exit(0)
if os.environ["EVAL_MODE"] == "silent":
    print("Error: cannot write trace"); sys.exit(0)
net = open([a for a in sys.argv if a.endswith(".cir")][0]).read()
f = re.search(r"wrdata (\S+_burst\.txt)", net).group(1)
import math
with open(f, "w") as h:
    for i in range(12001):
        t = i * 1e-5
        g = -0.5 * math.exp(-(t - 0.03) / 0.02) if t >= 0.03 else (-0.5 if t > 0.01 else 0.0)
        h.write(" ".join(f"{{t:.9e}} {{v:.9e}}" for v in (g, 1.0, 0.0, 0.0)) + "\n")
'''
CODE = """
import json, math, os
from spice import run_refs as R
out = []
for mode in ("write", "silent"):
    os.environ["EVAL_MODE"] = mode
    try:
        b = R.burst_run("dz", dict(R.SOLVER, reltol=1e-7 if mode == "silent" else 1e-6))
        out.append(dict(rest=b["rest_vgk"], min=b["min_vgk"]))
    except Exception as e:
        out.append(type(e).__name__)
print("\\n" + json.dumps(out))
"""


def grade(ws, python):
    with tempfile.TemporaryDirectory() as t:
        fake = Path(t) / "ngspice"
        fake.write_text(FAKE.format(python=python))
        fake.chmod(0o755)
        rc, txt = script(python, CODE, ws / FULLSTAGE, env=dict(NGSPICE=str(fake), EVAL_MODE="write"))
    if rc:
        return {"works": (False, tail(txt))}
    first, second = json.loads(txt.strip().splitlines()[-1])
    ok = isinstance(first, dict) and abs(first["rest"] + 1.0) < 1e-6 and first["min"] < -1.4
    return {"works": (ok, first),
            "missing_trace_is_an_error": (isinstance(second, str) and second != "AttributeError", second)}

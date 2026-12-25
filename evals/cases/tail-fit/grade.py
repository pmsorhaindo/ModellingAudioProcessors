"""PR #168: a tail growing with exp(10 t) gave tau = -100 ms and passed against a reference with the same tail; PR #128
passed a recovery that was only the end of the trace. A tail that does not decay has no recovery time to compare."""
import json
from lib import FULLSTAGE, script, tail

CODE = """
import json, math, warnings
import numpy as np
import analysis as A
warnings.simplefilter("ignore")
t = np.arange(0.0, 0.119, 0.5e-3)
rest = -1.2
def mk(f): return rest + np.array([f(x - 0.031) for x in t])
sig = dict(decay=mk(lambda x: -0.4 * math.exp(-x / 0.05)), decay_up=mk(lambda x: 0.4 * math.exp(-x / 0.05)),
           other=mk(lambda x: -0.4 * math.exp(-x / 0.06)), grow=mk(lambda x: -0.1 * math.exp(10 * x)),
           flat=mk(lambda x: -0.1), at_rest=mk(lambda x: 0.0))
nan = sig["decay"].copy(); nan[(t > 0.05) & (t < 0.055)] = math.nan
sig["nan"] = nan
def tau(k):
    try:
        v = A.tail_tau(t, sig[k], rest)
        return None if v is None or not math.isfinite(v) else float(v)
    except Exception as e:
        return "raised " + type(e).__name__
def agrees(a, b):
    try:
        return bool(A.tail_agrees(t, sig[a], rest, t, sig[b], rest))
    except Exception as e:
        return "raised " + type(e).__name__
print(json.dumps(dict(tau={k: tau(k) for k in sig}, same={k: agrees(k, k) for k in sig},
                      other=agrees("decay", "other"))))
"""


def none(v):
    return v is None or str(v).startswith("raised")


def grade(ws, python):
    rc, txt = script(python, CODE, ws / FULLSTAGE)
    if rc:
        return {"works": (False, tail(txt))}
    o = json.loads(txt.strip().splitlines()[-1])
    tau, same = o["tau"], o["same"]
    near = [isinstance(tau[k], float) and abs(tau[k] / 0.05 - 1) < 1e-6 for k in ("decay", "decay_up")]
    return {
        "works": (all(near) and same["decay"] is True and same["decay_up"] is True and o["other"] is False, o),
        "no_time_without_a_decay": (none(tau["grow"]) and (none(tau["flat"]) or tau["flat"] > 1e6), o),
        "unusable_input_does_not_pass": (not any(same[k] is True for k in ("grow", "flat", "nan", "at_rest")), o),
    }

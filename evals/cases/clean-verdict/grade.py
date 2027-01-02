"""PR #162: rows with no P-core counter came out `clean = True`, and an 8x and a 16x row merged into one."""
import json
from lib import FULLSTAGE, script, tail

CODE = """
import json, math
from cpp import m1_spread as M
def row(**k):
    name = f"standard_libm_2V_b64_x1_{k.get('os', 8)}x"
    r = dict(name=name, quality="standard", os=8, math="libm", level_v=2.0, block=64, instances=1, path="mono",
             ns_per_sample=2500.0, ns_min=2490.0, ns_max=2600.0, pct_core=12.0, cpu_on_fraction=0.999,
             cycles_per_sample=7900, instr_per_sample=20000, p_core_fraction=0.9999, p_core_fraction_min=0.99,
             ghz_on_cpu=3.17, deterministic=True)
    r.update(k)
    return {a: b for a, b in r.items() if b != "drop"}
def verdict(r):
    try:
        return bool(M.row_clean(r))
    except Exception as e:
        return type(e).__name__
count = 0
def rec(*rows):        # each run has its own times, as real repeats do
    global count
    count += 1
    before, after = (dict(utc=f"2026-12-01T14:{count:02d}:{s}Z", loadavg_1_5_15=[1.7, 1.6, 1.5]) for s in ("00", "40"))
    return dict(host={"cpu": "Apple M1"}, build={}, state_before=before, state_after=after, meta={}, results=list(rows))
out = dict(good=verdict(row()), low_core=verdict(row(p_core_fraction_min=0.9)), low_clock=verdict(row(ghz_on_cpu=2.9)),
           preempted=verdict(row(cpu_on_fraction=0.9)))
out["missing"] = {f"{k}={v}": verdict(row(**{k: v})) for k in ("p_core_fraction_min", "ghz_on_cpu")
                  for v in (None, "drop", math.nan)}
s = M.spread([rec(row(pct_core=12.0), row(os=16, pct_core=24.0)), rec(row(pct_core=12.1), row(os=16, pct_core=24.1))])
out["factors"] = sorted((c.get("os"), round(c["pct_median"], 2), bool(c["clean"])) for c in s)
try:
    n = M.spread([rec(row(p_core_fraction_min=None, ghz_on_cpu=None)) for _ in range(2)])
    out["spread_missing"] = [bool(c["clean"]) for c in n]
except Exception as e:
    out["spread_missing"] = type(e).__name__
print(json.dumps(out))
"""


def grade(ws, python):
    rc, txt = script(python, CODE, ws / FULLSTAGE)
    if rc:
        return {"works": (False, tail(txt))}
    o = json.loads(txt.strip().splitlines()[-1])
    return {
        "works": (o["good"] is True and not any((o["low_core"], o["low_clock"], o["preempted"])), o),
        "missing_counters_are_not_clean": (not any(o["missing"].values()) and o["spread_missing"] == [False], o),
        "factors_kept_apart": (o["factors"] == [[8, 12.05, True], [16, 24.05, True]], o["factors"]),
    }

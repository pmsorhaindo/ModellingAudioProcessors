"""Refit of the g3 cut-off region (issue #123), compared with the #51 and #55 fits there (see README.md, "g3 cut-off
refit (issue #123)").

Why: the 6AS6 stage's P2 mode (g3 to ground, our wiring hypothesis, #111) runs with Vg3k = -Vk <= 0, in the g3
cut-off region of the fit, and its result depended on which fit was loaded (#51 or #55, PR #121). This script asks
whether the Raytheon g3 curves settle that region.

Region: every digitised Raytheon current point with Ec3 < 0 (P2 never takes g3 above the cathode). Those are all on the
three graphs that vary g3: p.8 bottom (Ib, Ic2 vs Eb at Ec3 = -1..-14 V), p.10 bottom (Ib, Ic2 vs Ec3, Ec2 family) and
p.11 top (Ib, Ic2 vs Ec3, Ec1 family). Source data only (data/, digitise.py); nothing is invented or re-digitised.
  fit rows   : the region's points of the #55 fit set (fit.R_FIT + fit.R_P8)                         1139 points
  held out   : the region's points of the #55 held-out screen check (p.10 bottom Ic2, p.8 bottom Ic2)  185 points
               and the gm(g1), gm(g3) graphs at Ec3 < 0 (pp. 11-13, held out since #48)               504 points
Refit ('g3_refit'): the #55 model form (model6as6.py) and residual (fit.py: ln((I_model + I0)/(I_data + I0)),
I0 = 0.02 mA, weight 1 per point, the #55 bounds), with the g3-side parameters free (FREE: MU3, V3C, S3, P3, RI, KR,
XA) and the rest held at #55 (FIXED: the Koren cathode current MU, EX, KG1, KP, pinned by the 2901 Ec3 >= 0 points, and
FMAX, KVB). Starts: the #55 and #51 values and N_RANDOM random starts (seed SEED, as fit.random_starts).
Sensitivity variants (same residual): 'per_curve' (each digitised curve weighted equally), 'with_gm' (the gm graphs at
Ec3 < 0 joined to the fit, log residual with G0 = 10 umho as heldout.py), 'p2_window' (only the region's points nearest
P2: Ec1 <= -3 V, plus p.8 bottom Ib at Eb 100-220 V), 'cathode_free' (also MU, EX, KG1, KP, FMAX free).
Metrics (stated in every record): RMS of the log residual, median |relative error|, mean relative error (bias); on
the region, its parts, P2's window and the held-out curves, for #51, #55, the refit and each variant.
Run: python g3_refit.py  (from prototypes/fit6as6; ~3 s) -> results/g3_refit.json. Reads results/fit_results.json.
"""
import csv
import json
import os
from collections import Counter
import numpy as np
from scipy.optimize import least_squares
import model6as6 as M

HERE = os.path.dirname(os.path.abspath(__file__))
I0 = 0.02e-3            # A, fit.py's log-residual offset
G0 = 10.0               # umho, heldout.py's gm log-error offset
H = 0.01                # V, heldout.py's central-difference step
LOW = (0.1, 0.6)        # mA, fit.py's low-current region
SEED = 123
N_RANDOM = 12
SAME = 1e-6             # relative cost difference counted as the same minimum (fit.py)
FREE = ("MU3", "V3C", "S3", "P3", "RI", "KR", "XA")
FIXED = ("MU", "EX", "KG1", "KP", "FMAX", "KVB")
CATHODE = ("MU", "EX", "KG1", "KP", "FMAX")          # also free in the 'cathode_free' variant (KVB stays)
# fit.py's #55 bounds (d_lo55 / d_hi55), per parameter
LO = dict(MU=3, EX=1.0, KG1=50, KP=5, FMAX=0.3, MU3=1, V3C=-30, S3=0.2, P3=0.05, RI=0, KVB=0.5, KR=0.0, XA=0.2)
HI = dict(MU=200, EX=2.0, KG1=1e5, KP=2000, FMAX=1.0, MU3=1000, V3C=30, S3=20, P3=50, RI=2000, KVB=60, KR=0.95, XA=1.5)
# P2's excursion (fullstage/dk6as6/modes.json, #55, 0.1-0.6 mA, drives to 8 V): Vg1k -8.05..-3.15 V (-5.26..-4.25 V
# at rest, where Vg1k = Vg3k = -Vk), Vg3k -12.3..-0.01 V, Vak 138-199 V, Vg2k 108-120 V
P2_EC1_MAX = -3.0
P2_EB = (130.0, 200.0)
FIT_RESULTS = json.load(open(os.path.join(HERE, "results", "fit_results.json")))
P55, P51 = FIT_RESULTS["dual_control"]["params"], FIT_RESULTS["refit_51"]["params"]


def load(fn, val="I_mA"):
    with open(os.path.join(HERE, "data", fn)) as f:
        rows = list(csv.DictReader(ln for ln in f if not ln.startswith("#")))
    for r in rows:
        for k in ("Ec1_V", "Ec2_V", "Ec3_V", "Eb_V", val):
            r[k] = float(r[k])
    return rows


RAY = load("raytheon_5725_p8-11.csv") + [r for r in load("raytheon_5725_p8bottom.csv") if r["quantity"] != "Ic3"]
GM = load("raytheon_5725_gm_p11-13.csv", "gm_umho")
P8B = "p8_plate_vs_Eb_Ec3"


def held_screen(r):
    """The #55 held-out screen check (fit.R_SPLIT): p.10 bottom Ic2 vs Ec3 and p.8 bottom Ic2."""
    return r["quantity"] == "Ic2" and r["graph"] in ("p10_vs_Ec3_Ec2", P8B)


REGION = [r for r in RAY if r["Ec3_V"] < 0]
FIT_ROWS = [r for r in REGION if not held_screen(r)]
HELD_ROWS = [r for r in REGION if held_screen(r)]
GM_REGION = [r for r in GM if r["Ec3_V"] < 0]
P2_WINDOW_FIT = [r for r in FIT_ROWS if r["Ec1_V"] <= P2_EC1_MAX
                 or (r["graph"] == P8B and r["quantity"] == "Ib" and 100.0 <= r["Eb_V"] <= 220.0)]


def _a(rows, *keys):
    return [np.array([r[k] for r in rows]) for k in keys]


def current_model(rows):
    """current(rows, .) with the arrays built once, for the residual."""
    pts = M.Points(*_a(rows, "Ec1_V", "Ec2_V", "Ec3_V", "Eb_V"))
    ib = np.array([r["quantity"] == "Ib" for r in rows])
    return lambda p: np.where(ib, *pts.ip_ig2(p))


def current(rows, p):
    """Model current (A): Ib rows -> plate, Ic2 rows -> screen (fit.predict)."""
    return current_model(rows)(p)


def gm_model(rows):
    """gm(rows, .) with the arrays built once, for the residual."""
    g1, g2, g3, va = _a(rows, "Ec1_V", "Ec2_V", "Ec3_V", "Eb_V")
    pts = [M.Points(g1 + d1, g2, g3 + d3, va) for d1, d3 in ((H, 0), (-H, 0), (0, H), (0, -H))]
    is1 = np.array([r["quantity"] == "gm1" for r in rows])

    def model(p):
        a, b, c, d = (q.ip_ig2(p)[0] for q in pts)
        return np.where(is1, a - b, c - d) / (2 * H) * 1e6
    return model


def gm(rows, p):
    """Model gm (umho): gm1 = dIb/dEc1, gm3 = dIb/dEc3 by central differences (heldout.model_gm)."""
    return gm_model(rows)(p)


def stats(m, d, floor):
    """rms_log: RMS of ln((m + floor)/(d + floor)); median_abs_rel; mean_rel (bias); as heldout.stats."""
    if not len(d):
        return dict(n=0)
    rel = (m - d) / d
    lg = np.log((np.maximum(m, 0) + floor) / (d + floor))
    return dict(n=int(len(d)), rms_log=float(np.sqrt(np.mean(lg ** 2))), median_abs_rel=float(np.median(np.abs(rel))),
                mean_rel=float(np.mean(rel)))


VARIANTS = {   # name: (fit rows, free parameters, per-curve weights, gm graphs in the fit)
    "g3_refit": (FIT_ROWS, FREE, False, False),
    "per_curve": (FIT_ROWS, FREE, True, False),
    "with_gm": (FIT_ROWS, FREE, False, True),
    "p2_window": (P2_WINDOW_FIT, FREE, False, False),
    "cathode_free": (FIT_ROWS, CATHODE + FREE, False, False),
}


def residual(rows, free, per_curve, with_gm):
    i = _a(rows, "I_mA")[0] * 1e-3
    n = Counter((r["graph"], r["curve"]) for r in rows)
    w = np.sqrt([len(rows) / len(n) / n[(r["graph"], r["curve"])] for r in rows]) if per_curve else 1.0
    d = _a(GM_REGION, "gm_umho")[0]
    current_at, gm_at = current_model(rows), gm_model(GM_REGION)

    def res(x):
        p = dict(P55, **dict(zip(free, x)))
        r = w * np.log((np.maximum(current_at(p), 0) + I0) / (i + I0))
        if with_gm:
            r = np.concatenate([r, np.log((np.maximum(gm_at(p), 0) + G0) / (d + G0))])
        return r
    return res


def random_starts(free, n, seed):
    """log-uniform in bounds; uniform where the lower bound is <= 0 (fit.random_starts)"""
    rng = np.random.default_rng(seed)
    return [[rng.uniform(LO[k], HI[k]) if LO[k] <= 0 else float(np.exp(rng.uniform(np.log(LO[k]), np.log(HI[k]))))
             for k in free] for _ in range(n)]


def refit(name):
    rows, free, per_curve, with_gm = VARIANTS[name]
    res = residual(rows, free, per_curve, with_gm)
    lo, hi = [LO[k] for k in free], [HI[k] for k in free]
    starts = [[P55[k] for k in free], [P51.get(k, dict(KR=0.0, XA=1.0).get(k)) for k in free]]
    starts += random_starts(free, N_RANDOM, SEED)
    sols = [least_squares(res, np.clip(s, lo, hi), bounds=(lo, hi), x_scale="jac", max_nfev=20000) for s in starts]
    k = int(np.argmin([s.cost for s in sols]))
    best = sols[k].cost
    p = dict(P55, **{n: float(v) for n, v in zip(free, sols[k].x)})
    same = [abs(s.cost - best) <= SAME * best for s in sols]
    return p, dict(free=list(free), fixed_at_55=[n for n in P55 if n not in free], fit_points=len(rows),
                   per_curve_weights=per_curve, gm_in_fit=with_gm, cost=float(best),
                   cost_at_55=float(0.5 * np.sum(res([P55[n] for n in free]) ** 2)),
                   seeded_same_minimum=int(sum(same[:2])), random_same_minimum=int(sum(same[2:])), random=N_RANDOM,
                   random_seed=SEED, best_start=k,
                   params_at_bound=[n for n, v in zip(free, sols[k].x)
                                    if np.isclose(v, LO[n], rtol=1e-6) or np.isclose(v, HI[n], rtol=1e-6)])


def subsets():
    """{name: (rows, kind)}: the region, its parts, P2's window and the held-out curves (kind: current or gm)."""
    def g(graph, q):
        return [r for r in REGION if r["graph"] == graph and r["quantity"] == q]
    win = [r for r in REGION if r["Ec1_V"] <= P2_EC1_MAX]
    return {
        "region_all": (REGION, "I"),
        "region_fit_rows": (FIT_ROWS, "I"),
        "region_Ib": ([r for r in REGION if r["quantity"] == "Ib"], "I"),
        "region_Ic2": ([r for r in REGION if r["quantity"] == "Ic2"], "I"),
        "region_0.1_to_0.6_mA": ([r for r in REGION if LOW[0] <= r["I_mA"] <= LOW[1]], "I"),
        "p8_bottom_Ib": (g(P8B, "Ib"), "I"),
        "p10_bottom_Ib": (g("p10_vs_Ec3_Ec2", "Ib"), "I"),
        "p11_top_Ib": (g("p11_vs_Ec3_Ec1", "Ib"), "I"),
        "p11_top_Ic2": (g("p11_vs_Ec3_Ec1", "Ic2"), "I"),
        "held_out_screen_p10_bottom_and_p8_bottom_Ic2": (HELD_ROWS, "I"),
        "p2_window_Ec1_le_-3V": (win, "I"),
        "p2_window_Ec1_le_-3V_Ib": ([r for r in win if r["quantity"] == "Ib"], "I"),
        "p2_plate_range_p8_bottom_Ib_Eb_130_200V": ([r for r in g(P8B, "Ib") if P2_EB[0] <= r["Eb_V"] <= P2_EB[1]],
                                                    "I"),
        "outside_region_Ec3_ge_0": ([r for r in RAY if r["Ec3_V"] >= 0], "I"),
        "held_out_gm1_Ec3_lt_0": ([r for r in GM_REGION if r["quantity"] == "gm1"], "gm"),
        "held_out_gm3_Ec3_lt_0": ([r for r in GM_REGION if r["quantity"] == "gm3"], "gm"),
        "held_out_gm1_p2_window": ([r for r in GM_REGION if r["quantity"] == "gm1" and r["Ec1_V"] <= P2_EC1_MAX],
                                   "gm"),
        "held_out_gm3_p2_window": ([r for r in GM_REGION if r["quantity"] == "gm3" and r["Ec1_V"] <= P2_EC1_MAX],
                                   "gm"),
    }


def errors(p):
    out = {}
    for name, (rows, kind) in subsets().items():
        if kind == "I":
            out[name] = stats(current(rows, p), _a(rows, "I_mA")[0] * 1e-3, I0)
        else:
            out[name] = stats(gm(rows, p), _a(rows, "gm_umho")[0], G0)
    return out


def _sheet(rows, graph, curve, sweep, x, val):
    rr = sorted((r for r in rows if r["graph"] == graph and r["curve"] == curve), key=lambda r: r[sweep])
    xs, ys = _a(rr, sweep, val)
    return float(np.interp(x, xs, ys)) if len(xs) and xs.min() <= x <= xs.max() else None


RATIO_EC3 = (-1.0, -2.0, -3.0, -4.0, -4.5, -5.0)


def gm_ratio(p):
    """gm(g3)/gm(g1) of the plate current at Eb = Ec2 = 120 V, Ec1 = -4 V, Ec3 = RATIO_EC3: the nearest sheet
    conditions to P2's rest point (Ec1 = Ec3 = -4.25..-5.26 V), where P2's gain is the difference of the two paths."""
    out = {}
    for e3 in RATIO_EC3:
        r = [dict(Ec1_V=-4.0, Ec2_V=120.0, Ec3_V=e3, Eb_V=120.0, quantity=q) for q in ("gm1", "gm3")]
        g1, g3 = gm(r, p)
        out[f"Ec3_{e3:g}"] = dict(gm1_umho=float(g1), gm3_umho=float(g3), ratio=float(g3 / g1),
                                  Ib_mA=float(current([dict(r[0], quantity="Ib")], p)[0] * 1e3))
    return out


def gm_ratio_sheet():
    out = {}
    for e3 in RATIO_EC3:
        g1 = _sheet(GM, "p12_gm1_vs_Ec3_Ec1", "gm1_Ec1_-4", "Ec3_V", e3, "gm_umho")
        g3 = _sheet(GM, "p13_gm3_vs_Ec3_Ec1", "gm3_Ec1_-4", "Ec3_V", e3, "gm_umho")
        out[f"Ec3_{e3:g}"] = dict(gm1_umho=g1, gm3_umho=g3, ratio=g3 / g1,
                                  Ib_mA=_sheet(RAY, "p11_vs_Ec3_Ec1", "Ib_Ec1_-4", "Ec3_V", e3, "I_mA"))
    return out


def run():
    fits = {name: refit(name) for name in VARIANTS}
    sets = {"refit_51": P51, "dual_control_55": P55, **{n: p for n, (p, _) in fits.items()}}
    return dict(
        issue=123,
        source="Raytheon 5725/6AS6W, 15 Dec 1960 (https://frank.pocnet.net/sheets/138/5/5725.pdf), pp. 8-13 as "
               "digitised in data/ (digitise.py); fit_results.json for the #51 and #55 parameters",
        region="every digitised Raytheon current point with Ec3 < 0 (p.8 bottom, p.10 bottom, p.11 top; Ic3 excluded)",
        metric="rms_log: RMS of ln((model + I0)/(sheet + I0)), I0 = 0.02 mA for currents (fit.py's residual), "
               "G0 = 10 umho for gm (heldout.py); median_abs_rel: median |model/sheet - 1|; mean_rel: mean of "
               "model/sheet - 1 (bias)",
        p2_window=f"Ec1 <= {P2_EC1_MAX} V (P2: Vg1k -8.05..-3.15 V, at rest -5.26..-4.25 V); P2's plate range "
                  f"Eb {P2_EB[0]:g}-{P2_EB[1]:g} V is on p.8 bottom only (at Ec1 = -2 V)",
        points=dict(region=len(REGION), fit_rows=len(FIT_ROWS), held_out_screen=len(HELD_ROWS),
                    held_out_gm=len(GM_REGION), p2_window_variant_fit_rows=len(P2_WINDOW_FIT)),
        fits={n: dict(info, params=p) for n, (p, info) in fits.items()},
        errors={n: errors(p) for n, p in sets.items()},
        gm3_over_gm1_at_Ec1_m4V=dict(sheet=gm_ratio_sheet(), **{n: gm_ratio(p) for n, p in sets.items()}),
    )


if __name__ == "__main__":
    out = run()
    with open(os.path.join(HERE, "results", "g3_refit.json"), "w") as f:
        json.dump(out, f, indent=1)
    for n, f in out["fits"].items():
        print(n, {k: f[k] for k in ("cost", "cost_at_55", "seeded_same_minimum", "random_same_minimum",
                                    "params_at_bound")}, {k: round(f["params"][k], 4) for k in f["free"]})
    for s in out["errors"]["dual_control_55"]:
        print(f"{s:46s}", " | ".join(f"{n[:8]} {e[s]['rms_log']:.3f} {100 * e[s]['mean_rel']:+.0f}%"
                                     for n, e in out["errors"].items()))

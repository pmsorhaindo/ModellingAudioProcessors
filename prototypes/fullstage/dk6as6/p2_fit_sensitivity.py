"""How much P2 (#111's g3-to-ground hypothesis) depends on the valve fit's g3 cut-off region (#123; informational).

The same P2 stage (DK, standard 8x, FIR, 48 kHz, grid_hardness=0 as modes.py, the #111 records; P2's g1 never goes
positive) with each parameter set of the g3 cut-off study: #51 (refit_51), #55 (dual_control, the stage's default) and
the five fits of fit6as6/g3_refit.py (results/g3_refit.json: the refit and its four sensitivity variants). Each fits the
Raytheon g3 curves (Ec3 < 0) to RMS log 0.15-0.21, except p2_window (0.36 over the region, 0.09 in P2's window);
fit6as6/README.md, "g3 cut-off refit (issue #123)". Rk is solved per set for the target current, so bias stays the
meter reading. Per set and bias (BIASES):
  op       Rk, Va, Vk (= -Vg1k = -Vg3k at rest), Ip, Ig2
  gain     the 1 kHz small-signal gain (dk6as6.linear), dB
  paths    the plate current per volt at g1 through its two paths, from the valve law at the operating point with the
           plate held (an approximation: Ra and the coupling caps ignored): vk / vin = a = Rk gk1 / (1 + Rk (gk1 + gk2 +
           gk3)), with gkX = dIk/dVgXk; g1 term gm1 (1 - a), cathode term -(gm2 + gm3) a (gmX = dIp/dVgXk, Vg2k and
           Vg3k both fall by vk). P2's gain is their small difference.
  tones    1 kHz sines at DRIVES V peak: H1 (V peak) and H2-H5 (dBc), harmonics as modes.py (0.5 s, the last 100 cycles)
  doubling the lowest drive on DRIVES with H2 >= H1 (None if none)
like_quality() names the sets that fit the g3 region at least as well as #55 (the spreads RESULTS.md quotes).
Run: python -m dk6as6.p2_fit_sensitivity [--workers N]   (from prototypes/fullstage; ~10 min at 3 workers)
     -> dk6as6/p2_fit_sensitivity.json
"""
import argparse
import json
import os
import sys
import warnings
from concurrent.futures import ProcessPoolExecutor
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from analysis import harmonics, db_rel  # noqa: E402 -- after the sys.path setup
from dk.validate import aligned  # noqa: E402 -- after the sys.path setup
from dk6as6.stage import Stage, ExperimentalWarning  # noqa: E402 -- after the sys.path setup
from dk6as6 import linear, pentode  # noqa: E402 -- after the sys.path setup

FS = 48000.0
T = 0.5
MODE = "P2"
GRID_HARDNESS = 0.0
BIASES = (0.1, 0.15, 0.2, 0.25, 0.45, 0.6)             # mA: the documented doubling currents and the reference ones
DRIVES = (0.5, 1.5, 2.0, 3.0, 4.0)                      # V peak at the input
H = 0.01                                                # V, central differences (fit6as6/heldout.py)
G3_REFIT = os.path.join(pentode.FIT6AS6, "results", "g3_refit.json")


def param_sets():
    """{name: params}: #51, #55 and the g3_refit.json fits, in that order."""
    fits = json.load(open(G3_REFIT))["fits"]
    return {"refit_51": pentode.REFIT_51, "dual_control_55": pentode.DUAL_CONTROL,
            **{n: f["params"] for n, f in fits.items()}}


def stage(p, bias):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ExperimentalWarning)
        return Stage(FS, bias=bias, mode=MODE, experimental=True, grid_hardness=GRID_HARDNESS, pentode=p)


def paths(st):
    """The two small-signal paths of the plate current per input volt (module docstring), A/V."""
    m, d = pentode.model6as6, st.dc
    x = [d["vg1k"], d["vg2k"], d["vg3k"], d["vak"]]

    def g(f, i):
        a, b = list(x), list(x)
        a[i] += H
        b[i] -= H
        return float((f(*a, st.par) - f(*b, st.par)) / (2 * H))
    gm = [g(m.dual_ip, i) for i in range(3)]
    gk = [g(m.dual_cathode, i) for i in range(3)]
    a = st.rk * gk[0] / (1.0 + st.rk * sum(gk))
    return dict(gm1=gm[0], gm2=gm[1], gm3=gm[2], gk1=gk[0], gk2=gk[1], gk3=gk[2], a=a,
                g1_term=gm[0] * (1.0 - a), cathode_term=-(gm[1] + gm[2]) * a)


def tone(p, bias, drive):
    """A 1 kHz sine of `drive` V peak (T s, from rest) through the P2 stage with parameters p at `bias` mA: H1 (V
    peak), H2-H5 (dBc, the last 100 cycles, as modes.py) and the Newton non-convergence count."""
    s = stage(p, bias)
    t = np.arange(int(T * FS) + s.latency_samples) / FS
    r = aligned(s, drive * np.sin(2 * np.pi * 1000 * t))
    hh = harmonics(r["out"], FS, 1000.0, 100)
    return dict(H1_V_peak=float(hh[0]), H_dBc=db_rel(hh)[1:5].tolist(), nonconverged=int(s.nonconv))


def like_quality():
    """The sets that fit the g3 cut-off region at least as well as #55 (g3_refit.json errors, region_all RMS log <=
    #55's): #55 and the whole-region refits. #51 (0.213) and p2_window (0.356) are not; p2_window trades the region
    for P2's window, so what it shows is a window-fit sensitivity, not an ambiguity among equally good fits."""
    e = json.load(open(G3_REFIT))["errors"]
    ref = e["dual_control_55"]["region_all"]["rms_log"]
    return [n for n in param_sets() if e[n]["region_all"]["rms_log"] <= ref]


def point(name, p, bias):
    st = stage(p, bias)
    h, = linear.analog_response(st, [1000.0])
    d = st.dc
    out = dict(set=name, bias_ma=bias, rk=float(st.rk), va=float(d["nodes"]["a"]), vk=float(d["nodes"]["k"]),
               ip=float(d["ip"]), ig2=float(d["ig2"]), gain_1k_db=float(20 * np.log10(abs(h))),
               phase_1k_deg=float(np.degrees(np.angle(h))), paths=paths(st),
               tones={str(drive): tone(p, bias, drive) for drive in DRIVES})
    out["doubling_from_drive"] = next((x for x in DRIVES if out["tones"][str(x)]["H_dBc"][0] >= 0.0), None)
    return out


def _point(a):
    return point(*a)


def run(workers=1):
    sets = param_sets()
    jobs = [(n, p, b) for n, p in sets.items() for b in BIASES]
    with ProcessPoolExecutor(workers) as ex:
        pts = list(ex.map(_point, jobs))
    return dict(issue=123, mode=MODE, fs=FS, quality="standard", grid_hardness=GRID_HARDNESS, biases_ma=BIASES,
                drives_V_peak=DRIVES, params={n: dict(p) for n, p in sets.items()}, points=pts)


def table(res):
    rows = ["| set | " + " | ".join(f"{b:g} mA: gain / H2 at 2 V / doubles from" for b in res["biases_ma"]) + " |",
            "|---|" + "---|" * len(res["biases_ma"])]
    for n in res["params"]:
        cells = []
        for b in res["biases_ma"]:
            q = next(x for x in res["points"] if x["set"] == n and x["bias_ma"] == b)
            dbl = q["doubling_from_drive"]
            cells.append(f"{q['gain_1k_db']:+.1f} dB / {q['tones']['2.0']['H_dBc'][0]:+.1f} dBc / "
                         + (f"{dbl:g} V" if dbl is not None else "—"))
        rows.append(f"| {n} | " + " | ".join(cells) + " |")
    return "\n".join(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=1)
    res = run(ap.parse_args().workers)
    json.dump(res, open(os.path.join(HERE, "p2_fit_sensitivity.json"), "w"), indent=1)
    print(table(res))

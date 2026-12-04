"""Harmonic profile of the 6AS6 stage with the #51 vs the #55 valve fit (#26; informational, not a pass criterion).

Same circuit, same DK method and quality (standard, 8x), and the same target cathode current (stage.BIAS_MA, so Rk is
solved per fit), only the valve parameters change:
  #55 'dual' : fit_results["dual_control"]  (KR = 0.2737, XA = 0.5743; the stage's default)
  #51 'r51'  : fit_results["refit_51"]      (no KR / XA, i.e. KR = 0, XA = 1)
For each: the operating point, the 1 kHz small-signal gain, and H2-H5 (dBc) and THD of the 1 kHz sines at
spice/run_refs.AMPS. Each DK run is checked against its own same-model ngspice reference with dk/validate.CRIT
(validate.run(model=...)), so the difference between the columns is the fits', not the method's.
Run: python -m dk6as6.compare_fits   (from prototypes/fullstage). Writes dk6as6/fit_comparison.json.
The record names the resampler it was made with ("fir"; #170). The committed one is the stage default, k140 (#134):
before #170 it was a shipped-FIR record from #102 (the default then), and the switch of the default to k140
(9a3a62a, #134) is the only change that moved its numbers since.
tests/test_compare_fits.py checks the record without a rerun: its "fir" is the stage default, and its dual column is
entry() of the committed validation run it shares (results.json, P1 0.45 mA standard), so a change to the stage, a
criterion's metric or this schema that reruns results.json flags it.
--rescore (#167): rerun it with its recorded FIR and rewrite only each model's burst comparison with today's
dk/validate.burst_compare, after checking that every other field, the burst's traj_rel and its straddle shift
reproduce exactly (rescore()).
"""
import json
import os
import sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from spice.run_refs import AMPS  # noqa: E402 -- after the sys.path setup
from dk6as6 import validate as V  # noqa: E402 -- after the sys.path setup

LABEL = {"r51": "#51 refit_51", "dual": "#55 dual_control"}


def entry(m, r):
    """Model m's block of the record from its validate.run result r (an in-memory run, or a stored one whose sine and
    harm keys are the AMPS)."""
    return dict(label=LABEL[m], params=r["params"], op=r["op"], ac_gain_1k_db=r["ac_gain_1k_db"],
                harmonics={a: dict(zip(("H2", "H3", "H4", "H5"), r["sine"][a]["H_dBc"][1:5]),
                                   thd_pct=r["sine"][a]["thd_pct"],
                                   H1_peak_V=r["sine"][a]["H_peak_V"][0]) for a in AMPS},
                vs_own_reference=dict(passed=r["passed"], op_rel=r["vs"][m]["op_rel"],
                                      ac_maxdev_db_chain=r["vs"][m]["ac_maxdev_db_chain"],
                                      harm_maxdev_db_tested=max(abs(h["dev_db"]) for a in AMPS
                                                                for h in r["vs"][m]["harm"][a].values()
                                                                if isinstance(h, dict) and h["tested"]),
                                      burst=r["vs"][m]["burst"]))


def compare(quality="standard"):
    runs = {m: V.run(quality=quality, model=m) for m in ("r51", "dual")}
    assert runs["r51"]["fir"] == runs["dual"]["fir"]
    out = dict(quality=quality, oversampling=runs["dual"]["oversampling"], fir=runs["dual"]["fir"], amps_V_peak=AMPS,
               models={m: entry(m, r) for m, r in runs.items()})
    out["difference_55_minus_51"] = difference(out["models"])
    return out


def difference(models):
    """The record's difference_55_minus_51 from its two model blocks: H2-H5 in dB, THD as a ratio."""
    a, b = models["dual"]["harmonics"], models["r51"]["harmonics"]
    return {x: {k: a[x][k] - b[x][k] for k in ("H2", "H3", "H4", "H5")} |
            dict(thd_ratio=a[x]["thd_pct"] / b[x]["thd_pct"]) for x in a}


def table(c):
    hdr = "| drive (V peak) | fit | H2 dBc | H3 dBc | H4 dBc | H5 dBc | THD % |"
    rows = [hdr, "|" + "---|" * 7]
    for a in c["amps_V_peak"]:
        for m in ("r51", "dual"):
            h = c["models"][m]["harmonics"][a]
            rows.append(f"| {a} | {LABEL[m]} | " + " | ".join(f"{h[k]:.2f}" for k in ("H2", "H3", "H4", "H5"))
                        + f" | {h['thd_pct']:.4g} |")
    return "\n".join(rows)


def rescore(path=os.path.join(HERE, "fit_comparison.json")):
    """#167: rescore the committed record's burst comparisons (see the module docstring), rerunning with the FIR the
    record names ("fir", #170; the caller's validate.FIR is restored). ValueError, and nothing written, if the record
    names no FIR (a pre-#170 copy: add the "fir" it was made with, "shipped" for #102's) or the rerun does not
    reproduce it. Returns {model: (min_rel before, after)}."""
    rec = json.load(open(path))
    if "fir" not in rec:
        raise ValueError(f"{path}: names no FIR (a pre-#170 record); add the \"fir\" it was made with")
    fir, V.FIR = V.FIR, rec["fir"]
    try:
        new = json.loads(json.dumps(compare(rec["quality"]), default=float))
    finally:
        V.FIR = fir
    rep = {}
    for m, o in rec["models"].items():
        n = new["models"][m]
        ob, nb = o["vs_own_reference"]["burst"], n["vs_own_reference"]["burst"]
        same = (json.dumps(dict(o, vs_own_reference=None)) == json.dumps(dict(n, vs_own_reference=None))
                and json.dumps(dict(o["vs_own_reference"], burst=None)) == json.dumps(dict(n["vs_own_reference"],
                                                                                         burst=None))
                and nb["straddle_min_rel"] == ob.get("straddle_min_rel", ob["min_rel"])
                and nb["traj_rel"] == ob["traj_rel"])
        if not same:
            raise ValueError(f"{path}: {m} does not reproduce with the {rec['fir']} FIR")
        rep[m] = (ob["min_rel"], nb["min_rel"])
        o["vs_own_reference"]["burst"] = nb
    if json.dumps(dict(rec, models=None)) != json.dumps(dict(new, models=None)):
        raise ValueError(f"{path}: does not reproduce with the {rec['fir']} FIR")
    json.dump(rec, open(path, "w"), indent=1, default=float)
    return rep


if __name__ == "__main__":
    if sys.argv[1:] == ["--rescore"]:
        print(rescore())
        sys.exit(0)
    c = compare()
    json.dump(c, open(os.path.join(HERE, "fit_comparison.json"), "w"), indent=1, default=float)
    print(table(c))
    for m in ("r51", "dual"):
        mm = c["models"][m]
        print(m, {k: mm["op"][k] for k in ("va", "vk", "ia", "ig2")}, f"gain {mm['ac_gain_1k_db']:.3f} dB",
              mm["vs_own_reference"]["passed"])

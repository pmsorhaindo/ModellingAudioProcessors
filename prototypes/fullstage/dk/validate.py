"""Validate the DK stage against both ngspice references (spice/reference_{dz,koren}.json).

  (ii) 'dz'    : same Dempwolf-Zoelzer equations and params as the DK model -> isolates METHOD error.
                 The pass criteria (tightened in #5, see dk/RESULTS.md) are tested against this.
  (i)  'koren' : Koren 12AX7 -> adds MODEL mismatch; reported for information only.
Each quality setting (stage.QUALITY, #17) is validated against the same criteria.
Aliasing (#6): the full offset-tone sweep (dk/aliasing.py) for every setting and both filters, against
aliasing.LIMIT_DBC, reported alongside the 64x ground truth (dk/aliasing_64x.json). Exits with status 1 if a
setting exceeds its aliasing limit.
Run: python -m dk.validate [--workers N]   (from prototypes/fullstage). Writes dk/results.json, one entry per
setting plus "aliasing".
"""
import argparse
import json
import os
import sys
import time
import numpy as np
from scipy.optimize import minimize_scalar
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from analysis import (harmonics, thd, db_rel, tail_tau, tail_window, cross_tau,  # noqa: E402 -- after the sys.path setup
                      burst_shift, straddle_shift)
from spice.run_refs import burst_metrics, AMPS  # noqa: E402 -- after the sys.path setup
from dk.stage import Stage, QUALITY  # noqa: E402 -- after the sys.path setup
from dk import aliasing as AL  # noqa: E402 -- after the sys.path setup
from dk import kernel, linear  # noqa: E402 -- after the sys.path setup

FS = 48000.0
# #5 tightened op 1% -> 0.1%, harmonics 1 dB above -100 dBc -> 0.1 dB above -90 dBc, burst 5/10/5% -> 0.5/1/0.5%,
# each with >= 16x margin on the measured error against the tight-tolerance reference (dk/RESULTS.md).
CRIT = dict(op_rel=0.001, ac_db=0.1, ac_band=(20.0, 20000.0), harm_db=0.1, harm_floor_dbc=-90.0,
            burst_min_rel=0.005, burst_tau_rel=0.01, burst_traj_rel=0.005)
# Stage.process streams through stateful resamplers (#14): its output lags the input by stage.latency_samples
# (base rate). Each run below generates its input latency_samples longer than the window it analyses and drops
# the first latency_samples of output, so out[n] lines up with x[n] and the analysed samples never depend on
# input past the end of the signal (that edge was the #2 artefact; this replaces its GUARD_S trim).


def aligned(stage, x, record=("out",)):
    """x must run stage.latency_samples past the analysis window; returns outputs aligned with x[:len(x) - L]."""
    L = stage.latency_samples
    r = stage.process(x, record)
    return {k: (v[L:] if k != "_internal" else v) for k, v in r.items()}


def _rel(a, b):
    return abs(a / b - 1) if np.isfinite(a) and np.isfinite(b) else None


def burst_compare(dk, ref):
    """The burst criteria of a DK (or C++, or TIGHT ngspice) burst record against its reference's (both
    spice/run_refs.burst_metrics dicts). Shared by both stages (#124): dk6as6/validate wraps it.
      min_rel   the shift (#167; the name pairs it with CRIT's burst_min_rel): |shift / ref shift - 1|, each the burst
                shift (analysis.burst_shift, where it is defined and documented): the cycle-mean Vgk minus rest at
                29.0 ms, the last full-window sample in the burst;
      traj_rel  RMS of the trajectories' difference (each about its own rest) over |ref straddle shift| (the pre-#167
                shift, analysis.straddle_shift; unchanged by #167, see #169);
      tau_rel   the recovery: |tail tau / ref tail tau - 1|, both fitted over the REFERENCE's tail window
                (analysis.tail_tau, where the metric is defined and documented). tau_tested is False where the
                reference has no recovery time, with tau_untested saying why (no window; or no decay: a flat or
                growing tail). The shift and trajectory criteria still compare the whole trajectory then. A DK record
                with no recovery time on that window (it crosses rest, or does not decay) has tau_rel inf and fails.
    Informational only: the cross tau (analysis.cross_tau) and the padded crossing tau the records store
    ("recovery_tau_s", analysis.recovery_tau), which is what tau_rel compared before #124; straddle_min_rel, the shift
    min_rel compared before #167 (min_vgk - rest_vgk, the 30.0 ms sample straddling the burst's end)."""
    shift_ref, straddle_ref = burst_shift(ref), straddle_shift(ref)
    tr = np.array(dk["traj_vgk"]) - dk["rest_vgk"]
    rr = np.array(ref["traj_vgk"]) - ref["rest_vgk"]
    w = tail_window(ref)
    trf = tail_tau(ref, w) if w is not None else float("nan")
    tested = bool(np.isfinite(trf))
    td = tail_tau(dk, w) if tested else float("nan")
    cd, crf = cross_tau(dk), cross_tau(ref)
    return dict(min_rel=abs(burst_shift(dk) / shift_ref - 1),
                shift_v=dict(dk=burst_shift(dk), ref=shift_ref),
                straddle_min_rel=abs(straddle_shift(dk) / straddle_ref - 1),
                traj_rel=float(np.sqrt(np.mean((tr - rr) ** 2)) / abs(straddle_ref)),
                tau_tested=tested,
                **({} if tested else {"tau_untested": "reference: no tail window" if w is None
                                      else "reference: no decay (flat or growing tail)"}),
                tau_rel=(abs(td / trf - 1) if np.isfinite(td) else float("inf")) if tested else None,
                tail_tau_s=dict(dk=td, ref=trf), tail_window_s=w,
                cross_tau_s=dict(dk=cd, ref=crf), cross_tau_rel=_rel(cd, crf),
                padded_tau_s=dict(dk=dk["recovery_tau_s"], ref=ref["recovery_tau_s"]),
                padded_tau_rel=_rel(dk["recovery_tau_s"], ref["recovery_tau_s"]),
                **({"spice_exp_capped": True} if dk.get("spice_exp_capped") else {}),   # 6AS6: not the same law
                t_min_diff_ms=1e3 * (dk["t_min"] - ref["t_min"]),
                ref=dict(rest=ref["rest_vgk"], min=ref["min_vgk"]))


def burst_ok(b):
    """Shift, trajectory and (where the reference has a recovery time) the tail tau, against CRIT."""
    tau_ok = not b["tau_tested"] or (b["tau_rel"] is not None and np.isfinite(b["tau_rel"])
                                     and b["tau_rel"] < CRIT["burst_tau_rel"])
    return bool(b["min_rel"] < CRIT["burst_min_rel"] and b["traj_rel"] < CRIT["burst_traj_rel"] and tau_ok)


def ref(model):
    return json.load(open(os.path.join(ROOT, "spice", f"reference_{model}.json")))


def small_signal(stage, f):
    """Exact small-signal response (dB) of the discretised DK stage at its op point: the stage alone, and the whole
    chain as Stage.process() runs it (interpolator -> stage -> decimator). chain_response is already up -> down;
    before #38 it was squared here, which counted the FIR passband twice (an extra -0.00012 dB at standard,
    -0.00044 dB at hq, at 20 kHz; the IIR's magnitude is flat). The stage's own error is the trapezoidal warping
    (#38, dk/budget.py)."""
    f = np.asarray(f, float)
    Hs = np.abs(linear.stage_response(stage, f))
    Hc = Hs * np.abs(stage.rs.chain_response(f))
    return 20 * np.log10(Hs), 20 * np.log10(Hc)


def prewarp_minimax(factor=4, lo=10e3, hi=20e3, fs=FS):
    """The pre-warp frequency that minimises the worst small-signal deviation (whole chain) from (ii) over
    CRIT["ac_band"] at `fs` base rate and `factor`x oversampling: how stage.PREWARP_HZ was chosen."""
    r = ref("dz")
    f = np.array(r["ac"]["f"])
    sel = (f >= CRIT["ac_band"][0]) & (f <= CRIT["ac_band"][1])
    def worst(f0):
        return float(np.max(np.abs(small_signal(Stage(fs, quality=(factor, f0)), f[sel])[1]
                                               - np.array(r["ac"]["db"])[sel])))
    m = minimize_scalar(worst, bounds=(lo, hi), method="bounded", options=dict(xatol=1.0))
    return dict(fs_base=fs, oversampling=factor, prewarp_hz=float(m.x), ac_maxdev_db_chain=float(m.fun),
                without_prewarp_db=worst(None))


def burst(quality="standard", filt="fir", triode_math="libm", fs=FS):
    """The 4 V 1 kHz tone burst (10-30 ms, 120 ms as the references) through Stage.process: (burst_metrics of the
    internal-rate Vgk, iteration stats)."""
    s = Stage(fs, quality=quality, filt=filt, triode_math=triode_math)
    nb = int(0.12 * fs)
    tb = np.arange(nb + s.latency_samples) / fs
    xb = 4 * np.sin(2 * np.pi * 1000 * tb) * ((tb > 10e-3) & (tb < 30e-3))
    rb = aligned(s, xb, record=("out", "vgk"))
    vg = rb["_internal"]["vgk"]
    ti = (np.arange(len(vg)) - s.rs.up_delay_internal) / s.fs   # Vgk is seen after the interpolator only
    keep = (ti >= 0) & (ti < nb / fs)
    return burst_metrics(ti[keep], vg[keep]), s.iteration_stats()


def run(T=0.5, quality="standard", filt="fir", triode_math="libm", fs=FS, measure_cpu=False):
    """Existing analog-reference criteria at base rate fs; process timing is opt-in."""
    st = Stage(fs, quality=quality, filt=filt, triode_math=triode_math)
    out = dict(criteria=CRIT, fs_base=fs, quality=quality, oversampling=st.os, prewarp_hz=st.prewarp_hz, filter=filt,
               triode_math=triode_math)
    out["resampler"] = dict(latency_samples=st.latency_samples, latency_ms=st.rs.latency_ms,
                            macs_up_down=st.resampler_macs)
    dc = st.dc
    out["op"] = dict(va=dc["nodes"]["a"], vk=dc["nodes"]["k"], ia=dc["ia"], vgk=dc["vgk"], vg=dc["nodes"]["g"])
    R = {m: ref(m) for m in ("dz", "koren")}
    out["vs"] = {}
    for mname, r in R.items():
        o = {}
        o["op_rel"] = {k: abs(out["op"][k] / r["op"][k] - 1) for k in ("va", "vk", "ia", "vgk")}
        f = np.array(r["ac"]["f"])
        sel = (f >= CRIT["ac_band"][0]) & (f <= CRIT["ac_band"][1])
        ds, dch = small_signal(st, f[sel])
        refdb = np.array(r["ac"]["db"])[sel]
        o["ac_maxdev_db_stage"] = float(np.max(np.abs(ds - refdb)))
        o["ac_maxdev_db_chain"] = float(np.max(np.abs(dch - refdb)))
        o["ac_worst_f_stage"] = float(f[sel][np.argmax(np.abs(ds - refdb))])
        o["ac_worst_f_chain"] = float(f[sel][np.argmax(np.abs(dch - refdb))])
        o["ac_dev_at"] = {str(int(fx)): float((ds - refdb)[np.argmin(abs(f[sel] - fx))])
                          for fx in (20, 100, 1000, 10000, 20000)}
        o["ac_chain_dev_at"] = {str(int(fx)): float((dch - refdb)[np.argmin(abs(f[sel] - fx))])
                                for fx in (20, 100, 1000, 10000, 20000)}
        out["vs"][mname] = o
    out["ac_gain_1k_db"] = float(small_signal(st, [1000.0])[0][0])

    out["sine"], times, its, loops = {}, {}, {}, dict(kernel=0, python=0)
    n = int(T * fs)
    for a in AMPS:
        s = Stage(fs, quality=quality, filt=filt, triode_math=triode_math)
        t = np.arange(n + s.latency_samples) / fs
        t0 = time.perf_counter() if measure_cpu else None
        with kernel.counting() as ran:                        # which loop the timing measures
            y = aligned(s, float(a) * np.sin(2 * np.pi * 1000 * t))["out"]
        loops = {k: loops[k] + ran[k] for k in loops}
        if measure_cpu:
            times[a] = (time.perf_counter() - t0) / (len(t) / fs)
        h = harmonics(y, fs, 1000.0, 100)
        out["sine"][a] = dict(H_peak_V=h[:5].tolist(), H_dBc=db_rel(h)[:5].tolist(), thd_pct=100 * thd(h))
        its[a] = s.iteration_stats()
    for mname, r in R.items():
        o = out["vs"][mname]
        o["harm"] = {}
        for a in AMPS:
            rd = np.array(r["sine"][a]["H_dBc"])
            dd = np.array(out["sine"][a]["H_dBc"])
            rows = {}
            for hk in range(1, 5):          # H2..H5
                rows[f"H{hk+1}"] = dict(ref_dBc=float(rd[hk]), dk_dBc=float(dd[hk]), dev_db=float(dd[hk] - rd[hk]),
                                        tested=bool(rd[hk] > CRIT["harm_floor_dbc"]))
            rows["H1_dev_db"] = float(20 * np.log10(out["sine"][a]["H_peak_V"][0] / r["sine"][a]["H_peak_V"][0]))
            rows["thd_ref_pct"] = r["sine"][a]["thd_pct"]
            rows["thd_dk_pct"] = out["sine"][a]["thd_pct"]
            o["harm"][a] = rows

    out["burst"], its["burst"] = burst(quality, filt, triode_math, fs)
    for mname, r in R.items():
        out["vs"][mname]["burst"] = burst_compare(out["burst"], r["burst"])
    out["iterations"] = its
    if measure_cpu:
        out["cpu"] = dict(method=f"time.perf_counter around Stage.process ({kernel.loop_name(loops)}, one core, "
                                 f"{fs:g} Hz base, "
                                 f"{st.os}x OS, "
                                 f"{filt} half-band resampling included); value = seconds of CPU per second of audio",
                          seconds_per_second=times)
    o = out["vs"]["dz"]
    out["pass_vs_dz"] = dict(
        op=all(v < CRIT["op_rel"] for v in o["op_rel"].values()),
        ac_stage=o["ac_maxdev_db_stage"] < CRIT["ac_db"],
        ac_chain=o["ac_maxdev_db_chain"] < CRIT["ac_db"],
        harmonics=all(abs(h["dev_db"]) < CRIT["harm_db"] for a in AMPS for k, h in o["harm"][a].items()
                      if isinstance(h, dict) and h["tested"]),
        burst=burst_ok(o["burst"]))
    return out


def aliasing(workers=None):
    """Full sweep (aliasing.SWEEP_HZ x DRIVES, 1 s windows) for every quality setting and filter, checked against
    aliasing.LIMIT_DBC. Per setting / filter / drive: the worst tone, its total, the limit and the margin, and the
    64x ground truth at the same tone and drive, and whether the worst tone is in the lean CI subset."""
    t0 = time.perf_counter()
    recs = AL.sweep([(q, flt) for q in QUALITY for flt in AL.FILTERS], workers=workers)
    gt = AL.load_ground_truth()["records"]
    worst = {}
    for (q, flt, d), (w, f, lim, ok) in AL.check_limits(recs).items():
        g = next(r for r in gt if r["filt"] == flt and r["drive"] == d and r["tone"] == f)
        worst[f"{q}/{flt}/{d:g}V"] = dict(worst_dbc=w, tone=f, limit_dbc=lim, margin_db=lim - w, passed=ok,
                                          ground_truth_dbc=g["total_dbc"], tone_in_ci=f in AL.CI_TONES[(q, flt)][d])
    return dict(method=dict(tones=AL.SWEEP_HZ, drives=AL.DRIVES, settle_s=AL.SETTLE_S, window_s=AL.WINDOW_S,
                            band_hz=AL.BAND_HZ, mask_bins=AL.MASK_BINS, margin_db=AL.MARGIN_DB),
                wall_s=time.perf_counter() - t0, worst=worst, passed=all(v["passed"] for v in worst.values()),
                records=recs)


# Committed 12AX7 records holding dk.validate.run results (a DK or C++ burst record beside its "vs" comparisons).
RESCORE_FILES = ("dk/results.json", "dk/results_fastmath.json", "dk/results_sample_rates.json",
                 "dk/results_issue96_shipped.json", "cpp/results_sample_rates.json",
                 "cpp/results_internal_rate_proposal.json",
                 "../wdf/wdf/results.json")          # prototypes/wdf: dk.validate.run with its WdfStage (#12)


def _runs(x):
    """Every dk.validate.run-shaped dict inside a loaded record (any nesting)."""
    if isinstance(x, dict):
        if isinstance(x.get("burst"), dict) and "traj_t" in x["burst"] and isinstance(x.get("vs"), dict):
            yield x
        for v in x.values():
            yield from _runs(v)
    elif isinstance(x, list):
        for v in x:
            yield from _runs(v)


def rescore(files=RESCORE_FILES):
    """Re-evaluate the burst comparison (burst_compare, #124) of every run in `files` from its stored burst record and
    the committed references (no simulation), and rewrite the files. Returns {file: [(tau_rel before, after,
    burst pass before, after) per run, vs dz]}."""
    R = {m: ref(m)["burst"] for m in ("dz", "koren")}
    out = {}
    for fn in files:
        path = os.path.join(ROOT, fn)
        raw = open(path).read()
        res = json.loads(raw)
        rep = out.setdefault(fn, [])
        for r in _runs(res):
            before = (r["vs"]["dz"]["burst"]["tau_rel"], r["pass_vs_dz"]["burst"])
            for m in r["vs"]:
                r["vs"][m]["burst"] = burst_compare(r["burst"], R[m])
            r["pass_vs_dz"]["burst"] = burst_ok(r["vs"]["dz"]["burst"])
            rep.append((before[0], r["vs"]["dz"]["burst"]["tau_rel"], before[1], r["pass_vs_dz"]["burst"]))
        open(path, "w").write(json.dumps(res, indent=1, default=float) + ("\n" if raw.endswith("\n") else ""))
    return out


def summary(res):
    lines = [json.dumps(dict(op=res["op"], pass_vs_dz=res["pass_vs_dz"]), default=float)]
    for m in ("dz", "koren"):
        o = res["vs"][m]
        lines.append(f"{m}: op_rel {o['op_rel']} ac stage {o['ac_maxdev_db_stage']:.3f} dB "
                     f"@ {o['ac_worst_f_stage']:.0f} Hz, "
                     f"chain {o['ac_maxdev_db_chain']:.3f} dB @ {o['ac_worst_f_chain']:.0f}; at {o['ac_dev_at']} chain "
                     f"{o['ac_chain_dev_at']}")
        lines.append(f"{m}: burst {o['burst']}")
        for a in AMPS:
            lines.append(f"{m} {a}: " + str({k: (round(v['dev_db'], 3), v['tested'])
                                             if isinstance(v, dict) else round(v, 3)
                                            for k, v in o["harm"][a].items()}))
    lines.append(str({k: (round(v["mean"], 2), v["max"], v["nonconverged"]) for k, v in res["iterations"].items()}))
    if "cpu" in res:
        lines.append(str(res["cpu"]["seconds_per_second"]))
    lines.append(str({k: res["burst"][k] for k in ("rest_vgk", "min_vgk", "t_min", "recovery_tau_s")}))
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=os.cpu_count(), help="processes for the aliasing sweep")
    ap.add_argument("--measure-cpu", action="store_true", help="opt in to the informational process timing")
    ap.add_argument("--triode-math", default="libm", choices=("libm", "fast"),
                    help="fast (#18): every setting with dk/fastmath.py's exp/log1p/pow against the same criteria, "
                         "-> dk/results_fastmath.json (no aliasing sweep or prewarp search; results.json untouched)")
    ap.add_argument("--rescore", action="store_true",
                    help="#124: re-evaluate every committed RESCORE_FILES burst comparison from the stored records "
                         "(no simulation) and rewrite them")
    args = ap.parse_args()
    if args.rescore:
        print(json.dumps(rescore(), indent=1, default=float))
        sys.exit(0)
    if args.triode_math == "fast":
        res = {q: run(quality=q, triode_math="fast", measure_cpu=args.measure_cpu) for q in QUALITY}
        json.dump(res, open(os.path.join(HERE, "results_fastmath.json"), "w"), indent=1, default=float)
        for q in QUALITY:
            print(f"== {q} (triode_math=fast)")
            print(summary(res[q]))
        bad = [q for q in QUALITY if not all(res[q]["pass_vs_dz"].values())]
        sys.exit(f"criteria failed with fast math: {bad}" if bad else 0)
    res = {q: run(quality=q, measure_cpu=args.measure_cpu) for q in QUALITY}
    res["prewarp_minimax"] = prewarp_minimax()
    res["aliasing"] = aliasing(args.workers)
    json.dump(res, open(os.path.join(HERE, "results.json"), "w"), indent=1, default=float)
    for q in QUALITY:
        print(f"== {q}: {res[q]['oversampling']}x, prewarp {res[q]['prewarp_hz']}, resampler {res[q]['resampler']}")
        print(summary(res[q]))
    print("prewarp_minimax", res["prewarp_minimax"])
    al = res["aliasing"]
    print(f"== aliasing: full sweep, {al['wall_s']:.0f} s wall")
    print(AL.table(al["records"] + AL.load_ground_truth()["records"]))
    for k, v in al["worst"].items():
        print(f"{k}: worst {v['worst_dbc']:.2f} dBc at {v['tone']} Hz (64x {v['ground_truth_dbc']:.2f}), "
              f"limit {v['limit_dbc']:.1f}, margin {v['margin_db']:.2f} dB, {'pass' if v['passed'] else 'FAIL'}"
              + ("" if v["tone_in_ci"] else "  (worst tone not in aliasing.CI_TONES: update the CI subset)"))
    if not al["passed"]:
        sys.exit("aliasing limit exceeded: " + ", ".join(k for k, v in al["worst"].items() if not v["passed"]))

"""#171: rerun every committed 44.1 kHz-family DK burst comparison with the exact one-period analysis.cycle_mean.

Before #171 cycle_mean averaged round(fs / f0) samples. At the 44.1 kHz family's internal rates (fs / 1 kHz = 176.4,
352.8, 705.6, ...) that is not one period, so part of the burst's fundamental leaked into every stored trajectory
sample, and those records cannot be rescored from what they store. This re-renders each such burst (the DK stage,
Python or C++; no ngspice: the references are 1 MHz, an integer period, and do not change), and checks that the
re-render reproduces the committed record bit for bit when measured with the pre-#171 rounded mean
(burst_metrics_pre171): the burst record, its Newton iteration stats and, for the grid-ADAA rows (no stored record), the
whole row. Only then does it write the exact-mean record, and the comparisons, pass flags, parity deviations and
failure lists derived from it. Nothing else in a file changes. If any record of a file does not reproduce, it raises
and nothing in that file is written. Records at integer periods (the 48 kHz family) are not touched.

Families (independent; each writes only its own files). Run once: a record rewritten here no longer reproduces with
the pre-#171 mean, so a second run refuses and writes nothing.
  12ax7      Python and C++ (cpp/test_core, -O2) 12AX7 runs at 44.1 / 88.2 / 176.4 kHz: dk/ and cpp/
             results_sample_rates.json, cpp/results_internal_rate_proposal.json, dk/results_issue96_shipped.json, and
             the C++ / Python parity deviations between them (cpp/validate_cpp.compare)
  6as6       Python 6AS6 grid-bound runs at 44.1 kHz: dk6as6/results_grid_bounds_T_44100.json and the 44.1 kHz half of
             results_grid_bounds_T_burst8V.json
  grid-adaa  dk6as6/grid_adaa_results.json's 44.1 kHz rows, re-rendered with grid_adaa_screen.cpp (--lib: built as
             dk6as6/RESULTS.md's #154 reproduction steps say, grid_adaa_measure.build_screen)
Run from prototypes/fullstage:  python rerun_cycle_mean.py FAMILY [--workers N] [--lib RSD-1.so]
Prints, per comparison, the shift / trajectory / tail-tau relative errors and the burst pass flag before -> after.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
from analysis import integer_period, recovery_tau  # noqa: E402 -- after the sys.path setup
from spice.run_refs import burst_metrics  # noqa: E402 -- after the sys.path setup

KEYS = ("min_rel", "traj_rel", "tau_rel")


def burst_metrics_pre171(t, vgk, f0=1e3):
    """spice/run_refs.burst_metrics before #171, verbatim but for the mean: an n = round(fs / f0) sample boxcar at any
    rate, and the trajectory interpolated from it."""
    fs = 1.0 / (t[1] - t[0])
    n = int(round(fs / f0))
    b = np.convolve(vgk, np.ones(n) / n, "same")
    rest = float(np.mean(b[(t > 2e-3) & (t < 9e-3)]))
    m = (t > 10.5e-3) & (t < 119e-3)
    i = np.argmin(b[m])
    tau = recovery_tau(t, b, 30.5e-3, rest)
    tg = np.arange(0.0, 0.119, 0.5e-3)
    return dict(rest_vgk=rest, min_vgk=float(b[m][i]), t_min=float(t[m][i]), recovery_tau_s=tau,
                traj_t=tg.tolist(), traj_vgk=np.interp(tg, t, b).tolist())


def non_integer_period(fs_internal, f0=1e3):
    return not integer_period(fs_internal, f0)


class Both:
    """Stands in for burst_metrics in a generator module: returns the exact (#171) burst record and keeps the rounded
    (pre-#171) one of the same trace, to check against the committed record."""
    def __init__(self):
        self.rounded = []

    def __call__(self, t, vgk, f0=1e3):
        self.rounded.append(burst_metrics_pre171(t, vgk, f0))
        return burst_metrics(t, vgk, f0)


@contextmanager
def both(module):
    cap, saved = Both(), module.burst_metrics
    module.burst_metrics = cap
    try:
        yield cap
    finally:
        module.burst_metrics = saved


def canon(x):
    """x as its committed JSON reads (so NaN, tuples and numpy scalars compare as written)."""
    return json.dumps(x, default=float, sort_keys=True)


def same(a, b):
    return canon(a) == canon(b)


def load(rel):
    raw = open(os.path.join(ROOT, rel)).read()
    return json.loads(raw), raw.endswith("\n")


def save(rel, x, nl):
    open(os.path.join(ROOT, rel), "w").write(json.dumps(x, indent=1, default=float) + ("\n" if nl else ""))


def _crit(b):
    return {k: b[k] for k in KEYS}


def _reproduce(rounded, its, r_burst, r_its, where):
    flag = {"spice_exp_capped": True} if r_burst.get("spice_exp_capped") else {}
    if not same(dict(rounded, **flag), r_burst) or not same(its, r_its):
        raise ValueError(f"{where}: the re-rendered burst does not reproduce the committed record (rounded mean)")


# --- 12AX7 (dk.validate.run-shaped runs, Python and C++) ------------------------------------------------------------
def build_historical_core():
    """cpp/test_core (-O2, as cpp/validate_cpp.build) with the 127-tap first FIR at 44.1 kHz too: the C++ core as #95
    measured it, before #96's 215-tap 44.1 kHz exception (a scratch copy with that one table row changed)."""
    import shutil
    import subprocess
    import tempfile
    from cpp.build import CXXFLAGS, compiler
    root = tempfile.mkdtemp(prefix="dkcore_pre96_")
    for name in ("cpp/test_core.cpp", "cpp/dk_core.h", "cpp/alloc_hooks.h", "dk/fastmath.h", "dk/fastmath_tables.h"):
        os.makedirs(os.path.join(root, os.path.dirname(name)), exist_ok=True)
        shutil.copyfile(os.path.join(ROOT, name), os.path.join(root, name))
    core = os.path.join(root, "cpp/dk_core.h")
    code = open(core).read()
    row = "FIRST_FIR_BY_RATE[] = {{44100.0, FIR_FIRST_44100_TAPS}};"
    if code.count(row) != 1:
        raise RuntimeError("expected one 44.1 kHz first-FIR row in cpp/dk_core.h")
    open(core, "w").write(code.replace(row, "FIRST_FIR_BY_RATE[] = {{44100.0, FIR_FIRST_TAPS}};"))
    exe = os.path.join(root, "test_core")
    subprocess.run([compiler(), *CXXFLAGS, "-O2", "-o", exe, os.path.join(root, "cpp/test_core.cpp")], check=True,
                   capture_output=True, text=True)
    return exe


def _12ax7_render(job, exe=None):
    """job = (backend, fs, quality, pre96): pre96 renders with the 127-tap first FIR at 44.1 kHz (the #95 records,
    made before #96; Python: no FIRST_FIR_TAPS_BY_RATE exception; C++: build_historical_core, passed as exe)."""
    backend, fs, quality, pre96 = job
    from dk import resample as RS, validate as V
    saved = V.Stage, RS.FIRST_FIR_TAPS_BY_RATE
    if backend == "cpp":
        from cpp import validate_cpp as VC
        VC.EXE = exe
        V.Stage = VC.CppStage
    if pre96:
        RS.FIRST_FIR_TAPS_BY_RATE = {}
    try:
        with both(V) as cap:
            new, its = V.burst(quality, fs=fs)
    finally:
        V.Stage, RS.FIRST_FIR_TAPS_BY_RATE = saved
    return cap.rounded[0], new, its


def _quality(r):
    return tuple(r["quality"]) if isinstance(r["quality"], list) else r["quality"]


def family_12ax7(workers):
    from dk import validate as V, sample_rates as SR
    from cpp import validate_cpp as VC
    R = {m: V.ref(m)["burst"] for m in ("dz", "koren")}
    rate_files = ("dk/results_sample_rates.json", "cpp/results_sample_rates.json",
                  "cpp/results_internal_rate_proposal.json")
    files = {f: load(f) for f in (*rate_files, "dk/results_issue96_shipped.json")}
    runs = []          # (file, label, run dict, backend)
    for f in rate_files:
        backend = files[f][0]["method"]["backend"]
        for fs, row in files[f][0]["rates"].items():
            for q, r in row["settings"].items():
                runs.append((f, f"{fs}/{q}", r, backend))
    for q, e in files["dk/results_issue96_shipped.json"][0]["reference"].items():
        for backend in ("python", "cpp"):
            runs.append(("dk/results_issue96_shipped.json", f"reference/{q}/{backend}", e[backend], backend))
    runs = [x for x in runs if non_integer_period(x[2]["fs_base"] * x[2]["oversampling"])]
    # The sample-rate records' 44.1 kHz rows are #95's, made before #96 (dk/RESULTS.md, "Host sample rates (#74)"):
    # their method has no fir_first_taps_44100, and they are rerun with the 127-tap first FIR they were made with.
    jobs = [(b, float(r["fs_base"]), _quality(r), r["fs_base"] == 44100 and f.endswith("results_sample_rates.json")
             and "fir_first_taps_44100" not in files[f][0]["method"]) for f, _, r, b in runs]
    py = list(dict.fromkeys(j for j in jobs if j[0] == "python"))
    with ProcessPoolExecutor(workers) as ex:
        res = dict(zip(py, ex.map(_12ax7_render, py, chunksize=1)))
    exe = {False: VC.build(), True: build_historical_core()}
    res.update({j: _12ax7_render(j, exe[j[3]]) for j in jobs if j[0] == "cpp"})
    rep = []
    for (f, label, r, backend), j in zip(runs, jobs):
        rounded, new, its = res[j]
        _reproduce(rounded, its, r["burst"], r["iterations"]["burst"], f"{f} {label}")
        before = {m: _crit(r["vs"][m]["burst"]) for m in r["vs"]}, r["pass_vs_dz"]["burst"]
        r["burst"] = new
        for m in r["vs"]:
            r["vs"][m]["burst"] = V.burst_compare(new, R[m])
        r["pass_vs_dz"]["burst"] = V.burst_ok(r["vs"]["dz"]["burst"])
        rep.append(dict(file=f, run=label, backend=backend, oversampling=r["oversampling"],
                        before=before[0], after={m: _crit(r["vs"][m]["burst"]) for m in r["vs"]},
                        pass_before=before[1], pass_after=r["pass_vs_dz"]["burst"]))
    # File-level results derived from the runs: failure lists and the C++ / Python parity deviations.
    BURST_DEV = ("burst_v", "burst_t_s", "burst_tau_rel", "burst_crit", "pass_vs_dz")

    def parity(old, c, p, where):
        d = VC.compare(c, p)
        for k, v in old.items():
            if k not in BURST_DEV and not same(d[k], v):
                raise ValueError(f"{where}: parity deviation {k} changed ({v} -> {d[k]})")
        rep.append(dict(parity=where, before={k: old[k] for k in BURST_DEV[:4]}, after={k: d[k] for k in BURST_DEV[:4]},
                        failed_before=None, failed_after=VC.check(d)))
        return d
    out = {}
    for f in rate_files:
        x = files[f][0]
        before = list(x["failures"])
        x["failures"] = SR.failures(x)
        out[f] = (before, x["failures"])
    cr, pr = files["cpp/results_sample_rates.json"][0], files["dk/results_sample_rates.json"][0]
    for fs, row in cr["python_comparison"].items():
        if any(non_integer_period(float(fs) * r["oversampling"]) for r in cr["rates"][fs]["settings"].values()):
            for q, e in row.items():
                before = e["failed"]
                e["deviation"] = parity(e["deviation"], cr["rates"][fs]["settings"][q], pr["rates"][fs]["settings"][q],
                                        f"cpp/results_sample_rates.json python_comparison/{fs}/{q}")
                e["failed"] = VC.check(e["deviation"])
                rep[-1]["failed_before"] = before
    sh = files["dk/results_issue96_shipped.json"][0]
    fails = list(sh["failures"])
    for q, e in sh["reference"].items():
        before = e["failed"]
        e["comparison"] = parity(e["comparison"], e["cpp"], e["python"],
                                 f"dk/results_issue96_shipped.json reference/{q}")
        e["failed"] = VC.check(e["comparison"])
        rep[-1]["failed_before"] = before
        bad = bool(e["failed"]) or not all(e["python"]["pass_vs_dz"].values())
        if bad != (f"reference/{q}" in fails):
            fails = [x for x in fails if x != f"reference/{q}"] + ([f"reference/{q}"] if bad else [])
    out["dk/results_issue96_shipped.json"] = (sh["failures"], fails)
    sh["failures"] = fails
    for f, (x, nl) in files.items():
        save(f, x, nl)
    return dict(runs=rep, failures=out)


# --- 6AS6 grid-bound runs (dk6as6.validate) -------------------------------------------------------------------------
def _6as6_render(job):
    fs, quality, filt, model, bias, mode, amp = job
    from dk6as6 import validate as V6
    V6.FS = fs                      # validate reads its module-level FS at call time (as grid_bounds_burst does)
    with both(V6) as cap:
        m, its = V6.burst(quality, filt, model, bias, mode, amp=amp)
    return cap.rounded[0], m, its


def family_6as6(workers):
    from dk6as6 import validate as V6
    from spice6as6.run_refs import burst_ref_file
    f4, f8 = "dk6as6/results_grid_bounds_T_44100.json", "dk6as6/results_grid_bounds_T_burst8V.json"
    files = {f: load(f) for f in (f4, f8)}
    runs = []          # (file, label, run, job, committed iteration stats)
    rec = files[f4][0]
    for s, sb in rec["results"].items():
        for b, rb in sb.items():
            for q, r in rb.items():
                if non_integer_period(r["fs_base"] * r["oversampling"]):
                    runs.append((f4, f"{s}/{b}/{q}", r, (float(r["fs_base"]), r["quality"], r["filter"], r["model"],
                                                         r["bias_ma"], r["mode"], 4.0), r["iterations"]["burst"]))
    rec = files[f8][0]
    for fs, d in rec["results"].items():
        for s, sb in d.items():
            for b, rb in sb.items():
                for q, r in rb.items():
                    if non_integer_period(r["fs_base"] * r["oversampling"]):
                        runs.append((f8, f"{fs}/{s}/{b}/{q}", r, (float(r["fs_base"]), r["quality"], "fir",
                                                                   r["model"], r["bias_ma"], rec["mode"],
                                                                   float(r["burst_amp_v"])), r["iterations"]))
    with ProcessPoolExecutor(workers) as ex:
        res = list(ex.map(_6as6_render, [x[3] for x in runs], chunksize=1))
    rep = []
    for (f, label, r, job, its0), (rounded, new, its) in zip(runs, res):
        _reproduce(rounded, its, r["burst"], its0, f"{f} {label}")
        r["burst"] = new
        if f == f4:
            o = r["vs"][r["model"]]
            before = _crit(o["burst"]), r["passed"]["burst"], V6.status(r)
            o["burst"] = V6.burst_compare(new, V6.ref(r["model"], r["bias_ma"], r["mode"])["burst"])
            cmp = o["burst"]
        elif r.get("reference_pending"):
            rep.append(dict(file=f, run=label, reference_pending=True))
            continue
        else:
            before = _crit(r["vs"]), r["passed"]["burst"], V6.status(r)
            r["vs"] = V6.burst_compare(new, json.load(open(burst_ref_file(r["model"], r["bias_ma"], job[5],
                                                                          job[6])))["burst"])
            cmp = r["vs"]
        r["passed"]["burst"] = None if cmp.get("spice_exp_capped") else V6.burst_ok(cmp)
        rep.append(dict(file=f, run=label, before=before[0], after=_crit(cmp), pass_before=before[1],
                        pass_after=r["passed"]["burst"], status_before=before[2], status_after=V6.status(r)))
    for f, (x, nl) in files.items():
        save(f, x, nl)
    return rep


# --- grid-ADAA rows (dk6as6/grid_adaa_validate.compare, C++ renderer) -------------------------------------------------
def _grid_adaa_render(job):
    lib, row = job
    from dk6as6 import grid_adaa_validate as GV, validate as V6
    with both(V6) as cap:
        new = GV.compare((lib, row["config"], row["fs"], (row["mode"], row["bias"])))
    ref = json.load(open(V6.ref_file("dualg", row["bias"], row["mode"])))["burst"]
    c = V6.burst_compare(cap.rounded[0], ref)
    old = dict(new, burst={k: (float(c[k]) if c[k] is not None and np.isfinite(c[k]) else None)
                           for k in ("min_rel", "traj_rel", "tau_rel", "straddle_min_rel")},
               passed=dict(new["passed"], burst=None if new["passed"]["burst"] is None else bool(V6.burst_ok(c))))
    return old, new


def family_grid_adaa(workers, lib):
    from dk6as6.adaa_validate import rescored
    from dk6as6.grid_adaa_measure import config
    rel = "dk6as6/grid_adaa_results.json"
    path = os.path.join(ROOT, rel)
    text = open(path).read()
    rows = [r for r in json.loads(text)["validation"]
            if "burst" in r and non_integer_period(r["fs"] * config(r["config"])[1])]
    with ProcessPoolExecutor(workers) as ex:
        res = list(ex.map(_grid_adaa_render, [(os.path.abspath(lib), r) for r in rows], chunksize=1))
    rep = []
    for row, (old, new) in zip(rows, res):
        where = f"{rel} {row['config']} {row['fs']} {row['mode']} {row['bias']}"
        if not same(old, row):
            raise ValueError(f"{where}: the re-render does not reproduce the committed row (rounded mean)")
        line = json.dumps(row)
        if text.count(line) != 1:
            raise ValueError(f"{where}: row not found once as written")
        text = text.replace(line, json.dumps(rescored(row, new)))
        rep.append(dict(file=rel, run=where.split(" ", 1)[1], before=_crit(row["burst"]), after=_crit(new["burst"]),
                        pass_before=row["passed"]["burst"], pass_after=new["passed"]["burst"]))
    open(path, "w").write(text)
    return rep


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("family", choices=("12ax7", "6as6", "grid-adaa"))
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--lib", help="grid-adaa: grid_adaa_screen.cpp built for RSD-1 (grid_adaa_measure.build_screen)")
    ap.add_argument("--report", help="also write the before / after report here (JSON)")
    a = ap.parse_args()
    if a.family == "grid-adaa" and not a.lib:
        ap.error("grid-adaa needs --lib")
    rep = (family_12ax7(a.workers) if a.family == "12ax7" else family_6as6(a.workers) if a.family == "6as6"
           else family_grid_adaa(a.workers, a.lib))
    s = json.dumps(rep, indent=1, default=float)
    if a.report:
        open(a.report, "w").write(s + "\n")
    print(s)

"""The offered 6AS6 quality tiers on the C++ core (#113, Michael's decision of 25 Dec 2026): the assessment sweep, its
tables, and the C++ aliasing guard that CI runs, under the inaudibility criterion (dk6as6/inaudible.py).

The tiers are target internal rates (dk6as6.stage.TIER_OS / tier_os; cpp/dk6as6_core.h tier_os, which the plugin
runs): Eco 8x, Standard 16x, HQ 32x at 44.1 / 48 kHz, halving per doubling of the host rate. Each has its own bar:
  eco       a regression ratchet only: every guard point's criterion margin within TOLERANCE_DB (1.5 dB) of its
            committed baseline. Eco is NOT held to the criterion (the relaxed bar of decision 4); the sweep records
            how far it misses.
  standard  the criterion (margin >= 0: every alias product in 20 Hz-20 kHz below -100 dBFS and >= 10 dB under
            Terhardt's threshold of hearing, 0 dBFS = the output peak, a 0 dBFS sine = 105 dB SPL), plus the ratchet.
  hq        the criterion with at least stage.HQ_MARGIN_DB (18.5 dB) to spare, at the one-decimal precision the
            decision states it in (margin >= stage.HQ_BAR_DB, 18.45 dB: its tightest point, which PR #146 reported as
            +18.5, reads +18.46), plus the ratchet. HQ's bar is stated on the measured tone grid GRID_HZ up to
            19997 Hz only; above it, a measured counterexample reads +18.33 dB at 19999 Hz at 44.1 kHz (#217;
            Michael, 29 Dec 2026: the claim stays on the grid and k140 stays as is).
The bars cover inputs below 20 kHz as GRID_HZ samples them (inputs between 20 kHz and Nyquist are #147, tracked
separately).

Settings: the supported envelope with the default grid current (dk6as6.stage.SUPPORTED_MA since #113): P1 at 0.1 /
0.25 / 0.45 / 0.6 mA and T at 0.1 / 0.25 / 0.35 mA (0.35 = the top of T's envelope, Michael's cap). P2 is experimental
and not offered as supported, so it is not assessed here (dk6as6/RESULTS.md, #123). Every post-filter position (off,
4k, 7k: the criterion references each output's own peak, which the filter lowers; PR #146 review round 1), 2 and 8 V
peak, 44.1 and 48 kHz, the 29 tones of dk6as6.grid_bounds_inaudible.GRID_HZ (dk.aliasing.SWEEP_HZ plus the band edge
to 19997 Hz). Signal and metric as dk6as6.grid_bounds_inaudible: a coherent tone (dk.aliasing.tone_bin) from the DC
operating point, settle dk6as6.aliasing.SETTLE_S (1.25 s), then a 1 s window (dk.aliasing.WINDOW_S), assessed by
dk6as6.inaudible.assess (metric 3: every non-harmonic bin from the unwindowed DFT). The stage's own resampler
(DEFAULT_FIR, k140). One `test_core_6as6 cli` run per point (256-sample blocks, the libm law, mono), the core the plugin
links. Higher host rates (`highrates`): a spot check of the scaling at 88.2 / 96 / 176.4 / 192 kHz on the tightest
settings, recorded but not part of the bars (k140 was derived for 44.1 / 48 kHz only; dk_core.h K140_FIR).

Guard (CI, per rate): for every tier x setting x drive x post-filter position, the tone with the smallest margin in
the committed sweep (cpp/inaudible_6as6.json), re-measured on the default path, against the tier's bar and its committed
baseline (cpp/inaudible_6as6_baseline[_44100].json, format FORMAT; written only from the default path). --math fast
--stereo runs the same keys on the fast law and the two-lane kernel (what the plugin runs), against the same bars and
baselines: each run puts the 2 V and 8 V points of a tier x setting x post-filter position on the two lanes, one each,
and measures both (PR #210).

Run from prototypes/fullstage:
  python -m cpp.inaudible_6as6 sweep [--workers N]        -> .dispatch/scratch JSONL (resumable)
  python -m cpp.inaudible_6as6 highrates [--workers N]    -> the same JSONL, higher host rates
  python -m cpp.inaudible_6as6 collect                     JSONL -> cpp/inaudible_6as6.json
  python -m cpp.inaudible_6as6 table                       the RESULTS.md tables
  python -m cpp.inaudible_6as6 guard --fs 48000|44100 [--workers N] [--json OUT] [--math fast --stereo]
                                     [--update-baseline --reason "..."]      (--workers 1: in this process)
"""
import argparse
import datetime
import json
import os
import platform
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from dk.aliasing import tone_bin, WINDOW_S  # noqa: E402 -- after the sys.path setup
from dk.resample import Resampler  # noqa: E402 -- after the sys.path setup
from dk6as6 import inaudible as IN, stage as S  # noqa: E402 -- after the sys.path setup
from dk6as6.aliasing import SETTLE_S  # noqa: E402 -- after the sys.path setup
from dk6as6.grid_bounds_inaudible import GRID_HZ  # noqa: E402 -- after the sys.path setup
from cpp import validate_cpp_6as6 as VC  # noqa: E402 -- after the sys.path setup

RATES = IN.RATES                                    # (48000, 44100)
HIGH_RATES = (88200, 96000, 176400, 192000)
TIERS = S.TIERS
SETTINGS = (("P1", 0.1), ("P1", 0.25), ("P1", 0.45), ("P1", 0.6), ("T", 0.1), ("T", 0.25), ("T", 0.35))
DRIVES = IN.DRIVES                                  # (2.0, 8.0) V peak
LPFS = ("off", "4k", "7k")
TONES = GRID_HZ
# the higher-rate spot check: the settings with the smallest margins at 44.1 / 48 kHz, 8 V, every tier and position,
# on the tones that decide them there (HIGH_TONES) and the band edge
HIGH_SETTINGS = (("P1", 0.6), ("T", 0.35))
HIGH_TONES = (1037, 3037, 7037, 9037, 13037, 19037, 19997)
TOLERANCE_DB = 1.5                                  # the ratchet (dk.aliasing_guard.TOLERANCE_DB, #98)
FORMAT = "inaudible-cpp-v1"
SCRATCH = os.path.join(os.path.dirname(os.path.dirname(ROOT)), ".dispatch", "scratch")
JSONL = os.path.join(SCRATCH, "inaudible_6as6.jsonl")
SWEEP_JSON = os.path.join(HERE, "inaudible_6as6.json")
CLI_OPTS = {}                                       # VC.cli's math / stereo for the guard (empty: libm, mono)
KEEP = ("fs", "tier", "os", "mode", "bias_ma", "drive", "lpf", "tone", "f_hz", "passed", "margin_db", "worst_hz",
        "worst_dbfs", "worst_limit_dbfs", "worst_source", "worst_order", "loudest_dbfs", "loudest_hz",
        "floor_margin_db", "spl_headroom_db", "n_failing", "fund_dbfs", "first_hidden_order", "margin_hann_db",
        "nonconverged", "out_of_law", "restarted")


def baseline_path(fs):
    return os.path.join(HERE, "inaudible_6as6_baseline.json" if fs == 48000 else f"inaudible_6as6_baseline_{fs}.json")


def bar_db(tier):
    """The margin a tier's guard point must reach (None: eco, the ratchet only)."""
    return {"eco": None, "standard": 0.0, "hq": S.HQ_BAR_DB}[tier]


def latency(fs, os_):
    return Resampler(fs, os_, "fir", fir=S.fir_design("k140", fs)).latency_samples


def measure_lanes(fs, tier, mode, bias, lpf, points, window=WINDOW_S, settle=SETTLE_S, opts=None):
    """The records of one `test_core_6as6 cli` run at one setting, on the C++ core at the tier's factor for fs (the
    default design, k140): `points` is one (drive, tone), or, on the two-lane kernel (opts stereo), two: (left, right).
    The lanes share the stage's settings and are independent; the drive is the input's level, so two points that differ
    only in drive and tone share a run. wall_s is the run's time per point."""
    opts = CLI_OPTS if opts is None else opts
    if not 1 <= len(points) <= (2 if opts.get("stereo") else 1):
        raise ValueError(f"{len(points)} points: one, or two on the two-lane kernel")
    os_ = S.tier_os(tier, fs)
    n, n0 = int(round(window * fs)), int(round(settle * fs))
    L = latency(fs, os_)
    bins = [tone_bin(tone, n, fs) for _, tone in points]
    x = [drive * np.sin(2 * np.pi * m * np.arange(n0 + n + L) / n) for (drive, _), m in zip(points, bins)]
    t0 = time.perf_counter()
    y, _, info = VC.cli(x[0], fs, os_, mode, bias, S.HARDNESS, lpf=lpf, fir="default", **opts,
                        **(dict(right=x[1]) if x[1:] else {}))
    wall = (time.perf_counter() - t0) / len(points)
    if info["latency_samples"] != L or info["fir"] != "k140":
        raise RuntimeError(f"C++ latency {info['latency_samples']} / fir {info['fir']} != {L} / k140")
    out = []
    for (drive, tone), m, lane, st in zip(points, bins, y if x[1:] else [y], (info["stats"], info.get("stats_right"))):
        a = IN.assess(lane[n0 + L:n0 + L + n], m, fs, os_)
        out.append(dict(fs=int(fs), tier=tier, os=os_, mode=mode, bias_ma=float(bias), drive=float(drive), lpf=lpf,
                        tone=int(tone), f_hz=m * fs / n, window_s=window, settle_s=settle,
                        math=info["math"], stereo=bool(info["stereo"]),
                        nonconverged=int(st["nonconverged"]), restarted=int(st["restarted"]),
                        out_of_law=int(st["out_of_law"]), wall_s=wall, **a))
    return out


def measure(fs, tier, mode, bias, drive, lpf, tone, window=WINDOW_S, settle=SETTLE_S, opts=None):
    """One point on the C++ core at the tier's factor for fs (the default design, k140)."""
    return measure_lanes(fs, tier, mode, bias, lpf, [(drive, tone)], window, settle, opts)[0]


def point(r):
    return (int(r["fs"]), r["tier"], r["mode"], float(r["bias_ma"]), float(r["drive"]), r["lpf"], int(r["tone"]))


def _job(j):
    return measure(**j)


def jpoint(j):
    """point() of a job dict."""
    return (int(j["fs"]), j["tier"], j["mode"], float(j["bias"]), float(j["drive"]), j["lpf"], int(j["tone"]))


def lane_groups(jobs, stereo):
    """Job dicts in groups for one run each: on the two-lane kernel two at a time where only the drive and the tone
    differ (measure_lanes), else one."""
    if not stereo:
        return [[j] for j in jobs]
    by = {}
    for j in jobs:
        by.setdefault((j["fs"], j["tier"], j["mode"], j["bias"], j["lpf"]), []).append(j)
    return [g[i:i + 2] for g in by.values() for i in range(0, len(g), 2)]


def _lanes_job(g):
    j = g[0]
    return measure_lanes(j["fs"], j["tier"], j["mode"], j["bias"], j["lpf"], [(x["drive"], x["tone"]) for x in g])


def plan(rates=RATES, settings=SETTINGS, tones=TONES, drives=DRIVES):
    return [dict(fs=fs, tier=t, mode=m, bias=b, drive=d, lpf=lp, tone=f)
            for t in ("standard", "hq", "eco") for fs in rates for (m, b) in settings for d in drives
            for lp in LPFS for f in tones]


def load(path=JSONL):
    out = {}
    if os.path.exists(path):
        for line in open(path):
            if line.strip():
                r = json.loads(line)
                out[point(r)] = r
    return out


def run(jobs, workers, path=JSONL):
    done = load(path)
    todo = [j for j in jobs if jpoint(j) not in done]
    print(f"{len(jobs) - len(todo)} done, {len(todo)} to run -> {path}", flush=True)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    VC.exe()                                          # build once, before the pool
    with ProcessPoolExecutor(workers, initializer=_init, initargs=(VC.EXE,)) as ex, open(path, "a") as fh:
        futs = [ex.submit(_job, j) for j in todo]
        for i, fu in enumerate(as_completed(futs), 1):
            r = fu.result()
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            if i % 100 == 0 or (not r["passed"] and r["tier"] != "eco"):
                print(f"[{i}/{len(todo)}] {r['fs']} {r['tier']} {r['mode']} {r['bias_ma']:g} mA {r['drive']:g} V "
                      f"{r['lpf']} {r['tone']} Hz: margin {r['margin_db']:+.2f} dB at {r['worst_hz']:.0f} Hz",
                      flush=True)


def _init(path):
    VC.EXE = path


def method():
    head = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    return dict(engine="cpp/dk6as6_core.h through test_core_6as6 cli (-O2), libm law, mono, 256-sample blocks",
                git_head=head, platform=platform.platform(), python=platform.python_version(),
                numpy=np.__version__, criterion="dk6as6/inaudible.py (metric 3)", citation=IN.CITATION,
                calibration=IN.CALIBRATION, floor_dbfs=IN.FLOOR_DBFS, under_threshold_db=IN.UNDER_THRESHOLD_DB,
                settle_s=SETTLE_S, window_s=WINDOW_S, fir="k140 (DEFAULT_FIR)", grid_hardness=S.HARDNESS,
                tier_os_48k=S.TIER_OS, hq_margin_db=S.HQ_MARGIN_DB, hq_bar_db=S.HQ_BAR_DB, tolerance_db=TOLERANCE_DB,
                input_scope="tones below 20 kHz (#147 tracks inputs above 20 kHz)")


def collect(path=JSONL, out=SWEEP_JSON):
    recs = sorted(load(path).values(), key=point)
    keep = [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items() if k in KEEP} for r in recs]
    for r in keep:
        r["supported"] = S.supported(r["mode"], r["bias_ma"])
    with open(out, "w") as fh:
        json.dump(dict(issue=113, method=method(), settings=[list(s) for s in SETTINGS], lpfs=list(LPFS),
                       tones=list(TONES), drives=list(DRIVES), rates=list(RATES), high_rates=list(HIGH_RATES),
                       records=keep), fh, separators=(",", ":"))
        fh.write("\n")
    print(f"{len(keep)} records -> {out}")


def committed(path=SWEEP_JSON):
    return json.load(open(path))["records"]


# --- the guard -----------------------------------------------------------------------------------------------------

def gkey(r):
    return f"{r['tier']}/{r['mode']} {r['bias_ma']:g} mA/{r['drive']:g}V/{r['lpf']}"


def guard_points(fs, recs=None):
    """{key: tone}: per tier x setting x drive x post-filter position at fs, the tone with the smallest margin in the
    committed sweep."""
    recs = committed() if recs is None else recs
    best = {}
    for r in recs:
        if int(r["fs"]) != fs or (r["mode"], r["bias_ma"]) not in SETTINGS:
            continue
        k = gkey(r)
        if k not in best or r["margin_db"] < best[k]["margin_db"]:
            best[k] = r
    return {k: int(r["tone"]) for k, r in sorted(best.items())}


def solver_failed(m):
    """A measured point with any non-converged or out-of-law sample (as #104's guard, cpp/aliasing_6as6.py): its margin
    is not a measurement of the stage, so it fails whatever it reads. A point without the counters fails too."""
    return not (m.get("nonconverged") == 0 and m.get("out_of_law") == 0)


def compare(measured, baseline, tol=TOLERANCE_DB):
    """measured / baseline: {key: {margin_db, nonconverged, out_of_law, ...}}. Returns rows (key, tier, margin, base,
    bar, status): FAIL solver (any non-converged or out-of-law sample), FAIL criterion (under the tier's bar), FAIL
    ratchet (more than tol under the baseline margin), FAIL missing, or ok."""
    rows = []
    for k in sorted(set(measured) | set(baseline)):
        tier = k.split("/")[0]
        m, b, bar = measured.get(k), baseline.get(k), bar_db(tier)
        if m is None or b is None:
            rows.append((k, tier, m and m["margin_db"], b and b["margin_db"], bar, "FAIL missing"))
            continue
        if solver_failed(m):
            st = "FAIL solver"
        elif bar is not None and not m["margin_db"] >= bar:
            st = "FAIL criterion"
        elif not m["margin_db"] >= b["margin_db"] - tol:
            st = "FAIL ratchet"
        else:
            st = "ok"
        rows.append((k, tier, m["margin_db"], b["margin_db"], bar, st))
    return rows


def read_baseline(fs):
    p = baseline_path(fs)
    base = json.load(open(p))
    if base.get("format") != FORMAT or base.get("tolerance_db") != TOLERANCE_DB or int(base.get("fs", 0)) != fs:
        raise ValueError(f"{p}: format {FORMAT}, tolerance_db {TOLERANCE_DB} and fs {fs} expected")
    return base


def guard_jobs(fs):
    """[(key, job dict)] for guard_points(fs)."""
    jobs = []
    for k, tone in guard_points(fs).items():
        tier, setting, drive, lpf = k.split("/")
        mode, bias = setting.split()[0], float(setting.split()[1])
        jobs.append((k, dict(fs=fs, tier=tier, mode=mode, bias=bias, drive=float(drive[:-1]), lpf=lpf, tone=tone)))
    return jobs


def guard(fs, workers, json_out=None, update=False, reason=None):
    jobs = guard_jobs(fs)
    VC.exe()
    t0 = time.perf_counter()
    # on the two-lane kernel, a key's 2 V and 8 V points share a run, one per lane, and both are measured
    groups = lane_groups([j for _, j in jobs], CLI_OPTS.get("stereo"))
    if workers <= 1:
        res = [r for g in groups for r in _lanes_job(g)]
    else:
        with ProcessPoolExecutor(workers, initializer=_init_guard, initargs=(VC.EXE, dict(CLI_OPTS))) as ex:
            res = [r for rr in ex.map(_lanes_job, groups) for r in rr]
    # the path each point ran on, as the C++ harness reports it (PR #210 review: a forked worker once lost the options)
    path = (CLI_OPTS.get("math", "libm"), bool(CLI_OPTS.get("stereo", False)))
    wrong = [point(r) for r in res if (r["math"], r["stereo"]) != path]
    if wrong:
        raise RuntimeError(f"{len(wrong)} points not measured on math={path[0]} stereo={path[1]}: {wrong[:3]}")
    res = {point(r): r for r in res}
    measured = {k: {f: res[jpoint(j)][f] for f in ("margin_db", "worst_hz", "worst_dbfs", "tone", "os",
                                                   "nonconverged", "out_of_law")}
                for k, j in jobs}
    wall = time.perf_counter() - t0
    if update:
        if CLI_OPTS:
            raise SystemExit("baselines are written from the default path only (libm, mono)")
        bad = [k for k, m in measured.items() if solver_failed(m) or (bar_db(k.split("/")[0]) is not None
               and not m["margin_db"] >= bar_db(k.split("/")[0]))]
        if bad:
            raise SystemExit(f"refusing to write a baseline with points under their tier's bar or with non-converged "
                             f"/ out-of-law samples: {bad}")
        with open(baseline_path(fs), "w") as fh:
            json.dump(dict(format=FORMAT, fs=fs, reason=reason, updated=datetime.date.today().isoformat(),
                           tolerance_db=TOLERANCE_DB, method=method(), values=measured), fh, indent=1)
            fh.write("\n")
        print(f"baseline written: {baseline_path(fs)} ({len(measured)} points)")
        return 0
    rows = compare(measured, read_baseline(fs)["values"])
    fails = [r for r in rows if r[-1] != "ok"]
    print(f"| key ({fs} Hz, {CLI_OPTS or 'libm mono'}) | margin dB | baseline dB | bar dB | status |")
    print("|---|---:|---:|---:|---|")
    for k, _, m, b, bar, st in rows:
        print(f"| {k} | {m if m is None else f'{m:+.2f}'} | {b if b is None else f'{b:+.2f}'} | "
              f"{'ratchet' if bar is None else f'{bar:+.2f}'} | {st} |")
    print(f"{len(rows)} points, {len(fails)} failing, {wall:.0f} s")
    if json_out:
        with open(json_out, "w") as fh:
            json.dump(dict(fs=fs, opts=CLI_OPTS, wall_s=wall, rows=rows, measured=measured), fh, indent=1)
    return 1 if fails else 0


def _init_guard(path, opts):
    opts = dict(opts)                                 # a forked worker may be handed its own CLI_OPTS
    VC.EXE = path
    CLI_OPTS.clear()
    CLI_OPTS.update(opts)


# --- tables --------------------------------------------------------------------------------------------------------

def table(recs=None):
    recs = committed() if recs is None else recs
    main = [r for r in recs if int(r["fs"]) in RATES]
    print("Smallest margin (dB) per tier, rate and drive over every supported setting, position and tone; the bar:")
    print("| tier | os | bar | fs | drive | min margin dB | at | worst product | passing points |")
    print("|---|---:|---|---:|---:|---:|---|---|---:|")
    for t in TIERS:
        for fs in RATES:
            for d in DRIVES:
                sel = [r for r in main if r["tier"] == t and r["fs"] == fs and r["drive"] == d]
                if not sel:
                    continue
                w = min(sel, key=lambda r: r["margin_db"])
                bar = bar_db(t)
                ok = sum(r["margin_db"] >= (bar if bar is not None else 0.0) for r in sel)
                print(f"| {t} | {w['os']} | {'ratchet' if bar is None else f'>= {bar:+.2f}'} | {fs} | {d:g} | "
                      f"{w['margin_db']:+.2f} | {w['mode']} {w['bias_ma']:g} mA, {w['lpf']}, {w['tone']} Hz | "
                      f"{w['worst_dbfs']:.1f} dBFS at {w['worst_hz']:.0f} Hz ({w['worst_source']}) | "
                      f"{ok} / {len(sel)} |")
    print()
    print("Smallest margin (dB) per setting at 8 V (worst of both rates, every position and tone):")
    print("| setting | " + " | ".join(TIERS) + " |")
    print("|---|" + "---:|" * len(TIERS))
    for m, b in SETTINGS:
        cells = []
        for t in TIERS:
            sel = [r for r in main if r["tier"] == t and r["mode"] == m and r["bias_ma"] == b and r["drive"] == 8.0]
            cells.append(f"{min(r['margin_db'] for r in sel):+.2f}" if sel else "-")
        print(f"| {m} {b:g} mA | " + " | ".join(cells) + " |")
    hi = [r for r in recs if int(r["fs"]) in HIGH_RATES]
    if hi:
        print()
        print("Higher host rates (spot check, 8 V, " + ", ".join(f"{m} {b:g} mA" for m, b in HIGH_SETTINGS)
              + "; every position; tones " + ", ".join(map(str, HIGH_TONES)) + "):")
        print("| fs | " + " | ".join(f"{t} (os)" for t in TIERS) + " |")
        print("|---:|" + "---:|" * len(TIERS))
        for fs in HIGH_RATES + RATES:
            cells = []
            for t in TIERS:
                sel = [r for r in recs if r["tier"] == t and r["fs"] == fs and r["drive"] == 8.0
                       and (r["mode"], r["bias_ma"]) in HIGH_SETTINGS and r["tone"] in HIGH_TONES]
                cells.append(f"{min(r['margin_db'] for r in sel):+.2f} ({sel[0]['os']}x)" if sel else "-")
            print(f"| {fs} | " + " | ".join(cells) + " |")
    nc = sum(r["nonconverged"] for r in recs)
    print(f"\n{len(recs)} records; non-converged samples in total: {nc}; "
          f"out-of-law samples: {sum(r['out_of_law'] for r in recs)}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=("sweep", "highrates", "collect", "table", "guard"))
    ap.add_argument("--workers", type=int, default=os.cpu_count())
    ap.add_argument("--fs", type=int, choices=RATES, default=48000)
    ap.add_argument("--json")
    ap.add_argument("--update-baseline", action="store_true")
    ap.add_argument("--reason")
    ap.add_argument("--math", choices=("libm", "fast"), default="libm")
    ap.add_argument("--stereo", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd != "guard" and (a.math != "libm" or a.stereo):
        ap.error("--math / --stereo are for the guard only (the sweep is the libm mono path)")
    if a.update_baseline and not (a.reason and a.reason.strip()):
        ap.error('--update-baseline needs --reason "..."')
    if a.cmd == "sweep":
        run(plan(), a.workers)
    elif a.cmd == "highrates":
        run(plan(rates=HIGH_RATES, settings=HIGH_SETTINGS, tones=HIGH_TONES, drives=(8.0,)), a.workers)
    elif a.cmd == "collect":
        collect()
    elif a.cmd == "table":
        table()
    else:
        if a.math != "libm":
            CLI_OPTS["math"] = a.math
        if a.stereo:
            CLI_OPTS["stereo"] = True
        return guard(a.fs, a.workers, a.json, a.update_baseline, a.reason)
    return 0


if __name__ == "__main__":
    sys.exit(main())

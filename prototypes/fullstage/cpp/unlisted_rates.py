"""Host rates without their own first-stage design (#214): the resampler's rate rule, measured on the C++ cores.

Before #214 the half-band resampler matched its first-stage FIR to the host rate exactly (44.1 / 48 kHz) and ran the
48 kHz first stage at every other rate. Below 48 kHz that stage's transition band is wider than the rate allows, so at
44,101 Hz the 6AS6 Standard tier leaked a resampler product (-74.06 dB under the criterion, issue #214). Since #214 a
rate runs the design of its highest design rate at or below it (dk.resample.first_stage_rate, dk_core.h
first_fir_rate), whose band edges fit; below 44.1 kHz the 44.1 kHz design, scaled, without a claim.

This module measures both paths at listed, unlisted and low host rates, on this tree's C++ cores and, for comparison,
on a `before` build of the same harnesses from the commit before #214 (--before-dir: a directory holding its
test_core_6as6 and test_core executables; the records say which build each point ran on):
  6as6   cpp/dk6as6_core.h through test_core_6as6 cli (libm law, mono, 256-sample blocks), the default resampler
         (k140), each tier at dk6as6.stage.tier_os, under dk6as6/inaudible.py (metric 3), exactly as
         cpp.inaudible_6as6.measure: coherent tone from the DC point, SETTLE_S settle, 1 s window.
  12ax7  cpp/dk_core.h through test_core cli (libm triode law, the shipped FIR), the 12AX7 qualities (dk.stage.QUALITY),
         under its own dBc budget (dk.aliasing.alias_dbc, total dBc; LIMIT_DBC_44100 and LIMIT_DBC) and, for reference,
         the same inaudibility criterion.
Points (plan): the unlisted and low rates, every supported 6AS6 setting (inaudible_6as6.SETTINGS), drive and
post-filter position, per tier, on tones_6as6 (the committed guard tones at 44.1 and 48 kHz for that key, plus
inaudible_6as6.HIGH_TONES; the `before` build on BEFORE_TONES instead); the 12AX7 on dk.aliasing.SWEEP_HZ. Below
44.1 kHz only tones under the scaled design's passband edge (20 kHz fs / 44.1 kHz) run: a tone above it is outside
what the design passes flat (the same class of input as #147). There both builds run the same tones, and the records
add margin_pass_db: the same margin over the products below that edge only, a diagnostic and NOT the criterion (which
reads every product up to fs / 2). HQ is not run there: its factor is Standard's (32x). Standard's two tightest
settings (inaudible_6as6.HIGH_SETTINGS), filter off, also run every dk.aliasing.SWEEP_HZ tone there: a half-band is
-6 dB at fs / 2 by construction, so a harmonic just above fs / 2 folds to just below it, and below 40 kHz that is
inside 20 Hz-20 kHz (at 32 kHz, 8037 Hz's 2nd harmonic, 16074 Hz, lands at 15926 Hz).

Run from prototypes/fullstage (heavy: nice it; resumable, JSONL in .dispatch/scratch):
  python -m cpp.unlisted_rates run --before-dir DIR [--workers N] [--only 6as6|12ax7]
  python -m cpp.unlisted_rates collect          JSONL -> cpp/unlisted_rates.json
  python -m cpp.unlisted_rates table            the PR / RESULTS.md tables
"""
import argparse
import functools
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
from dk import aliasing as AL  # noqa: E402 -- after the sys.path setup
from dk.stage import QUALITY as Q12  # noqa: E402 -- after the sys.path setup
from dk6as6 import inaudible as IN, stage as S  # noqa: E402 -- after the sys.path setup
from dk6as6.aliasing import SETTLE_S  # noqa: E402 -- after the sys.path setup
from cpp import inaudible_6as6 as I6, validate_cpp as V12, validate_cpp_6as6 as V6  # noqa: E402 -- after the setup
from cpp.build import build  # noqa: E402 -- after the sys.path setup

LISTED = (44100, 48000)
UNLISTED = (44101, 46000, 47999)
LOW = (22050, 32000)
RATES = LISTED + UNLISTED + LOW
TIERS = S.TIERS
SCRATCH = I6.SCRATCH
JSONL = os.path.join(SCRATCH, "unlisted_rates.jsonl")
OUT_JSON = os.path.join(HERE, "unlisted_rates.json")
BUILDS = ("this", "before")
EXE = {}                                          # (build, path) -> executable, set per worker


def edge_hz(fs):
    """The highest tone a point at fs runs: 20 kHz, or below 44.1 kHz the scaled design's passband edge."""
    return min(20000.0, 20000.0 * fs / 44100.0)


BEFORE_TONES = (19037, 19997)                     # the band edge, where the issue's leak was found


def tones_6as6(key, build_):
    """The committed guard tones at 44.1 and 48 kHz for a tier/setting/drive/position key, plus HIGH_TONES (this
    tree) or BEFORE_TONES (the `before` build, a comparison only)."""
    t = set(I6.HIGH_TONES if build_ == "this" else BEFORE_TONES)
    for fs in LISTED:
        t.add(_guard_points(fs)[key])
    return sorted(t)


@functools.cache
def _guard_points(fs):
    return I6.guard_points(fs)


def plan():
    """Every unlisted and low rate on both builds. The design rates (LISTED) are not re-run here: their design is
    unchanged (test_fir_rate_rule_and_geometry_match_python), so the CI guards and the committed sweep stand."""
    jobs = []
    for fs in UNLISTED + LOW:
        for build_ in BUILDS:
            for tier in TIERS:
                for mode, bias in I6.SETTINGS:
                    for d in IN.DRIVES:
                        for lpf in I6.LPFS:
                            key = f"{tier}/{mode} {bias:g} mA/{d:g}V/{lpf}"
                            if fs in LOW and tier == "hq":
                                continue             # tier_os is standard's (32x) at 22.05 / 32 kHz: the same point
                            tones = tones_6as6(key, "this" if fs in LOW else build_)
                            if fs in LOW and tier == "standard" and (mode, bias) in I6.HIGH_SETTINGS and lpf == "off":
                                tones = sorted(set(tones) | set(AL.SWEEP_HZ))   # the zone near fs / 2 (below)
                            for tone in tones:
                                if tone < edge_hz(fs):
                                    jobs.append(dict(path="6as6", build=build_, fs=fs, tier=tier, mode=mode,
                                                     bias=bias, drive=d, lpf=lpf, tone=tone))
            for q in ("eco", "standard", "hq"):
                for d in AL.DRIVES:
                    for tone in AL.SWEEP_HZ:
                        if tone < edge_hz(fs):
                            jobs.append(dict(path="12ax7", build=build_, fs=fs, tier=q, mode="", bias=1.0, drive=d,
                                             lpf="", tone=tone))
    return jobs


def pkey(r):
    return (r["path"], r["build"], int(r["fs"]), r["tier"], r["mode"], float(r["bias"]), float(r["drive"]), r["lpf"],
            int(r["tone"]))


def measure(path, build, fs, tier, mode, bias, drive, lpf, tone):
    n, n0 = int(round(AL.WINDOW_S * fs)), int(round(SETTLE_S * fs))
    m = AL.tone_bin(tone, n, fs)
    exe = EXE[build, path]
    t0 = time.perf_counter()
    if path == "6as6":
        os_ = S.tier_os(tier, fs)
        L = _latency(exe, path, fs, os_, mode, bias, lpf)
        x = drive * np.sin(2 * np.pi * m * np.arange(n0 + n + L) / n)
        V6.EXE = exe
        y, _, info = V6.cli(x, fs, os_, mode, bias, S.HARDNESS, lpf=lpf, fir="default")
        st = info["stats"]
        extra = dict(nonconverged=int(st["nonconverged"]), out_of_law=int(st["out_of_law"]), fir=info["fir"])
    else:
        os_, pw = Q12[tier]
        L = _latency(exe, path, fs, os_, pw)
        x = drive * np.sin(2 * np.pi * m * np.arange(n0 + n + L) / n)
        y, _, info = V12.cli(x, os_, pw, exe=exe, fs=fs)
        w = y[n0 + L:n0 + L + n]
        dbc = AL.alias_dbc(w, m, fs, os_)
        extra = dict(nonconverged=int(info["stats"]["nonconverged"]), total_dbc=dbc["total_dbc"],
                     resampler_dbc=dbc["resampler_dbc"], internal_dbc=dbc["internal_dbc"],
                     limit_dbc_44100=AL.LIMIT_DBC_44100[tier, "fir"][drive],
                     limit_dbc_48000=AL.LIMIT_DBC[tier, "fir"][drive])
    if info["latency_samples"] != L:
        raise RuntimeError(f"latency {info['latency_samples']} != {L}")
    a = IN.assess(y[n0 + L:n0 + L + n], m, fs, os_)
    if fs < 44100:                                # a diagnostic, not the criterion: products under the scaled edge
        f, lv, _, _ = IN.products(y[n0 + L:n0 + L + n], m, fs)
        sel = f < edge_hz(fs)
        extra["margin_pass_db"] = float(np.min(IN.limit_dbfs(f[sel]) - lv[sel]))
    keep = ("margin_db", "worst_hz", "worst_dbfs", "worst_source", "loudest_dbfs", "fund_dbfs")
    return dict(path=path, build=build, fs=int(fs), tier=tier, os=os_, mode=mode, bias=float(bias), drive=float(drive),
                lpf=lpf, tone=int(tone), f_hz=m * fs / n, latency_samples=L, wall_s=time.perf_counter() - t0,
                **{k: a[k] for k in keep}, **extra)


_LAT = {}


def _latency(exe, path, fs, os_, *a):
    """The build's own latency at fs (a `before` build's differs from this tree's Python geometry at unlisted rates)."""
    k = (exe, path, fs, os_)
    if k not in _LAT:
        if path == "6as6":
            V6.EXE = exe
            mode, bias, lpf = a
            _LAT[k] = V6.cli(np.zeros(0), fs, os_, mode, bias, S.HARDNESS, lpf=lpf)[2]["latency_samples"]
        else:
            _LAT[k] = V12.cli(np.zeros(0), os_, a[0], exe=exe, fs=fs)[2]["latency_samples"]
    return _LAT[k]


def _init(exes):
    EXE.update(exes)


def _job(j):
    return measure(**j)


def load(path=JSONL):
    out = {}
    if os.path.exists(path):
        for line in open(path):
            if line.strip():
                r = json.loads(line)
                out[pkey(r)] = r
    return out


def run(before_dir, workers, only=None):
    exes = {("this", "6as6"): build(name="test_core_6as6"), ("this", "12ax7"): build(name="test_core"),
            ("before", "6as6"): os.path.join(before_dir, "test_core_6as6"),
            ("before", "12ax7"): os.path.join(before_dir, "test_core")}
    for e in exes.values():
        if not os.access(e, os.X_OK):
            raise SystemExit(f"missing executable {e}")
    done = load()
    jobs = [j for j in plan() if (only is None or j["path"] == only) and pkey(j) not in done]
    jobs.sort(key=lambda j: (j["path"] != "6as6", j["fs"] not in UNLISTED, j["build"]))
    print(f"{len(done)} done, {len(jobs)} to run -> {JSONL}", flush=True)
    os.makedirs(SCRATCH, exist_ok=True)
    with ProcessPoolExecutor(workers, initializer=_init, initargs=(exes,)) as ex, open(JSONL, "a") as fh:
        futs = [ex.submit(_job, j) for j in jobs]
        for i, fu in enumerate(as_completed(futs), 1):
            r = fu.result()
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            if i % 200 == 0:
                print(f"[{i}/{len(jobs)}]", flush=True)


def method():
    head = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    return dict(issue=214, git_head=head, platform=platform.platform(), python=platform.python_version(),
                numpy=np.__version__, criterion="dk6as6/inaudible.py (metric 3)", calibration=IN.CALIBRATION,
                settle_s=SETTLE_S, window_s=AL.WINDOW_S,
                engine_6as6="cpp/dk6as6_core.h via test_core_6as6 cli (-O2), libm law, mono, 256-sample blocks, k140",
                engine_12ax7="cpp/dk_core.h via test_core cli (-O2), libm triode law, shipped FIR",
                before="the same harnesses built from the parent commit of #214 (exact-match first stage)")


def collect():
    recs = sorted(load().values(), key=pkey)
    keep = [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items() if k != "wall_s"} for r in recs]
    with open(OUT_JSON, "w") as fh:
        json.dump(dict(method=method(), rates=list(RATES), records=keep), fh, separators=(",", ":"))
        fh.write("\n")
    print(f"{len(keep)} records -> {OUT_JSON}")


def committed():
    return json.load(open(OUT_JSON))["records"]


def table(recs=None):
    recs = committed() if recs is None else recs
    print("6AS6 (C++ core, k140): smallest inaudibility margin (dB) over every supported setting, drive, position and "
          "tone; latency in samples (ms); `before` = the exact-match rule:")
    print("| fs | tier (os) | margin after | worst product after | margin before | worst product before | "
          "latency after | latency before | points |")
    print("|---:|---|---:|---|---:|---|---:|---:|---:|")
    for fs in LISTED:                     # not re-run (design unchanged): the committed #113 sweep, every tone
        for t in TIERS:
            sel = [r for r in I6.committed() if int(r["fs"]) == fs and r["tier"] == t]
            w = min(sel, key=lambda r: r["margin_db"])
            L = I6.latency(fs, w["os"])
            print(f"| {fs} | {t} ({w['os']}x) | {w['margin_db']:+.2f} | {w['worst_dbfs']:.1f} dBFS at "
                  f"{w['worst_hz']:.0f} Hz ({w['worst_source']}; {w['mode']} {w['bias_ma']:g} mA {w['drive']:g} V "
                  f"{w['lpf']}, {w['tone']} Hz) | = | = (same design; cpp/inaudible_6as6.json) | {L} "
                  f"({1e3 * L / fs:.2f} ms) | {L} | {len(sel)} |")
    for fs in UNLISTED + LOW:
        for t in TIERS:
            row = {}
            for b in BUILDS:
                sel = [r for r in recs if r["path"] == "6as6" and r["build"] == b and r["fs"] == fs and r["tier"] == t]
                row[b] = (min(sel, key=lambda r: r["margin_db"]), len(sel)) if sel else None
            if row["this"] is None:
                print(f"| {fs} | {t} | = standard (the same factor, 32x) | | | | | | 0 |")
                continue
            a, n = row["this"]

            def cell(w):
                return (f"{w['margin_db']:+.2f}", f"{w['worst_dbfs']:.1f} dBFS at {w['worst_hz']:.0f} Hz "
                        f"({w['worst_source']}; {w['mode']} {w['bias']:g} mA {w['drive']:g} V {w['lpf']}, "
                        f"{w['tone']} Hz)")
            ma, wa = cell(a)
            mb, wb = cell(row["before"][0]) if row["before"] else ("=", "= (same design)")
            lb = row["before"][0]["latency_samples"] if row["before"] else a["latency_samples"]
            print(f"| {fs} | {t} ({a['os']}x) | {ma} | {wa} | {mb} | {wb} | {a['latency_samples']} "
                  f"({1e3 * a['latency_samples'] / fs:.2f} ms) | {lb} ({1e3 * lb / fs:.2f} ms) | {n} |")
    print()
    print("Below 44.1 kHz, diagnostic only (NOT the criterion): the smallest margin over products below the scaled "
          "passband edge (20 kHz fs / 44.1 kHz), against the criterion's margin over every product to fs / 2:")
    print("| fs | path | tier | edge Hz | margin < edge after | before | criterion margin after | before |")
    print("|---:|---|---|---:|---:|---:|---:|---:|")
    for fs in LOW:
        for path, tiers in (("6as6", ("eco", "standard")), ("12ax7", ("eco", "standard", "hq"))):
            for t in tiers:
                c = {}
                for b in BUILDS:
                    sel = [r for r in recs
                           if r["path"] == path and r["build"] == b and r["fs"] == fs and r["tier"] == t]
                    c[b] = (min(r["margin_pass_db"] for r in sel), min(r["margin_db"] for r in sel))
                print(f"| {fs} | {path} | {t} | {edge_hz(fs):.0f} | {c['this'][0]:+.2f} | {c['before'][0]:+.2f} | "
                      f"{c['this'][1]:+.2f} | {c['before'][1]:+.2f} |")
    print()
    print("12AX7 (C++ core, shipped FIR): worst total dBc over SWEEP_HZ against the 44.1 / 48 kHz budgets, and the "
          "smallest inaudibility margin (reference only); `before` = the exact-match rule:")
    print("| fs | quality (os) | drive | total dBc after | before | budget 44.1 / 48 | criterion margin after | "
          "before | latency after (before) |")
    print("|---:|---|---:|---:|---:|---|---:|---:|---:|")
    for fs in UNLISTED + LOW:
        for q in ("eco", "standard", "hq"):
            for d in AL.DRIVES:
                cells = {}
                for b in BUILDS:
                    sel = [r for r in recs if r["path"] == "12ax7" and r["build"] == b and r["fs"] == fs
                           and r["tier"] == q and r["drive"] == d]
                    cells[b] = sel
                a = cells["this"]
                wa, ma = max(a, key=lambda r: r["total_dbc"]), min(a, key=lambda r: r["margin_db"])
                if cells["before"]:
                    wb = max(cells["before"], key=lambda r: r["total_dbc"])
                    mb = min(cells["before"], key=lambda r: r["margin_db"])
                    tb, cb, lb = f"{wb['total_dbc']:.1f}", f"{mb['margin_db']:+.2f}", wb["latency_samples"]
                else:
                    tb, cb, lb = "=", "=", wa["latency_samples"]
                print(f"| {fs} | {q} ({wa['os']}x) | {d:g} V | {wa['total_dbc']:.1f} ({wa['tone']} Hz) | {tb} | "
                      f"{wa['limit_dbc_44100']:.1f} / {wa['limit_dbc_48000']:.1f} | {ma['margin_db']:+.2f} | {cb} | "
                      f"{wa['latency_samples']} ({lb}) |")
    nc = sum(r["nonconverged"] for r in recs) + sum(r.get("out_of_law", 0) for r in recs)
    print(f"\n{len(recs)} records; non-converged + out-of-law samples: {nc}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=("run", "collect", "table", "plan"))
    ap.add_argument("--before-dir")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    ap.add_argument("--only", choices=("6as6", "12ax7"))
    a = ap.parse_args(argv)
    if a.cmd == "run":
        if not a.before_dir:
            ap.error("run needs --before-dir")
        run(a.before_dir, a.workers, a.only)
    elif a.cmd == "collect":
        collect()
    elif a.cmd == "plan":
        js = plan()
        print(len(js), {p: sum(j["path"] == p for j in js) for p in ("6as6", "12ax7")})
    else:
        table()
    return 0


if __name__ == "__main__":
    sys.exit(main())

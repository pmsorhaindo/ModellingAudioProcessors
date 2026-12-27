"""Aliasing of the DK stage (#6): offset-tone sweep, 64x ground truth, per-setting limits.

Metric: drive Stage.process with a sine of `drive` volts near f, skip `settle` seconds, and analyse the next
`window` seconds of base-rate output: total non-harmonic energy 20 Hz-20 kHz relative to the fundamental (dBc).
Periodic Hann window; fundamental = its bin +-MASK_BINS; every harmonic bin below fs/2 +-MASK_BINS is masked;
everything else in 20 Hz-20 kHz is summed. Also reported: the largest single component and where it is.

Coherent: the tone sits exactly on a DFT bin m of the n-sample window (whole number of cycles), so in steady state
every harmonic and every alias is a line on its own bin, spread over +-1 bin by the window. The window must be the
DFT-periodic Hann (np.hanning(n + 1)[:-1]); the symmetric np.hanning(n) is not periodic in n and leaks a coherent
tone's skirt into the neighbouring bins at about -113 dBc (1 s window, +6 dB per halving of the window), which is
where the earlier "-110 to -113 dBc measurement floor" came from. With the periodic window an exactly harmonic
signal reads ANALYSIS_FLOOR_DBC (test_aliasing.py checks it).

Offset tones: SWEEP_HZ = 1037, 2037, ... 19037 Hz. A harmonic of order k folds onto bin +-k*m (mod n). It lands in the
mask of harmonic j only if (k -+ j)*m is within MASK_BINS of a multiple of n; collision_order() is the smallest such
k -+ j. A tone that divides 48 kHz folds its harmonics onto its own harmonic bins (10 kHz: order 24, e.g. H22 lands
on H2), where they are masked and not counted. At 1 s every sweep tone has collision order >= 81 (13037 Hz; the
rest >= 919). Shorter windows (CI) cannot hold 1 Hz offsets: tone_bin() moves the tone to the nearest bin that
keeps the collision order >= MIN_ORDER (19037 Hz becomes 19040 Hz in a 0.1 s window).

Source of each alias line: bin b is the fold of the lowest harmonic order k <= kmax with +-k*m = b (mod n), where
kmax = max(collision order - 1, os*fs/f, 1000) covers at least every harmonic up to twice the stage's internal
Nyquist (above the collision order a line can be credited to a lower order sharing its bin). If
k*f > os*fs/2 that harmonic is above the stage's internal Nyquist and folded INSIDE the stage ("internal": what
oversampling buys). Otherwise it was in the internal band and reached 0-20 kHz through the resampler: decimator
stopband leakage, or intermodulation with the interpolator's residual images, which lands on the same bins
("resampler": set by the half-band filters, about the same at every oversampling factor). Bins on no fold of
order <= kmax are "other" (e.g. settling transients). Empty sums read DB_FLOOR.

Latency: Stage.process lags its input by latency_samples (#14); the input runs latency_samples past the window and
the first latency_samples of output are dropped, so the window never depends on input past the end of the signal
(the #2 FIR-tail artefact). The stage starts at its DC operating point; SETTLE_S lets the coupling/bypass caps and
the bias shift settle (time constants ~20-30 ms).

Use: measure() one point, sweep() a set of points (optionally in parallel processes). validate.py runs the full
sweep (1 s windows) for every setting and enforces LIMIT_DBC; dk/aliasing_guard.py (the CI `aliasing` job) runs
CI_TONES with short buffers. `python -m dk.aliasing` regenerates the 64x ground truth (GROUND_TRUTH_JSON; 11 min on 8
cores).
"""
import argparse
import json
import math
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from dk.stage import Stage  # noqa: E402 -- after the sys.path setup

FS = 48000
SWEEP_HZ = tuple(range(1037, 20000, 1000))      # 1037, 2037, ... 19037 Hz
DRIVES = (2.0, 8.0)                              # V peak
FILTERS = ("fir", "iir")
SETTLE_S, WINDOW_S = 0.25, 1.0                   # full sweep
CI_SETTLE_S, CI_WINDOW_S = 0.2, 0.1             # CI subset (CI_TONES below)
BAND_HZ = (20.0, 20000.0)
MASK_BINS = 3
MIN_ORDER = 64
DB_FLOOR = -300.0
ANALYSIS_FLOOR_DBC = -200.0                      # an exactly harmonic signal reads below this (measured ~-250)
GROUND_TRUTH_OS = 64
GROUND_TRUTH_JSON = os.path.join(HERE, "aliasing_64x.json")

# Pass limits, dBc: the worst total over the full sweep (SWEEP_HZ, 1 s windows; validate.py) for each setting,
# filter and drive, plus MARGIN_DB, rounded up to 0.1 dB (so every margin is 3.0-3.1 dB). The computation is
# deterministic, so the margin is not noise headroom: it covers the CI subset's short buffers (within 0.05 dB of
# the full sweep at CI_TONES), floating-point differences between platforms, and changes too small to matter, while
# still failing on any real loss of oversampling benefit (one octave is worth 14-19 dB at 8 V). Numbers behind
# each limit, with the 64x ground truth: dk/RESULTS.md, "Aliasing (#6)".
MARGIN_DB = 3.0
LIMIT_DBC = {                                   # worst measured: tone, dBc (2 V; 8 V)
    ("hq", "fir"): {2.0: -118.2, 8.0: -63.0},          # 19037 -121.22 (resampler floor); 19037 -66.03
    ("hq", "iir"): {2.0: -112.2, 8.0: -63.0},          # 14037 -115.20 (resampler floor); 19037 -66.03
    ("standard", "fir"): {2.0: -118.3, 8.0: -48.6},    # 19037 -121.36 (resampler floor); 19037 -51.70
    ("standard", "iir"): {2.0: -111.0, 8.0: -48.6},    # 13037 -114.04 (resampler floor); 19037 -51.70
    ("eco", "fir"): {2.0: -72.7, 8.0: -29.6},          # 16037 -75.74; 19037 -32.65
    ("eco", "iir"): {2.0: -72.7, 8.0: -29.6},          # 16037 -75.74; 19037 -32.65
}
# The lean CI subset (dk/aliasing_guard.py, CI_SETTLE_S / CI_WINDOW_S buffers): each setting's worst tone at
# each drive from the full sweep, plus 10037 Hz at 8 V as a mid-band point. validate.py flags a setting whose
# full-sweep worst tone is no longer in its CI tones.
CI_TONES = {
    ("hq", "fir"): {2.0: (19037,), 8.0: (10037, 19037)},
    ("hq", "iir"): {2.0: (14037,), 8.0: (10037, 19037)},
    ("standard", "fir"): {2.0: (19037,), 8.0: (10037, 19037)},
    ("standard", "iir"): {2.0: (13037,), 8.0: (10037, 19037)},
    ("eco", "fir"): {2.0: (16037,), 8.0: (10037, 19037)},
    ("eco", "iir"): {2.0: (16037,), 8.0: (10037, 19037)},
}

# #96: 44.1 kHz FIR policy, measured and derived in RESULTS.md / results_issue96.json. Keep the resampler-floor
# limits at 2 V HQ/standard; the 215-tap first FIR restores them. For the internal-folding cases, extrapolate the
# independent #95 48->96 kHz octave secant over log2(48000/44100), preserving the original margin and rounding up
# to 0.1 dB. Retain the original HQ/8 V and eco/8 V limits: #95 already passed them at 44.1 kHz.
# This is a rate/headroom budget, not an audibility claim. IIR at 44.1 kHz is not yet validated.
LIMIT_DBC_44100 = {
    ("hq", "fir"): {2.0: -118.2, 8.0: -63.0},
    ("standard", "fir"): {2.0: -118.3, 8.0: -46.8},
    ("eco", "fir"): {2.0: -65.9, 8.0: -29.6},
}
CI_TONES_44100 = {
    ("hq", "fir"): {2.0: (8037, 19037), 8.0: (10037, 19037)},
    ("standard", "fir"): {2.0: (8037, 19037), 8.0: (10037, 16037)},
    ("eco", "fir"): {2.0: (13037,), 8.0: (10037, 18037)},
}


LIMITS_BY_RATE = {48000: LIMIT_DBC, 44100: LIMIT_DBC_44100}
CI_TONES_BY_RATE = {48000: CI_TONES, 44100: CI_TONES_44100}


def limits_for_rate(fs=FS):
    """44.1 kHz FIR budget; otherwise retain the original 48 kHz acceptance budget (#74)."""
    return LIMITS_BY_RATE.get(fs, LIMIT_DBC)


def ci_tones_for_rate(fs=FS):
    """Only rates with measured, full-sweep-verified CI coverage have a lean subset."""
    if fs not in CI_TONES_BY_RATE:
        raise ValueError(f"no verified CI subset at {fs} Hz")
    return CI_TONES_BY_RATE[fs]


def collision_order(m, n, mask=MASK_BINS):
    """Smallest d >= 1 with d*m within `mask` bins of a multiple of n: harmonics k, j with k -+ j < d never fold
    into each other's masks, so every alias of a harmonic of order < d is on its own (counted) bin."""
    d = 1
    while True:
        r = (d * m) % n
        if min(r, n - r) <= mask:
            return d
        d += 1


def tone_bin(f, n, fs=FS, min_order=MIN_ORDER):
    """DFT bin of the coherent tone nearest f in an n-sample window whose collision order is >= min_order."""
    m0 = int(round(f * n / fs))
    for dm in range(n // 4):
        for m in (m0 - dm, m0 + dm):
            if 0 < m < n // 2 and collision_order(m, n) >= min_order:
                return m
    raise ValueError(f"no coherent bin near {f} Hz for n = {n}")


def fold_order(m, n, kmax):
    """Per rfft bin: the lowest harmonic order k <= kmax whose fold (+-k*m mod n) lands on it or next to it
    (the Hann main lobe is +-1 bin); 0 where none does."""
    org = np.zeros(n // 2 + 1, int)
    for k in range(kmax, 0, -1):          # descending, so the lowest order wins
        r = (k * m) % n
        b = min(r, n - r)
        org[max(b - 1, 0):b + 2] = k
    return org


def alias_dbc(y, m, fs=FS, os_=None, band=BAND_HZ, mask=MASK_BINS):
    """y: one analysis window (n samples) of output; m: the tone's bin. Returns the total and the largest single
    non-harmonic component in `band` (dBc) and where the largest is (Hz); with os_ (the stage's oversampling)
    also the total split by source: internal / resampler / other (see the module docstring)."""
    n = len(y)
    P = np.abs(np.fft.rfft((y - y.mean()) * np.hanning(n + 1)[:-1])) ** 2
    fb = np.arange(len(P)) * fs / n
    harm = np.zeros(len(P), bool)
    for k in range(1, n // (2 * m) + 1):
        harm[max(k * m - mask, 0):k * m + mask + 1] = True
    sel = (fb >= band[0]) & (fb <= band[1]) & ~harm
    fund = P[m - mask:m + mask + 1].sum()
    def db(e):
        return max(float(10 * np.log10(max(e, 1e-300) / fund)), DB_FLOOR)
    j = int(np.argmax(np.where(sel, P, 0.0)))
    out = dict(total_dbc=db(P[sel].sum()), worst_dbc=db(P[j]), worst_hz=float(fb[j]))
    if os_ is not None:
        k = fold_order(m, n, max(collision_order(m, n) - 1, int(np.ceil(os_ * n / m)), 1000))
        internal = k * m * fs / n > os_ * fs / 2
        out.update(internal_dbc=db(P[sel & (k > 0) & internal].sum()),
                   resampler_dbc=db(P[sel & (k > 0) & ~internal].sum()), other_dbc=db(P[sel & (k == 0)].sum()))
    return out


def setting_name(quality):
    return quality if isinstance(quality, str) else f"{quality[0]}x"


def measure(quality, filt, drive, f, window=WINDOW_S, settle=SETTLE_S, fs=FS, triode_math="libm"):
    """Aliasing of Stage(fs, quality, filt) for a `drive`-volt sine near f Hz (on a coherent bin, see tone_bin).
    quality: a stage.QUALITY key, or an (os, prewarp_hz) pair such as (GROUND_TRUTH_OS, None)."""
    n, n0 = int(round(window * fs)), int(round(settle * fs))
    m = tone_bin(f, n, fs)
    st = Stage(fs, quality=quality, filt=filt, triode_math=triode_math)
    L = st.latency_samples
    x = drive * np.sin(2 * np.pi * m * np.arange(n0 + n + L) / n)
    y = st.process(x)["out"][n0 + L:n0 + L + n]
    return dict(setting=setting_name(quality), os=st.os, filt=filt, drive=float(drive), tone=int(f),
                fs_base=fs, f_hz=m * fs / n, window_s=window, settle_s=settle, collision_order=collision_order(m, n),
                **alias_dbc(y, m, fs, st.os))


def _job(a):
    t = time.perf_counter()
    r = measure(*a[:4], **a[4])
    r["cpu_s"] = time.perf_counter() - t
    return r


def sweep(settings, drives=DRIVES, tones=SWEEP_HZ, window=WINDOW_S, settle=SETTLE_S, workers=None, fs=FS):
    """measure() over every (quality, filt) in `settings` x drives x tones; a flat list of result dicts.
    workers > 1 runs the points in that many processes (each point is independent)."""
    jobs = [(q, flt, d, f, dict(window=window, settle=settle, fs=fs))
            for q, flt in settings for d in drives for f in tones]
    if workers and workers > 1:
        with ProcessPoolExecutor(workers) as ex:
            return list(ex.map(_job, jobs))
    return [_job(j) for j in jobs]


def select(records, setting, filt, drive):
    return [r for r in records if r["setting"] == setting and r["filt"] == filt and r["drive"] == drive]


def worst(records, setting, filt, drive):
    """The record with the largest total for one setting / filter / drive. A NaN total (a render that diverged) ranks
    above every number, so check_limits fails it: max() alone would skip it or not depending on the record order."""
    return max(select(records, setting, filt, drive),
               key=lambda r: (math.isnan(r["total_dbc"]), r["total_dbc"]))


def check_limits(records):
    """{(setting, filt, drive): (worst total, its tone, limit, pass)} for every limited combination in records."""
    rates = {r.get("fs_base", FS) for r in records}
    if len(rates) > 1:
        raise ValueError("check_limits expects one host rate at a time")
    limits = limits_for_rate(next(iter(rates), FS))
    if any((r["setting"], r["filt"]) in LIMIT_DBC and (r["setting"], r["filt"]) not in limits for r in records):
        raise ValueError("no validated aliasing budget for this rate/filter (44.1 kHz is FIR only)")
    out = {}
    for (q, flt), lim in limits.items():
        for d, L in lim.items():
            if select(records, q, flt, d):
                w = worst(records, q, flt, d)
                out[(q, flt, d)] = (w["total_dbc"], w["tone"], L, w["total_dbc"] <= L)
    return out


def load_ground_truth():
    return json.load(open(GROUND_TRUTH_JSON))


def table(records, drives=DRIVES):
    """Markdown tables of the total (dBc), one per drive: a row per tone, a column per setting / filter."""
    cols = list(dict.fromkeys((r["setting"], r["filt"]) for r in records))
    val = {(r["setting"], r["filt"], r["drive"], r["tone"]): r["total_dbc"] for r in records}
    lines = []
    for d in drives:
        lines += [f"\n{d:g} V, total non-harmonic energy 20 Hz-20 kHz, dBc",
                  "| tone Hz | " + " | ".join(f"{q} {flt}" for q, flt in cols) + " |", "|---" * (len(cols) + 1) + "|"]
        for f in sorted({r["tone"] for r in records if r["drive"] == d}):
            lines.append(f"| {f} | " + " | ".join(f"{val.get((q, flt, d, f), float('nan')):.1f}"
                                                  for q, flt in cols) + " |")
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Regenerate the 64x aliasing ground truth (dk/aliasing_64x.json).")
    ap.add_argument("--workers", type=int, default=os.cpu_count())
    a = ap.parse_args()
    t = time.perf_counter()
    recs = sweep([((GROUND_TRUTH_OS, None), flt) for flt in FILTERS], workers=a.workers)
    json.dump(dict(method=dict(fs=FS, settle_s=SETTLE_S, window_s=WINDOW_S, band_hz=BAND_HZ, mask_bins=MASK_BINS,
                               oversampling=GROUND_TRUTH_OS, prewarp_hz=None),
                   wall_s=time.perf_counter() - t, records=recs), open(GROUND_TRUTH_JSON, "w"), indent=1)
    print(table(recs))

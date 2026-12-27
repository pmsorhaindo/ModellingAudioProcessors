"""Shared measurement helpers for the full-stage references and models.

harmonics(): amplitude of H1..Hn of a periodic signal by a single-bin DFT over an exact integer
number of cycles (no window needed, no leakage when the signal is settled and periodic).
"""
import numpy as np


def load_wrdata(path, ncols):
    """ngspice `wrdata` (without wr_singlescale) writes (t, v) pairs per vector.
    Returns t and an (N, ncols) array of the vectors on ngspice's own time points."""
    with open(path) as f:
        lines = f.readlines()
    first = next((i for i, s in enumerate(lines) if s.strip()), None)
    if first is not None and lines[first].strip()[0].isalpha():      # a header line of vector names
        first += 1
    if first is None or not any(s.strip() for s in lines[first:]):
        raise ValueError(f"{path}: no data (did ngspice write this file?)")
    d = np.loadtxt(lines[first:], ndmin=2)
    return d[:, 0], d[:, 1:2 * ncols:2]


def resample_uniform(t, x, fs, t0=None, t1=None):
    t0 = t[0] if t0 is None else t0
    t1 = t[-1] if t1 is None else t1
    tu = np.arange(t0, t1, 1.0 / fs)
    return tu, np.interp(tu, t, x)


def harmonics(x, fs, f0, ncycles, nharm=10):
    """Amplitudes (peak) of H1..H{nharm} over the LAST `ncycles` cycles of x (uniformly sampled)."""
    n = int(round(ncycles * fs / f0))
    seg = x[-n:]
    k = np.arange(n)
    out = []
    for h in range(1, nharm + 1):
        out.append(2.0 * abs(np.dot(seg, np.exp(-2j * np.pi * h * f0 * k / fs))) / n)
    return np.array(out)


def thd(h):
    return float(np.sqrt(np.sum(h[1:] ** 2)) / h[0])


def db_rel(h):
    """Harmonic levels in dB relative to the fundamental (dBc)."""
    return 20 * np.log10(np.maximum(h, 1e-30) / h[0])


CYCLE_INTEGER_TOL = 1e-6      # samples: a period P = fs / f0 this close to an integer is that integer


def integer_period(fs, f0):
    p = fs / f0
    return abs(p - round(p)) <= CYCLE_INTEGER_TOL


def cycle_mean(x, fs, f0):
    """One-cycle moving average (removes the f0 content and its harmonics, leaves the bias shift) at every sample.

    Integer P = fs / f0 (the ngspice references at 1 MHz, the 48 kHz family): the n = P sample boxcar, zero-padded as
    np.convolve(..., "same"), bit for bit as before #171. At sample i it averages samples i - P/2 .. i + P/2 - 1 (even
    n), a window centred half a sample before i.
    Non-integer P (#171: the 44.1 kHz family's internal rates, P = 176.4 / 352.8 / 705.6, ...): cycle_mean_at at the
    samples, the mean over exactly one period with the same centring and the same share of the record at its ends. The
    rounded boxcar used before #171 is not one period there, so it let ~(P - round(P)) / P of the burst's fundamental
    into the bias (up to 2.3e-3 of its amplitude at 176.4)."""
    if integer_period(fs, f0):
        n = int(round(fs / f0))
        return np.convolve(x, np.ones(n) / n, "same")
    return cycle_mean_at(x, fs, f0, np.arange(len(x)))


def cycle_mean_at(x, fs, f0, u):
    """The mean over exactly one period P = fs / f0 (samples) at positions u (samples, fractional allowed): the
    integral over [u - 1/2 - P/2, u - 1/2 + P/2) of x's linear interpolant, held for half a sample at each end of the
    record and zero beyond, over P. The window is centred half a sample early and holds exactly half a period of the
    record at u = 0 and the whole first period at u = P/2, as the integer boxcar's (and the references') do, so the
    first trajectory samples compare like with like (#169's edge samples). A tone at harmonic h of f0 leaves less than
    h^2 / P^3 of its amplitude at P = 176.4 / 352.8 / 705.6, at or between samples (measured <= 0.64 h^2 / P^3: 1.2e-7
    of the fundamental at 176.4; dk/tests/test_burst_metric.py).
    spice/run_refs.burst_metrics reads a non-integer-P trajectory with it at the trajectory's own times (#171)."""
    p = fs / f0
    x = np.asarray(x, float)
    n = len(x)
    trap = np.concatenate(([0.0], np.cumsum(0.5 * (x[:-1] + x[1:]))))      # integral of the interpolant over [0, k]

    def integral(v):        # over [-1/2, v), v clipped to the record's [-1/2, n - 1/2]
        v = np.clip(v, -0.5, n - 0.5)
        k = np.clip(np.floor(v).astype(int), 0, n - 2)
        f = np.clip(v - k, 0.0, 1.0)
        inside = 0.5 * x[0] + trap[k] + f * x[k] + 0.5 * f * f * (x[k + 1] - x[k])
        return np.where(v < 0, (v + 0.5) * x[0], np.where(v > n - 1, 0.5 * x[0] + trap[-1] + (v - n + 1) * x[-1],
                                                          inside))
    u = np.asarray(u, float) - 0.5
    return (integral(u + p / 2) - integral(u - p / 2)) / p


def recovery_tau(t, b, t_end, rest):
    """The PADDED crossing tau: time after t_end for (b - rest) to fall to 1/e of its value at t_end (cycle-averaged
    bias). Not a criterion (#124): kept only because spice/run_refs.burst_metrics stores it in every committed reference
    and DK record as "recovery_tau_s", and the references must reproduce. See tail_tau below for why it misreads."""
    i0 = np.searchsorted(t, t_end)
    d0 = b[i0] - rest
    rel = (b[i0:] - rest) / d0
    j = np.argmax(rel < np.exp(-1))
    return float(t[i0 + j] - t[i0]) if rel[j] < np.exp(-1) else float("nan")


# The burst recovery-time metric (#124), shared by every burst comparison (dk/validate.burst_compare: the 12AX7 stage,
# and through it the 6AS6 stage in every mode, the C++ parity checks and the ngspice TIGHT convergence checks).
#
# The stimulus (spice/run_refs.BURST, dk[6as6]/validate): a 4 V 1 kHz burst at 10-30 ms, a 120 ms trace. A record
# (spice/run_refs.burst_metrics) holds rest_vgk and traj_t / traj_vgk: the one-cycle mean of Vgk (analysis.cycle_mean)
# on a 0.5 ms grid at 0-118.5 ms. Every one of those samples is a full one-cycle window inside the trace.
#
# What the metric measures: how fast the cycle-mean grid bias returns to rest after the burst (the bias shift's
# recovery): the bypass-cap recovery of the 12AX7 stage (~13 ms, overshooting rest at ~77 ms), the coupling-cap
# tail of the 6AS6 stage (88-114 ms, single-signed) and, with grid current, its grid blocking (102-107 ms).
#
# tail tau = -1 / slope of a least-squares fit of ln(v / v0) against t, v = traj_vgk - rest_vgk, over the samples
#            from TAU_T0 = 31 ms (v0 = v at 31 ms) up to the first one where v / v0 drops below 1/e (which includes
#            crossing rest), and at most TAU_T1 = 118 ms: the recovery's first e-fold, or as much of it as the trace
#            holds. For a single exponential this is its time constant, whichever end applies. NaN ("not resolved":
#            no recovery time to compare) if v0 is 0 or the window holds fewer than TAU_MIN_SAMPLES samples, and NaN
#            ("no decay", PR #168 review) unless the fit shows the tail returning to rest within the trace: the slope
#            must be finite and negative, and tau at most TAU_MAX_SPANS = 10 window lengths, i.e. the fitted tail falls
#            by at least 1 - exp(-1/10) = 9.5 % across the window. A growing tail (positive slope), an exactly flat one
#            (zero slope) and a constant offset whose slope is rounding (tau ~1e14 windows) are all "no decay". Every
#            committed reference and record is far inside the bound: the longest is 114 ms over the 87 ms window (1.3).
#            burst_compare fits the DK record over the reference's window, so both use the same samples.
#
# Why the padded crossing (recovery_tau, above) misreads, and why P2 0.6 mA failed it (52.5 % against 1 %) while the
# shift, the trajectory and the tail agreed:
#   1. It starts on the 30.5 ms sample of the full-rate cycle mean, whose window [30.0, 31.0) ms still holds the
#      burst's end, and takes that ONE sample as v0. P2 0.6 mA barely shifts: its tail is +110 uV above rest at 31 ms.
#      DK's 30.5 ms window also holds the interpolator's ringing after the burst (Vgk is seen after the 8x
#      interpolator), so its v0 is 186.8 uV against ngspice's 110.3 uV, and its 1/e level is 68.7 uV against 40.6 uV.
#      The same tail (DK and ngspice agree to 0.26 % from 31 ms on) then crosses those levels at 72.2 ms and 118.3 ms:
#      41.7 against 87.8 ms. The tail tau fits both from 31 ms: 87.58 against 87.60 ms (0.027 %).
#   2. It searches the full-rate cycle mean to the end of the trace, where np.convolve(..., "same") pads with zeros:
#      where the true crossing lies beyond the trace it reports the padded edge (#128: 89.0 ms in every T case with
#      grid current; 106.0 ms on a 250 ms capture).
#   3. It is a single-sample threshold crossing, quantised to each run's own grid (DK 2.6 us at 8x, ngspice 1 us): the
#      12AX7's 0.041 % (12.755 against 12.750 ms) is mostly that quantisation.
# The tail tau uses only full-window samples from 31 ms (1, 2) and a fit over many samples (1, 3).
TAU_T0, TAU_T1 = 31e-3, 118e-3
TAU_MIN_SAMPLES = 3
TAU_MAX_SPANS = 10


def tail_window(burst, t0=TAU_T0, t1=TAU_T1):
    """(t first, t last) of the samples the tail tau of a burst record is fitted over (see above); None if fewer than
    TAU_MIN_SAMPLES (or v0 = 0)."""
    t, v = np.array(burst["traj_t"]), np.array(burst["traj_vgk"]) - burst["rest_vgk"]
    m = (t >= t0 - 1e-9) & (t <= t1 + 1e-9)
    t, v = t[m], v[m]
    if not len(v) or v[0] == 0:
        return None
    below = np.nonzero(v / v[0] < np.exp(-1))[0]
    n = below[0] if len(below) else len(v)
    return (float(t[0]), float(t[n - 1])) if n >= TAU_MIN_SAMPLES else None


def tail_tau(burst, window=None):
    """The tail tau (s) of a burst record (see above), fitted over `window` (default: its own, tail_window). NaN if
    there is no window, if the record's v changes sign from v0 (crosses rest) inside the window, or if the fit shows no
    decay (slope not finite and negative, or tau over TAU_MAX_SPANS window lengths)."""
    window = tail_window(burst) if window is None else window
    if window is None:
        return float("nan")
    t, v = np.array(burst["traj_t"]), np.array(burst["traj_vgk"]) - burst["rest_vgk"]
    m = (t >= window[0] - 1e-9) & (t <= window[1] + 1e-9)
    t, v = t[m], v[m]
    if len(v) < TAU_MIN_SAMPLES or v[0] == 0 or not np.all(v / v[0] > 0):
        return float("nan")
    slope = float(np.polyfit(t, np.log(np.sign(v[0]) * v), 1)[0])        # ln|v|: the slope of ln(v / v0)
    if not (np.isfinite(slope) and slope < 0) or -1.0 / slope > TAU_MAX_SPANS * (t[-1] - t[0]):
        return float("nan")
    return -1.0 / slope


# The burst shift metric (#167), shared like the tail tau above (dk/validate.burst_compare's min_rel, against CRIT's
# burst_min_rel; spice6as6/run_refs.convergence_burst's shift_rel).
#
# burst shift = traj_vgk - rest_vgk at SHIFT_T = 29.0 ms: the cycle-mean grid bias over the window [28.5, 29.5) ms, the
#               last trajectory sample whose window lies wholly inside the 10-30 ms burst with half a window (0.5 ms) to
#               spare. It is signed (no min or max is taken) and read off the stored trajectory, so every committed
#               record and reference has it. It is the bias shift the burst has built up when it ends, where the
#               recovery (the tail tau, from TAU_T0 = 31 ms, the mirror image after the burst) starts from.
#
# What it replaces: min_vgk - rest_vgk (spice/run_refs.burst_metrics), the minimum of the full-rate cycle mean over
# 10.5-119 ms. In every committed reference that minimum is the 30.0 ms sample, whose window [29.5, 30.5) is half burst
# and half silence, so it holds the burst's last half-cycle: 1.6 to 14 times the bias shift (-2.84 V in the 12AX7 dz
# reference, where the bias has shifted by -1.75 V; -0.213 V in 6AS6 P1 0.1 mA, shifted by -0.061 V; in T 0.6 mA,
# -1.10 V where the shift is +58 mV). It is kept, informational, as the straddle shift (straddle_shift below), and
# traj_rel is still scaled by it: changing the trajectory criterion is #169.
#
# Why 29.0 ms and not the other full-window candidates (evidence in dk/RESULTS.md, "Burst shift metric (#167)"):
#   - 29.5 ms, window [29.0, 30.0), is wholly inside the burst in the ideal signal, but DK sees Vgk after its
#     interpolator, which spreads the burst's end over the neighbouring fraction of a millisecond (the same ringing that
#     put the tail's start at 31 ms, not 30.5 ms). Over the compared 6AS6 records with a stored trajectory (the
#     dk6as6/validate rescore files), the DK shift agrees with ngspice's to 7.3e-5 relative at 29.0 ms at 48 kHz
#     (7.8e-4 at 44.1 kHz), but only to 4.9e-3 at 29.5 ms (6.2e-3 at 44.1 kHz, over CRIT's 0.5 %): the difference is the
#     edge, not the bias.
#   - The minimum (or largest |v|) over every full window inside or outside the burst depends on the sign and shape of
#     the shift: in the 6AS6 without grid current the in-burst shift is nearly flat (it varies by 0.3 % over 11-29 ms
#     in P1 and P2, 2.9 % in T) and its extreme is the 10.5 ms window, the burst's onset, which the interpolator smears
#     in the same way; in T 0.6 mA the in-burst shift is positive (+58 mV) and the minimum is the -1 mV coupling-cap
#     tail after it.
#   Where the shift builds up during the burst (the 12AX7's bypass cap; grid blocking), the 29.0 ms value is within
#   0.17 % (12AX7) to 1.2 % (grid blocking) of the 29.5 ms one: the same bias, without the edge.
# #171: before it, at 44.1 kHz-family rates the DK record's cycle_mean window was a rounded period (n = round(fs/f0)),
# so some of the burst's fundamental leaked into every trajectory sample, alternating with the sample's phase: most of
# those rates' larger shift errors (largest: 0.38 % at 4x, 44.1 kHz; 0.012 % with the exact one-period window).
SHIFT_T = 29e-3


def burst_shift(burst, t=SHIFT_T):
    """The burst shift (V) of a burst record (see above): its cycle-mean Vgk minus rest at SHIFT_T, off the stored
    trajectory. Raises if the trajectory has no sample at t."""
    tt = np.array(burst["traj_t"])
    i = int(np.argmin(np.abs(tt - t)))
    if abs(tt[i] - t) > 1e-9:
        raise ValueError(f"burst record has no trajectory sample at {t * 1e3:g} ms")
    return float(burst["traj_vgk"][i] - burst["rest_vgk"])


def straddle_shift(burst):
    """Informational (#167): min_vgk - rest_vgk, the shift every record stored and compared before #167. In every
    committed reference it falls on the 30.0 ms sample, which straddles the burst's end (see above)."""
    return float(burst["min_vgk"] - burst["rest_vgk"])


def cross_tau(burst, t0=TAU_T0):
    """Informational: the time from t0 for |v| to fall to 1/e of its t0 value on the full-window trajectory (no
    padding), quantised to its 0.5 ms grid; NaN ("unobserved") if it does not within the trace."""
    t, v = np.array(burst["traj_t"]), np.array(burst["traj_vgk"]) - burst["rest_vgk"]
    m = t >= t0 - 1e-9
    t, v = t[m], v[m]
    j = np.nonzero(v / v[0] < np.exp(-1))[0] if v[0] != 0 else []
    return float(t[j[0]] - t[0]) if len(j) else float("nan")

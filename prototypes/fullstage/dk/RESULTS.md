# DK stage — validation of the quality settings (4 Nov 2026)

Host-rate extension: [#74 results](#host-sample-rates-74-18-nov-2026), including the unchanged-limit failures at 44.1 kHz.

`python -m dk.validate` → `results.json` (one entry per setting, plus the aliasing sweep); `python -m pytest -q dk/tests`
→ **124 passed, all criteria pass for every setting** (criteria tightened in #5, aliasing limits from #6, CI guard #35, small-signal budget #38, below).

Setup: 48 kHz base rate, Drive = Bias = Output = 1, default setting **standard = 8× oversampling (stage at
384 kHz)**. History: the first pass ran at 4× and failed only the small-signal criterion (0.21 dB at 20 kHz, see the
diagnosis below). Michael chose to run at 8× rather than add a warping correction or relax the target;
the small-signal tolerance is unchanged. #17 adds the warping correction back as the eco setting, and a 16× setting.

## Quality settings (#17)
`Stage(fs, quality="hq" | "standard" | "eco", filt="fir" | "iir")`. The resampler (`filt`) is independent of the
setting; the settings are defined and validated with the FIR. Latency at the base rate, as `Stage.latency_samples`
reports it; MACs = resampler multiplies per base-rate sample (`Stage.resampler_macs`), each way (up / down).
Measured against (ii) (the #5 tight-tolerance reference) with the #5 criteria below; aliasing is the worst tone of the
offset-tone sweep against each setting's limit (#6, "Aliasing" below).

| | hq | standard (default) | eco |
|---|---|---|---|
| oversampling | 16× (768 kHz) | 8× (384 kHz) | 4× (192 kHz) + small-cap pre-warp at 17.3 kHz |
| FIR resampler: latency | 73 samples, 1.521 ms (exact) | 72 samples, 1.500 ms | 69 samples, 1.438 ms |
| FIR resampler: MACs up / down | 247 / 247 | 143 / 143 | 91 / 91 |
| IIR option: latency, MACs | 5 samples (0.104 ms, nominal), 36 / 36 | 5 samples, 20 / 20 | 4 samples (0.083 ms), 12 / 12 |
| small signal, worst 20 Hz–20 kHz (target 0.1 dB; #38 budget below) | 0.0133 dB at 20 kHz | 0.0520 dB at 20 kHz | **0.0538 dB** at 20 kHz; **+0.0535 dB at 11 kHz** (plain 4×: 0.213 dB, fail) |
| H2–H5 worst tested dev (target 0.1 dB, ref > −90 dBc) | 0.00023 dB (H5, 2 V) | 0.00076 dB (H5, 2 V) | 0.0165 dB (H5, 2 V): 6× margin |
| burst shift / τ / trajectory (0.5 % / 1 % / 0.5 %) | 0.031 % / 0.041 % / 0.0035 % | 0.031 % / 0.041 % / 0.0035 % | 0.009 % / 0.041 % / 0.0078 % |
| aliasing, sweep worst, 8 V / 2 V (limit) | −66.03 (−63.0) / −121.22 dBc (−118.2) | −51.70 (−48.6) / −121.36 dBc (−118.3) | −32.65 (−29.6) / −75.74 dBc (−72.7) |
| Newton iterations, 8 V sine: mean / max | 2.18 / 3 | 2.45 / 4 | 2.55 / 5 |
| CPU, pure Python (informational) | 12.2–12.9 s/s | 6.4–6.6 s/s | 3.1–3.6 s/s |

Operating point identical in all three (2×10⁻⁹ relative). Standard is bit-identical to the pre-#17 stage. Eco
has the least margin on the #5 harmonic limit (0.0165 dB at H5, 2 V, vs 0.1 dB); its harmonics carry the 4× and
pre-warp error that standard and hq do not. With `filt="iir"` every setting also passes every criterion above
(small signal 0.0129 / 0.0518 / 0.0537 dB, H2–H5 worst 0.00013 / 0.00053 / 0.0167 dB, burst shift ≤ 0.025 % (#167;
≤ 0.031 % as the pre-#167 straddle shift),
τ ≤ 0.082 %, trajectory ≤ 0.011 %). Its aliasing at 8 V matches the FIR's within 0.02 dB from 5 kHz up, including
the worst tone. Its resampler floor is higher (it shows at 2 V and at low tones), and since #6 it has its own limits.
In the pure-Python prototype CPU scales with the internal rate (the per-sample loop dominates: hq 1.9×, eco 0.53× of
standard), so it does not reproduce the ~0.99× / 0.55× / 0.31× of today's 8× quoted in #17; re-measure in C++.

### Eco: the pre-warp, and how 17.3 kHz was chosen
The trapezoidal companion conductance 2C/T is the bilinear map, which compresses frequency; pre-warping uses
Gc = C·ω₀ / tan(ω₀T/2) instead, so that capacitor's admittance is exact at ω₀ (`circuit.companion_g`; the companion
model and history update are unchanged, so this only changes the matrices: no runtime cost). It is applied to the
capacitors below 1 nF only — the pF valve capacitances, which with the Miller effect set the HF roll-off. The coupling and
bypass caps (poles below ~10 Hz) stay plain trapezoidal: pre-warped to ~17 kHz they would act ~2.7 % small at low
frequency, and pre-warping every cap at 17.5 kHz measures 0.086 dB worst (at 21 Hz) instead of 0.056 dB.

The pre-warp frequency is the one that minimises the worst |deviation| from (ii) over 20 Hz–20 kHz at 4×
(`validate.prewarp_minimax`, bounded scalar minimisation; `test_prewarp_frequency_is_the_minimax_optimum` re-derives it):

| f₀ | none | 15 kHz | 17.0 kHz | 17.3 kHz (used) | **17.310 kHz (optimum)** | 17.5 kHz | 18 kHz | 20 kHz |
|---|---|---|---|---|---|---|---|---|
| worst dev | 0.213 dB | 0.094 | 0.059 | 0.0538 | **0.0536** | 0.0556 | 0.061 | 0.085 |
| at | 20 kHz | 20 kHz | 20 kHz | 20 kHz | both | 11 kHz | 11 kHz | 12 kHz |

Below the optimum the worst case is still the warped roll-off at 20 kHz. Above it the error is set by the overshoot
around 11 kHz, where pre-warping makes the response slightly too high. The 17.5 kHz in #17 is the same optimum on a
0.5 kHz grid. (Re-measured in #38, now that the reference includes the exact 20 kHz band edge and the resampler
is counted once: the optimum moved from 17.267 to 17.310 kHz, 10 Hz from the 17.3 kHz used.) The price is below
1 kHz: the pre-warped small caps act ~2.7 % small there, and CGP's Miller feedback still matters at 100 Hz, so eco is +0.0012 dB at 20 Hz and +0.0028 dB at 1 kHz (8×: < 10⁻⁴ dB). Its H2–H5
deviations are within 0.02 dB of standard's. The optimum depends on the circuit values and the base rate, so
re-derive it (one call) when either changes.

## Aliasing (#6): offset-tone sweep against a 64× ground truth
`dk/aliasing.py`. `python -m dk.validate` runs the full sweep for every setting and both resamplers, writes it to
`results.json` (`"aliasing"`) and exits with status 1 if any setting exceeds its limit; `dk/aliasing_guard.py` (the
blocking `aliasing` CI job, below) enforces the same limits on a lean subset. `python -m dk.aliasing` regenerates the 64× ground truth
(`dk/aliasing_64x.json`, 11 min on 8 cores). This replaces the single-point guard (10 kHz at 8 V, limits equal to the
measured values: 0.02 dB headroom at standard).

**Method.**
- Tones 1037, 2037, … 19037 Hz (37 Hz above each kHz) at 2 V and 8 V peak, 48 kHz base rate, Drive = Bias = Output = 1.
  Every point is a fresh `Stage` started at its operating point: 0.25 s settling, then a 1 s analysis window (1 Hz
  bins, the tone exactly on a bin). The input runs `latency_samples` past the window and that many output samples are
  dropped (#14), so the FIR tail never enters the window.
- Metric: total non-harmonic energy 20 Hz–20 kHz relative to the fundamental (dBc). Periodic Hann window; the
  fundamental and every harmonic below 24 kHz ±3 bins are masked; everything else in the band is summed.
- Every alias on its own bin: harmonic k folds onto ±k·f mod 48 kHz, and lands in another harmonic's mask only if
  (k ∓ j)·f is within 3 Hz of a multiple of 48 kHz. The smallest such k ∓ j ("collision order") is ≥ 919 for every
  sweep tone except 13037 Hz (81). For 10 kHz it is 24 (H22 folds onto H2), which is why tones that divide 48 kHz hide
  aliasing under the harmonic masks. In practice that cost little: the exact 10 kHz point reads −74.87 / −59.72 /
  −44.12 dBc (hq / standard / eco, 8 V) against −74.88 / −59.84 / −44.02 at 10037 Hz. What the old guard missed is that
  the worst tone is 19037 Hz, 8.8 / 8.0 / 11.5 dB worse.
- Where each alias comes from: each line is credited to the lowest harmonic order that folds onto its bin. A harmonic
  above the stage's internal Nyquist (os·24 kHz) folded **inside the stage** ("internal": what oversampling buys).
  Otherwise it reached 0–20 kHz **through the resampler** ("resampler": decimator stopband leakage, or intermodulation
  with the interpolator's residual images, which lands on the same bins). That share is about the same at every
  oversampling factor.
- Ground truth: the same sweep at 64× (no pre-warp), with each resampler.
- Lean subset (pytest): each setting's worst tone per drive, plus 10037 Hz at 8 V, with 0.2 s settling and a 0.1 s
  window. Tones move to the 10 Hz grid, e.g. 19037 → 19040 Hz (collision order ≥ 64 kept). At those tones it reads
  within 0.05 dB of the full sweep. Shorter settling leaves a start-up transient at 2 V. Even with 0.2 s, the short
  buffers read up to 1.4 dB high at other 2 V tones, and far more where the full sweep is near the settling floor
  (47 dB at 1037 Hz, which reads −174 dBc). That is why the subset uses each setting's worst tones.

**Measurement floor.** Measured, in parts:

| part | how | level |
|---|---|---|
| analysis (window, FFT) | an exactly harmonic synthetic signal through the metric (`test_aliasing.py`) | −253 dBc (1 s window) |
| — with the symmetric `np.hanning(n)` used before #6 | same | −113 dBc at 1 s, +6 dB per halving of the window |
| settling and anything unattributed | "other" share, max over the sweep, all settings | −174 dBc at 2 V, −164 dBc at 8 V (1037 Hz) |
| resampler, FIR | "resampler" share at 64×, max over the sweep | −121.2 dBc at 2 V (19037 Hz: H2 at 38 kHz through the ≥ 92.8 dB stopband), −105.6 dBc at 8 V |
| resampler, IIR | same | −115.0 dBc at 2 V, −100.3 dBc at 8 V |
| folding left at 64× | "internal" share at 64× | −175 dBc at 2 V, −102.8 dBc at 8 V (19037 Hz) |

The "−110 to −113 dBc measurement floor" quoted before was the symmetric window, not the simulation. A coherent
tone's skirt leaked past the ±3 bin mask. With the periodic window the floor is set by the resampler, and the 64×
worst case (−101.0 dBc FIR, −99.5 dBc IIR, at 8 V) is resampler leakage and residual folding of similar size. So 64×
is a ground truth for the stage's own folding down to about −100 dBc at 8 V and −115 to −121 dBc at 2 V.

**Full sweep**, total non-harmonic dBc, every setting × filter vs 64× (`results.json`, `aliasing_64x.json`):

**2 V** (bold: each column's worst tone)

| tone (Hz) | hq FIR | hq IIR | standard FIR | standard IIR | eco FIR | eco IIR | 64× FIR | 64× IIR |
|---|---|---|---|---|---|---|---|---|
| 1037 | −173.9 | −173.7 | −173.9 | −173.8 | −173.9 | −173.8 | −173.9 | −173.7 |
| 2037 | −167.7 | −155.5 | −167.8 | −156.2 | −168.0 | −155.6 | −167.7 | −154.8 |
| 3037 | −166.7 | −140.3 | −166.9 | −140.5 | −166.8 | −141.5 | −166.6 | −140.3 |
| 4037 | −155.2 | −136.8 | −155.3 | −136.2 | −140.5 | −136.7 | −155.2 | −137.7 |
| 5037 | −145.2 | −132.1 | −145.3 | −133.2 | −123.0 | −122.6 | −145.1 | −131.9 |
| 6037 | −147.0 | −144.2 | −147.0 | −146.7 | −104.7 | −104.7 | −146.9 | −143.3 |
| 7037 | −147.0 | −127.7 | −144.0 | −126.5 | −98.3 | −98.3 | −146.9 | −129.0 |
| 8037 | −140.1 | −122.9 | −134.6 | −122.7 | −90.0 | −90.0 | −140.1 | −122.4 |
| 9037 | −142.1 | −121.5 | −133.7 | −120.8 | −90.7 | −90.7 | −142.1 | −122.0 |
| 10037 | −134.4 | −117.1 | −130.8 | −116.1 | −94.0 | −94.0 | −134.3 | −117.8 |
| 11037 | −128.4 | −129.7 | −126.9 | −126.3 | −83.5 | −83.5 | −128.4 | −131.2 |
| 12037 | −136.7 | −119.0 | −132.6 | −120.5 | −81.7 | −81.7 | −136.6 | −118.5 |
| 13037 | −130.8 | −115.8 | −129.2 | **−114.0** | −77.0 | −77.0 | −130.7 | −116.4 |
| 14037 | −125.6 | **−115.2** | −125.2 | −115.6 | −78.3 | −78.3 | −125.6 | −115.1 |
| 15037 | −139.3 | −128.1 | −136.3 | −130.0 | −76.1 | −76.1 | −139.2 | −128.0 |
| 16037 | −124.9 | −115.3 | −125.0 | −116.7 | **−75.7** | **−75.7** | −124.8 | **−115.0** |
| 17037 | −128.9 | −118.6 | −129.3 | −116.9 | −77.7 | −77.7 | −128.8 | −119.3 |
| 18037 | −123.0 | −119.8 | −123.2 | −121.2 | −79.2 | −79.2 | −123.0 | −119.6 |
| 19037 | **−121.2** | −126.4 | **−121.4** | −122.9 | −85.3 | −85.3 | **−121.2** | −126.8 |

**8 V** (bold: each column's worst tone)

| tone (Hz) | hq FIR | hq IIR | standard FIR | standard IIR | eco FIR | eco IIR | 64× FIR | 64× IIR |
|---|---|---|---|---|---|---|---|---|
| 1037 | −152.0 | −131.5 | −152.2 | −131.5 | −121.1 | −120.8 | −152.0 | −131.6 |
| 2037 | −135.3 | −116.3 | −104.1 | −103.9 | −79.1 | −79.1 | −136.1 | −116.3 |
| 3037 | −110.5 | −108.8 | −85.2 | −85.2 | −66.7 | −66.7 | −138.4 | −113.8 |
| 4037 | −97.3 | −97.1 | −77.0 | −77.0 | −59.8 | −59.8 | −128.5 | −111.2 |
| 5037 | −89.9 | −89.9 | −71.9 | −71.9 | −56.8 | −56.8 | −128.0 | −112.3 |
| 6037 | −84.8 | −84.8 | −68.7 | −68.7 | −53.5 | −53.5 | −123.3 | −121.4 |
| 7037 | −82.2 | −82.1 | −65.2 | −65.2 | −51.7 | −51.7 | −123.3 | −107.3 |
| 8037 | −79.0 | −79.0 | −63.3 | −63.3 | −46.2 | −46.2 | −119.1 | −101.2 |
| 9037 | −76.3 | −76.2 | −62.3 | −62.3 | −47.6 | −47.6 | −120.3 | −101.8 |
| 10037 | −74.9 | −74.9 | −59.8 | −59.8 | −44.0 | −44.0 | −117.8 | −102.5 |
| 11037 | −73.0 | −73.0 | −58.1 | −58.1 | −44.0 | −44.0 | −112.4 | −113.3 |
| 12037 | −72.6 | −72.6 | −58.1 | −58.1 | −37.5 | −37.5 | −113.3 | −105.7 |
| 13037 | −71.0 | −71.0 | −55.3 | −55.3 | −41.6 | −41.6 | −110.1 | −100.9 |
| 14037 | −69.7 | −69.7 | −55.1 | −55.1 | −37.1 | −37.1 | −107.7 | −101.0 |
| 15037 | −68.2 | −68.2 | −54.9 | −54.9 | −36.9 | −36.9 | −106.9 | −105.9 |
| 16037 | −67.2 | −67.2 | −53.3 | −53.3 | −35.7 | −35.7 | −104.1 | −99.5 |
| 17037 | −66.2 | −66.2 | −52.0 | −52.0 | −40.4 | −40.4 | −103.9 | **−99.5** |
| 18037 | −66.7 | −66.8 | −52.2 | −52.2 | −34.8 | −34.8 | −102.8 | −102.3 |
| 19037 | **−66.0** | **−66.0** | **−51.7** | **−51.7** | **−32.6** | **−32.6** | **−101.0** | −100.2 |

- 8 V: every setting is real stage aliasing, 34–68 dB above 64× at its worst tone. FIR and IIR agree within 0.02 dB
  from 5 kHz up; below that the IIR's resampler floor shows (1037 Hz: −131.5 vs −152.0 dBc at hq).
  Each doubling of the rate is worth 14.3 dB (standard → hq) and 19.1 dB (eco → standard) at 19037 Hz.
- 2 V: hq and standard sit on the resampler floor. Their worst tone reads within 0.2 dB of 64× (FIR) and within
  2.3 dB with the IIR, whose floor differs a little between factors. Some real folding shows at standard (FIR) from
  7 to 15 kHz: up to 8.4 dB above 64× (9037 Hz), internal share ≤ −131.8 dBc. Eco at 2 V is real aliasing:
  −75.7 dBc at 16037 Hz against −124.8 at 64×.
- These reproduce the 8 V worst cases quoted in #6 (4× −32.7, 8× −51.7, 16× −66.0 dBc): −32.65 / −51.70 / −66.03.

**Limits** (`aliasing.LIMIT_DBC`): the worst total over the full sweep for each setting, filter and drive, plus a
**3 dB margin**, rounded up to 0.1 dB. "CI subset" is the worst reading of the pytest subset with its short buffers.

| setting | filter | drive | worst tone | worst | internal / resampler | 64× at that tone | limit | margin | CI subset |
|---|---|---|---|---|---|---|---|---|---|
| hq | FIR | 2 V | 19037 | −121.22 | −220.6 / −121.2 | −121.18 | **−118.2** | 3.02 dB | −121.27 at 19040 Hz |
| hq | FIR | 8 V | 19037 | −66.03 | −66.0 / −105.7 | −100.96 | **−63.0** | 3.03 dB | −66.03 at 19040 Hz |
| hq | IIR | 2 V | 14037 | −115.20 | −203.8 / −115.2 | −115.06 | **−112.2** | 3.00 dB | −115.23 at 14040 Hz |
| hq | IIR | 8 V | 19037 | −66.03 | −66.0 / −102.4 | −100.16 | **−63.0** | 3.03 dB | −66.03 at 19040 Hz |
| standard | FIR | 2 V | 19037 | −121.36 | −151.0 / −121.4 | −121.18 | **−118.3** | 3.06 dB | −121.40 at 19040 Hz |
| standard | FIR | 8 V | 19037 | −51.70 | −51.7 / −105.7 | −100.96 | **−48.6** | 3.10 dB | −51.69 at 19040 Hz |
| standard | IIR | 2 V | 13037 | −114.04 | −133.8 / −114.1 | −116.36 | **−111.0** | 3.04 dB | −114.00 at 13040 Hz |
| standard | IIR | 8 V | 19037 | −51.70 | −51.7 / −102.8 | −100.16 | **−48.6** | 3.10 dB | −51.69 at 19040 Hz |
| eco | FIR | 2 V | 16037 | −75.74 | −75.7 / −125.5 | −124.85 | **−72.7** | 3.04 dB | −75.71 at 16040 Hz |
| eco | FIR | 8 V | 19037 | −32.65 | −32.6 / −105.5 | −100.96 | **−29.6** | 3.05 dB | −32.60 at 19040 Hz |
| eco | IIR | 2 V | 16037 | −75.74 | −75.7 / −116.4 | −114.97 | **−72.7** | 3.04 dB | −75.70 at 16040 Hz |
| eco | IIR | 8 V | 19037 | −32.65 | −32.6 / −108.4 | −100.16 | **−29.6** | 3.05 dB | −32.60 at 19040 Hz |

Why 3 dB: the simulation is deterministic (re-runs are bit-identical), so the margin is not noise headroom. It covers
the CI subset's short buffers (≤ 0.05 dB here), floating-point differences between platforms and library versions,
and changes too small to matter. Doubling the rate is worth 14–19 dB at 19 kHz / 8 V, so any real loss of oversampling
benefit fails. The limits are sweep-wide, so tones below the worst one have more room (e.g. hq at 10037 Hz / 8 V:
−74.9 dBc under a −63.0 limit). The 2 V limits for hq and standard sit 3 dB above the resampler floor, so they guard
the half-band filters, not the stage. `validate.py` also flags a setting whose worst tone is no longer in its CI tones.

Cost: the full sweep is 228 points, 324 s on 8 cores (`python -m dk.validate` now takes 6.2 min in total, was ~50 s).
The lean subset was a pytest test at first: 18 points, ~50 s on one core, against 44 s for the old guard (the
fullstage suite went from 109.4 s to 114.0 s, 105 tests). It now runs only in `dk.aliasing_guard` (#35, #37), so
pytest keeps just the metric, limit-coverage and ground-truth unit tests.

### CI guard and baseline ratchet (#35)
`dk/aliasing_guard.py`, run by the blocking `aliasing` CI job (separate from `test`). It runs the lean subset
(`CI_TONES`, `CI_SETTLE_S` / `CI_WINDOW_S`: 18 points, 12 setting / filter / drive combinations) in parallel
processes, and checks every setting × requested tone separately. It fails if any point

- reads above its absolute limit (`LIMIT_DBC`, above), or
- reads more than **1.5 dB** worse than its own recorded value in `dk/aliasing_baseline.json`
  (`aliasing_guard.TOLERANCE_DB`), even under the limit.

Reading more than 1.5 dB better passes, with a note suggesting a baseline update. A configured tone with no
baseline entry or measurement also fails; an actual coherent frequency mismatch
fails as well. The current job writes one row per tone (18 at 48 kHz, 11 at 44.1 kHz) to the step
summary (measured, baseline, delta = measured − baseline, limit, margin = limit − measured, status) and uploads the
full results (every record, the baseline used, the rows) as the `aliasing-guard-results` artifact.

Why 1.5 dB: the run is deterministic and the baseline is that same subset, so on a given platform delta is
exactly 0.00 dB. The tolerance covers platform and library floating-point differences and changes too small to
matter. It sits halfway into the ~3 dB margin of every limit, so the ratchet trips before the limit does. Losing an
octave of oversampling costs 14–19 dB at 8 V. A slightly weaker half-band shows directly in the 2 V resampler floor
(the demo below: +2.2 dB for Kaiser β 9.0 → 8.8 in the first FIR stage).

Historical initial baseline (`--update-baseline --reason "Initial baseline (#35): CI subset at 330ee9a"`);
the table shows each setting's worst point. Current format version 2 stores all tones separately:

| setting / filter / drive | worst CI tone | baseline dBc | limit dBc | margin dB |
|---|---|---|---|---|
| hq / FIR / 2 V | 19040 Hz | −121.27 | −118.2 | 3.07 |
| hq / FIR / 8 V | 19040 Hz | −66.03 | −63.0 | 3.03 |
| hq / IIR / 2 V | 14040 Hz | −115.23 | −112.2 | 3.03 |
| hq / IIR / 8 V | 19040 Hz | −66.03 | −63.0 | 3.03 |
| standard / FIR / 2 V | 19040 Hz | −121.40 | −118.3 | 3.10 |
| standard / FIR / 8 V | 19040 Hz | −51.69 | −48.6 | 3.09 |
| standard / IIR / 2 V | 13040 Hz | −114.00 | −111.0 | 3.00 |
| standard / IIR / 8 V | 19040 Hz | −51.69 | −48.6 | 3.09 |
| eco / FIR / 2 V | 16040 Hz | −75.71 | −72.7 | 3.01 |
| eco / FIR / 8 V | 19040 Hz | −32.60 | −29.6 | 3.00 |
| eco / IIR / 2 V | 16040 Hz | −75.70 | −72.7 | 3.00 |
| eco / IIR / 8 V | 19040 Hz | −32.60 | −29.6 | 3.00 |

**Historical proof by deliberate degradation** (original worst-per-setting guard, local only, reverted, never
committed; `git diff` of `dk/stage.py` and
`dk/resample.py` empty afterwards):

| change | result | exit |
|---|---|---|
| none | all 12 ok, delta 0.00 dB | 0 |
| standard forced to 2× (`QUALITY["standard"] = (2, None)`) | standard FIR / IIR at 2 V and 8 V **FAIL limit**: 8 V −15.70 dBc (+35.98 dB, limit −48.6); 2 V −49.28 (FIR) / −44.83 (IIR) dBc. Other settings ok | 1 |
| first FIR half-band Kaiser β 9.0 → 8.8 | hq and standard FIR 2 V **FAIL regression**: −119.07 / −119.21 dBc, +2.20 / +2.19 dB, still 0.87 / 0.91 dB **under** the limit. Only the ratchet catches it | 1 |
| (β 8.6, for scale) | same two over the limit: −117.02 / −117.15 dBc, +4.25 dB | 1 |
| baseline (temporary copy) 3 dB worse at standard / FIR / 8 V | that row "improved" (−3.00 dB) with the update note; passes | 0 |

Lowering the IIR's design attenuation (96 → 87–90 dB per stage) changes nothing: the coefficient count is quantised (6
coefficients either way), so the output is bit-identical and the guard correctly reads 0.00 dB.

**Updating the baseline** (an intended trade-off, or locking in an improvement):
`python -m dk.aliasing_guard --update-baseline --reason "..."` reruns the subset and rewrites the baseline with the
reason, date and git revision, format version 2 and every measured tone's exact total_dbc/f_hz. Put the same
reason in the commit message. It refuses when a configured point is missing or over its absolute limit;
investigate those points before updating.

Cost: 7.8 s wall on 8 cores (54 s CPU). CI runs it with `--workers $(nproc)` (4 on `ubuntu-latest`, so expect
~15–20 s plus install). The unit tests of the comparison logic (`dk/tests/test_aliasing_guard.py`, synthetic
numbers, no DSP) take 0.6 s.

Oversampling filters (#14, `dk/resample.py`): streaming cascade of 2× half-band stages that keep their state, so
`Stage.process` can run block by block. Default `filt="fir"`: linear-phase half-band FIRs (Kaiser), 127 taps β 9 next
to the base rate, then 23 taps β 9; 143 multiplies per base sample each way at 8×; **latency 72 samples = 1.50 ms**
at 48 kHz, reported by `Stage.latency_samples` and compensated by `validate.py` and the tests (no trim).
Measured through the streaming code: passband within 0.0011 dB to 20 kHz (whole chain 0.0021 dB), ≥ 92.8 dB
rejection of every band that folds onto 0–20 kHz. `filt="iir"`: polyphase allpass half-bands (HIIR's elliptic design,
96 dB per stage: 6 + 3 + 2 coefficients), 20 multiplies per sample each way, nominal latency 5 samples (0.10 ms),
non-linear phase near 20 kHz. Replaces the one-shot 511-tap Kaiser FIR (511 MACs, ~1.3 ms delay hidden by trimming).
References: **(ii)** ngspice with the same Dempwolf–Zölzer equations and parameters (`spice/models_dz/`) —
the pass criteria are tested against this, so it measures *method* error. **(i)** ngspice with Koren's
12AX7 — adds *valve-model* mismatch; informational only.
The criteria started as first-pass targets and were tightened 10–100× in #5, after reference (ii) was regenerated
at tight ngspice tolerances (reltol 1e-6, 0.5 µs step; `spice/RESULTS.md`, v3).

| criterion | first pass | since #5 | measured worst (standard; other settings above) | margin |
|---|---|---|---|---|
| operating point, each of Va/Vk/Ia/Vgk | 1 % | 0.1 % | 2.1×10⁻⁹ (Vk) | 5×10⁵ |
| H2–H5 at 0.05/0.5/2/8 V, where ref > floor | 1 dB, floor −100 dBc | 0.1 dB, floor −90 dBc | 0.00076 dB (H5, 2 V) | 130× |
| burst Vgk shift (the 29.0 ms full-window shift since #167) | 5 % | 0.5 % | 0.00023 % (0.031 % as the straddle shift) | 2100× |
| burst recovery τ (tail τ since #124) | 10 % | 1 % | 0.0012 % (0.041 % as the padded crossing) | 850× |
| burst trajectory RMS / straddle shift (#169) | 5 % | 0.5 % | 0.0034 % | 145× |
| small signal 20 Hz–20 kHz (unchanged) | 0.1 dB | 0.1 dB | 0.0520 dB, trapezoidal warping (#38 budget below) | 1.9× |

With `filt="iir"` the worst values are 2.1×10⁻⁹ / 0.00053 dB / 0.030 % / 0.0014 % / 0.0047 %, also passing (recovery τ
was 0.082 % as the padded crossing; #124, rerun from the DK burst, every setting: 0.0006 / 0.0014 / 0.0105 % at hq /
standard / eco). The shift's 0.030 % is the pre-#167 straddle shift; #167, rerun from the DK burst again: 0.00014 /
0.00035 / 0.0249 % at hq / standard / eco (tail τ reproduced to every digit above).

## Against (ii), same valve equations — the test

| criterion | target | result | |
|---|---|---|---|
| operating point (Va, Vk, Ia, Vgk) | within 0.1 % | all within 2×10⁻⁹ relative (Va 204.536 V, Vk 1.4321 V, Ia 0.9546 mA, Vgk −1.5178 V) | pass |
| small signal, 20 Hz–20 kHz | within 0.1 dB | **0.0520 dB** worst, at 20 kHz (with resampling filters; stage alone 0.0518 dB; before #38, on a grid without the band edge, 0.0517 dB at 19.95 kHz). −0.0067 dB at 10 kHz, < 0.001 dB at 1 kHz and below. At 4× it is 0.213 dB (fail). Breakdown: "Small-signal error budget" below | pass |
| H2–H5 per drive level (where the reference is above −90 dBc) | within 0.1 dB | worst 0.00076 dB (H5 at 2 V: −43.0353 vs ref −43.0346 dBc); every tested harmonic ≤ 0.00076 dB; H1 within 2.1×10⁻⁵ dB; THD 0.169/1.776/16.700/60.691 % vs ref 0.169/1.776/16.700/60.693 % | pass |
| 4 V burst: cycle-averaged Vgk shift, recovery τ, trajectory | 0.5 % / 1 % / 0.5 % RMS of shift | shift −2.841 V vs −2.842 V (0.03 %); tail τ 12.6887 ms vs 12.6885 ms (0.0012 %; #124, fitted over 31–43.5 ms, the reference's first e-fold; the padded crossing it replaced read 12.755 vs 12.750 ms, 0.04 %, i.e. 2 samples at 384 kHz); trajectory RMS 0.003 % of shift; minimum at 30.0 ms in both | pass |

**Measurement fix (issue #2).** Earlier figures (H5 at 0.5 V −0.645 dB, H3 at 0.05 V 0.22 dB) were an artefact: `Stage.process` resamples offline, so its last ~1.3 ms is FIR ringing against zero padding, and `harmonics()` analyses the last cycles of the buffer. `validate.py` now simulates 20 ms extra and ends the analysis window before that tail. The remaining -0.138 dB on H5 at 0.5 V was reference precision: an ngspice run with reltol 1e-6 and a 0.5 µs step gave −97.866 dBc (audit, 4 Nov 2026), within 0.004 dB of DK. Since #5 the committed reference is that tight run (−97.875 dBc, DK within 0.005 dB); H5 at 0.5 V is now below the −90 dBc floor anyway. Since #14 the resampler streams: every run feeds `latency_samples` extra input and drops that many output samples, so the analysed window never depends on input past the end of the signal, and the 20 ms guard is gone. Table rows below are generated from `results.json`.

The table below and the next sections are the standard setting (8×) unless stated.

Excluded harmonics (reference below −90 dBc; ngspice is converged to < 1e-3 dB above that and only to ~0.01 dB
near −97 dBc, see `spice/RESULTS.md` v3): H3/H4/H5 at 0.05 V (−96.3/−137.2/−178.9 dBc; DK within 0.0003/0.006/0.52 dB)
and H5 at 0.5 V (−97.9 dBc, within 0.005 dB). They are listed in `results.json` with `tested: false`.

### Diagnosis of the small-signal failure
It is the trapezoidal rule's frequency warping, not a derivation error. The stage's high-frequency
roll-off comes from the Miller capacitance (CGP × stage gain) against the 68k grid stopper, and the
bilinear map moves that pole. Evidence: the error at 20 kHz scales as 1/fs² with the internal rate —

| internal rate | 96 kHz (2×) | 192 kHz (4×) | 384 kHz (8×) | 768 kHz (16×) |
|---|---|---|---|---|
| max deviation 20 Hz–20 kHz | 0.956 dB | 0.212 dB | 0.052 dB | 0.013 dB |

and below 1 kHz the DK response matches ngspice's AC analysis to < 10⁻⁵ dB. Options were: run at 8×; pre-warp the Miller pole /
use a higher-order discretisation for the small capacitances; or relax the criterion above ~10 kHz.
**Decision (Michael, 4 Nov 2026): 8×.** Re-measured at 8×: 0.050 dB (chain), 0.052 dB (stage) — pass.
The warping correction is now the eco setting (#17, above): 4× with the small caps pre-warped, 0.054 dB.

## Burst recovery metric (#124): one definition for every burst comparison
The recovery criterion (CRIT's `burst_tau_rel`, 1 %, unchanged) now compares the **tail τ**, defined and documented
once in `analysis.py` (`tail_window`, `tail_tau`) and applied by `dk/validate.burst_compare`. That comparison is
shared by the 12AX7 stage, the 6AS6 stage in every mode (`dk6as6/validate` wraps it), the WDF stage, the C++ parity
checks (`cpp/validate_cpp[_6as6].py`) and the ngspice TIGHT convergence check (`spice6as6/run_refs.convergence`).
No reference JSON changes: every input is already in the committed records (`rest_vgk`, `traj_t` / `traj_vgk`).

**What it measures.** How fast the cycle-averaged grid bias returns to rest after the 4 V burst (10–30 ms): the
12AX7's bypass-cap recovery (τ ≈ 12.7 ms; it overshoots rest at ~77 ms), the 6AS6 coupling-cap tail (88–114 ms) and,
with grid current, its grid blocking (102–107 ms). The tail τ is −1 / slope of a least-squares fit of ln(v / v0),
v = cycle-mean Vgk − rest, on the 0.5 ms trajectory. Every sample on that trajectory is a full one-cycle window inside
the trace. The fit runs from 31 ms, the first sample whose window has left the burst, to the last sample before v / v0
drops below 1/e (crossing rest counts), and at most to 118 ms. That is the recovery's first e-fold, or as much of it as
the trace holds. For a single exponential the result is its time constant either way. The DK record is fitted over the
reference's window, so both sides use the same samples. A tail that does not decay has no recovery time (PR #168
review): the fitted slope must be finite and negative, and τ at most 10 window lengths. The fitted tail must therefore fall
by at least 9.5 % across the window. A growing tail, an exactly flat one, or a constant offset whose slope is only
rounding all fail that. The longest committed tail is 114 ms over the 87 ms window, so the bound has a margin of 7.6×. If
the reference has no window or does not decay, recovery is not tested, and `tau_untested` records why (the shift and
trajectory criteria still compare the whole trajectory). If the DK record has no recovery time on that window, it fails.

**What the old metric was, and why P2 0.6 mA failed it.** `analysis.recovery_tau` (still stored in every record as
`recovery_tau_s`, now labelled the padded crossing and informational only) took the full-rate cycle mean's value at
30.5 ms as v0 and reported the first time it fell below v0 / e. It had three defects:
1. **The start sample straddles the burst.** The 30.5 ms window, [30.0, 31.0) ms, still holds the burst's end. P2
   0.6 mA hardly shifts at all: its tail is +110 µV at 31 ms. On the DK side that window also holds the 8× interpolator's
   ringing after the burst (Vgk is seen after the interpolator), so v0 was 186.8 µV for DK against 110.3 µV for
   ngspice, and the 1/e levels 68.7 µV against 40.6 µV. The two tails agree to 0.26 % from 31 ms on, and they cross
   those levels at 72.2 ms and 118.3 ms: **41.7 ms against 87.8 ms, 52.5 % off**. This is why the shift, the trajectory
   and the fitted tail all agreed while this one number did not. The tail τ gives 87.58 against 87.60 ms (0.027 %).
2. **It reads the zero padding.** The crossing search runs to the end of the full-rate cycle mean, where
   `np.convolve(..., "same")` pads with zeros. Where the true crossing lies beyond the trace, it reports the padded edge
   (#128: 89.0 ms in every T case with grid current, against 106.0 ms on a 250 ms capture).
3. **It is one quantised sample.** The crossing falls on each run's own time grid (DK 2.6 µs at 8×, ngspice 1 µs).
   Most of the 12AX7's 0.041 % (12.755 against 12.750 ms) is that quantisation, and two runs that cross on the same
   sample read exactly 0 (the C++ parity's "measured 0").

#128 had already fixed the 6AS6 side with a 31–118 ms fit (`dk6as6/validate.tail_tau`). That fit cannot be shared: the
12AX7 tail crosses rest, so a log fit over 31–118 ms is undefined there (it returns NaN, which would have left the
12AX7 recovery untested). Ending the window at the first e-fold makes one definition serve both stages. No 6AS6
4 V reference reaches 1/e by 118 ms, so every 6AS6 value #128 recorded is unchanged, bit for bit.

**Rerun (rescored from the committed records, no simulation):** `python -m dk.validate --rescore` (12AX7 and WDF:
`dk.validate.RESCORE_FILES`), `python -m cpp.validate_cpp --rescore` (the stored C++ / Python deviations) and
`python -m dk6as6.validate --rescore` (every 6AS6 record with a stored trajectory). `dk/tests/test_burst_metric.py`
checks the definition on synthetic records and checks that every committed comparison is current.

12AX7, against (ii) (dz). The worst tail τ is 0.013 %, the worst padded crossing was 0.062 %, and no pass / fail
changed. Koren (i) is informational: 4.21 % → 4.44 % at 48 kHz (its own bypass-cap recovery is 13.28 ms against
12.69 ms).

| record | settings | τ_rel, padded crossing → tail τ | DK / ref tail τ, ms |
|---|---|---|---|
| `dk/results.json`, `results_fastmath.json`, `wdf/results.json` (48 kHz) | hq / standard / eco | 0.0408 / 0.0408 / 0.0408 % → 0.0004 / 0.0012 / 0.0107 % | 12.6886 / 12.6887 / 12.6872 vs 12.6885 |
| `filt="iir"`, rerun from the DK burst (48 kHz) | hq / standard / eco | 0.0715 / 0.0817 / 0.0817 % → 0.0006 / 0.0014 / 0.0105 % | |
| `dk/` and `cpp/results_sample_rates.json` | 44.1–192 kHz × 3 | 0.0000–0.0622 % → 0.0001–0.0129 % (table above) | 12.6869–12.6887 |
| `dk/results_issue96_shipped.json` (44.1 kHz, Python and C++) | hq / standard / eco | 0.0400 / 0.0622 / 0.0400 % → 0.0006 / 0.0002 / 0.0129 % | |
| `cpp/results_internal_rate_proposal.json` | 88.2–192 kHz × 3 | 0.0000–0.0400 % → 0.0002–0.0131 % | |

The C++ / Python deviation of the recovery τ (`cpp/validate_cpp.LIMITS["burst_tau_rel"]`, 1e-6, unchanged) is now a fit
on trajectories that differ by ≤ 5.0e-9 V. It reads 6e-13 to 7.0e-9 (worst at 176.4 kHz hq) where the padded crossing read 0
(the same sample). `burst_crit` goes up to 7.0e-9 (limit 1e-7). `cpp/results.json` (#62, Linux gcc) stores no C++ burst
record, so it cannot be rescored; its recorded 0 is the padded crossing's. `test_validate_reproduced` recomputes the
deviation live on every CI run.

6AS6 (every mode, with and without grid current, the #131 bounds and their 44.1 kHz and 8 V runs). No status changed.

| record | cases | padded crossing (pre-#128): compared / τ_rel | τ_rel at #128 (31–118 ms) | τ_rel now | unchanged |
|---|---|---|---|---|---|
| `results.json` (P1) | 9 | 0 / – | 0.0022–0.0028 % | 0.0022–0.0028 % | 9 |
| `results_P2.json` | 8 | 2 / **52.50–53.03 %** (0.6 mA) | 0.0012–0.0272 % | 0.0012–0.0272 % | 8 |
| `results_T.json` | 10 | 0 / – | 0.0011–1.3647 %* | 0.0011–1.3647 %* | 10 |
| `results_grid.json`, `results_grid_T.json` | 6 + 12 | 6 / 0.0002–0.0019 % | 0.0000–0.0060 % | 0.0000–0.0060 % | 18 |
| `results_grid_{rsd2,ehx1}_T.json` | 12 + 12 | 12 / 0.0002–0.0019 % | 0.0000–0.0060 % | 0.0000–0.0060 % | 24 |
| `results_grid_bounds_T_44100.json` | 30 | 12 / 0.0001–0.0033 % | 0.0000–0.0059 % | 0.0000–0.0059 % | 30 |
| `results_grid_bounds_T_burst8V.json` (8 V) | 60 | 36 / 0.0000–**99.99 %** | 0.0000–0.4413 % | 0.0000–0.4375 % | 56 |
| `results_4x.json` (informational 4×) | 7 | 0 / – | **not compared** (pre-#128 record) | 0.0003–0.0052 % | 0 |

*T 0.6 mA without grid current: ngspice's exp() cap, so not compared ("inconclusive"), as before.

The 11 cases (of 166) that change:
- **`results_4x.json`:** #128's rescore did not cover this file, so its seven records still held the pre-#128
  comparison. In those, recovery was "not tested", because the reference's padded crossing was not observed. They are
  now compared and pass (≤ 0.0052 %).
- **RSD-2 T 0.35 mA, 8 V** (`results_grid_bounds_T_burst8V.json`, 48 and 44.1 kHz, standard and hq; experimental): this
  is the one 6AS6 reference whose tail reaches 1/e inside the trace (at 100.5 ms; its tail is a near-zero residual,
  0.26 mV). The window therefore ends at 100 ms. The reference's tail τ is 69.39 ms (68.18 ms over 31–118 ms). τ_rel goes
  0.322 → 0.296 % (48 kHz) and 0.441 → 0.437 % (44.1 kHz). Both still pass.

The ADAA records (`dk6as6/adaa_results.json`, `grid_adaa_results.json`) and `fit_comparison.json` store no DK
trajectory, so they cannot be rescored. All their references are 4 V references with a 31–118 ms window, so their
recorded tail-τ comparisons are what the shared metric gives. The five completed ngspice TIGHT convergence runs
(`spice6as6/convergence_dual_{0.1,0.25,0.45,0.6}mA.json`, `convergence_dual_T_0.45mA.json`) held the padded crossing,
NaN in every case (the crossing was never observed), so their recovery was not compared. They are rescored from the
TIGHT runs' archived burst traces (`python -m spice6as6.run_refs --rescore-convergence DIR dual dual/T:0.45`, no
ngspice run; PR #168 review). The rescore refuses a trace whose shift and trajectory differences do not reproduce the
committed ones exactly, and all five reproduce bit for bit. TIGHT moves the tail τ by 4.7e-07 / 2.3e-07 /
1.9e-08 / 2.2e-07 (P1 0.1 / 0.25 / 0.45 / 0.6 mA) and 4.3e-08 (T 0.45 mA), against CRIT's 1e-2.
The shift and trajectory (≤ 1.6e-6) are unchanged. The P2 TIGHT runs, which never finished their bursts before,
were rerun whole after #167 (#125), so they were scored with the current metrics from the start: tail τ 2.1e-7 /
2.2e-7 / 9.1e-8 / 1.2e-6 (P2 0.1 / 0.25 / 0.45 / 0.6 mA).

**Not changed here: the shift is a straddling sample too.** `min_vgk` is the minimum of the cycle mean over 10.5–119 ms.
In every committed reference (12AX7 and 6AS6) it falls on the 30.0 ms sample, whose window is half burst and half
silence. It is a fixed, well-defined sample that both sides compute the same way, so the comparison is valid, but it
reads the waveform's last half-cycle rather than the bias shift alone (12AX7: −2.84 V at 30.0 ms against −1.76 V at
29.5 ms; this paragraph first said −0.24 V, which is not what the reference holds). That is outside #124 (the recovery
time); it was filed as #167 and is fixed there (next section).

## Burst shift metric (#167): the full-window shift at 29.0 ms
The shift criterion (CRIT's `burst_min_rel`, 0.5 %, unchanged; the comparison's key is still `min_rel`) now compares
the **burst shift**: the cycle-mean Vgk minus rest at **29.0 ms**, read off the stored 0.5 ms trajectory
(`analysis.burst_shift`, defined and documented next to `tail_tau`). Its window, [28.5, 29.5) ms, is the last one
wholly inside the 10–30 ms burst with half a window to spare, the mirror image of the tail τ's 31 ms start. It is the
bias shift the burst has built up when it ends, where the recovery starts from, and it is signed (no min or max is
taken). It is shared the same way as the tail τ: `dk/validate.burst_compare` (12AX7, 6AS6 in every mode, WDF, C++
parity, the ADAA research records) and `spice6as6/run_refs.convergence_burst` (TIGHT ngspice). The grid DC tables
(`dk6as6/grid._burst_row`) report it as their "shift" too. No reference JSON changes and no ngspice runs: every input
is in the committed records.

**What it replaces.** `min_vgk − rest_vgk`, the minimum of the full-rate cycle mean over 10.5–119 ms. In all 52
committed references it is the 30.0 ms sample (Koren: 30.001 ms, its own grid). That window, [29.5, 30.5) ms, is half
burst and half silence, so it holds the burst's last half-cycle as well as the bias: 1.6 to 14 times the bias shift,
and in T 0.6 mA (no grid current) the opposite sign. It is kept, informational, as `straddle_min_rel` in every
comparison (`straddle_shift_rel` in the TIGHT records; `analysis.straddle_shift`; the tables' `straddle_shift_v`).

| reference | straddle (30.0 ms), V | shift (29.0 ms), V |
|---|---|---|
| 12AX7 dz | −2.842 | −1.753 |
| 12AX7 Koren | −2.658 | −1.548 |
| 6AS6 P1 0.1 mA | −0.2130 | −0.0607 |
| 6AS6 T 0.45 mA, grid current | −0.8549 | −0.0743 |
| 6AS6 T 0.6 mA, no grid current (exp cap, not compared) | −1.102 | +0.0577 |
| 6AS6 T 0.5 mA, grid current, 8 V burst | −3.447 | −2.036 |

**Why 29.0 ms, and not the other full-window candidates.**
- **29.5 ms** (window [29.0, 30.0)) is wholly inside the burst in the ideal signal. But DK sees Vgk after its
  interpolator, which spreads the burst's end into the neighbouring fraction of a millisecond. This is the same ringing
  that put the tail τ's start at 31 ms rather than 30.5 ms. Over the compared 6AS6 records with a stored trajectory
  (`dk6as6/validate.rescore_files`), the DK shift agrees with ngspice's to ≤ 7.3e-5 relative at 29.0 ms at 48 kHz
  (≤ 7.8e-4 at 44.1 kHz). At 29.5 ms it agrees only to 4.9e-3 at 48 kHz (T 0.45 mA hq, no grid current) and 6.2e-3 at
  44.1 kHz, which is over CRIT's 0.5 %. For example, in grid T 0.35 mA hq (48 kHz), DK − ngspice is 3.3–3.9e-6 V at
  the in-burst samples from 11 to 29 ms, then 2.4e-4 V at 29.5 ms (2.3e-4 V at 10.5 and 30.5 ms, the burst's other
  edges). That is the edge, not the bias.
- **The minimum, or the largest |v|, over every full window inside or outside the burst** depends on the shift's sign
  and shape. In the 6AS6 without grid current the in-burst shift is nearly flat (it varies by 0.3 % over 11–29 ms in P1
  and P2, 2.9 % in T), and its extreme is the 10.5 ms window, the burst's onset, which the interpolator smears in the
  same way. In T 0.6 mA the in-burst shift is positive, and the minimum is the −1 mV coupling-cap tail after it.
- Where the shift builds up during the burst (the 12AX7's bypass cap; grid blocking), the 29.0 ms value is within
  0.17 % (12AX7) to 1.2 % (grid blocking) of the 29.5 ms one: the same bias, without the edge.

**Not changed: the trajectory criterion (#169).** `traj_rel` is still the RMS of the whole trajectory's difference
over |the reference's straddle shift|, bit for bit as before. Its RMS also reads non-full-window samples: the 0.0 ms
sample (half `np.convolve` zero padding) and the straddling 10.0 and 30.0 ms samples. Together those make up a median
64 % of the sum of squares, and up to 99.7 % in the 44.1 kHz #131 bound runs. Rescaling it by the #167 shift without
fixing those samples would fail 12 of those runs (0.53–2.3 %) on the edge samples alone. That change, and its own
before/after, is #169.

**Rerun (rescored from the committed records, no simulation):** `python -m dk.validate --rescore`,
`python -m cpp.validate_cpp --rescore`, `python -m dk6as6.validate --rescore`, and
`python spice6as6/run_refs.py --rescore-convergence DIR case ...` with the TIGHT runs' archived burst traces. The
convergence rescore now checks the trace against the record's straddle `shift_rel` and `traj_rel`, and all five
reproduce bit for bit. `filt="iir"` has no committed record, so it was rerun from the DK burst as in #124 (its tail τ
reproduces #124's to every digit). In every rescored comparison, `straddle_min_rel` equals the committed `min_rel` bit
for bit, and nothing else changed except `min_rel`, the added fields and two C++ `burst_crit` values.
`dk/tests/test_burst_metric.py` checks the definition and that every committed comparison is current.

**No pass / fail / not-compared status changed anywhere.** Most shift errors get smaller. The ones that grow, each
explained below, are 12AX7 eco (and 88.2 kHz hq, by 0.0002 percentage points), 8 of the 336 compared #136 ADAA rows
and 21 of the 144 #154 grid-ADAA rows. Every compared shift is inside CRIT: the validation records (12AX7, WDF, C++,
6AS6) by at least 6×, the ADAA research records by at least 1.3×.

12AX7, against (ii) (dz), shift relative error, straddle → #167:

| record | settings | shift rel, straddle → #167 |
|---|---|---|
| `dk/results.json`, `results_fastmath.json`, `wdf/results.json` (48 kHz) | hq / standard / eco | 0.0308 / 0.0306 / 0.0091 % → 0.00004 / 0.00023 / 0.0251 % |
| `filt="iir"`, rerun from the DK burst (48 kHz) | hq / standard / eco | 0.0306 / 0.0303 / 0.0078 % → 0.00014 / 0.00035 / 0.0249 % |
| `dk/` and `cpp/results_sample_rates.json` | 44.1–192 kHz × 3 | 0.0004–0.0977 % → 0.00004–0.0698 % |
| `dk/results_issue96_shipped.json` (44.1 kHz, Python and C++) | hq / standard / eco | 0.0628–0.0979 % → 0.0075–0.0697 % |
| `cpp/results_internal_rate_proposal.json` | 88.2–192 kHz × 3 | 0.0015–0.1256 % → 0.00009–0.0703 % |

- **Eco goes up (48 kHz: 0.0091 → 0.025 %; 96 and 192 kHz and two internal-rate proposals likewise, all ≤ 0.026 %).**
  Eco's 4× stage has the most method error, and its end-of-burst bias is 0.44 mV
  deeper than ngspice's (−1.75371 against −1.75327 V). The straddle measure diluted that difference in a half-cycle
  1.6× larger and partly cancelled it with the half-cycle's own difference. That is a real bias difference the old
  number hid, and it is still 20× inside CRIT.
- Koren (i), informational: 6.85–7.05 % → 13.2–13.3 %. Koren's end-of-burst bias shift really is 13 % smaller (−1.548
  against −1.753 V). The straddle measure halved the difference.
- C++ / Python: `burst_crit` (the largest difference of the C++ and Python comparisons' min_rel / tau_rel / traj_rel)
  stays ≤ 7.0e-9 (limit 1e-7); two entries changed (1.8e-12 → 2.3e-12 and 8.6e-11 → 1.1e-10). `burst_v` (rest, min, every trajectory sample) and
  `burst_t_s` compare the records themselves, and are unchanged.

6AS6, shift relative error, straddle → #167 (cases compared; statuses unchanged):

| record | cases | shift rel, straddle → #167 |
|---|---|---|
| `results.json` (P1) | 9 | 0.0556–0.0582 % → 0.0016–0.0018 % |
| `results_P2.json` | 8 | 0.0566–0.0594 % → 0.0018–0.0022 % |
| `results_T.json` | 8 (+ 2 not compared*) | 0.0672–0.0700 % → 0.0048–0.0073 % |
| `results_grid.json` | 6 | 0.0559–0.0582 % → 0.0017–0.0018 % |
| `results_grid_T.json`, `results_grid_{rsd2,ehx1}_T.json` | 12 + 12 + 12 | 0.0356–0.0695 % → 0.0004–0.0068 % |
| `results_grid_bounds_T_44100.json` | 30 | 0.108–0.138 % → 0.020–0.078 % |
| `results_grid_bounds_T_burst8V.json` (8 V) | 60 | 0.039–0.133 % → 0.0004–0.065 % |
| `results_4x.json` (informational 4×) | 7 | 0.0567–0.0718 % → 0.0015–0.0072 % |

*T 0.6 mA without grid current: ngspice's exp() cap makes the reference a different law, so the burst is not compared
("inconclusive"), as before. Its shift reads 1.25 % → 731 %: the two laws' in-burst biases differ in sign, which the
straddling half-cycle hid.

TIGHT ngspice convergence (`spice6as6/convergence_dual_*.json`), shift: P1 0.1 / 0.25 / 0.45 / 0.6 mA 1.6e-6 / 1.3e-6
/ 1.2e-6 / 9.4e-7 → 7.6e-7 / 4.4e-7 / 2.9e-7 / 2.3e-7; T 0.45 mA 1.4e-7 → 3.4e-6; P2 0.1 / 0.25 / 0.45 / 0.6 mA
(#125, run after #167) 4.9e-7 / 3.5e-7 / 2.7e-7 / 2.3e-7. All are far inside CRIT's 5e-3, so the references are
converged in the shift as before.

**ADAA research records (#136, #154), re-rendered.** These records store no trajectory. Each of their burst
comparisons was rescored by re-rendering it with the committed renderer source (`dk6as6/adaa_screen.cpp`,
`grid_adaa_screen.cpp`, built as their reproduction steps say), through a new `--rescore` path:
`python -m dk6as6.adaa_validate --lib … --rescore dk6as6/adaa_results.json` and
`python -m dk6as6.grid_adaa_validate --lib … --rescore dk6as6/grid_adaa_results.json`. A row is rewritten only if the
re-render reproduces every other field of the committed row exactly and its straddle shift reproduces the committed
`min_rel`. Otherwise nothing is written. The rows do not record their quadrature node count (`adaa_results.json` holds
the ADAA configurations at 4 nodes and again at 2), so each row is tried at 4, 2 and 8 nodes, and the rescore keeps
the count that reproduces it. All 352 + 144 rows reproduce bit for bit; only their `burst` objects change, and no
status changed.
- `adaa_results.json` (#136): 336 compared rows. Another 16 are T 0.6 mA without grid current: exp-capped, so not
  compared. The worst shift goes from 0.131 % to 0.209 % (ADAA1 + 2×, grid T 0.45 mA). It grows in 8 rows, all
  ADAA1 / ADAA2 + 2× with grid current in T at 48 kHz, the record's lowest oversampling (not analysed further; a
  research configuration, inside CRIT). ADAA1 + 2×'s 26 burst failures are trajectory failures (≥ 0.52 %) before and after; their shift
  is ≤ 0.088 %.
- `grid_adaa_results.json` (#154), 144 rows: 0.053–0.163 % → 0.0003–0.376 %. It grows in 21 rows, all at 4× and
  44.1 kHz (P1 and T). The largest is at 4× (OS only, ADAA1 and ADAA2), 44.1 kHz, T 0.35 mA: 0.147 % → 0.376 %. That is still inside 0.5 %, and it is mostly #171's 44.1 kHz
  cycle-mean leak: the same record reads 0.043 % at 28.5 ms. The #154 table in `dk6as6/RESULTS.md` is updated.

**Known limit: the 44.1 kHz cycle-mean leak (#171).** `cycle_mean` averages over `round(fs / 1 kHz)` samples, which
is not one period at the 44.1 kHz family's internal rates (176.4 / 352.8 / 705.6 kHz). Part of the burst's
fundamental leaks into those DK trajectories, alternating in sign from one 0.5 ms sample to the next. The references
(1 MHz) and the 48 kHz family are exact. That is part of why the 44.1 kHz shift errors above are larger than the
48 kHz ones. It cannot be fixed from the stored trajectories, so it is filed as #171. **Fixed by #171** (next section):
the 44.1 kHz-family records were re-rendered with an exact one-period mean; the 0.376 % above is now 0.012 %.

**Records rescored in review round 1 (PR #172).**
- `cpp/results_6as6.json` and `cpp/results_6as6_shipped.json` (the C++ 6AS6 parity runs, k140 and the shipped FIR)
  store `burst_crit`, the largest difference of the C++ and Python comparisons' min_rel / tau_rel / traj_rel, but no
  C++ trajectory. `python -m cpp.validate_cpp_6as6 --rescore [--fir shipped]` re-runs the C++ bursts (no ngspice) and
  rewrites `burst_crit` only if every other deviation, flag and status of every row reproduces exactly. All 88 rows
  reproduce.
  - k140: no row changes (worst 5.2e-7, set by the recovery and trajectory, not the shift).
  - Shipped: 7 of 44 rows change, all T: grid T 0.45 mA hq 1.76e-6 → 3.46e-6 and standard 1.82e-6 → 2.95e-6; grid T
    0.5 mA 1.83 / 1.92e-6 → 0.82 / 1.12e-6; grid T 0.6 mA 1.29 / 1.36e-6 → 0.48 / 0.60e-6; T 0.6 mA (no grid) hq
    1.85e-6 → 2.12e-6. The worst is unchanged, at 3.85e-5. That record is judged on CRIT alone (its limits are for
    information), so no status depends on it.
  - #163's records, merged in during review round 3 (`results_6as6_fast.json`, `results_6as6_stereo.json`,
    `results_6as6_stereo_fast.json`; `--rescore --math fast`, `--stereo`, `--stereo --math fast`): every row
    reproduces on the merged core and none changes (worst 5.2e-7, set by the recovery and trajectory). k140 and shipped
    were rescored again on the merged core and reproduce too. All five rescores were run once more after #161 (the live
    Bias / Mode core) was merged, and every row still reproduces with nothing changed.
- `dk6as6/fit_comparison.json` (#51 vs #55, informational) stores no trajectory. A k140 run moves more than its burst
  block. The cause is #134: the record predates it, and a rerun with `dk6as6/validate.FIR = "shipped"` reproduces every
  one of its numbers. Its burst traj_rel and straddle shift reproduce bit for bit, too. So
  `python -m dk6as6.compare_fits --rescore` reruns it with the shipped FIR, checks that, and replaces only the two burst
  comparisons, which were still in the pre-#124 format:
  - shift 0.0556 % → 0.0016 % (r51) and 0.0557 % → 0.0016 % (dual);
  - the tail τ, untested before (the padded crossing), now 6.9e-5 (r51) and 2.7e-6 (dual).
  #170 then regenerated it with k140 (the stage default), which it now records; the figures above are the
  shipped-FIR record's. The new record and the cause, bounded to the commit, are in `dk6as6/RESULTS.md`, "#51 vs #55
  valve fit".

**12AX7 TIGHT convergence (rescored after Michael authorised the reruns, PR #172).** The burst column of the
`spice/RESULTS.md` v3 convergence check had no record or trace. Its three TIGHT variants were rerun as burst-only
ngspice runs (`python spice/run_refs.py --convergence-burst` → `spice/convergence_dz_burst.json`; the method,
commands and toolchain check are in `spice/RESULTS.md`, v3). They reproduce the November straddle and trajectory figures to every digit shown. Shift
3e-7 / 1e-7 / 3e-7 (straddle) → 3.0e-7 / 3.6e-8 / 2.5e-7 (29.0 ms); τ 0 / 0 / 0 (padded) → 7.9e-9 / 2.3e-9 / 4.5e-9
(tail). The same section's old-to-new reference change (burst shift 8e-6) is rescored from git history: 9.2e-6.

## Exact one-period cycle mean (#171)
`analysis.cycle_mean` averaged `n = round(fs / 1 kHz)` samples. At the 44.1 kHz family's internal rates (P = fs / 1 kHz
= 176.4 / 352.8 / 705.6 / 1411.2 …) that is not one period, so part of the burst's fundamental leaked into every DK
trajectory sample there (up to 2.3e-3 of its amplitude at P = 176.4), alternating in sign with the sample's phase
("Known limit" above). Now:
- **Integer P** (every ngspice reference at 1 MHz, the 48 kHz family's internal rates): the same `n`-sample boxcar, bit
  for bit (`test_cycle_mean_at_an_integer_period_is_the_boxcar_bit_for_bit`). No reference or 48 kHz-family record
  changes.
- **Non-integer P**: the mean over exactly one period, `analysis.cycle_mean_at`: the integral of the samples' linear
  interpolant over [u − ½ − P/2, u − ½ + P/2), the record held for half a sample at each end and zero beyond, over P.
  It has the boxcar's centring (half a sample early) and holds the same share of the record at the trace's ends: at
  0.0 ms exactly half a period, at 0.5 ms exactly the first period, as the references' do
  (`test_cycle_mean_edge_windows_match_the_references`). A tone at harmonic h of 1 kHz leaves < h² / P³ of its
  amplitude, at and between samples (measured ≤ 0.64 h² / P³: 1.2e-7 of the fundamental at 176.4, 1.1e-8 at 352.8,
  1.8e-9 at 705.6; the rounded boxcar leaks > 4e-4: `test_cycle_mean_removes_a_tone_at_a_non_integer_period`).
  `spice/run_refs.burst_metrics` reads a non-integer-P trajectory with it at each 0.5 ms grid time itself, rather
  than interpolating between two sample windows (at integer P it interpolates `cycle_mean` as before).

A first version weighted the end samples of a window centred on the sample (the issue's suggestion, and a linear
interpolant centred on the sample). Its shift was as good, but its 0.0 ms window held 0.5 + 0.5 / P of the record
against the references' 0.5, and its 0.5 ms window reached one sample before the trace. With a −8 V rest that put
up to 0.47 % into `traj_rel` (a1x4, 44.1 kHz, T 0.1 mA; CRIT 0.5 %), all from those two edge samples (#169). It was
replaced before any record was written.

**Rerun** (`python rerun_cycle_mean.py 12ax7 | 6as6 | grid-adaa`, no ngspice, `nice -n 19`, 3 workers). Every
committed DK burst comparison at a non-integer period was re-rendered: 12AX7 Python and C++ at 44.1 / 88.2 /
176.4 kHz (the #95 sample-rate rows at 44.1 kHz with the 127-tap first FIR they were made with, the #96 shipped
rows with the 215-tap one), the 6AS6 #131 grid-bound runs at 44.1 kHz (4 V and 8 V), and the #154 grid-ADAA rows at
44.1 kHz (`grid_adaa_screen.cpp` built as that section says). Before anything was written, every re-render was
measured with the pre-#171 `burst_metrics` (`rerun_cycle_mean.burst_metrics_pre171`) and reproduced its committed
burst record and Newton statistics bit for bit (the grid-ADAA rows, which store no record: the whole row). Then
the exact-mean record replaced it, with the comparisons, pass flags, C++ / Python parity deviations and failure
lists derived from it; nothing else changed (checked leaf by leaf against the committed files, and no 48 / 96 /
192 kHz entry moved). 162 runs: 30 12AX7 (each against dz and Koren) with their 12 C++ / Python parity entries, 60
6AS6, 72 grid-ADAA.

Shift / trajectory / tail-τ relative error against the same-model reference, before → after (range over the
record's affected comparisons; "interior" is the trajectory RMS without the 0.0 / 10.0 / 30.0 ms edge samples, #169,
same scale as `traj_rel`):

| record (rate) | n | shift | trajectory | trajectory, interior | tail τ |
|---|---|---|---|---|---|
| 12AX7 `dk/`, `cpp/results_sample_rates.json` (44.1) | 3 + 3 | 0.0073–0.0698 % → 0.0003–0.0295 % | 0.0063–0.0168 % → 0.0041–0.0092 % | 0.0032–0.0156 % → 0.0024–0.0090 % | 0.0003–0.0129 % → 0.0005–0.0129 % |
| same (88.2) | 3 + 3 | 0.0009–0.0078 % → 0.0003–0.0077 % | 0.0023–0.0057 % → 0.0010–0.0026 % | 0.0014–0.0027 % → 0.0006–0.0026 % | 0.0004–0.0044 % → 0.0001–0.0028 % |
| same (176.4) | 3 + 3 | 0.0022–0.0061 % → 0.0002–0.0020 % | 0.0013–0.0032 % → 0.0005–0.0008 % | 0.0013–0.0025 % → 0.0004–0.0008 % | 0.0004–0.0007 % → 0.0001–0.0007 % |
| 12AX7 `dk/results_issue96_shipped.json` (44.1, Python and C++) | 6 | 0.0075–0.0697 % → 0.0004–0.0294 % | 0.0063–0.0168 % → 0.0041–0.0092 % | 0.0032–0.0155 % → 0.0024–0.0090 % | 0.0002–0.0129 % → 0.0006–0.0128 % |
| 12AX7 `cpp/results_internal_rate_proposal.json` (88.2) | 3 | 0.0067–0.0703 % → 0.0001–0.0301 % | 0.0038–0.0178 % → 0.0010–0.0092 % | 0.0018–0.0156 % → 0.0006–0.0092 % | 0.0004–0.0131 % → 0.0003–0.0131 % |
| same (176.4) | 3 | 0.0007–0.0080 % → 0.0001–0.0075 % | 0.0035–0.0056 % → 0.0004–0.0027 % | 0.0011–0.0028 % → 0.0004–0.0027 % | 0.0003–0.0045 % → 0.0003–0.0028 % |
| 6AS6 `results_grid_bounds_T_44100.json` (4 V) | 30 | 0.0202–0.0775 % → 0.0019–0.0126 % | 0.0113–0.2366 % → 0.0072–0.0092 % | 0.0050–0.0479 % → 0.0040–0.0053 % | 0.0000–0.0059 % → 0.0000–0.0059 % |
| 6AS6 `results_grid_bounds_T_burst8V.json` (44.1, 8 V) | 30 | 0.0168–0.0650 % → 0.0010–0.0055 % | 0.0088–0.1090 % → 0.0049–0.0087 % | 0.0055–0.0228 % → 0.0029–0.0050 % | 0.0000–0.4375 % → 0.0000–0.4376 % |
| 6AS6 `grid_adaa_results.json` (44.1; no trajectory stored) | 72 | 0.0164–0.3759 % → 0.0003–0.0773 % | 0.0112–0.2366 % → 0.0072–0.0102 % | — | 0.0000–0.0181 % → 0.0000–0.0181 % |

**No pass / fail / not-compared status changed** (no burst pass flag, 6AS6 status, C++ / Python parity failure or
failure list). Every shift and trajectory error now sits at its 48 kHz counterpart's level:
- **The largest #167 shift error**, grid-ADAA `os4` / `a1x4` / `a2x4`, T 0.35 mA, 44.1 kHz, 0.376 %, is now 0.012 % /
  0.012 % / 0.012 %; the grid-ADAA maximum is 0.077 % (ADAA2 + 4×), against CRIT's 0.5 %. The 6AS6 bound runs at
  44.1 kHz read 0.0019–0.0126 % (48 kHz, the same shapes over 0.1–0.6 mA: 0.0004–0.0068 %, #167).
- **12AX7**: hq / standard / eco at 44.1 kHz 0.0003 / 0.0005 / 0.0295 % (48 kHz 0.00004 / 0.0002 / 0.0251 %). Koren
  (informational) 13.25–13.34 % → 13.26–13.29 %.
- **Trajectory**: every 44.1 kHz-family `traj_rel` falls; the largest, 0.237 % (6AS6 T 0.1 mA, 44.1 kHz standard, and
  grid-ADAA at 8×), was the leak in the 0.0 ms edge sample (352.8 kHz: the odd 353-sample window held 0.5 + 0.5 / P of
  the record). It is now ≤ 0.010 % everywhere. This is #169's edge-sample question; the criterion is unchanged.

What grows, all inside the 48 kHz family's own values and far inside CRIT:
- **12AX7 eco shift at 88.2 kHz (0.0009 → 0.0077 %) and the 176.4 kHz internal-rate eco (0.0007 → 0.0075 %)**, both at
  352.8 kHz internal: eco's real end-of-burst bias difference (#167: 48 kHz eco reads 0.025 %; 96 kHz eco, 384 kHz
  internal, 0.0065 %), which the leak had partly cancelled.
- **Tail τ**: 12AX7 standard at 44.1 kHz 0.0002 → 0.0014 % (48 kHz standard 0.0012 %); the 6AS6 and grid-ADAA ones
  move by ≤ 0.0006 percentage points either way (the largest τ error, RSD-2 T 0.35 mA 8 V, 0.4375 → 0.4376 %,
  against 1 %).
- **C++ / Python parity**: `burst_crit` ≤ 7.0e-9 as before (every change ≤ 6e-13); `burst_v` unchanged to 3 digits
  (≤ 5.0e-9 V).

Tables updated from the records: the host-rate table above (whose shift column still showed the pre-#167 straddle
shift; now #167's at every rate), `cpp/README.md`'s host-rate table, and `dk6as6/RESULTS.md`'s 44.1 kHz 4 V and 8 V
bound tables and #154 grid-ADAA table.

## Small-signal error budget (#38): the 1.9× headroom is the trapezoidal warping
`python -m dk.budget [--e2e]` prints the tables below; `dk/tests/test_smallsignal_budget.py` pins them. The deviation
from (ii) that `validate.small_signal` measures splits exactly into four sources (signed dB; the rows add up to the
total to 1e-14 dB). FIR resampler, the default:

| source | hq @ 20 kHz | standard @ 20 kHz | eco @ 20 kHz | eco @ 10.96 kHz | worst hq / standard / eco |
|---|---|---|---|---|---|
| reference: ngspice `.ac` vs exact analog solve (7-decimal rounding) | +3.3e-8 | +3.3e-8 | +3.3e-8 | −2.1e-8 | 5.9e-8 (all) |
| operating point: DK vs ngspice | +2.4e-9 | +2.4e-9 | +2.4e-9 | +4.2e-9 | 6.5e-9 (all) |
| **warping**: discretised stage vs exact analog, same op point | **−0.01287** | **−0.05184** | **−0.05371** | **+0.05339** | 0.01287 / 0.05184 / 0.05371 |
| resampler passband (FIR ripple) | −4.4e-4 | −1.2e-4 | −9.3e-5 | +1.3e-4 | 1.1e-3 / 8.1e-4 / 6.4e-4 (17.4 kHz) |
| total = chain − reference | −0.01331 | −0.05196 | −0.05380 | +0.05352 | 0.01331 / 0.05196 / 0.05380 |

With `filt="iir"` the resampler's magnitude is flat (3e-9 dB) and the totals are the warping alone (0.01287 / 0.05184 /
0.05371 dB). So 99.8 % of standard's 0.0520 dB is the stage's own discretisation; nothing else is above 0.0011 dB.

**Why the warping is 0.052 dB at 8×.** Every capacitor is trapezoidal with the same step T, so the linearised DK stage
is exactly the bilinear transform of the analog circuit: H_d(f) = H_a(f_w) with f_w = (fs/π)·tan(πf/fs)
(`test_stage_is_the_bilinear_warped_analog_response`: equal to 4e-9 dB, 1e-8°). The stage rolls off inside the audio
band: the Miller capacitance (CGP × (1 + gain), gain 36.2 dB) against the 68k grid stopper puts its −3 dB point at
14.3 kHz, so at 20 kHz it is already 4.70 dB below 1 kHz and falling at 4.0 dB/octave. At 384 kHz the bilinear map
evaluates 20 kHz at analog 20.180 kHz (+0.90 %, ≈ (πf/fs)²/3), and the response there is 0.05184 dB lower: the
measured stage error to all printed digits. That shift scales as 1/fs², and so does the error:

| internal rate | 96 kHz (2×) | 192 kHz (4×) | 384 kHz (8×) | 768 kHz (16×) | 1.536 MHz (32×) | 3.072 MHz (64×) | 6.144 MHz (128×) |
|---|---|---|---|---|---|---|---|
| stage alone at 20 kHz (= worst) | −0.9626 dB | −0.2133 | −0.05184 | −0.01287 | −0.003212 | −0.000803 | −0.000201 |
| ratio to previous | | 4.51 | 4.12 | 4.03 | 4.01 | 4.002 | 4.001 |

The 1/fs² (Richardson) extrapolation from 64× and 128× leaves 6.5e-8 dB at fs → ∞, i.e. the reference's rounding.

**The other suspects in #38, measured.** DK core without resamplers: 0.05184 dB, the chain 0.05196. FIR vs IIR: above.
ngspice AC vs transient: the AC reference is ngspice's linear solve at the operating point and agrees with an
independent s-domain solve (`circuit.analog_response`) to 7e-8 dB over 1 Hz–100 kHz (`spice/RESULTS.md` v3.1; the
transient tolerances of #5 do not enter it). Measurement method, two real errors, both fixed in #38, and two that
only `test_e2e_response` sees:
- the reference's 50/decade grid had no point at either band edge, so the worst case was read at 19.95 kHz; the
  reference now includes 20 Hz and 20 kHz exactly, which moves the reported worst *up* by 0.0004 dB;
- `validate.small_signal` squared `chain_response`, which is already up → down, so the FIR passband was counted twice
  (an extra −1.2e-4 dB at 20 kHz at standard, −4.4e-4 dB at hq; 0 with the IIR);
- the 1 mV multitone through `process()` differs from the linearised chain by 7.5e-4 dB (second-order
  intermodulation landing on tone bins, proportional to level: 7.5e-5 dB at 0.1 mV). `test_e2e_gain_matches_linearised_chain`
  now checks process() against the same matrices to 0.002 dB;
- log-f interpolation of the reference at the multitone's frequencies: 7.9e-4 dB.

| worst small-signal deviation, 20 Hz–20 kHz (FIR) | hq | standard | eco |
|---|---|---|---|
| before #38 (grid without the band edges, resampler counted twice) | 0.01358 dB at 19.95 kHz | 0.05166 dB at 19.95 kHz (1.94×) | 0.05365 dB at 10.96 kHz |
| after (`results.json`) | 0.01331 dB at 20 kHz | 0.05196 dB at 20 kHz (1.92×) | 0.05380 dB at 20 kHz |

**Decision: documented as inherent, not changed.** The headroom is not a defect. It is the exact, predicted error of
the trapezoidal rule at 384 kHz for this circuit, deterministic (no noise, no drift), and only the internal rate or the
circuit can move it. To check after a change of `circuit.VALUES` (e.g. the real Culture Vulture values), rerun
`python -m dk.budget`; the warping row is ≈ (slope at 20 kHz in dB/octave) × log2(1 + (πf/fs)²/3).
The cheap fix exists and was measured: pre-warping the small capacitances at 8× as eco does at 4× (minimax optimum
17.31 kHz). It brings standard to 0.0130 dB (7.7× headroom), but it is not free: the worst harmonic error grows from
0.00076 to 0.00409 dB (H5, 2 V), 1 kHz moves by +0.0007 dB and 20 Hz by +0.0003 dB, and the default setting's
output changes. That reverses the 4 Nov decision above (8×, no warping correction) and would make the #43 demo
renders stale, so it is left to Michael. Its aliasing was not measured. Where more small-signal accuracy is wanted
today, hq gives 0.0133 dB (7.5×).

## Resampler change (#14): before / after, against (ii)
`python -m dk.validate` before (main at 7c182b4, 511-tap Kaiser, whole-buffer, delay trimmed) and after, at 8×.
IIR is `run(filt="iir")` in the same harness. Aliasing: 10 kHz at 8 V with the metric of that time (symmetric Hann,
the guard that #6 replaced); 16× and 4× measured the same way for reference.

| metric | Kaiser 511 (before) | half-band FIR (default) | half-band IIR |
|---|---|---|---|
| small signal, worst 20 Hz–20 kHz (chain) | 0.0503 dB | 0.0517 dB | 0.0515 dB |
| H2–H5 worst tested dev (old reference and floor) | 0.1375 dB (H5, 0.5 V) | 0.1370 dB | 0.1368 dB |
| largest change in any tested H2–H5 dev vs before | — | 0.0010 dB | 0.0010 dB |
| burst shift / τ / trajectory | 0.032 % / 0.041 % / 0.0036 % | 0.030 % / 0.041 % / 0.0034 % | 0.030 % / 0.082 % / 0.0047 % |
| operating point | 2×10⁻⁹ | unchanged | unchanged |
| aliasing 10 kHz / 8 V, 8× | −59.7 dBc | −59.72 dBc | −59.73 dBc |
| aliasing 10 kHz / 8 V, 16× / 4× | — | −74.87 / −44.20 dBc | −74.75 / −44.21 dBc |
| latency, 8× | ~1.33 ms (hidden by trim) | 72 samples, 1.500 ms (exact) | 5 samples, 0.104 ms (nominal) |
| multiplies per base sample, up / down, 8× | 511 / 511 | 143 / 143 | 20 / 20 |
| streams in blocks | no (clicks) | yes, = whole buffer to < 1e-9 | yes |

Latency and MACs at the other factors (FIR / IIR): 2× 63 / 3 samples, 65 / 6 MACs; 4× 69 / 4, 91 / 12;
16× 73 / 5, 247 / 36 (each way). The IIR burst τ error (0.08 %) is far below the ~5 % in `ALIASING.md`: that
experiment did not compensate the IIR delay; here the burst time axis is shifted by the interpolator's delay.

## Against (i), Koren 12AX7 — informational (valve-model differences)
- Operating point: Va 0.8 %, Vk 1.7 %, Ia 1.7 %, Vgk 4.3 % different (DZ RSD-1 is a different, measured valve).
- Small signal: DZ stage is ~0.8 dB hotter mid-band (36.19 vs 35.39 dB at 1 kHz).
- Harmonics: H2 4.0 dB lower at 0.05 V and 3.7 dB lower at 0.5 V; H3 up to 6.2 dB higher at 2 V.
  THD 0.169/1.776/16.70/60.69 % vs Koren 0.269/2.725/13.73/57.75 %.
- Burst: shift 13.3 % larger (−1.753 vs −1.548 V at 29.0 ms, #167; 6.9 % as the pre-#167 straddle shift), τ 4.2 % shorter
  (12.76 vs 13.32 ms), trajectory RMS 3.2 % of the straddle shift.
So most of any difference from the Koren reference is the valve model, which is why (ii) exists.

## Newton–Raphson iterations per sample (384 kHz, 8×)
Count includes the final converged check (tol **1e-6 V** on step and residual, was 1e-9 V). Each sample starts
from the linear extrapolation 2·v[n−1] − v[n−2] of the last two solutions (#15); pnjlim, the line search and
the 50-iteration cap are unchanged. No sample failed to converge, in any setting. Eco and hq mean / max in their own columns. Since #14 the sine runs
are 0.5 s + latency (no 20 ms guard) and start from a causal interpolator, hence the slightly different counts.

| run | mean | max | histogram | eco (4×) | hq (16×) | before #15 (tol 1e-9, v[n−1] start) |
|---|---|---|---|---|---|---|
| 0.05 V sine | 2.00 | 2 | 1: 580, 2: 191 996 | 2.00 / 2 | 2.00 / 2 | 2.97 / 3 (2: 6 761, 3: 192 919) |
| 0.5 V | 2.00 | 2 | 1: 47, 2: 192 529 | 2.00 / 3 | 2.00 / 2 | 3.00 / 3 (2: 520, 3: 199 160) |
| 2 V | 2.29 | 3 | 1: 35, 2: 137 074, 3: 55 467 | 2.95 / 3 | 2.02 / 3 | 3.81 / 4 (2: 17, 3: 38 369, 4: 161 294) |
| 8 V | 2.45 | 4 | 1: 32, 2: 109 466, 3: 79 102, 4: 3 976 | 2.55 / 5 | 2.18 / 3 | 3.06 / 6 (2: 81 925, 3: 37 053, 4: 68 246, 5: 12 453, 6: 3) |
| 4 V burst | 1.32 | 4 | 1: 35 349, 2: 7 779, 3: 3 527, 4: 1 | 1.58 / 4 | 1.20 / 3 | 2.41 / 5 (1: 3 593, 2: 24 430, 3: 13 636, 4: 4 242, 5: 179) |

Every accuracy metric above is unchanged by #15 to better than 1e-12 relative (operating point, response,
H2–H5, burst). The line search now evaluates the Jacobian once per accepted step rather than on every halving
(audit finding 8); that change alone is bit-identical.

## CPU (informational)
Pure Python 3.13.5 (NumPy/SciPy), one core of the lab box (Intel Xeon, shared VM), `time.perf_counter` around `Stage.process`
on 0.5 s sines at 48 kHz in/out, half-band FIR resampling included; all three settings measured in the same `python -m dk.validate` run.

| drive | standard (8×) | eco (4×) | hq (16×) | 8× before #14 (Kaiser 511) | 8× before #15 |
|---|---|---|---|---|---|
| 0.05 V | 6.41 s/s | 3.13 s/s | 12.87 s/s | 6.42 | 7.69 |
| 0.5 V | 6.39 | 3.20 | 12.66 | 6.45 | 7.65 |
| 2 V | 6.39 | 3.61 | 12.16 | 6.74 | 8.34 |
| 8 V | 6.58 | 3.36 | 12.45 | 6.83 | 7.39 |

#14 changes nothing measurable here: the per-sample Python loop dominates and the run-to-run spread is a few %.
The resampler saving is in multiplies (511 → 143 per sample each way for FIR, 20 for IIR), which matters in C++.

#15 cut the Python time by 8–19 %. Iterations fell 20–45 %, but here the per-sample NumPy matrix work dominates;
the solver share is far larger in C/C++ (~85–90 % in the C port timing), where the saving should be re-measured.
So in Python each doubling of the rate costs ~2× (eco ≈3.4, standard ≈6.5, hq ≈12.5 s of CPU per second of
audio). This is interpreter overhead and says nothing about the C++ core, where the cost of each setting should be
re-measured.

### Compiled per-sample loop
The Python loops of `dk/stage.py` and `dk6as6/stage.py` stay the definition of the stages; `dk/kernel.c` is a
transcription of them, which `dk/kernel.py` builds, checks and runs in their place. The numbers above are the Python
loop's (`DK_KERNEL=off`).

One 0.3 s tone of `aliasing.measure` (8 V, standard, 48 kHz), Apple M1, one core, medians of 7 (kernel) and 3 (Python),
the two results equal bit for bit:

| stage | Python loop | compiled loop | ratio |
|---|---|---|---|
| 12AX7, 10037 Hz | 2.515 s | 0.072 s | 35× |
| 6AS6 with grid current, 19037 Hz | 5.716 s | 0.156 s | 37× |
| 6AS6 without grid current, 19037 Hz | 5.087 s | 0.154 s | 33× |

End to end on the same (shared) machine, single runs, 4 workers for the modules, one process for pytest:

| run | Python loop | compiled loop |
|---|---|---|
| `python -m dk.aliasing_guard` | 21.8 s | 2.5 s |
| `python -m dk6as6.aliasing_guard` (48 kHz) | 269.3 s | 8.7 s |
| `dk6as6/tests/test_dk6as6_envelope.py` | 328.1 s | 14.1 s |
| `dk6as6/tests/test_dk6as6_aliasing.py` | 176.3 s | 7.8 s |
| `dk6as6/tests/test_dk6as6_validation.py` | 159.2 s | 7.5 s |
| `dk6as6/tests/test_dk6as6_stage.py` | 134.8 s | 8.6 s |
| `dk6as6/tests/test_lpf.py` | 101.5 s | 14.1 s |
| `dk/tests/test_dk_stage.py` | 52.1 s | 3.4 s |

Loading takes 9 ms per process from the cache (0.4 s to compile once), the matrix-product checks and each kind of
stage's Python-against-kernel run 4–6 ms per kind. What stays in Python: `triode_math="fast"`, the ADAA stages
(`dk6as6/adaa.py`, `grid_adaa.py`), the DC solves and the WDF stage.

Why the matrix products call numpy's BLAS: a plain left-to-right sum does not reproduce `@`. On the M1 it gave
Accelerate's bits for only 3–37 % of random vectors on the products with 6 or 7 columns (A, D and G).

## Triode evaluation cost (#16)
`dk/triode.currents()` now shares one exp(−|z|) between each softplus and its sigmoid (`softplus_sigmoid`), and
forms the derivative powers as sk^(γ−1) = sk^γ / sk and sg^(ξ−1) = sg^ξ / sg. libm calls executed per evaluation:

| | exp | log1p | pow | total | the issue's count |
|---|---|---|---|---|---|
| `currents()` before | 4 | 2 | 4 | 10 | 8 (2 softplus + 2 sigmoid + 4 pow) |
| `currents()` after | 2 | 2 | 2 | 6 | 4 (2 softplus/sigmoid pairs + 2 pow) |
| `currents_only()` | 2 | 2 | 2 | 6 | unchanged: it had no sigmoid and no derivative powers |

The C port's disassembly has the same counts (each `log1p` is on one of two branches, so one runs per pair).

**Accuracy** (`dk/tests/test_triode.py`, against a verbatim copy of the pre-#16 formulas on 511 × 453 points,
Vgk −20…+5 V plus the cutoff tail down to −300 V, Vak 0…450 V plus 1000 V): softplus, sigmoid, `currents_only()`,
Ig and Ia are bit-identical. The Jacobian is within 4 ulps (worst 3 ulps on dIg/dVgk, 4 on dIa/dVgk and dIa/dVak;
the test allows 8). Entries below 1e-300 agree to 1e-300 absolute: where exp(−|z|) underflows, softplus is 0 and the
new code returns a zero derivative where the old one had 0^(γ−1) = 0. Everything downstream is unchanged:
`python -m pytest -q` → 238 passed, 1 skipped (the Koren model is not fetched in this worktree), including every
criterion against the ngspice references, and `python -m dk.aliasing_guard` passes with 0.00 dB deltas.

**Speed** (`python -m dk.bench_triode` → `bench_triode.json`): 930 operating points (Vgk −4…+1 V × 30, Vak
50–350 V × 31), before and after timed in interleaved blocks, median of 41 blocks. The C part is `dk/bench_triode.c`,
a port of both forms as noinline functions, built with gcc 14.2.0 at
`-O2 -fno-builtin-exp -fno-builtin-log1p -fno-builtin-pow` so that every call stays a real libm call. The figures
are from the committed JSON run. The ranges are over all runs of 6 Nov 2026 on the lab VM: 5 for Python, 6 for C
(including a first hand-built run). The VM was not idle (load average 2–3.5 from other work).

| eval | before | after | speedup (committed run) | speedup range (all runs) |
|---|---|---|---|---|
| C double, ns/call | 97.0 | 58.4 | 1.66× | 1.57–1.66× |
| C float, ns/call | 64.1 | 39.6 | 1.62× | 1.62× |
| Python `currents()`, ns/call | 625.8 | 578.5 | 1.08× | 1.04–1.10× |
| Python `currents_only()`, ns/call | — | — | 1.01× (unchanged code) | 0.98–1.01× |

The C figures show what #16 saves on the evaluation itself: 1.57–1.66× in double and 1.62× in float, at the low
end of the issue's 1.6–1.8× estimate.
In Python, interpreter overhead (dict lookups, tuple building, calls) dominates and the saving is about 8 %.
Python's timings are noise for the stage as a whole; re-measure the C++ core (#20).

## Fast exp / log / pow (#18)
`dk/fastmath.py` (Python reference) and `dk/fastmath.h` (C twin, same ops / tables, no FMA) replace libm
`exp` / `log1p` / `pow` in `currents_fast()` / `currents_only_fast()`. Algorithm: table reduction (N=128) +
minimax polynomials fitted by `dk/fastmath_fit.py`; `pow(s,g) = exp(g·log s)`. Stage switch:
`Stage(triode_math="libm"|"fast")` (default remains `"libm"` — in Python the fast path is slower than a C
libm call; it exists to run the C arithmetic against the criteria). Domain of every argument the stage hits
is recorded in `dk/fastmath_domain.json` (`python -m dk.fastmath_domain`).

**Error bounds** (`dk/tests/test_fastmath.py` asserts `fastmath.BOUND`; corrected in #60 after an independent
review of #59). Kernels: relative error against glibc libm. Currents: componentwise against the term magnitudes
(below). Measured worst on the test grids (6 Nov 2026, this box), then ~2.5–3.5× margin. These are measured
bounds, not proofs:

| fn | grid | measured worst | BOUND | before #60 |
|---|---|---|---|---|
| exp | `[EXP_LO, EXP_HI]`, dense at the `EXP_LO` edge | 3.87×10⁻¹³ | 1×10⁻¹² | 1×10⁻¹² |
| log1p | `(0, 1]` | 9.21×10⁻¹⁴ | 3×10⁻¹³ | 3×10⁻¹³ |
| log | positive normals: logspace 10⁻³⁰⁷…10³⁰⁸, every reduction bin, 1 ∓ 2⁻ᵏ, 1 ∓ 10⁻¹⁶…10⁻² | 9.21×10⁻¹⁴ | 3×10⁻¹³ | 5×10⁻¹² (false near 1⁻) |
| pow(s, 1.26) | stage domain (and a bit beyond), s → 1 | 3.97×10⁻¹³ | 1×10⁻¹² | 1×10⁻¹² |
| pow(s, 1.314) | stage domain (and a bit beyond) | 4.21×10⁻¹³ | 1×10⁻¹² | 1×10⁻¹² |
| currents_fast vs currents (Ig, Ia, J) | Vgk −16…+2 V × Vak 0…450 V (121 × 121) + 108 points on and next to Ia = 0 | 8.78×10⁻¹³ | 3×10⁻¹² | 1×10⁻⁹ (per element, grid-dependent) |

- *log near 1 (#60, M1).* Before #60 the reduction bin [1 − 2⁻⁸, 1) had centre 0.998046875. As x → 1⁻,
  log x = ln c + P(r) cancelled, and the relative error had no bound: 1.1×10⁻¹⁰ at 1 − 2⁻²⁰ and 0.95 at
  `nextafter(1, 0)`, against the published 5×10⁻¹². The old grid's 1.56×10⁻¹² was this cancellation at
  x = 0.99975. That bin now has centre 1, as the bin [1, 1 + 2⁻⁷) above it already did. Near 1, log x = P(x − 1)
  with x − 1 exact, so the bound is relative from both sides; it is exact (equal to libm) at 1 − 2⁻ᵏ for k ≥ 17.
- *Polynomial refit.* The log polynomial's r range widens from [−0.003861, 0.0078125] to [−2⁻⁸, 0.0078125]. It was
  refitted with `dk/fastmath_fit.py`: poly_err goes from 9.03×10⁻¹⁴ to 9.21×10⁻¹⁴. This is the only change to the
  arithmetic. The other bins next to 1 cancel by at most about 2×.
- *Stage impact.* pow only ever saw log's absolute error, so it and the stage were never affected.
- *Currents metric (#60, M2).* Ia = Ik − Ig and dIa/dVgk = dIk − dIg cross zero inside the stage's domain. A
  per-element |Δ|/|·| has no bound there: about 3×10³ on the Ia = 0 curve, and 1.5×10⁻⁸ on a dense grid next to it
  with the pre-#60 code. Each output is now divided by the sum of the magnitudes of the terms it is formed from
  (`currents_err`): Ia by Ik + Ig, dIa/dVgk by |dIk| + |dIg|. That denominator is ≥ Ig0 > 0.
- *Currents box.* It covers the recorded (Vgk, Vak), which `dk/fastmath_domain.py` now records as well: Vgk
  −13.87…+0.20 V and Vak 12.75…296.8 V over hq/standard/eco. The test also checks every grid against the recorded
  domain. 2×10⁵ random points in the box give 9.22×10⁻¹³.

**C.** With `-O2 -ffp-contract=off`, C matches Python bit for bit, in `test_c_matches_python_kernels` and
`test_c_matches_python_currents`. Those tests cover:
- every bound grid above, including the `EXP_LO` edge, where C adds to the exponent bits and Python calls `ldexp`;
- every log bin, and x → 1;
- `cur_fast` on the whole currents grid.

A separate 6.9×10⁵-point spot check also agreed bit for bit.

With FMA contraction (`-O2 -march=x86-64-v3`, the 1.39× build below), some bits differ:
- 848 of the 14749 currents points;
- 1 of the pow(s, 1.314) grid points;
- 12 / 10 of 10⁶ random log / log1p inputs.

`test_c_fma_kernels_within_bound` and `test_c_currents_within_bound` hold that build to the same BOUND against
libm. The measured worst is the same as in the table. `test_c_fma_build_is_contracted` checks that the build really
differs. The bench's `max_rel_diff_fast` is the old per-element metric; it is informational and not a bound.

**Criteria** (`python -m dk.validate --triode-math fast` → `results_fastmath.json`, rerun with the #60 tables):
- hq / standard / eco: all `pass_vs_dz` true (op, AC stage/chain, harmonics, burst), with CRIT unchanged.
- Worst AC vs DZ: hq 0.013 dB, standard 0.052 dB, eco 0.054 dB (CRIT 0.1 dB). These are libm's own deviations to
  about 10⁻¹² dB.
- Newton iteration statistics are identical to `results.json`.

`dk/tests/test_fastmath_stage.py` (#60) is the lean pytest of the fast path. It runs:
- the full `validate.run` on eco (~20 s; the cheapest setting, and the one with the largest AC deviation);
- the op point and AC against CRIT on every setting.

`python -m dk.aliasing_guard --triode-math fast` (CI subset, #35) passes: 12 of 12 rows ok, every delta vs the
libm baseline 0.00 dB.

**Speed** (`python -m dk.bench_triode` → `bench_triode.json`, same 930-point method as #16; fast timed against
the #16 libm `after` baseline):

| eval | after (#16 libm) | fast (#18) | speedup |
|---|---|---|---|
| C double `-O2`, ns/call (throughput) | 58.1 | 51.9 | 1.12× |
| C double `-O2`, ns/call (chain / Newton-like) | 75.0 | 72.6 | 1.03× |
| C double `-O2 -march=x86-64-v3`, throughput | 58.4 | 42.0 | 1.39× |
| C double `-O2 -march=x86-64-v3`, chain | 74.6 | 58.6 | 1.27× |
| Python `currents_fast` vs `currents` | — | — | 0.23× (slower; expected) |

This is one run on the lab VM; 1.12× is a gap of about 6 ns per call. `bench_triode.json` was measured with the
pre-#60 tables. #60 changed table entries and coefficients, not operations, so the timings still apply.
The issue hoped ~3–5× on the model eval; on this box the C double path is 1.12× (baseline ISA) to 1.39× (FMA).
Kernel throughput of `fm_exp` alone can look better, but the full `currents` path still spends time on the
non-transcendental arithmetic and call overhead. No float fast path (not needed for the double stage).

## C++ core (#19)
`cpp/dk_core.h` is the header-only realtime port of this stage; details, protocol and limitations are in
`cpp/README.md`. Measured on this lab VM (gcc 14.4, x86-64, 6–7 Nov 2026):
- `dk.validate.run` on the C++ core (`python -m cpp.validate_cpp` → `cpp/results.json`) reproduces this file in hq,
  standard and eco. Op point identical. AC within 8.8e-9 dB, H2–H5 within 5.5e-8 dB, burst Vgk within 5.1e-9 V,
  Newton histograms identical. Every `pass_vs_dz` criterion holds.
- Sample vectors (`cpp/vectors.txt`): with Python's matrices loaded, the C++ stage agrees to 2.7e-11 V (tolerance
  1e-9 V). With its own matrices it agrees to 7.7e-7 V (tolerance 1e-5 V). That gap is matrix rounding: Python's own
  matrices put its output 2.5e-7 V from the exact-matrix stage (`python -m cpp.matrix_rounding`). `solve()` and the
  triode currents are bit-identical to Python without FMA contraction.
- `process()` makes 0 allocations (counted by replaced `operator new` / `delete` and interposed glibc `malloc`).
- Speed: standard 8× costs 2.98–3.64 µs per base sample, one channel (5.7–7.0× realtime; Python 6.4 s/s). libm time /
  fast time is 0.96–1.06× there (0.94–1.21× over all settings), so the core's default stays libm, as in the Python
  stage.

## Host sample rates (#74, 18 Nov 2026)

Historical #95 measurements with the original 127-tap first FIR. The #96 report below supersedes the 44.1 kHz
DSP, acceptance budget and latency. The #95 JSONs are retained unchanged as the before measurements.

The shipped quality policy stays **fixed factor** at every tested host rate: HQ 16× without pre-warp, standard 8×
without pre-warp, eco 4× with the existing 17,300 Hz small-cap pre-warp. The 48 kHz settings, coefficients and
output are unchanged. The alternative internal-rate policy was measured separately below; it is not enabled by
`Stage` or `prepare()`.

**Method and scope.** `python -m dk.sample_rates --workers 8` and, serially, `python -m dk.sample_rates --backend
cpp --resume` write `dk/results_sample_rates.json` and `cpp/results_sample_rates.json`. Each calls the existing
`dk.validate.run(fs=...)`: operating point, 20 Hz–20 kHz analytical small signal (stage and full chain), 0.5 s 1
kHz sines at 0.05 / 0.5 / 2 / 8 V (last 100 cycles, H2–H5 above −90 dBc), and the 4 V, 10–30 ms burst followed
through 120 ms. All `validate.CRIT` thresholds are unchanged. The ngspice DZ reference (ii) remains the test
reference; Koren remains informational. These references describe the analog circuit, rather than a 48 kHz discrete
signal. A 100-cycle 1 kHz window has an integer sample count at every listed rate, and H2–H5 are below every base
Nyquist, so this harmonic comparison is fair at every rate. No new harmonic reference was made.

Every setting also starts with 100 ms of silence from prepare/reset, measuring the maximum over the entire startup
and the last 10 ms against the existing #70 **1e-9 V** rest criterion (stricter than the 1e-6 V startup criterion).
The full offset sweep is 1037, 2037, …, 19037 Hz × 2 / 8 V, 0.25 s settling and 1 s analysis, periodic Hann, ±3-bin
harmonic masks and total non-harmonic energy in 20 Hz–20 kHz, exactly as in `dk.aliasing`. Its
coherent-bin/collision-order safeguard is retained; records include actual `f_hz` and collision order. Latency
compensation is the existing extended-input/drop-output method. Each backend measures 114 sweep points per rate,
684 in total. The C++ time-domain data are actual `process()` output; its small-signal analysis uses C++ matrices
with the shared Python analytical code, as before.

This extension measures **FIR / libm / double precision**, the common Python/C++ path, Drive = Bias = Output = 1.
The full reference checks and offset sweeps are mono. C++ native prepare/process tests additionally cover
mono/stereo and libm/fast at all rates. Full fast-math and Python IIR reference/aliasing validation at the new
rates, demo renders, live rate switching, and other platforms were not measured. The existing 48 kHz IIR checks and
aliasing guard remain. No timed benchmarks were run; `validate.run` timing is now opt-in (`measure_cpu=True`, CLI
`--measure-cpu`).

**Aliasing policy.** Apply the existing `aliasing.LIMIT_DBC` unchanged at all rates: FIR HQ −118.2 / −63.0,
standard −118.3 / −48.6, eco −72.7 / −29.6 dBc at 2 / 8 V. These are acceptance checks against the existing 48 kHz
budget, not newly fitted rate-specific limits. No failed limit was raised and no new 3 dB margin was added. The
validators finish all rates, record the failed measurements and return nonzero when a criterion fails.
`dk/aliasing_64x.json` is still a 48 kHz reference; it is not a ground truth for another rate. No new 64× sweep was
run, so the very low high-rate readings should not be taken as a newly established accuracy floor or a comparison
against high-rate ground truth.

 Measured environment: `macOS-15.6.1-arm64-arm-64bit-Mach-O`, Python 3.15.2, NumPy 2.5.4, SciPy 1.18.1; C++ `Apple
clang version 17.0.0 (clang-1700.6.3.2)`, `-O2` with the existing `cpp.build` warning flags.

 **Fixed quality definitions.** All internal rates in kHz; pre-warp is none / none / 17.3 kHz for HQ / standard /
eco.

| host kHz | HQ factor / internal kHz | standard factor / internal kHz | eco factor / internal kHz |
|---|---|---|---|
| 44.1 | 16× / 705.6 | 8× / 352.8 | 4× / 176.4 |
| 48 | 16× / 768 | 8× / 384 | 4× / 192 |
| 88.2 | 16× / 1411.2 | 8× / 705.6 | 4× / 352.8 |
| 96 | 16× / 1536 | 8× / 768 | 4× / 384 |
| 176.4 | 16× / 2822.4 | 8× / 1411.2 | 4× / 705.6 |
| 192 | 16× / 3072 | 8× / 1536 | 4× / 768 |

 **Reference validation.** Each paired cell is **Python / C++**. AC and tested H2–H5 errors are maxima in dB;
limits are 0.1 dB. Burst is shift / recovery τ / trajectory error in %, limits 0.5 / 1 / 0.5 %. Recovery τ is the
tail τ (#124, "Burst recovery metric" below), rescored from the committed records; the padded crossing it replaced
read 0.0026–0.0622 % here. The shift is #167's (29.0 ms); until #171 this column still showed the pre-#167 straddle
shift (0.0004–0.0977 %). The 44.1 / 88.2 / 176.4 kHz rows are #171's reruns with the exact one-period cycle mean
("Exact one-period cycle mean (#171)" below).

| host kHz | setting | AC stage dB P / C | AC chain dB P / C | H2–H5 dB P / C | burst % Python | burst % C++ |
|---|---|---|---|---|---|---|
| 44.1 | hq | 0.01525 / 0.01525 | 0.01492 / 0.01492 | 0.000247 / 0.000247 | 0.0003 / 0.0005 / 0.0041 | 0.0003 / 0.0005 / 0.0041 |
| 44.1 | standard | 0.06152 / 0.06152 | 0.06085 / 0.06085 | 0.000877 / 0.000877 | 0.0005 / 0.0014 / 0.0041 | 0.0005 / 0.0014 / 0.0041 |
| 44.1 | eco | 0.06421 / 0.06421 | 0.06359 / 0.06359 | 0.019561 / 0.019561 | 0.0295 / 0.0129 / 0.0092 | 0.0295 / 0.0129 / 0.0092 |
| 48 | hq | 0.01287 / 0.01287 | 0.01331 / 0.01331 | 0.000228 / 0.000228 | 0.0000 / 0.0004 / 0.0035 | 0.0000 / 0.0004 / 0.0035 |
| 48 | standard | 0.05184 / 0.05184 | 0.05196 / 0.05196 | 0.000760 / 0.000760 | 0.0002 / 0.0012 / 0.0034 | 0.0002 / 0.0012 / 0.0034 |
| 48 | eco | 0.05371 / 0.05371 | 0.05380 / 0.05380 | 0.016495 / 0.016495 | 0.0251 / 0.0107 / 0.0078 | 0.0251 / 0.0107 / 0.0078 |
| 88.2 | hq | 0.00381 / 0.00381 | 0.00417 / 0.00417 | 0.000197 / 0.000197 | 0.0004 / 0.0001 / 0.0013 | 0.0004 / 0.0001 / 0.0013 |
| 88.2 | standard | 0.01525 / 0.01525 | 0.01547 / 0.01547 | 0.000213 / 0.000213 | 0.0003 / 0.0003 / 0.0010 | 0.0003 / 0.0003 / 0.0010 |
| 88.2 | eco | 0.01563 / 0.01563 | 0.01529 / 0.01529 | 0.004900 / 0.004900 | 0.0077 / 0.0028 / 0.0026 | 0.0077 / 0.0028 / 0.0026 |
| 96 | hq | 0.00321 / 0.00321 | 0.00367 / 0.00367 | 0.000195 / 0.000195 | 0.0004 / 0.0001 / 0.0011 | 0.0004 / 0.0001 / 0.0011 |
| 96 | standard | 0.01287 / 0.01287 | 0.01320 / 0.01320 | 0.000184 / 0.000184 | 0.0003 / 0.0003 / 0.0009 | 0.0003 / 0.0003 / 0.0009 |
| 96 | eco | 0.01319 / 0.01319 | 0.01296 / 0.01296 | 0.004171 / 0.004171 | 0.0065 / 0.0023 / 0.0022 | 0.0065 / 0.0023 / 0.0022 |
| 176.4 | hq | 0.00095 / 0.00095 | 0.00143 / 0.00143 | 0.000179 / 0.000179 | 0.0003 / 0.0004 / 0.0008 | 0.0003 / 0.0004 / 0.0008 |
| 176.4 | standard | 0.00381 / 0.00381 | 0.00425 / 0.00425 | 0.000176 / 0.000176 | 0.0002 / 0.0001 / 0.0005 | 0.0002 / 0.0001 / 0.0005 |
| 176.4 | eco | 0.00389 / 0.00389 | 0.00410 / 0.00410 | 0.001357 / 0.001357 | 0.0020 / 0.0007 / 0.0007 | 0.0020 / 0.0007 / 0.0007 |
| 192 | hq | 0.00080 / 0.00080 | 0.00123 / 0.00123 | 0.000183 / 0.000183 | 0.0003 / 0.0004 / 0.0009 | 0.0003 / 0.0004 / 0.0009 |
| 192 | standard | 0.00321 / 0.00321 | 0.00360 / 0.00360 | 0.000180 / 0.000180 | 0.0002 / 0.0002 / 0.0005 | 0.0002 / 0.0002 / 0.0005 |
| 192 | eco | 0.00329 / 0.00329 | 0.00347 / 0.00347 | 0.001180 / 0.001180 | 0.0017 / 0.0006 / 0.0005 | 0.0017 / 0.0006 / 0.0005 |

 All reference criteria pass in both backends at all rates. Worst operating-point error (Va / Vk / Ia / Vgk, all
settings and rates) is 2.15e-09 relative, against 0.001. No reference-validation or rest sample failed Newton
convergence.

 **Startup and rest.** Worst over the three settings, volts; all pass 1e-9 V.

| host kHz | 100 ms max Python | 100 ms max C++ | last 10 ms max Python | last 10 ms max C++ |
|---|---|---|---|---|
| 44.1 | 3.37e-14 | 0 | 2.5e-14 | 0 |
| 48 | 0 | 1.22e-13 | 0 | 8.93e-15 |
| 88.2 | 3.21e-14 | 0 | 7.31e-16 | 0 |
| 96 | 0 | 1.37e-13 | 0 | 8.79e-15 |
| 176.4 | 0 | 2.29e-13 | 0 | 7.55e-16 |
| 192 | 0 | 0 | 0 | 0 |

 **Full aliasing sweep.** Each cell is Python / C++ worst total dBc, with tone in Hz. The verdict uses the
unchanged limit at that drive.

| host kHz | setting | 2 V dBc P / C (tones P / C) | 2 V | 8 V dBc P / C (tones P / C) | 8 V |
|---|---|---|---|---|---|
| 44.1 | hq | -112.51 / -112.51 (19037 / 19037) | **FAIL** | -64.59 / -64.59 (19037 / 19037) | pass |
| 44.1 | standard | -112.61 / -112.61 (19037 / 19037) | **FAIL** | -47.53 / -47.53 (16037 / 16037) | **FAIL** |
| 44.1 | eco | -68.22 / -68.22 (13037 / 13037) | **FAIL** | -29.74 / -29.74 (18037 / 18037) | pass |
| 48 | hq | -121.22 / -121.22 (19037 / 19037) | pass | -66.03 / -66.03 (19037 / 19037) | pass |
| 48 | standard | -121.36 / -121.36 (19037 / 19037) | pass | -51.70 / -51.70 (19037 / 19037) | pass |
| 48 | eco | -75.74 / -75.74 (16037 / 16037) | pass | -32.65 / -32.65 (19037 / 19037) | pass |
| 88.2 | hq | -149.07 / -149.07 (15037 / 15037) | pass | -79.69 / -79.69 (19037 / 19037) | pass |
| 88.2 | standard | -149.29 / -149.29 (15037 / 15037) | pass | -64.59 / -64.59 (19037 / 19037) | pass |
| 88.2 | eco | -123.75 / -123.75 (11037 / 11037) | pass | -47.52 / -47.52 (16037 / 16037) | pass |
| 96 | hq | -152.95 / -152.95 (16037 / 16037) | pass | -81.55 / -81.55 (19037 / 19037) | pass |
| 96 | standard | -153.19 / -153.19 (16037 / 16037) | pass | -66.03 / -66.03 (19037 / 19037) | pass |
| 96 | eco | -131.06 / -131.06 (11037 / 11037) | pass | -51.74 / -51.74 (19037 / 19037) | pass |
| 176.4 | hq | -173.88 / -173.88 (1037 / 1037) | pass | -99.68 / -99.68 (19037 / 19037) | pass |
| 176.4 | standard | -173.88 / -173.88 (1037 / 1037) | pass | -79.69 / -79.69 (19037 / 19037) | pass |
| 176.4 | eco | -173.87 / -173.87 (1037 / 1037) | pass | -64.57 / -64.57 (19037 / 19037) | pass |
| 192 | hq | -173.88 / -173.88 (1037 / 1037) | pass | -102.77 / -102.77 (19037 / 19037) | pass |
| 192 | standard | -173.88 / -173.88 (1037 / 1037) | pass | -81.55 / -81.55 (19037 / 19037) | pass |
| 192 | eco | -173.87 / -173.87 (1037 / 1037) | pass | -66.02 / -66.02 (19037 / 19037) | pass |

 At **44.1 kHz**, HQ / 2 V, standard / 2 V and 8 V, and eco / 2 V fail. The unchanged limits are exceeded by
approximately 5.69, 5.69, 1.07 and 4.48 dB respectively. Eco / 8 V passes with only 0.14 dB margin. All other
rate/setting/drive combinations pass. The records retain the internal / resampler / other attribution from the
existing method. At 44.1 kHz the HQ and standard 2 V worst cases are dominated by the resampler share: the fixed
127-tap first FIR has a narrower 20 kHz-to-Nyquist transition than at 48 kHz. The 8 V standard and 2 V eco failures
contain internal folding. Retuning eco pre-warp does not address that filter transition or substitute for more
oversampling. A 44.1 kHz FIR redesign and renewed sweeps would be needed before claiming the existing aliasing
budget at that rate.

 **Eco pre-warp.** Existing `validate.prewarp_minimax(fs=...)`, same DZ grid and band edges, bounded minimisation
(1 Hz search tolerance), FIR and factor 4.

| host kHz | internal kHz | optimum Hz | worst dB at optimum | worst dB at 17300 Hz | without pre-warp dB |
|---|---|---|---|---|---|
| 44.1 | 176.4 | 17302.0 | 0.063550 | 0.063594 | 0.253891 |
| 48 | 192 | 17309.7 | 0.053621 | 0.053803 | 0.213409 |
| 88.2 | 352.8 | 17296.5 | 0.015275 | 0.015285 | 0.061400 |
| 96 | 384 | 17309.1 | 0.012919 | 0.012960 | 0.051851 |
| 176.4 | 705.6 | 17478.5 | 0.003864 | 0.004101 | 0.015552 |
| 192 | 768 | 17475.3 | 0.003278 | 0.003475 | 0.013136 |

 At **176.4 kHz internal** (44.1 kHz × 4), the optimum is 17,302 Hz: keeping 17,300 Hz costs only about 0.000044 dB
in worst error and passes 0.1 dB. Keep 17.3 kHz. At host rates 88.2 kHz and above (eco internal rate ≥ 352.8 kHz),
even plain trapezoidal passes; the optimum drifts slightly as FIR ripple becomes more significant, with no accuracy
requirement to retune.

 **Oversampling recommendation: retain the fixed factors in this change.** The alternative below keeps internal
rates close to the original 768 / 384 / 192 kHz, with the existing minimum factor 2 and eco pre-warp still 17.3
kHz. It was measured with C++ at all four high rates using the same complete reference, rest and offset-sweep
validation (`cpp/results_internal_rate_proposal.json`); its minimax search uses the Python analytical stage at the
proposed eco factor. HQ / standard / eco order throughout:

| host kHz | proposed factors | internal kHz | worst AC chain dB | H2–H5 max dB | aliasing failures |
|---|---|---|---|---|---|
| 88.2 | 8 / 4 / 2 | 705.6 / 352.8 / 176.4 | 0.01547 / 0.06140 / 0.06415 | 0.00021 / 0.00084 / 0.01960 | standard 8V, eco 2V |
| 96 | 8 / 4 / 2 | 768 / 384 / 192 | 0.01320 / 0.05185 / 0.05370 | 0.00018 / 0.00068 / 0.01658 | none |
| 176.4 | 4 / 2 / 2 | 705.6 / 352.8 / 352.8 | 0.01555 / 0.06148 / 0.01563 | 0.00016 / 0.00071 / 0.00503 | standard 8V |
| 192 | 4 / 2 / 2 | 768 / 384 / 384 | 0.01314 / 0.05179 / 0.01319 | 0.00017 / 0.00056 / 0.00428 | none |

 The 44.1 / 48 kHz proposal retains 16 / 8 / 4 and the existing pre-warp values. The proposal passes the reference
and rest criteria at each high rate, but **fails the unchanged aliasing limits at 88.2 kHz (standard / 8 V, eco / 2
V) and 176.4 kHz (standard / 8 V)**. At the proposed 88.2 kHz × 2, also 176.4 kHz internal, the minimax frequency
is 17,321 Hz; worst error is 0.063688 dB at the optimum and 0.064146 dB at 17,300 Hz. The difference from 44.1 kHz
× 4 comes from the changed resampler cascade/normalised frequencies. This also supports keeping 17.3 kHz; its
measured aliasing failure remains. Merely matching a nearby internal rate does not preserve the aliasing budget:
folding depends on the actual internal rate and tone, as the offset sweep shows. 96 and 192 kHz are promising for a
later selective reduction: HQ/standard at both rates, and eco at 96 kHz, can match their validated 48 kHz internal
rates exactly. That selective policy still needs Python time-domain/sweep validation and a decision on eco at 176.4
/ 192 kHz: factor 1 is unsupported by the current core, so eco at factor 2 costs the same internal steps as
standard (and retains its distinct pre-warp). The unimplemented proposal does not include those missing Python
sweeps.

 With fixed factors, internal steps per second scale with host rate: 88.2 / 96 / 176.4 / 192 kHz require 1.8375 / 2
/ 3.675 / 4 times the 48 kHz internal samples. Those are sample counts, not measured CPU ratios. The proposed
reductions halve that count at 88.2 / 96 kHz and quarter HQ/standard at 176.4 / 192 kHz; eco is limited to factor
2. No performance claim is inferred from an unrun benchmark.

 **Latency.** The fixed FIR geometry gives HQ / standard / eco = **73 / 72 / 69 base-rate samples at every rate**,
checked in Python and native C++ mono/stereo tests. The host must use `latency_samples()` after prepare;
milliseconds change with the session rate:

| host kHz | HQ ms | standard ms | eco ms |
|---|---|---|---|
| 44.1 | 1.6553 | 1.6327 | 1.5646 |
| 48 | 1.5208 | 1.5000 | 1.4375 |
| 88.2 | 0.8277 | 0.8163 | 0.7823 |
| 96 | 0.7604 | 0.7500 | 0.7188 |
| 176.4 | 0.4138 | 0.4082 | 0.3912 |
| 192 | 0.3802 | 0.3750 | 0.3594 |

 A future factor mapping changes the sample count as well: factor 8 / 4 / 2 reports 72 / 69 / 63 samples. A host
must refresh its reported delay after any prepare that changes the factor or rate; converting the old 48 kHz
milliseconds to samples would be wrong. No wrapper changes or live transition behavior are part of this
measurement.

**C++ / Python agreement.** All 18 reference-result comparisons pass the existing `cpp.validate_cpp.LIMITS`.
Worst AC difference is 1.26e-7 dB (limit 1e-6); tested H2–H5 difference 9.12e-8 dB (limit 1e-5), H1 relative
1.80e-9 (limit 1e-7), THD relative 1.97e-9 (limit 1e-6), and burst voltage difference 5.00e-9 V (limit 1e-6 V).
Burst minimum times and recovery times match exactly, as do all Newton histograms. Over all 684 offset-sweep
points, the largest difference in total dBc is 6.48e-6 dB; both backends give the same pass/fail decisions.
These are reproduction differences, separate from the analog-reference errors and aliasing acceptance limits.

**Verification on this host.** `python -m pytest -q dk/tests cpp/tests -k 'not bench_smoke'`: **227 passed,
2 skipped** (the x86-only C++ builds on arm64), **1 deselected** (the timed benchmark smoke test, not run).
This includes the new Python rate/minimax/rest/metric checks, C++/Python short waveform parity at every rate,
and native C++ mono/stereo prepare/process, rest, convergence, latency and allocation checks at all six rates
with libm and fast math. `python -m dk.aliasing_guard --workers 8` passes every existing 48 kHz FIR/IIR limit
and baseline ratchet. The multi-rate validators return 1 for the four genuine 44.1 kHz aliasing failures;
the experimental factor proposal returns 1 for its three documented failures. All numerical suites ran serially.
Ruff 0.17.3 passes with the unchanged 120-character E/F configuration.

## 44.1 kHz aliasing (#96)

**Recommendation: combine a rate-appropriate internal-folding budget with a longer first FIR.** At 44.1 kHz,
ship 215 / 23 taps (first / later stages, Kaiser β 9), keep HQ / standard / eco at 16× / 8× / 4× and keep eco's
17.3 kHz pre-warp. Preserve the existing HQ/standard 2 V limits: the FIR addresses those resampler-floor misses.
Use the independently derived octave-headroom limits below for standard/8 V and eco/2 V; retain the original
limits for HQ/8 V and eco/8 V, which already passed before the DSP change. This accepts a measured rate
trade-off; it does **not** claim to meet every original 48 kHz aliasing limit or establish inaudibility. No 48 kHz
limit, factor, coefficient or delay is changed. Both rate baselines now use the shared per-tone ratchet.
The #95 recommendation against halving factors
at higher host rates still stands; #74's broader rate-policy work is not settled by this change.

### Method and baseline confirmation

`dk/experiments/issue96.py` generates isolated C++ research headers from the exact #95 core (`bb588c4`), then
uses the existing `cpp/test_core.cpp` CLI and `dk.aliasing.measure` metric. It measures the original design,
a 231-tap first FIR, eco pre-warp at 20 kHz, and a first-order ADAA prototype. All points are **44,100 Hz,
FIR / libm / double / mono**, Drive = Bias = Output = 1, sine peak 2 / 8 V, the complete 19-tone offset grid
1037, 2037, …, 19037 Hz. Settling is 0.25 s and analysis 1 s, periodic Hann, ±3-bin harmonic masks,
20 Hz–20 kHz total non-harmonic energy relative to the fundamental. The coherent-bin/collision-order safeguard
and extended-input/drop-output latency compensation are unchanged. Each candidate starts from its DC rest point.
The experimental pre-warp applies only to eco; other qualities are not re-labelled as new measurements.

`results_issue96.json` retains every sweep record, the A calculation and the initial short CPU runs.
`results_issue96_cost.json` contains the comparative CPU repeats, measured group delay and ADAA quadrature check.
`results_issue96_shipped.json` separately measures the **actual shipped Python and C++ implementations**, full
reference validation and full offset sweeps, plus a complete short-buffer C++ grid to verify CI coverage.
The #95 sample-rate JSONs and 48 kHz 64× ground truth remain unchanged. No 44.1 kHz 64× ground truth was generated.
Suites ran serially; the shipped Python sweep alone uses independent worker processes within its suite.

The pinned baseline full sweep reproduces the #95 worst values below (both Python and C++ #95 records agree at
this displayed precision). It confirms the four misses and eco/8 V's tight pass before making any comparison.

| setting | drive V | original 44.1 kHz worst dBc | tone Hz | 48 kHz limit dBc | margin dB |
|---|---|---|---|---|---|
| hq | 2 | −112.51 | 19037 | −118.2 | −5.69 |
| hq | 8 | −64.59 | 19037 | −63.0 | 1.59 |
| standard | 2 | −112.61 | 19037 | −118.3 | −5.69 |
| standard | 8 | −47.53 | 16037 | −48.6 | −1.07 |
| eco | 2 | −68.22 | 13037 | −72.7 | −4.48 |
| eco | 8 | −29.74 | 18037 | −29.6 | 0.14 |

### A: a headroom budget, with audibility considered and rejected as the acceptance basis

Use an empirical power-law model of alias **energy relative to the fundamental**, calibrated independently of
44.1 kHz: for each setting/drive, let `W48` and `W96` be the full-sweep worst total dBc already committed in #95
with fixed factors. Define `s = W48 − W96` dB per octave, equivalent to energy proportional to internal rate
raised to `−s/(10 log10(2))`. Losing `log2(48000/44100) = 0.122256` octaves then costs
`Δ = s log2(48000/44100)` dB. Transfer the **existing limit**, including its existing margin, by that Δ and round
up to 0.1 dB: `L44 = ceil(10 (L48 + Δ)) / 10`. Do not add another 3 dB. This rule predicts acceptance before
using the 44.1 kHz sweep; it is not a fit of the acceptance line to that sweep's maximum.

| setting | drive V | s dB/octave | predicted Δ dB | pure headroom proposal dBc | original 44.1 margin dB |
|---|---|---|---|---|---|
| hq | 2 | 31.7266 | 3.8788 | −114.3 | **−1.79** |
| hq | 8 | 15.5174 | 1.8971 | −61.1 | 3.49 |
| standard | 2 | 31.8271 | 3.8911 | −114.4 | **−1.79** |
| standard | 8 | 14.3287 | 1.7518 | −46.8 | 0.73 |
| eco | 2 | 55.3200 | 6.7632 | −65.9 | 2.32 |
| eco | 8 | 19.0897 | 2.3338 | −27.2 | 2.54 |

This is a local engineering budget, not a universal spectral law: harmonic crossings move the worst tone and
make rate dependence non-smooth. The untouched 88.2 kHz fixed-factor sweep is an intermediate held-out check:
for the four internal-folding rows (HQ/8 V, standard/8 V, eco/2 V, eco/8 V), measured minus predicted is
−0.044 / −0.316 / +0.550 / +1.884 dB, within the original approximately 3 dB margin. At 44.1 kHz,
standard/8 V is 2.42 dB worse than the predicted *measurement*, leaving only 0.73 dB against the transferred
limit. That uncertainty is explicit; no extra allowance was added to cover it.

**Reject applying this model to the HQ/standard 2 V resampler floor.** Their original 44.1 kHz results fail even
the pure headroom proposals. The filter transition changes disproportionately when the base Nyquist approaches
20 kHz; internal-rate scaling alone does not model it. Retain −118.2 / −118.3 dBc there and redesign the FIR.
For standard/8 V and eco/2 V, choose the headroom proposals as the 44.1 kHz limits. HQ/8 V and eco/8 V
already passed their original limits in #95: retain −63.0 and −29.6 dBc rather than spending the model's
allowance unnecessarily (C6). HQ/standard 2 V retain −118.2 / −118.3 dBc. Tests derive the two transferred
limits from the independent 48/96 kHz records and check the other four against the unchanged original limits.
This is a selective engineering budget, with only two relaxed rows. Standard/8 V remains a thin-margin case: its
short-window margin is about 0.63 dB and the empirical model misses about 2.42 dB of its rate effect; no further
adjustment is made. If that margin later proves insufficient, investigate the model or DSP rather than nudging
the limit again.

An **audibility-based budget** would require output calibration, playback SPL, alias frequencies, masking by
the fundamental/harmonics and a stated listening criterion. dBc alone supplies none of those: the same relative
alias level can correspond to different absolute listening levels. The low-drive HQ/standard floor and the
strongly driven eco result also cannot share a credible universal audibility threshold. No calibrated listening
experiment or perceptual reference was measured here, so do not invent an “inaudible” dBc cutoff or substitute
one for the engineering budget. The headroom argument is reproducible from existing independent measurements;
the audibility argument is rejected as an acceptance basis with the available evidence.

### B: FIR, pre-warp and ADAA experiments

**FIR design.** The first half-band's protected transition is from 20 kHz to `fs − 20 kHz`: 8 kHz at 48 kHz,
4.1 kHz at 44.1 kHz. Scale the existing **tap length** inversely with normalised transition width:
`127 × (8000/96000) / (4100/88200) = 227.6707`; round upward to a half-band length `4m+3`, giving **231 taps**.
That transition scaling supplied the original 231-tap candidate; it is not a minimum-latency selection.

**C1 review: measure length, do not assume monotonic rejection.** The first-stage length is swept through
**every half-band length 127, 131, …, 231** (27 lengths). For each, measure both HQ and standard at 2 V over
the complete 19-tone grid with the full 0.25 s / 1 s buffers: **1,026 actual C++ process records**.
`experiments/tap_sweep_issue96.py` pins the pre-review core at `29c4153` and varies only that filter length;
`results_issue96_taps.json` stores all records. The selection rule, declared before the sweep, is the
**shortest tested length with at least the existing `MARGIN_DB = 3.0` dB headroom against both unchanged
2 V limits**. This retains the nominal margin used in the original 48 kHz design; it neither adds 3 dB
to a limit nor claims that 3 dB guarantees all unmeasured tones or platforms.

| first taps | added base samples | minimum HQ/standard 2 V margin dB | full-grid worst tone Hz |
|---|---|---|---|
| 127 | 0 | -5.694 | 19037 |
| 131 | 2 | -1.779 | 18037 |
| 135 | 4 | 0.628 | 17037 |
| 139 | 6 | -0.056 | 19037 |
| 143 | 8 | -3.892 | 19037 |
| 147 | 10 | -4.817 | 19037 |
| 151 | 12 | -2.986 | 19037 |
| 155 | 14 | -0.752 | 8037 |
| 159 | 16 | 1.908 | 8037 |
| 163 | 18 | 2.356 | 19037 |
| 167 | 20 | -1.701 | 19037 |
| 171 | 22 | -2.540 | 19037 |
| 175 | 24 | -1.665 | 19037 |
| 179 | 26 | 0.104 | 8037 |
| 183 | 28 | 1.915 | 8037 |
| 187 | 30 | 1.550 | 8037 |
| 191 | 32 | 0.900 | 19037 |
| 195 | 34 | -0.831 | 19037 |
| 199 | 36 | -0.486 | 19037 |
| 203 | 38 | 1.491 | 19037 |
| 207 | 40 | 1.725 | 8037 |
| 211 | 42 | 2.612 | 8037 |
| 215 | 44 | 3.401 | 8037 |
| 219 | 46 | 1.081 | 19037 |
| 223 | 48 | 0.419 | 19037 |
| 227 | 50 | 1.387 | 19037 |
| 231 | 52 | 3.785 | 18037 |

The reviewer correctly identified 159 taps' improvement at 19 kHz, but its full-grid worst moves to **8,037 Hz**:
minimum margin **1.908 dB**, versus **3.785 dB** for 231. 163 taps is a lower-latency trade-off at +18 samples
and 2.356 dB; 175 fails at −1.665 dB. **215 taps is the shortest meeting the stated 3 dB criterion**, at
3.401 dB and **+44 samples**, eight samples less than 231. That is the selected margin/latency trade-off,
not a claim that longer always helps or that 159 fails the absolute limits.

Keep cutoff at half-band, β = 9, and later stages at 23 taps. The original 0.01 dB passband / 85 dB
image-rejection test is a **nonregression** check (C2): 127 taps also passes it. Peak stopband rejection alone
does not predict the nonlinear stage's −120 dBc floor. The full stage sweeps above and the actual aliasing CI
guard discriminate that floor. The FIR cannot remove aliases already folded inside the circuit solver.
The FIR/pre-warp/ADAA and cost tables below retain the original #95-based **231-tap experiment** as historical
comparison; the current 215-tap implementation is remeasured in “Shipped measurements” below.

**Pre-warp.** Test 20 kHz, the top of the protected audio band, as an alternative to the existing 17.3 kHz
minimax compromise. It changes the small-cap companion coefficients without adding per-sample operations or
buffering. It makes eco aliasing slightly worse. The direct 1 mV / 20 kHz gain error changes from −0.06359 dB
to +0.00148 dB, but that single-frequency result is not a full-band accuracy claim. #95's independent minimax
search still favours 17,302 Hz at this internal rate. Retain 17.3 kHz; retuning it does not repair FIR transition
rejection or substitute for oversampling.

**ADAA applicability and honest prototype.** The stage is an implicit two-port nonlinear feedback system,
`v = p − K i(v)`, with capacitor history updated from the solved currents. Applying a scalar waveshaper's ADAA
formula only to the final audio output would not anti-alias this stage. However, the DZ currents decompose into
two scalar laws: grid current depends on Vgk; cathode current depends on `Vgk + Vak/μ`; plate current is cathode
minus grid current. A first-order divided difference of each law's antiderivative equals its average along the
segment from the previous solved port value to the current unknown.

The prototype evaluates that integral by eight-point Gauss–Legendre quadrature, avoiding subtraction of nearby
antiderivatives of fractional softplus powers. It integrates both currents and the **matching Jacobian**
`∫ t J(v_previous + t(v − v_previous)) dt`; history stays fixed during every Newton solve and line search.
DC still uses the original law. This is a changed feedback discretisation, with its own frequency response,
not a circuit-equivalent drop-in. The research generator changes the mono tick only; no production ADAA or
stereo ADAA option is exposed. The `currents_only` prototype also evaluates the Jacobian, so its measured cost
is the cost of this honest prototype, not an optimised lower bound for all ADAA implementations.

Worst full-sweep dBc for every implemented candidate; “—” means the pre-warp candidate does not apply to that
quality. The two limit columns allow direct comparison with both the original budget and A's pure proposal.

| setting / drive | 48 kHz limit | pure A limit | baseline | FIR 231 | eco pre-warp 20k | ADAA 8-node |
|---|---|---|---|---|---|---|
| hq / 2 V | −118.2 | −114.3 | −112.51 | −122.13 | — | −113.00 |
| hq / 8 V | −63.0 | −61.1 | −64.59 | −64.59 | — | −71.78 |
| standard / 2 V | −118.3 | −114.4 | −112.61 | −122.09 | — | −113.41 |
| standard / 8 V | −48.6 | −46.8 | −47.53 | −47.53 | — | −45.74 |
| eco / 2 V | −72.7 | −65.9 | −68.22 | −68.22 | −67.74 | −72.38 |
| eco / 8 V | −29.6 | −27.2 | −29.74 | −29.74 | −29.72 | −24.47 |

The longer FIR passes all six chosen limits; it still fails the original standard/8 V and eco/2 V limits.
Pre-warp 20k leaves both resampler-floor misses and standard/8 V unchanged, and still fails eco/2 V against
the original budget. ADAA passes only HQ/8 V against the original budget; against the pure A proposal it passes
HQ/8 V and eco/2 V, while standard/8 V and eco/8 V worsen. In particular, ADAA eco/2 V at −72.38 dBc still
misses −72.7 dBc. There is no claim of universal ADAA improvement.

ADAA's directly measured 1 mV / 20 kHz errors versus the existing DZ AC reference are **−0.14089 / −0.31350 /
−0.58280 dB** (HQ / standard / eco), exceeding the unchanged 0.1 dB criterion in every setting. These come from
actual processed audio; using the old DK matrices' analytical small-signal result for ADAA would be invalid.
Together with the aliasing regressions and CPU cost, this rejects this ADAA discretisation. More elaborate
state/integrator compensation or a different ADAA method remains research work, not an unmeasured shipped option.

### Comparative M1 CPU and latency cost

`python -m dk.experiments.cost_issue96` uses the existing `cpp/bench.cpp` signal, block timers, counters and
round-robin configuration scheduling, with generated headers for each option. Apple M1 (MacBookAir10,1,
4 P + 4 E cores), macOS 15.6.1, Apple clang 17, project warning flags and **`-O3`**; no fast-math switch.
Mono/libm, block 64, same quality and 2 / 8 V input peak for baseline and candidate. Each pass processes
22,016 base samples (0.499229 s), the beginning of the existing Karplus–Strong phrase, with one untimed warm-up
and **three timed passes**. Repeat three short rounds, forward / reverse / forward candidate order; report the
median of the three run medians. Runs are serial, on the same machine, without simultaneous numerical suites.
Raw run ranges, host power/thermal/load state, counters and P-core fractions are committed in
`results_issue96_cost.json`; the earlier five-pass exploratory timings remain in `results_issue96.json`.
This is a targeted comparison, not a replacement for the official CPU benchmarks.

Wall ns per base sample; parentheses are candidate / same-quality, same-level baseline:

| quality / input peak | baseline ns | FIR 231 ns (ratio) | pre-warp 20k ns (ratio) | ADAA 8-node ns (ratio) |
|---|---|---|---|---|
| hq / 2 V | 5271.3 | 5219.3 (0.990×) | — | 27525.5 (5.222×) |
| hq / 8 V | 5853.0 | 5866.6 (1.002×) | — | 29232.1 (4.994×) |
| standard / 2 V | 2881.1 | 2897.6 (1.006×) | — | 14985.6 (5.201×) |
| standard / 8 V | 3220.6 | 3246.7 (1.008×) | — | 16261.7 (5.049×) |
| eco / 2 V | 1635.0 | 1662.7 (1.017×) | 1630.9 (0.997×) | 8586.2 (5.251×) |
| eco / 8 V | 1772.6 | 1795.9 (1.013×) | 1771.6 (0.999×) | 8735.4 (4.928×) |

FIR ratios span 0.990–1.017: small effects relative to run variability, not evidence of an HQ speedup. For
example HQ/2 V run medians span 5213.9–5360.9 ns baseline and 5190.0–5290.8 ns with the longer FIR. Pre-warp
has the same runtime operation structure and its measured ratios are approximately 1. ADAA costs 4.93–5.25×
in this prototype. Every timed configuration was deterministic and had zero counted non-converged samples.
Some passes migrated between core types (lowest reported P-cycle fraction 0.9226); do not turn these short
wall-clock comparisons into precise hardware-throughput or cross-machine claims.

| option | reported HQ / standard / eco base samples | buffering increase | measured 1 kHz group-delay change, base samples |
|---|---|---|---|
| original 44.1 kHz | 73 / 72 / 69 | reference | 0 / 0 / 0 |
| first FIR 231 taps | 125 / 124 / 121 | +52 each = +1.17914 ms | +52.000000 / +52.000000 / +52.000000 |
| eco pre-warp 20k | — / — / 69 | 0 | — / — / −0.005206 |
| ADAA prototype | 73 / 72 / 69 | 0 whole output-delay samples | +0.011275 / +0.022544 / +0.045118 |

The group-delay measurement processes coherent 999 and 1001 Hz tones, 10 µV each, with 0.25 s settling and a
1 s window, and differentiates their complex transfer phase. It includes the circuit's phase, whereas reported
latency is the FIR delay. ADAA's port averaging changes frequency-dependent phase through feedback, so its
unchanged reported FIR delay must not be described as unchanged transfer phase or as an exact half-sample
output delay. Pre-warp also changes circuit phase without adding buffering. The FIR's exact added delay is
confirmed by the group measurement and impulse tests. Its structural non-zero coefficient count per direction
rises by 52 (247/143/91 → 299/195/143 for HQ/standard/eco); this is not an instruction or CPU estimate.

The sixteen-node ADAA check repeats all six eight-node sweep worst cases and each quality/drive at 19,037 Hz
(nine unique points). Largest total-dBc change is **0.001901 dB**, far smaller than the aliasing regressions
that reject this candidate. This is a targeted integration-convergence check, not a sixteen-node full sweep.

### Shipped measurements, CI and scope (C1–C9 review revision)

The **215-tap implementation** is remeasured with full 114-point sweeps in each backend, and a complete
114-point short-buffer C++ grid. Python / C++ full-sweep worst dBc follow; `LIMIT_DBC` at 48 kHz is unchanged.

| setting / drive | Python / C++ dBc | worst tone Hz | chosen limit dBc | full-sweep margin dB |
|---|---|---|---|---|
| hq/2V | -122.48710 / -122.48710 | 8037 | -118.2 | 4.28710 |
| hq/8V | -64.59115 / -64.59115 | 19037 | -63.0 | 1.59115 |
| standard/2V | -121.70139 / -121.70139 | 8037 | -118.3 | 3.40139 |
| standard/8V | -47.53168 / -47.53168 | 16037 | -46.8 | 0.73168 |
| eco/2V | -68.22041 / -68.22041 | 13037 | -65.9 | 2.32041 |
| eco/8V | -29.74234 / -29.74234 | 18037 | -29.6 | 0.14234 |

Maximum Python/C++ total-dBc difference is **2.02e-7 dB** (rounded upward). Both backends pass the existing
operating-point, AC stage/chain, tested H2–H5 and burst criteria, without tolerance changes.
Worst AC-chain error is 0.0154175 / 0.0613472 / 0.0640930 dB for HQ/standard/eco (rounded upward).
All comparison tolerances pass. First-100-ms rest stays below 1e-9 V (worst Python 3.384e-14 V; C++ zero).
Against the **pre-review 29c4153 core** on this machine with the same build flags, all six 48 kHz mono
waveforms (8192 samples, libm/fast × HQ/standard/eco) remain bit-identical. This is a waveform check,
not a new full 48 kHz sweep.

The original **18-point 48 kHz FIR/IIR tone set and limits are retained**; its baseline is freshly measured
in the same per-tone format as 44.1 kHz. The same 15-minute CI job runs
`--fs 44100` with **11 FIR points**, the chosen limits, and independent `aliasing_baseline_44100.json`
with the unchanged 1.5 dB tolerance applied to each tone separately. The 44.1 kHz step now uses
`if: success() || failure()` (C7), so a
48 kHz failure still produces both rate reports; cancellation still skips the step.

| quality | 2 V CI tones Hz | 8 V CI tones Hz |
|---|---|---|
| hq | 8037, 19037 | 10037, 19037 |
| standard | 8037, 19037 | 10037, 16037 |
| eco | 13037 | 10037, 18037 |

N1 re-review retains 19037 Hz as well as the worst 8037 Hz in both 2 V rows to protect the near-Nyquist
region independently. Fresh Python measurements use unchanged 215/23 taps, factors, limits and libm:
full 0.25 s / 1 s buffers in `results_issue96_regions.json`, and short 0.2 s / 0.1 s buffers in
`results_issue96_guard_44100.json`. Short tones land at 8040 / 19040 Hz after the coherent-bin safeguard.

| quality / 2 V tone Hz | full dBc | full margin dB | short dBc | short margin dB |
|---|---|---|---|---|
| hq / 8037 | -122.48710 | 4.28710 | -121.93416 | 3.73416 |
| hq / 19037 | -123.23064 | 5.03064 | -123.44120 | 5.24120 |
| standard / 8037 | -121.70139 | 3.40139 | -121.22442 | 2.92442 |
| standard / 19037 | -123.27340 | 4.97340 | -123.47123 | 5.17123 |

Both baselines use `format_version: 2`, retaining reason / updated / git_rev / tolerance_db / method.
Each `values[setting]["tones"][requested_tone]` maps to an unrounded `total_dbc` and actual coherent `f_hz`.
The guard compares each point to its own recorded total, using the setting's unchanged absolute limit
and the same 1.5 dB tolerance. All 11 / 18 measured records are committed with the two guard results.
The loader, writer and comparison are shared across rates.

This removes the former worst-per-setting gap: a better tone can now fail the ratchet even when its
regression leaves the setting's worst value unchanged. Synthetic guard tests exercise that case at
44.1 kHz HQ/standard 2 V and a 48 kHz multi-tone setting, using an increase of 1.51 dB while remaining
below the limit and better than the unchanged worst tone. Boundary, missing-point, coherent-frequency,
round-trip and legacy-format rejection tests also cover the shared path.

Legacy single-value files fail with a useful error before measurement, including during an update.
Migration therefore measures into a new --baseline path with --update-baseline --reason, validates
complete coverage/limits, then replaces the corresponding committed file. No old worst value is
expanded or padded to stand in for an unmeasured tone.

The entire short grid (0.2 s settling / 0.1 s analysis) confirms the subset covers **every full and short
worst tone** with 215 taps. Short-buffer worst totals are −121.93416 / −64.59071 / −121.22442 / −47.42561 /
−68.22746 / −29.72203 dBc (HQ2/HQ8/standard2/standard8/eco2/eco8).
The thinnest margins are eco/8 V **0.12203 dB** and standard/8 V **0.62561 dB**. The 3 dB FIR selection
criterion applies to the full 2 V grids; standard/2 V's short-window margin is 2.92442 dB.
Mid-band 10037 Hz points at 8 V remain. Coverage tests examine all committed records, and the Python
guard independently measures its actual short-buffer subset and baseline.

Both baselines were regenerated from fresh CI-window measurements on the 62b3272-based worktree,
without changing DSP, filters, limits, tones or tolerance. Reasons recorded via --update-baseline --reason:

- 48 kHz: “Per-tone ratchet migration: freshly measured 48 kHz CI points; preserve 1.5 dB tolerance, limits, tones and DSP”.
- 44.1 kHz: “Per-tone ratchet migration: freshly measured 44.1 kHz CI points; preserve 1.5 dB tolerance, limits, tones and DSP”.

No rounding or margin padding is applied to recorded values. For example, this measured 44.1 kHz point
is stored as follows (excerpt; the file also contains the metadata and other tone entries):

```json
{
  "format_version": 2,
  "values": {
    "hq/fir/2V": {
      "tones": {
        "19037": {
          "total_dbc": -123.44120206910112,
          "f_hz": 19040.0
        }
      }
    }
  }
}
```

A baseline from another host rate is refused before measuring.

### Shared geometry, storage and host reporting (C3–C5, C8–C9)

Python and C++ each have one `first_fir_taps(fs)` registry. C++ `fir_geometry(os, fs)` derives pad, total
latency and interpolator delay for both the resampler and plugin; there is no independent plugin rate rule
or hard-coded latency increment. The engine fills atomic target-latency entries in its constructor and
non-RT `prepare()`; target queries load the requested quality's entry. Direct resampler preparation and
`Engine::latency_for` now require an explicit rate, including #97's smoothing and bias-option harnesses.
No allocations, filter designs, mutexes or syscalls are added to processing.

The 215-tap FIR adds **44 base samples = 0.997732 ms**. Reported HQ/standard/eco FIR delays are
**117 / 116 / 113 samples** (2.653061 / 2.630385 / 2.562358 ms), versus 73 / 72 / 69 with 127 taps.
This saves eight samples (0.181406 ms) over 231. Structural non-zero coefficient counts per direction are
**291 / 187 / 135**, +44 over the original 247 / 143 / 91; these are not instruction counts.
The existing 512-sample dry ring holds 256 + 117 samples.

A capacity-specific half-band helper gives only the first stage long storage. Before changing the tap count,
the pure refactor is bit-identical to 29c4153 for **18 waveforms** (44.1 / 48 / 96 kHz × all qualities ×
libm/fast). At the same 231-tap capacity on M1, `sizeof(Resampler / Stage / StereoStage)` falls from
**37936 / 49120 / 80320** to **12992 / 24176 / 35408 bytes**, recorded in `results_issue96_refactor.json`.
Those are the #97-inclusive objects, not the older #95 sizes in the historical cost table.

C8 adds 44.1 kHz FIR taps and 256-base-sample up/down vectors at 4×/8×/16×, checked at the existing
`TOL_TAPS=1e-14` and `TOL_RS=1e-13`. Every prior 48 kHz vector byte is retained. Native geometry asserts
8× pad 6, latency 116, up delay 461, MAC count 187, plus HQ/eco delays. A Python/C++ geometry parity test
also covers 12 rates × 4 factors, including 44,056 / 44,144 / 32,000 / 22,050 Hz.

**C3 scope decision:** centralize selection, but do not extend a transition formula or threshold table to
unmeasured nearby/lower rates. The measured alias floor is non-monotonic in tap count; a formula does not
certify it. Also, protecting 20 kHz is impossible at 32 / 22.05 kHz base rates, whose Nyquists are below
20 kHz. Those rates need an explicit protected-band policy and renewed sweeps, suitable for a follow-up
rate-policy issue under #74. No issue is opened here. The exact validated 44,100 Hz exception stays; all
other positive rates retain historical geometry without a new aliasing claim. Adding a validated rate is
a registry/table change with parity and coverage checks. *(Superseded by #214: a rate runs the first stage of
its highest design rate at or below it, whose band edges fit, not a formula; below 44.1 kHz the 44.1 kHz stage
scaled, without a claim. See `../dk6as6/RESULTS.md`, "Host rates without their own design (#214)".)*

The VST3 wrapper change is required for latency reporting (C9): after `setupProcessing()` but before
activation, the engine still holds the previous prepared rate. `getLatencySamples()` now derives geometry
from `processSetup.sampleRate`, with a 48 kHz fallback when the setup rate is not positive, and tail reporting uses that
same latency. The packaged null tool checks both reports across 48 / 44.1 / 96 kHz setups **before activation**.
AU code and DSP/parameter flow are unchanged.

### Short M1 cost comparison after review

`experiments/review_cost_issue96.py` uses the existing `cpp/bench.cpp` harness pinned to 29c4153,
with its base rate changed to 44,100 Hz. Apple M1 MacBookAir10,1 / macOS 15.6.1, compiler and host/power/thermal
state recorded in `results_issue96_review_cost.json`; C++17 / `-O3`, libm, mono, block 64, one instance,
same quality and 2 / 8 V inputs. Each run is **0.5 s × 3 timed passes**, three rounds in alternating
baseline/previous/shipped order; report the median of the three run medians in ns per base sample.
No other numerical suite runs concurrently. This is a short comparison, not an official #21/#76 benchmark.

127 and 231 use the same pre-review #97-inclusive core, changing only the first FIR length at 44.1 kHz.
The shipped 215 variant includes the C3–C5 geometry/storage refactor, so its cost includes that actual layout
rather than attributing every difference to tap count alone. Rejected pre-warp and ADAA costs above remain
their original matched #95-based comparisons; absolute times from different runs are not mixed.

| quality / input peak | baseline 127 ns | previous 231 ns (ratio) | shipped 215 ns (ratio) |
|---|---|---|---|
| hq / 2 V | 5175.0 | 5281.4 (1.021×) | 5266.3 (1.018×) |
| hq / 8 V | 5894.4 | 5833.3 (0.990×) | 5832.6 (0.990×) |
| standard / 2 V | 2870.7 | 2891.5 (1.007×) | 2886.8 (1.006×) |
| standard / 8 V | 3193.4 | 3258.8 (1.020×) | 3226.9 (1.010×) |
| eco / 2 V | 1627.3 | 1659.8 (1.020×) | 1652.0 (1.015×) |
| eco / 8 V | 1764.5 | 1795.2 (1.017×) | 1780.7 (1.009×) |

All passes are deterministic with zero nonconvergence. Shipped/baseline ratios span 0.990–1.018×;
differences this small are comparable to run scatter and do not establish a speedup. The deterministic
latency saving over 231 is eight samples; against 127 the cost remains +44 samples. Per-run ranges,
counters and host states are retained. At 215 capacity, measured `sizeof(Stage / StereoStage)` is
**23536 / 34256 bytes**, versus 49120 / 80320 before review (231 capacity), and 32480 / 50368 for the
127-tap baseline using the pre-review layout. The plugin's two core slots save 92,128 bytes versus the
pre-review 231 implementation, excluding unchanged engine/ring/allocator overhead.

### Verification and unmeasured scope

Per-tone migration: the two affected pytest modules pass **44 tests**, including the non-worst-tone regression,
format I/O, legacy rejection and committed per-tone coverage. Both measured guards pass all 29 point comparisons.
The downstream WDF validator uses the same per-tone API; its nine affected pytest cases and targeted 18-point
WDF aliasing subset also pass, without changing or regenerating the full WDF reference results.
The earlier full DSP/native/host validation below is retained; DSP source and parameters are unchanged here.

All numerical suites ran serially. `python -m pytest -q dk/tests cpp/tests` passes **243 tests, 2 skipped**
(x86-only builds on arm64), including native C++ core vectors, mono/stereo no-allocation checks, SIMD/scalar,
TSan, rate/geometry parity, all affected Python suites and the short functional bench smoke.
The separate pure-refactor check passed 18 bit-identical waveforms; the shipped check passed six unchanged
48 kHz waveforms, both 114-point full sweeps, the complete short grid, reference and rest criteria.

Both Python guards pass every limit and ratchet row: **14.95 s at 48 kHz** (18 points), **9.20 s at 44.1 kHz**
(11 points), serially on this M1, recorded in `results_issue96_guard_{48000,44100}.json`.
Their 24.16 s local total is not a hosted-runner timing claim. CI keeps its 15-minute timeout and adds no
full sweep, C++ build or benchmark to the aliasing job. The #95 JSONs, 48 kHz limits/tones, `MARGIN_DB`,
and 64× ground truth are unchanged. Both baseline files are deliberately regenerated in per-tone format.

Release arm64 CMake build of the shared engine, packaged VST3 and null tool succeeds.
`map_engine_test` and `map_smoothing_test` both pass, including exact engine nulls, bypass/live switching
and zero process allocations. **Nine packaged VST3 null/live-switch runs** pass (all three qualities ×
44.1 / 48 / 96 kHz); each checks the C9 pre-activation reports across all three setup rates.
Ruff **0.17.3** passes all prototypes and the existing commit hook, with the unchanged E/F and 120-column config.

Not remeasured: the original rejected pre-warp/ADAA experiments (their pinned results are retained), calibrated
audibility, 44.1 kHz 64× truth, full IIR/fast-math/stereo aliasing, all drive/bias positions, unlisted rates,
compensated/higher-order ADAA, official benchmarks, other machines, AU packaged host tests or live host
sample-rate transitions. Hosted GitHub CI and renewed cross-model review still need their normal run.
No issue is claimed complete by this review response, and the PR is not merged.

# Live Bias, Mode and Filter on the 6AS6 stage (#115)

**What the 6AS6 path does now.** The bias ramps on the audio thread over 20 ms along the mode's bias line. That is
#73's method, ported, with one exact pack per internal sample. A T / P1 / P2 switch uses one voice throughout
(Michael, 1 Dec 2026): the old mode fades out over 2.5 ms into a linear stand-in, the voice is re-installed at the new
mode and runs 5 ms behind the stand-in, then the stand-in fades into it over 20 ms. The filter keeps #103's 15 ms
crossfade. Drive and Output keep the wrapper's 20 ms ramps. None of this involves the worker. Nothing on the audio
thread builds or inverts a matrix, takes a lock or allocates, and a switch costs no more CPU than the stage itself.

| control | method | worst step, silence | worst step, sine | unsmoothed, sine | limit (silence / sine) |
|---|---|---|---|---|---|
| Bias, full range | the bias line, per internal sample | 6.4e-5 V (T), 4.5e-7 V (P1) | 7.5e-5 V (T), 5.0e-7 V (P1) | 2.4–73 V | 3e-4 V / 2e-2 V |
| Mode, at 1 V | one voice: 2.5 ms fade-out, 5 ms bridge, 20 ms fade-in | 1.4e-12 V | 0.024–0.132 V | 0.30–11.6 V (hard), 0.47–3.0 V (5 ms fade) | 3e-4 V (#73) / **0.5 V (the switch's own, loosened; Michael, 1 Dec 2026)** |
| Mode, at 8 V | the same | — | 0.84–2.26 V against "always running" (reported) | 17.7–86 V | reported, not asserted (Michael, 27 Nov 2026) |
| Filter | #103's 15 ms crossfade, unchanged | 1e-25 V | 2.1e-14 V | 1.4–30 V | 3e-4 V / 2e-2 V |
| Drive / Output | the wrapper's 20 ms ramps, unchanged | 0 FS | 0 FS | 0.34–0.62 FS | 1e-6 FS |

The voltages are at the stage output (core, standard 8×, 48 kHz). The plugin mapped 1 V there to 1/64 FS at Output 1
when this was measured, so 1 mV = −96 dBFS. Since #181 the 6AS6 path maps 1 V to 1/9.772 FS
(`plugin/src/map_params.h`, the reference level), so 1 mV = −79.8 dBFS; the volts here are unchanged. The plugin's
own numbers, in full-scale units, are under "Through the plugin". Everything was measured on an Apple M1 (macOS, Apple clang 17, `-O2`) on 27 Nov 2026, with the commands
under "Reproduce"; the one-voice switch on 1 Dec 2026. Timings are informal in-test medians and were taken while other
runs shared the machine.

## Method

This is #73's method ([RESULTS-smoothing.md](RESULTS-smoothing.md)), unchanged:
- a fast full-range move during a sine (220 Hz, 1 V and 8 V peak at the stage input) and during silence;
- 0.1 s into 0.3 s of signal at 48 kHz, host blocks of 64;
- worst step = max |r[n] − r[n−1]| with r = y − y_ref at the base rate;
- max |y − ref| reported beside it;
- the same block sizes (16 / 64 / 512);
- the same limits.

The issue asks to start from the 12AX7 figures and to record any change. The limits are #73's `LIMIT_STEP_SILENCE`
(0.3 mV), `LIMIT_STEP_SINE` (20 mV) and `MIN_STEP_REDUCTION` (200× core, 30× plugin). **They are unchanged for
everything except a mode switch with a signal**: bias moves, filter changes, Drive / Output, and a mode switch in
silence keep them. One reading is recorded: the reduction ratio is required only where the unsmoothed change itself
exceeds the step limit. In silence a filter change or a mode change has nothing to step, and both methods then
measure 1e-25 V of rounding.

**The change (decision map-161-one-voice-switch-loosen-73: Michael, PR #161, 1 Dec 2026, "Let's loosen the constraint
for switching and switch with one voice").** A mode switch with a signal has its own limits, `LIMIT_SWITCH_STEP_SINE` =
0.5 V at the stage output (7.81e-3 FS at the plugin then; 5.12e-2 FS since #181) and `MIN_SWITCH_REDUCTION_HARD` = 2× against the hard switch:
- 0.5 V covers the one-voice switch's reported 0.023–0.23 V (PR #161, round 1) with a 2.2× margin. This branch's
  defaults measure 0.024–0.132 V over every pair, both biases, standard and hq: a 3.8× margin.
- 2× against the hard switch: the measured minimum is 3.17× (P2 → P1 at 0.45 mA), a 1.6× margin. #73's 200× is the
  ratio of a continuous move to a single swap, which a discrete switch with a linear bridge does not reach.

**References.**
- *Bias* (`live_ref_6as6.h`, `bias_reference`): the same 20 ms line in mA, with an exact pack at every internal sample.
  Each pack is built at the Rk that draws its bias to 1e-14 in log Ik: a secant on the source-stepped DC solve that
  Brent uses, then `build_pack_at_rk`. Each pack is adopted keeping the absolute capacitor histories (`adopt_pack`),
  and the stage runs with its own resampler. This reference is independent of the bias line, its table and its rest
  maps. Unsmoothed: one exact pack (`build_pack`) adopted at the block boundary.
- *Mode* (`crossfade`), *always running*: (1 − w) A + w B, where A and B are the two modes each run continuously
  from the start and w rises linearly over the switch's whole span (27.5 ms from the switch). This is the best any
  switch could do. The unsmoothed baselines are a hard switch to B′ (the new mode started from its operating point)
  at the block boundary, and the engine's pre-#115 behaviour: a 5 ms fade-out, a swap to a B′ started then, and a 5 ms
  fade-in.
- *Filter*: the ideal crossfade of the two positions at the internal rate, where `PostFilter` mixes them. It uses two
  stages run through `process_internal`, mixed with weight min(1, (t + 1)/n), and one decimator. Unsmoothed: the
  same with the weight stepped at the switch.

## Bias: the bias line, per internal sample

`dk6as6_core.h`, section "live bias": `BiasLine`, `build_line`, `StageT::line_plan` / `line_follow`.

- **Matrices.** As in the 12AX7 stage, Rk is the one resistor from the cathode to ground. By Sherman–Morrison every
  AC matrix A..K is affine in β(g) = dg / (1 + dg Si(g0)[k][k]). The packs at the two ends of the mode's range
  (exact, `build_pack`) give the matrices at any Rk. Measured against `build_pack` at Brent's Rk, at ten biases per
  mode: 4.7e-12 relative (tolerance `TOL_COEF` = 1e-10, the 6AS6 core's).
- **Rest constants: on the DC network, not from (I − A)⁻¹.** The first build of this PR took x0 = (I − A)⁻¹ (B s + C i0)
  from the trapezoidal matrices, as #73 does. On the 6AS6 stage that is ill-conditioned: Cout's τ = 0.127 s at
  384 kHz puts an eigenvalue of A within 2e-5 of 1. The operating point came out up to 2.7e-5 V from `build_pack`'s
  (scratch run, 27 Nov). The DC network has Rk as the same rank-one term, with its own Si. So the DC node voltages for
  given valve currents i0, and with them x0 = Gx Nx nodes, v0, p_dc and y_dc, are affine in a DC weight β_dc
  (`BiasLine::rest`). Against `build_pack`: 3.3e-10 V / mA.
- **Rk(Ik).** A 65-node table, uniform in log Rk, interpolates log Rk against log Ik with a cubic Hermite. Its error
  is 1.3e-6 relative in Rk (worst in T, where Rk spans 4.1–80 kΩ), against Brent. `BiasLine::exact()` refines it on
  the audio thread: Newton on log Rk, each step one DC solve (the stage's solver on the DC network at full supply,
  warm-started from the table's currents). It takes at most 3 steps and lands at 4.2e-14 relative to Brent's Rk; the
  operating point agrees with `build_pack`'s to 3.3e-10 V / mA. A move plans its end point with `exact()` and corrects
  the table's Rk linearly along the move, so the move starts on the running pack's Rk and lands on the exact one.
  There is no jump at either end.
- **Why per internal sample.** The 6AS6 stage has no cathode bypass capacitor, so Rk is directly in the signal path:
  a step of Rk steps the output at once. In the 12AX7 stage Ck smooths it, and #73 updates per base sample. An
  earlier build of this PR updated the 6AS6 line per base sample, as #73 does, and stepped by 17–64 mV on these moves
  (scratch run, 27 Nov): over the 20 mV sine limit, and 100× over the silence limit. One pack per internal sample
  removes that. Within a base sample the bias steps linearly, as in the reference.
- **The ramp** (`LiveStage`): `set_bias()` is read once per block and ramps linearly over 20 ms of base-rate time
  (#73's, and the wrapper's Drive / Output ramps). A new target re-plans the ramp from where it is. The ramp runs in
  the union of the modes' ranges (0.1–0.6 mA), and each voice clamps it to its own mode: T stops at the plugin's
  0.5 mA cap (#114 / #132), so a T stage asked for 0.6 mA runs at 0.5 mA. `reset()` jumps to the target.
- **At rest after a move** (then `reset()`), against a stage prepared at the target, on a 2 V sine: 3.6e-7 V
  (`TOL_BUILT_ABS` = 1e-5 V).

### Fast full-range moves, core (`test_live_6as6`)

Standard 8×, 48 kHz, 20 ms. Each cell is the worst step, with max |y − ref| and the unsmoothed swap in brackets.

| mode | move | silence | 1 V sine | 8 V sine | the move itself (vs constant bias) |
|---|---|---|---|---|---|
| P1 | 0.1 → 0.6 mA | 0.45 µV (2.9 µV; 46.5 V) | 0.50 µV (3.2 µV; 39.2 V) | 0.45 µV (3.1 µV; 2.45 V) | 58–106 V |
| P1 | 0.6 → 0.1 mA | 0.43 µV (4.5 µV; 44.9 V) | 0.37 µV (4.5 µV; 38.1 V) | 0.25 µV (4.3 µV; 2.37 V) | 56–100 V |
| T | 0.1 → 0.5 mA | 63.5 µV (225 µV; 73.4 V) | 74.5 µV (263 µV; 64.9 V) | 45.7 µV (91 µV; 15.8 V) | 91–136 V |
| T | 0.5 → 0.1 mA | 60.6 µV (200 µV; 62.3 V) | 51.0 µV (171 µV; 54.3 V) | 38.8 µV (74 µV; 2.48 V) | 81–126 V |
| P2 (experimental) | 0.1 → 0.6 mA | 0.26 µV (5.5 µV; 29.4 V) | — | 0.10 µV (11.6 µV; 1.83 V) | 36–39 V |
| P2 (experimental) | 0.6 → 0.1 mA | 0.24 µV (1.6 µV; 27.8 V) | — | 0.12 µV (0.56 µV; 1.80 V) | 35–38 V |

HQ 16× (`--hq`, the same 18 moves with P2 at 1 V too): the worst step is 68.9 µV in silence and 80.7 µV with a sine
(both T), at least 63 930× below the unsmoothed swap. P1 and P2 are ≤ 0.51 µV. At rest against a prepared stage the
difference is 3.9e-7 V. The line's matrices are within 6.4e-12 relative and its rest constants within 4.1e-10 V / mA.

- Every limit is met. The worst cases are T's: 74.5 µV against 20 mV with a sine, and 63.5 µV against 300 µV in
  silence (4.7× margin). Every move beats its unsmoothed swap by at least 63 849×.
- T's residual is the table's mid-move Rk error (1.3e-6 relative). It is smooth, and the ends are exact. P1 and P2
  are at the 1e-7 V level.
- **The thump stays.** A full-range bias move in 20 ms moves the stage output by 36–136 V (0.56–2.1 FS at Output 1).
  This is the circuit's own operating-point transient, as #73 found on the 12AX7 path, and it is in the continuous
  reference. It is larger here than on the 12AX7 path (22–36 V): the 6AS6 bias range spans 6×, against the 12AX7's
  4× Rk range, and there is no Ck. A slower host move shrinks it.

## Mode: one voice and a linear bridge

`LiveStage`: one `StageT` voice per channel. The bias lines of all three modes are built once per slot
(`build_lines`) and shared by both channels.

1. While no switch runs, the stage tracks the **bridge's gain** g: the least-squares gain of its output against its
   input delayed by the stage's latency (and multiplied by the drive). It uses leaky sums over 20 ms, three
   multiply-adds per sample.
2. `set_mode()` is read once per block. A switch freezes g, and the old mode **fades out** over 2.5 ms into the bridge,
   g · x[n − latency], a linear stand-in for the stage. At 1 V, P1 is −9.8 to −11.9, T −12.9 to −15.2, and P2 +1.19
   at 0.6 mA. **The gain is used only where the fit means something** (`LIVE_BRIDGE_MIN_RMS`, `LIVE_BRIDGE_MIN_R2`;
   PR #161 review, round 2):
   - the input's RMS over the window is at least 1 mV at the stage (−60 dBFS at Drive 1);
   - the input explains the output: the squared correlation R² of output and delayed input is at least 0.5;
   - and, independently of both, the gain is one the stage can have: |g| ≤ 20 × the output gain
     (`LIVE_BRIDGE_MAX_GAIN`; review round 3). The stage's largest small-signal gain is 15.15 (T at its 0.5 mA cap),
     measured over P1 / T / P2, 0.1–0.6 mA, 10 Hz–15 kHz and 1 mV–8 V (LS fit of a steady sine, standard, 48 kHz;
     scratch run, 1 Dec 2026). 20 leaves a 1.3× margin. A fit above it is contamination, not gain, so it is rejected,
     not clamped. Whatever the fit, the bridge is then at most 20 × the input.

   Otherwise g = 0 and the bridge is silent for that switch. The old mode fades out to silence, and the new mode fades
   in from it. In the matrix below that happens for P2 at 0.45 mA at 1 V (R² < 0.5: P2 is the most distorted mode)
   and for P2 at 8 V; P1 and T keep their gains.
3. The same voice is then installed at the new mode and the current bias (`install_line`: a pack copy and `exact()`,
   bounded at 6 Newton steps of one DC solve each; no matrix build). It runs 5 ms on the live input behind the
   **bridge**, with its output discarded, so its resampler and fast valve states fill.
4. The bridge **fades into** the new mode over 20 ms.

A bias ramp that is running moves the voice throughout. A mode change during a switch waits for it to finish (at most
27.5 ms). **The CPU of a switch is the stage's**, plus a delay-line read and a multiply per sample: there is never a
second voice ("Realtime and cost").

**Why this design.** The first design crossfaded two voices: the new mode warmed up for 10 ms at zero weight, then a
20 ms crossfade. Against "always running" it met #73's 20 mV limit at 1 V (5.3e-4 V). But it ran two voices for 30 ms,
twice the stage's CPU, and on this M1 in stereo at Standard that overran every callback of a switch (133–208 % of a
64-sample period; PR #161, review round 1). Michael chose one voice and a loosened switch limit (1 Dec 2026). The
alternatives:
- A hard switch steps by 7.7–11.6 V at 1 V and by 18–86 V at 8 V.
- The engine's pre-#115 5 ms fade-out / fade-in dips the output to silence for 10 ms and fades in a cold stage.
- A topology morph ("source stepping") would move the anode's operating point and so thump through Cout, by tens of
  volts, like the bias thump.

The bridge has no silence and no thump. For 2.5 + 5 + 20 ms the output passes through a linear version of the stage,
so the distortion of both modes is partly missing there. That shows as the residual below, smooth rather than a step.

### Core results (`test_live_6as6`, all six ordered pairs, 0.45 and 0.6 mA, standard and hq)

| signal | against always running | hard switch | 5 ms fade out / in | limit |
|---|---|---|---|---|
| silence | ≤ 1.4e-12 V | 6.6e-13–1.9e-10 V | ≤ 1.4e-12 V | 3e-4 V (#73) |
| 1 V sine | 0.024–0.132 V (max \|y − ref\| ≤ 4.8 V) | 0.30–11.6 V (≥ 3.17×) | 0.47–3.0 V (≥ 5.1×) | 0.5 V and 2× against the hard switch (the switch's own) |
| 8 V sine | 0.84–2.26 V (max \|y − ref\| ≤ 43.9 V) | 17.7–86 V | 7.6–18.8 V | reported (Michael, 27 Nov 2026) |

- At 1 V the worst cases involve P2 (0.132 V, P2 → T at 0.6 mA). P2's output is small (bridge gain about +1, against
  −10 to −15 in P1 and T, or 0 where the fit is not trusted), so the fade-in from the bridge has the whole level change
  to make.
- The hard switch out of P2 is mild (0.30–0.45 V) because the new mode, started cold, fills its resampler from zero:
  its onset is a ramp, not a step. That is where the 3.17× minimum is (P2 → P1 at 0.6 mA, standard; HQ 3.45×).
- These figures are the same before and after the fit gate. Silencing P2's bridge at 0.45 mA lowered its worst steps
  (P2 → P1 0.093 → 0.073 V, P2 → T 0.111 → 0.090 V).

**The bridge under a quiet input and a Bias thump** (`test_live_6as6` section 4b, `smoothing_test`; the reviewer's cases
in review rounds 2 and 3):
- The input is a 220 Hz sine at a quiet level a0. Bias moves 0.45 → 0.6 mA at sample 1024; its thump is tens of volts,
  which the quiet input does not explain. P1 → T is requested at 2048, while the sine fades in to 0.9 V (0.9 FS) over
  128 samples.
- Without the gate, the fit read the thump as gain: g = 117 at a0 = 0.01 V, 1 270 at 0.001 V, 12 800 at 1e-4 V. The
  switch then put out 105 V, 1 140 V and 11 500 V (17.8 FS at 0.001 FS through the plugin, the reviewer's figure),
  with steps up to 331 V.
- With the gate, every case uses a silent bridge (R² 0.0002–0.01). The switched output peaks at 15.3–15.5 V core and
  0.24 FS plugin, against 25.2 V and 0.394 FS for the held modes, and its worst step stays at the held modes' (0.393
  against 0.395 V core; 6.1e-3 against 6.2e-3 FS plugin).
- Checked at a0 = 1e-4, 1e-3, 1e-2 and 0.1 V (core) and 1e-4 to 1e-2 FS (plugin, stereo). The limits: the switched peak
  within 1.1× the larger held mode's, and the worst step within theirs plus the switch's step limit.
- The RMS and R² guards both matter at 220 Hz. At a0 = 0.01 the input clears the RMS floor (6.6 mV), and only R²
  (0.008) rejects the fit.
- **At low frequencies they are not enough** (round 3). Over the 20 ms window a 20 Hz input correlates with the
  thump. At a0 = 0.003 V the fit passed both (R² 0.678, 2.17 mV RMS) with g = 3 170, and the switch put out 1.59 kV
  (24.7 FS through the plugin, the reviewer's figure). The gain cap rejects it. The regression now includes 20 Hz at
  a0 = 0.001, 0.003 and 0.01, P1 → T and T → P1 (core), and the reviewer's stereo engine case: 0.24 FS against
  0.352 FS held, worst step 2.3e-3 FS against 1.4e-3 + 7.8e-3 FS.
- An adversarial sweep (`test_live_6as6 --bridge-sweep`, standard: 10 Hz–1 kHz × a0 = 1e-4–0.1 V × every mode pair,
  420 cases) finds none over the limits; the worst switched peak is 0.81× the held modes'. Without the cap, 46 of
  the 420 fail, all at 10 and 20 Hz, up to 70× the held peak.
- At 8 V the residual adds the new mode's own settling, as measured for the two-voice design (27 Nov 2026). The
  circuit's coupling and grid-leak states (Cout (Ra + Rl) = 0.127 s, the grid-leak charge on Cin) take ~0.1–0.3 s to
  reach where an always-running mode is. The same mode started at any instant, with no switch at all, shows a worst
  step of 1.29–1.88 V against itself always running. Per Michael's decision of 27 Nov 2026, it is reported, not
  asserted.

**Option sweep** (`test_live_6as6 --options`; worst step against always running over P1 ↔ T, P1 ↔ P2 and T ↔ P2
at 0.45 mA, standard; 1 Dec 2026). The rows are fade-out / bridge / fade-in:

| fade-out | bridge | fade-in | 1 V | min × below the hard switch, 1 V | 8 V | switch time |
|---|---|---|---|---|---|---|
| 2.5 ms | 0 | 20 ms | 0.28 V | 1.6× | 1.90 V | 22.5 ms |
| 2.5 ms | 5 ms | 10 ms | 0.161 V | 2.3× | 1.87 V | 17.5 ms |
| **2.5 ms** | **5 ms** | **20 ms** | **0.111 V** | **3.2×** | **1.71 V** | **27.5 ms** |
| 2.5 ms | 10 ms | 20 ms | 0.152 V | 2.4× | 1.75 V | 32.5 ms |
| 5 ms | 5 ms | 20 ms | 0.139 V | 2.6× | 1.76 V | 30 ms |
| 5 ms | 10 ms | 10 ms | 0.238 V | 1.6× | 1.96 V | 25 ms |
| 10 ms | 10 ms | 10 ms | 0.271 V | 1.5× | 2.15 V | 30 ms |
| 5 ms | 0 | 10 ms | 1.17 V | 0.3× | 8.37 V | 15 ms |

- Without a bridge the new mode's onset (its resampler filling from zero) is faded in, which is worse than a hard
  switch.
- A short fade-out and bridge spend less time on the linear stand-in, and a long fade-in spreads the level change.
- 2.5 / 5 / 20 ms is the default. It halves the worst step of the 5 / 10 / 10 ms first pick (0.238 V), and both lie
  inside the reported 0.023–0.23 V.

**The two-voice design's numbers, kept for the record** (27 Nov 2026, the default run; superseded for CPU):
- Against always running: silence 2.2e-13 V; 1 V 7.3e-5–5.3e-4 V (at least 1 596× below the hard switch over the full
  run); 8 V 0.015–2.0 V.
- What the switch itself added: 1.3e-8 V.
- Carrying the old voice's Cin charge or capacitor deviations into the new voice did not help (1.39 V at 8 V either
  way).

## Filter

There is no change: #103's `PostFilter` already runs both filters all the time and crossfades its output linearly
over 15 ms at the internal rate. Against the ideal internal-rate crossfade it is exact to rounding (2.1e-14 V). A hard
switch steps by 1.4–30 V on a 3150 Hz tone. When a mode switch re-installs the voice, the voice starts settled at the
requested position.

## Drive and Output

These are unchanged: the wrapper's 20 ms per-sample ramps, with Drive applied before the stage and so before its
upsampler. There is no measured reason to change them, and through the 6AS6 path they are bit-equal to the ideal
ramps (0 FS). The aliasing check of `plugin/tests/smoothing_test.cpp` now runs on the 6AS6 path too. Drive moves
1 → 8 on a 0.9 FS tone, and the base-rate ramp is compared with the same ramp per internal sample after the
upsampler:

| tone | 12AX7 path (#73) | 6AS6 path | an unsmoothed jump, 6AS6 |
|---|---|---|---|
| 1037 Hz | −114.4 dB | −115.2 dB | −14.0 dB |
| 9037 Hz | −108.9 dB | −115.4 dB | −14.1 dB |
| 19037 Hz | −99.5 dB | −107.0 dB | −14.1 dB |

The limit is −90 dB in band (#73's, unchanged).

## Through the plugin (`plugin/tests/smoothing_test.cpp`, section 5)

The engine runs in stereo (L 220 Hz, R 330 Hz at 0.7×, 0.9 FS), standard, 48 kHz, host blocks of 64, with host
steps at sample 5120. Each value is the worst step over both channels, in FS at the plugin output, against references
built per channel from the direct core. The limits are the plugin's #73 limits (the core limits through 1/64 FS per
volt), except a mode switch with a signal, which has the switch's own (0.5 V / 64 = 7.81e-3 FS, and 2× against the
hard switch).

| change | silence | sine, Drive 1 | sine, Drive 8 | unsmoothed | limit |
|---|---|---|---|---|---|
| P1 Bias 0.1 ↔ 0.6 mA | 6.0e-8 FS | 1.2e-7 FS | 1.2e-7 FS | 0.70–1.27 FS | 4.69e-6 / 3.13e-4 FS |
| T Bias 0.1 ↔ 0.5 mA | 9.5e-7 FS | 1.1e-6 FS | — | 0.97–1.28 FS | same |
| Mode P1 ↔ T, P1 ↔ P2 (one voice), vs always running | ≤ 2.2e-14 FS | 3.4e-4–1.32e-3 FS (≥ 67.5× below the hard switch) | 0.011–0.023 FS (reported) | 0.085–0.84 FS (hard) | 4.69e-6 FS (#73) / 7.81e-3 FS and 2× (the switch's) |
| Drive 0 ↔ 8, Output 0 ↔ 4 | 0 | 0 | — | 0.34–0.62 FS | 1e-6 FS |

**Since #113** (PR #213, 27 Dec 2026) T caps at 0.35 mA. The live tests (`test_live_6as6`) and the plugin's
`map_smoothing_test` therefore move T over 0.1 ↔ 0.35 mA, and the plugin test runs the 6AS6 path at Eco, which is
8× at 48 kHz: the factor of these references and limits (Standard is 16× since #113). Both pass on PR #213's head.
The T rows below are the records of the 0.1 ↔ 0.5 mA range they were measured over.

**Since #181** the 6AS6 path's output map is 1/9.772 FS per volt, not 1/64, so every figure in FS in the table above
and below scales by 64 / 9.772 = 6.55× (+16.3 dB). The limits scale with it, because they are the same stage volts, so
the margins do not change. Rerun on 17 Dec 2026 (`map_smoothing_test`, Apple M1):
- P1 Bias: 4.8e-7 FS (one float rounding step at the larger output); T Bias: 6.2e-6–6.7e-6 FS in silence and
  5.7e-6–7.3e-6 FS with a sine. Limits 3.07e-5 / 2.05e-3 FS. A single swap is 4.6–8.4 FS.
- Mode at Drive 1: 2.2e-3–8.7e-3 FS (limit 5.12e-2 FS), still at least 67.5× below the hard switch. Mode at Drive 8:
  0.073–0.155 FS (reported).
- Drive / Output: 0 FS. The automation curve over block sizes differs by 0.144 FS (4.29 % of peak); the lag bound
  is 0.482 FS.
- `engine_test` 4c: after reset the stage nulls against the core prepared there to 1.19e-7 FS (limit 1e-6 FS,
  unchanged).

**Block sizes 16 / 64 / 512.**
- Drive, Bias, Output, Mode and Filter stepped together at sample 5120 give the same output bit for bit. In the core
  too: bias, mode and filter changes, including a re-plan mid-ramp and a mode change during a switch, are bit-exact.
- Every step happens at a base sample of the stream, never at a block boundary the host chose.
- An automation curve of Drive, Bias and Output differs between block sizes by 0.022 FS (4.3 % of peak). The lag
  bound, the same run with the curve read 512 samples late, is 0.074 FS, as #73 states its tolerance.

**Engine (`engine_test`, 4c).** A P1 → T and 0.45 → 0.35 mA change on the running stage lands within 40 ms of
audio (the switch takes 27.5 ms), without a build: `Engine::build_count()` is unchanged after the worker has polled many
times, and a quality change, the positive control, adds exactly one. It makes no allocation, lock or hooked syscall (the `rt_hooks` tripwire), and
after a reset it nulls against a core stage prepared there to 1.5e-8 FS. The existing live-switch section, run under
the hooks, now goes through the live path for every 6AS6 mode and bias change.

## Realtime and cost

- **No allocation, no lock, no syscall** in `LiveStage::process` / `Engine::process`. Allocations are counted in
  `test_live_6as6` and `smoothing_test`, and locks and syscalls through `rt_hooks` in `engine_test`: 0 everywhere.
- **Bounded work.**
  - Per internal sample of a bias move: a table lookup (a 6-step binary search and a Hermite) plus 280
    multiply-adds, 0.23–0.44 µs.
  - Per plan (a new target) and per voice install: `exact()`, 2.1–2.3 µs typical, at most 6 DC solves of at most
    3 × 50 Newton iterations.
  - Per mode switch: one voice install (as above) and, per sample, a delay-line write and read and a multiply for
    the bridge; while idle, three multiply-adds for the bridge's fit.
- **CPU while a bias ramp runs**, an informal ratio only: one line update is about 150 ns (table 32 ns, matrices
  85 ns, rest constants 30 ns; `-O2`, M1), so 8 per base sample add about 1.2 µs to the 5.5–9 µs of one base sample
  of the stage (1 V, standard). That is roughly +15–20 % for the 20 ms of the ramp, and nothing at rest. The first
  figure this file gave, 0.23–0.44 µs per update (+25–40 %), included loop overhead and was taken on a loaded machine.
- **Callback CPU around a mode switch** (`plugin/tests/switch_cpu.cpp`, `map_switch_cpu`; the round-1 review's
  measurement: 48 kHz, host blocks of 64 = 1.333 ms, stereo L 220 Hz 0.9 FS / R 330 Hz 0.63 FS, Drive 1 and 8, 30
  P1 ↔ T switches at 0.45 mA, thread CPU per `process()` call, median; 1 Dec 2026, load average 3–4):

  | | before switching | during a switch | during a switch with a bias ramp | callbacks over the period, switching |
  |---|---|---|---|---|
  | one voice (this design), Standard | 0.70 ms (52–53 %) | 0.69–0.70 ms (51–53 %) | 0.84–0.87 ms (63–65 %) | 0 of 630 (default thread); 0–11 of 630 with `--rt` |
  | two voices (the first design, 27 Nov), Standard | 0.91–1.03 ms (68–77 %) | 1.78–2.34 ms (133–176 %) | 2.20–2.78 ms (165–208 %) | 630 of 630 |

  - A switch costs what the stage costs. The rest of a switch callback is the bias ramp's line updates, when one
    runs.
  - `--rt` runs the thread under a Mach time-constraint policy and paces each call to its period, as an audio I/O
    thread runs. Its few overruns (1.4–2.3 ms) fall at unrelated points of a switch and also before any switch (1–2
    of 150 calls). They are scheduler jitter on this shared machine, not the switch.
  - The first version of the tool ran `--rt` without pacing. That measured the scheduler demoting a thread that
    overran its constraint (3.7 ms per call), not the engine, and those figures (PR #161, round 1) are withdrawn.
  - The stage itself measured 68–77 % on 27 Nov and 52–53 % on 1 Dec. The difference is the machine's load (load
    average 5–10, then 3–4), not the code.
  - HQ stereo takes 150–171 % of the period on this machine even without switching. That is the stage's own cost,
    #135's (fast maths, a lazier Jacobian, a two-lane stereo kernel), and was so before this PR.
- **Non-RT.** `build_lines` (three modes) takes about 11 ms on the M1 (20 ms on 1 Dec, under load). It runs on the
  worker for a quality or valve change, and in `Engine::prepare`; the plugin does it once per process and internal
  rate (`plugin/src/map_lines.h`).
- **Memory.** The engines of a process share one `Lines` (29 KB) per internal rate. A slot holds two `LiveStage` (one
  per channel, 29 KB each: one voice and the bridge's 512-sample delay line), on the heap, allocated once.

## NaN / inf and out-of-range values

- NaN / inf audio during a switch and a ramp gives finite output: the voice replaces non-finite input samples by 0 and
  recovers a non-finite state, as `Stage` does, and the bridge's delay line stores a non-finite driven input as 0.
- A finite input far outside any signal (PR #161 review, round 4). The case: the largest double in the core, or
  FLT_MAX through the plugin at Drive 8 and Output 4.
  - During a bridge with an accepted gain, the bridge's product overflowed to a non-finite output, though the held
    mode stayed finite. The bridge mix is now checked like the voice's own output: a non-finite sample is written as
    0 and counted (`bridge_nonfinite_outputs`).
  - While idle, the sample overflowed the fit's leaky sums, which never recover from inf / NaN, so every later bridge
    was silent. The sums now restart from 0 when they go non-finite: the next switch fitted −9.73 again.
  - The engine's conversion to the host's float is range-checked too. A value outside float's range is written as 0,
    as the cores do for their own float output, because an out-of-range double → float conversion is undefined.
  - Regressions: `test_live_6as6` (the largest double at sample 2248, during the bridge, and at 500, while idle;
    P1 → T at 2048) and `engine_test` 5b (the reviewer's stereo case). Every output is finite. Against the round-3
    core, both core cases fail.
- `set_bias()` ignores NaN / inf. A finite out-of-range bias is clamped to the union of the ranges, then to each
  mode's.
- `set_mode()` ignores values outside P1 / T / P2. The engine also clamps every target before passing it on.
- A failed voice install (not seen) keeps the old mode, counts it (`switch_failures`) and is not retried until the
  target changes. A failed end point of a bias plan keeps the bias where it is (`Stats::line_failures`).

## Out of scope (left)

- Valve and quality changes still go through the worker and the 5 ms fade-out / fade-in.
- The paths' different levels were #22; #181 matched them at the defaults (`plugin/README.md`, "Host full scale ↔
  volts").
- The T panel range beyond 0.5 mA is #132 / #146.

## Reproduce

```bash
cd prototypes/fullstage
c++ -std=c++17 -O2 -pthread -o test_live_6as6 cpp/test_live_6as6.cpp && ./test_live_6as6   # --hq, --options
python -m pytest -q cpp/tests/test_cpp_live_6as6.py
cd ../.. && cmake --build plugin/build --target map_smoothing_test map_engine_test \
  && plugin/build/bin/Release/map_smoothing_test && plugin/build/bin/Release/map_engine_test
```

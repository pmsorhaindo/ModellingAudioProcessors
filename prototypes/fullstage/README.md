# fullstage: one valve gain stage with its reactive parts

Goal: model a full common-cathode stage (coupling caps, bypassed cathode, plate load, grid current) so
bias shift, blocking and recovery come out of the circuit. The nodal DK method came first, then the 6AS6 stage and
the C++ core. A wave digital filter **reference** of the same stage (not the shipping core) is in `../wdf/` (#12); the plugin
and the C++ core do not depend on it.

| folder | what | status |
|---|---|---|
| `RESEARCH-numerics.md` | pitfalls and published fixes (NR robustness, DC init, aliasing, WDF multiport) | done |
| `spice/` | ngspice references: Koren 12AX7 (i) and Dempwolf–Zölzer (ii) on the same netlist, generated from `dk/circuit.VALUES` (#4) | done; settled 500 ms sine data, tight solver (#5) |
| `analysis.py` | shared measurements (DFT harmonics, THD, bias shift, recovery τ) | done |
| `dk/` | nodal DK prototype in Python/NumPy with streaming half-band resamplers, Drive/Bias/Output, quality settings hq 16× / standard 8× (default) / eco 4× + small-cap pre-warp | all tests pass in every setting (small-signal worst 0.013 / 0.052 / 0.054 dB; plain 4× fails with 0.21 dB from trapezoidal warping) — see `dk/RESULTS.md` |
| `dk6as6/`, `spice6as6/` | the 6AS6 stage (#26, values #102): HT 200 V, Ra 270k, unbypassed cathode rheostat solved for a target cathode current (0.1–0.6 mA, default 0.45 mA; knob law and bias meter #110), Distortion-switch modes (#111) P1 (default: g3 on the cathode, screen at Ec2 = 120 V), T (g2 + g3 strapped to the plate) and P2 (g3 to ground, our hypothesis), the fit6as6 `dual_control` law (#55); nodal DK in `dk6as6/` (reusing `dk/`'s resampler, stage controls and tolerances), its same-model ngspice references at 0.1–0.6 mA per mode in `spice6as6/` | g1 grid current on by default (#112): Dempwolf–Zölzer's 12AX7 grid law scaled by the fitted cathode-perveance ratio, **unvalidated for the 6AS6** (no sheet has grid-current data), a `grid_hardness` control (0 = the #111 stage, exactly). Supported envelope (`stage.SUPPORTED_MA`): P1 0.1–0.6 mA and T 0.1–0.5 mA stay in the law over #121's stimulus class and pass the 12AX7 criteria against same-model ngspice references with the grid current, at standard 8× and hq 16×, and the aliasing quality gate (which ends T at 0.5 mA); without grid current (`grid_hardness=0`) T only to 0.3 mA; P2 experimental only (opt-in), with its failing results recorded — see `dk6as6/RESULTS.md`, "Modes (#111)" and "Grid current (#112)" |
| `cpp/` | header-only realtime C++17 core of the 12AX7 DK stage (#19): fixed-size state, no allocation in `process()`, FTZ/DAZ guard, lock-free coefficient swap, #7 fallback, hq / standard / eco with the FIR resampler | reproduces `dk/results.json` in every setting (harmonics to 5.5e-8 dB, identical Newton histograms) — see `cpp/README.md` |
| `../wdf/` | WDF **reference** (#12), not the shipping core: R-type root with the triode's two ports (Werner et al., DAFx-15), reusing `dk/`'s values, triode, Newton, quality settings, resamplers and `dk.validate` | passes the DK criteria in every setting; same output as DK to ≤ 1e-7 V — see `../wdf/README.md` and `../wdf/RESULTS.md`. Kept for comparison; the plugin and the C++ core do not depend on it |
| `dk6as6/lpf.py` | the 6AS6 post-distortion low-pass (#103): linear 2-pole TPT SVF, Q 0.4277, Off / 4k / 7k (f0 5449 / 9535 Hz, S5 chart fit), decoupled from the plate, inside the oversampled block before decimation; crossfaded position changes | Python prototype; ≤ 0.064 dB / 0.29° from the analog prototype at 8×, float32 ≤ −131.5 dBc over 20 Hz–20 kHz, lower total alias energy than Off at every measured point above the analysis floor (settled, #102 stage, 0.1–0.6 mA) — see `dk6as6/RESULTS-lpf.md` (P1; T / P2 through the filter not measured). C++ port with the 6AS6 core (#104) |

**The 12AX7 stage's circuit values are example values, not Culture Vulture values** (`dk/circuit.VALUES`, the single
source for every ngspice netlist, which `spice/run_refs.py` generates; see `spice/README.md`). The 6AS6 stage's are
inferred from the manuals and datasheets in #102 (no public schematic); `dk6as6/RESULTS.md` lists each one with its
source and confidence.

## Process so far
1. Research the numerics → `RESEARCH-numerics.md`.
2. ngspice reference with Koren's 12AX7; rerun the sines for 500 ms so the caps settle → `spice/RESULTS.md`.
3. DK derivation (`dk/circuit.py`), Dempwolf–Zölzer triode with grid current (`dk/triode.py`),
   damped Newton (`dk/solver.py`), stage + oversampling + DC init (`dk/stage.py`).
4. A second ngspice reference using the DK model's own valve equations, to separate method error
   from valve-model error (`spice/run_refs.py`, `spice/models_dz/`).
5. Validation and tests against both (`dk/validate.py`, `dk/tests/`, `dk/RESULTS.md`).
6. Default oversampling raised from 4× to 8× (Michael's choice) to clear the 20 kHz small-signal target
   without touching tolerances; ~2× CPU.
7. Streaming half-band resamplers with reported latency (#14, `dk/resample.py`): linear-phase FIR by
   default, polyphase IIR allpass as the cheap option; `Stage.process` now works block by block.
8. Quality settings (#17): hq 16×, standard 8×, eco 4× with the valve capacitances pre-warped at the
   frequency that minimises the worst small-signal error (17.3 kHz); the resampler choice is separate.
9. Aliasing pass criterion (#6, `dk/aliasing.py`): offset-tone sweep 1037…19037 Hz at 2 V and 8 V against a
   64× ground truth, with a limit for each setting and resampler (worst case + 3 dB).
10. CI aliasing guard (#35, `dk/aliasing_guard.py`): a blocking `aliasing` CI job runs the lean subset for every
    setting × resampler at 2 V and 8 V. It fails over the absolute limit, and also on any regression of more than
    1.5 dB on any tone against its own committed baseline (`dk/aliasing_baseline.json`). Proven with
    deliberately degraded local changes,
    never committed (`dk/RESULTS.md`).
11. Netlists generated from `dk/circuit.VALUES` (#4): `spice/run_refs.py` builds every ngspice netlist from VALUES and
    the shared `SOLVER`; the hand-written `.cir` duplicates are gone, and `spice/tests/test_netlists.py` fails on any
    divergence. The regenerated references are bit-identical to the committed ones.
12. Cheaper triode evaluation (#16, `dk/triode.py`): each sigmoid reuses its softplus's exp(−|z|), and the derivative
    powers are sk^γ / sk and sg^ξ / sg, so `currents()` makes 6 libm calls instead of 10 (8 → 4 in the issue's count).
    Ig and Ia are unchanged bit for bit; the Jacobian moves by ≤ 4 ulps (`dk/tests/test_triode.py`). Measured with
    `dk/bench_triode.py` (`dk/RESULTS.md`).
13. Realtime C++ core (#19, `cpp/dk_core.h`): a header-only port of the stage, checked against vectors exported from
    the Python stage, bit for bit against the live solver and triode, and by running `dk.validate` on it
    (`cpp/README.md`). libm stays the default math (fast is 0.94–1.21× in the full process(), #18).

## Run
```bash
cd prototypes/fullstage
bash spice/models/fetch_models.sh                  # Koren model (not redistributed)
bash spice/build_ngspice.sh                        # Apple Silicon: native ngspice 41 (#126); elsewhere
                                                   # ln -s /path/to/ngspice-env .ngenv, or set NGSPICE
python spice/run_refs.py                           # regenerates spice/reference_{koren,dz}.json (~2 min)
python spice/run_refs.py --write-netlist           # rewrites the GENERATED spice/stage_12ax7.cir (no ngspice)
python -m dk.validate                              # -> dk/results.json (~6 min on 8 cores; all settings + aliasing sweep)
python -m dk.aliasing                              # regenerates the 64x aliasing ground truth (~11 min on 8 cores)
python -m pytest -q                                # dk/tests + spice/tests (netlists vs VALUES, #4)
python -m pytest -q -n auto --dist loadgroup       # the same on every core, as CI runs it (-n 2 on a shared machine)
python -m dk.kernel                                # which per-sample loop runs here: compiled (dk/kernel.c) or Python, and why
python -m dk.aliasing_guard                        # CI aliasing guard: limits + baseline ratchet (~8 s on 8 cores)
python -m dk.aliasing_guard --fs 44100              # #96: separate FIR budget and baseline at 44.1 kHz
python -m dk.bench_triode                          # #16: triode eval before/after, Python + C (gcc) -> dk/bench_triode.json (~5 s)
python -m pytest -q cpp/tests                      # #19: C++ core vs the Python stage (needs a C++17 compiler; ~20 s)
python spice6as6/run_refs.py                       # 6AS6: regenerates spice6as6/reference_{dual_{0.1,0.25,0.45,0.6}mA,r51_0.45mA}.json
python spice6as6/run_refs.py dual/T dual/P2        # 6AS6 modes (#111): spice6as6/reference_dual_{T,P2}_{0.1,0.25,0.45,0.6}mA.json
python spice6as6/run_refs.py --convergence dual    # 6AS6: TIGHT rerun of the dual references -> spice6as6/convergence_*.json
python spice6as6/run_refs.py --convergence dual/P2  # 6AS6 modes; dual/T skips T 0.1-0.35 (TIGHT aborts at t = 0) and 0.6 mA (#125)
python spice6as6/run_refs.py --convergence-step    # #125: T 0.1 / 0.25 / 0.35 mA, time-step-only check (NOT full TIGHT) -> convergence_dual_T_*mA_step.json
python -m dk6as6.validate                          # 6AS6: -> dk6as6/results.json (P1: standard, hq at 0.1 / 0.25 / 0.45 / 0.6 mA; plain 4x), results_{T,P2}.json
python spice6as6/run_refs.py --split 6 dualg dualg/T  # 6AS6 with grid current (#112): reference_dualg[_T]_*mA.json, main split into 6 ngspice calls
python -m dk6as6.validate --grid --workers 8       # 6AS6 with grid current (#112, the default stage): -> results_grid[_T].json
python -m dk6as6.grid                              # 6AS6 grid current (#112): static Ig-Vgk vs ngspice, envelope, burst / THD tables -> dk6as6/grid.json
python -m dk6as6.envelope --grid                   # 6AS6 grid current (#112): #121's stimulus class with grid current -> dk6as6/envelope_grid.json
python -m dk6as6.compare_fits                      # 6AS6: #51 vs #55 harmonics -> dk6as6/fit_comparison.json
python -m dk6as6.bias_sweep                        # 6AS6: Rk, gain, THD at 3 V out over 0.1-0.6 mA, knob law, Newton -> dk6as6/bias_sweep.json
python -m dk6as6.aliasing                          # 6AS6: aliasing sweep at 0.1 / 0.25 / 0.45 / 0.6 mA per mode -> dk6as6/aliasing[_{T,P2}].json
python -m dk6as6.aliasing --grid --modes P1 T     # 6AS6 with grid current (#112) -> dk6as6/aliasing_grid[_T].json
python -m dk6as6.modes                             # 6AS6 modes (#111): DC, harmonics, P2 traits, fit-range swings -> dk6as6/modes.json
```

### Aliasing guard and its baseline (#35)
The `aliasing` CI job runs `python -m dk.aliasing_guard` at 48 kHz, then `--fs 44100` for the 11-point FIR subset.
At 48 kHz, for each setting / resampler / drive / requested tone it fails if that tone's
total is over `aliasing.LIMIT_DBC`, or if it is more than **1.5 dB** worse than its own recorded value in
`dk/aliasing_baseline.json`
(`aliasing_guard.TOLERANCE_DB`), even under the limit. More than 1.5 dB better passes, with a note to update the
baseline. The job writes a per-tone table to the run's step summary and uploads `aliasing_guard_results.json` as
the `aliasing-guard-results` artifact.

44.1 kHz uses `aliasing.LIMIT_DBC_44100`, `CI_TONES_44100`, and `dk/aliasing_baseline_44100.json`, with the same
1.5 dB per-tone ratchet and shared loader/writer/comparison code. The first FIR half-band has 215 taps at this rate,
retaining 127 at every other rate. The
[derivation, experiments and costs](dk/RESULTS.md#441-khz-aliasing-96) explain the rate-specific internal-folding
budget; it is not an audibility claim. Baseline updates select only the requested rate: add `--fs 44100` to
`--update-baseline --reason "..."`. A baseline for another rate is refused.

Baselines use `format_version: 2`: `values[setting]["tones"][requested_tone]` stores that point's unrounded
`total_dbc` and actual coherent `f_hz`. The JSON tone key is the requested integer frequency as a string;
the actual short-window bin can differ. Every configured point gets its own comparison, including
non-worst tones. Missing measurements/baseline points and mismatched coherent frequencies fail.

Old single-value baselines are rejected before DSP runs, even with `--update-baseline`. To migrate, measure
into a new file, review it, then replace the rate's committed baseline (repeat for each rate):

```bash
python -m dk.aliasing_guard --fs 44100 --baseline new-baseline.json --update-baseline --reason "Per-tone baseline migration"
# Review new-baseline.json, then replace dk/aliasing_baseline_44100.json.
```

To change the baseline on purpose (an intended trade-off, or locking in an improvement):
```bash
python -m dk.aliasing_guard --update-baseline --reason "first FIR half-band 127 -> 159 taps: 2 V floor 4 dB lower"
git commit -m "Aliasing baseline: <the same reason>" dk/aliasing_baseline.json
```
The reason is stored in the baseline JSON. **Put the same reason in the commit message**, so `git log
dk/aliasing_baseline.json` tells you why each change was made. The update requires all configured points to be measured and within their existing absolute limits.
**The per-sample loop.** The Python loops of `dk/stage.py` and `dk6as6/stage.py` define the stages. With a C compiler
on PATH they run as a compiled transcription, `dk/kernel.c`, which is bit-identical and 33–37× faster per stage
(`dk/kernel.py`; [checks and timings](dk/RESULTS.md#compiled-per-sample-loop)). It is checked against Python in every
process and falls back to it by itself. `DK_KERNEL=off` runs the Python only: use it when you change a stage, a solver or
a valve law, and then make the same change in `kernel.c`. The end of a pytest run says which loop was used.

Python needs numpy and scipy (see `../valvelab/requirements.txt`). Plots are not committed (the
connector used for commits only accepts text); `results.json` carries the numbers.

## Parameters (our choices)
- **Drive**: linear gain on the input voltage. **Output**: linear gain on the output.
- **Bias**: scales the cathode resistor Rk (1.0 = 1.5 kΩ). It is a set-before-processing control here
  (rebuilds matrices and re-solves the operating point). The C++ core ramps it without a rebuild (#73,
  [cpp/RESULTS-smoothing.md](cpp/RESULTS-smoothing.md)).

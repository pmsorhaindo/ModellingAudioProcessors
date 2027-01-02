# ModellingAudioProcessors
Research and C/C++ implementations of analog audio processor models. The first target is a fast valve saturator
plugin (AU / VST3) *inspired by* the Thermionic Culture Vulture.

It is not an emulation of that unit, and nothing here is measured from one. No schematic is public, so the circuit
values are example values (`prototypes/fullstage/dk/circuit.py` says where each one comes from). The product name
will not use a brand or device name.

## Structure
| path | what |
|---|---|
| `references/` | manuals, datasheets and modelling papers (links; free author copies where found) |
| `prototypes/valvelab/` | static valve-stage lab: Koren / Dempwolf models, bias vs harmonics, ADAA vs oversampling, C benchmark |
| `prototypes/fit6as6/` | our 6AS6 pentode model, fitted to the Raytheon 1960 datasheet curves (the dual-control g3 law is our own empirical model), verified in ngspice |
| `prototypes/research/` | research notes: grid-current models, the panel controls of the unit that inspires the project, 6AS6 / 5725 datasheet survey |
| `prototypes/fullstage/` | one valve gain stage with its reactive parts: ngspice references, the nodal DK model in Python (`dk/`, `dk6as6/`), demo renders (`demo/`) |
| `prototypes/fullstage/cpp/` | **the realtime cores**: header-only C++17 ports of the 12AX7 stage (`dk_core.h`) and the 6AS6 stage (`dk6as6_core.h`), their tests and CPU benchmarks |
| `plugin/` | the AU v2 + VST 3 wrapper of those cores (code name Gyre), its build, tests and checks (`plugin/README.md`) |
| `docs/` | [Gyre v0.1 user manual](docs/gyre-user-manual.md) (and plain-text pre-release copy `docs/gyre-user-manual.txt`), [licensing and wrapper plan](docs/licensing-and-wrapper-plan.md) |
| `prototypes/wdf/` | **reference only**, not the shipping core: the same 12AX7 stage as a wave digital filter in Python (R-type root, triode solved by Newton), compared with the DK stage. The plugin does not depend on it |

## Status (23 Dec 2026)
The first test release, Gyre v0.1, is tracked in the
[v0.1 milestone][m1] ("v0.1 testable in Ableton").
Testing is in Ableton Live only; other hosts are out of scope for now (#182, closed 13 Dec 2026).

**Done** (merged on `main`)
- **12AX7 model.** One 12AX7 common-cathode stage (nodal DK method, Dempwolf–Zölzer triode with grid current),
  checked against an ngspice reference that runs the same valve equations. Three quality settings: hq 16×, standard
  8× (default) and eco 4× with pre-warped valve capacitances. All three pass every criterion; the worst small-signal
  error over 20 Hz–20 kHz is 0.013 / 0.052 / 0.054 dB (`prototypes/fullstage/dk/RESULTS.md`).
- **12AX7 C++ core** (`prototypes/fullstage/cpp/README.md`). No allocation or locks in `process()`, lock-free
  coefficient swap, denormal guard, reported latency, recovery from NaN / Inf audio and state (#137). It reproduces
  the Python stage's validation results in every setting.
- **12AX7 CPU** (`prototypes/fullstage/cpp/BENCHMARK.md`, Apple M1, 48 kHz). One mono instance at standard 8× takes
  11.1–14.3 % of one core, depending on level and math path. A stereo instance (`StereoStage`, two SIMD lanes) costs
  1.25–1.35 × one mono instance with fast math and 1.57–1.67 × with libm; with the vectorised maths of #67 (the
  default with fast math) 1.13–1.21 ×. On the x86-64 Linux benchmark (#76) a stereo instance costs 1.37–1.55 × one
  mono instance with fast math and 1.38–1.53 × with libm (both with the per-lane maths), and 1.27–1.43 × with the
  vector maths (fast).
- **Host sample rates** (#74, closed). The 12AX7 stage passes its reference criteria in Python and C++ at 44.1, 48,
  88.2, 96, 176.4 and 192 kHz with fixed factors (PR #95). At 44.1 kHz it runs a longer first FIR and has its own
  aliasing budget (#96, PR #98), which does not claim to meet every original 48 kHz limit. The 6AS6 stage's
  aliasing is measured and guarded at 44.1 and 48 kHz; its full ngspice comparison is at 48 kHz, with T-mode burst,
  blocking, recovery and THD checks also at 44.1 kHz (#131, `dk6as6/results_grid_bounds_T_44100.json`); and its C++
  tests prepare and process at the same six rates. What is still untested is under "Not done".
- **Aliasing guards.** Blocking CI jobs with a per-tone baseline ratchet: the 12AX7 stage at 48 and 44.1 kHz,
  against a pass criterion set from a 64× ground truth, and the 6AS6 stage, Python and C++, at 48 and 44.1 kHz. The
  C++ 6AS6 guard checks the offered quality tiers against #113's inaudibility criterion (below).
- **6AS6 model** (`prototypes/fullstage/dk6as6/RESULTS.md`). A datasheet fit that covers the low-current region
  (`prototypes/fit6as6/README.md`), and a Python DK stage with the circuit values inferred in #102 (HT 200 V, Ra 270k,
  unbypassed cathode set by a target current over 0.1–0.6 mA), the T / P1 / P2 Distortion-switch wirings of #111
  (inferred), the post-distortion low-pass (#103), a borrowed, unvalidated g1 grid-current law (#112) and the k140
  resampler (#134). Its supported envelope, P1 at 0.1–0.6 mA and T at 0.1–0.35 mA with grid current (0.5 mA before #113), passes the 12AX7
  stage's criteria against same-model ngspice references at 48 kHz (T also at 44.1 kHz for burst, blocking,
  recovery and THD, nominal grid law and the #131 bounds). P2 is experimental only: a voiced mode, not
  sourced (#123, PR #179; #178).
- **6AS6 C++ core** (`prototypes/fullstage/cpp/README-6as6.md`, #104, PR #133). `dk6as6_core.h` reproduces the
  44 committed `dk6as6.validate` results (48 kHz, standard and hq) with the C++ core in place of the Python stage.
  `LiveStage` moves Bias and Mode on the audio thread without allocation or locks (#115, PR #161).
  Gyre's `LiveStereoStage` uses the two-lane kernel from PR #163 for live bias ramps and mode switches
  (#164, PR #192). The channels share the bias update and keep separate signal histories.
- **6AS6 CPU** ([live stereo measurements](prototypes/fullstage/cpp/RESULTS-cpu-6as6.md#live-stereo-in-gyre-164),
  Apple M1, 48 kHz, 64 frames). In the paced run, median steady-state CPU with Fast used 33–35% of the callback
  at 8× (Standard before #113, Eco since) and 70% at 16× (HQ before, Standard since). Exact used 54% and 109%
  respectively, exceeding the budget at 16×.
  The [earlier quiet-window measurements](prototypes/fullstage/cpp/m1_timing/README.md) cover two mono stages (#143).
- **Plugin** ([plugin guide](plugin/README.md), #22). The AU v2 and VST 3 builds of Gyre (#116) offer the
  6AS6 and stereo 12AX7 stages (#114). A new instance opens on 6AS6 at Standard, P1 0.45 mA, filter off
  (#143, PR #162), with Fast maths. Both paths share Drive, Output, Quality, Bypass and Valve. The 12AX7 has
  its own Bias control. On the 6AS6, Quality is a target internal rate (#113): Eco 8×, Standard 16×, HQ 32× at
  44.1 / 48 kHz, halved per doubling of the host rate. The 6AS6 has Bias (T capped at 0.35 mA), Mode (P2
  experimental only), Filter and
  **6AS6 Maths** (ID 9). Hosts can automate and save Fast (vector maths) or Exact (per-lane libm) without
  resetting the running stage. Older presets without the parameter load Fast. 6AS6 Bias and Mode change live,
  sample-aligned (#115). A 6AS6 instance that a host changes from mono to stereo without re-activating resets the
  right stage at the first stereo block (#183, PR #189). The engine test checks for no allocation, lock or listed
  syscall on the audio thread, and offline renders through both plugins null exactly against each path's C++ core.
  The host shows its generic parameter UI.
- **Reference level** (#181, PR #188; `plugin/README.md`, "Host full scale ↔ volts"). 0 dBFS at Drive 1 is 1 V at
  the stage input on both paths. Each path has its own output map (12AX7 1/64, 6AS6 1/9.772 full scale per volt), so
  at Drive 1 / Output 1 both defaults play small signals at unity (+0.07 dB, matched within 0.1 dB, checked through
  the VST 3 by `map_level_vst3`). Other 6AS6 biases and modes keep their own gain, and driven the 6AS6 path is louder
  (trim it with Output). Michael signed off the listening check on 27 Dec 2026. It is a chosen reference, not a
  calibration to hardware.
- **Plugin checks and install** (#140, #142). The macOS plugin CI job builds both bundles and runs the Steinberg
  validator, `auval` and pluginval at strictness 10 on pushes to `main`, ready PRs and manual dispatch; manual runs
  keep the bundles as Actions artifacts for seven days. `plugin/install.sh` installs a build locally, and
  `plugin/README.md` has an Ableton Live smoke checklist.
- **Factory presets** ([#144][i144]; `plugin/src/map_presets.h`). Six presets for auditioning: Init (the defaults above),
  four starting points from the user manual on both paths, and one P2 preset marked experimental. They are AU factory
  presets, a VST 3 program list and the editor's preset bar. A preset sets the sound and leaves Quality, Maths and Bypass
  alone; `map_presets_test` checks recall and state round trips in both formats.
- **User manual** (#185, PR #193). The tester-facing
  [Gyre v0.1 user manual and quick start](docs/gyre-user-manual.md), with a plain-text copy
  (`docs/gyre-user-manual.txt`) that manually dispatched CI plugin runs pack with each bundle.
- **WDF reference** (#12, `prototypes/wdf/README.md`, `prototypes/wdf/RESULTS.md`). A wave digital filter version of
  the 12AX7 stage, kept as a reference implementation for comparison, not as the shipping core. It passes the DK
  stage's criteria in every setting, with the same output as the DK stage to ≤ 7.4e-8 V. In Python it is 0.92–0.94×
  the DK stage's time per sample, and a bias change costs it 0.12× (no DC solve). The plugin and the C++ core do not
  depend on it.
- Research notes: [grid current](prototypes/research/grid-current.md),
  [panel controls](prototypes/research/culture-vulture-controls.md),
  [6AS6 datasheets](prototypes/research/6as6-datasheets.md).

**Not done** (see the issues)
- **Open v0.1 issues:** the tag-triggered public pre-release ([#141][i141]), the
  12AX7-only fallback build ([#145][i145]), the graphics and design track ([#105][i105]) and the 6AS6 aliasing
  decision ([#113][i113]; Michael settled it on 25 Dec 2026, and the quality tiers, the 0.35 mA T cap and the tier
  guard implement it).
- **Open v0.1 pull requests** (drafts, not merged): the v0.1 WebView editor, [PR #149][p149] (#105).
- **Aliasing.** On the 6AS6 path, at 44.1 and 48 kHz (88.2–192 kHz spot-checked; unlisted rates from 44.1 to 48 kHz
  measured; no claim below 44.1 kHz, #214), Standard (the default) meets #113's inaudibility criterion over the
  supported envelope for inputs below 20 kHz, HQ meets it with ≥ +18.46 dB to spare on #113's tone grid (`GRID_HZ`,
  29 tones from 1,037 to 19,997 Hz), and Eco does not (it is held to a measured-baseline ratchet);
  `prototypes/fullstage/dk6as6/RESULTS.md`, "Quality tiers (#113)".
  Above the grid's top tone HQ is not claimed: at 44.1 kHz, 19,999 Hz reads +18.33 dB (#217). Inputs between 20 kHz
  and Nyquist image into the audio band on both stages (#147).
- **Sample rates still untested:** the 6AS6 stage against ngspice at any rate but 48 kHz, apart from the T-mode checks
  at 44.1 kHz above, and its aliasing at any rate but 44.1 and 48 kHz (and #214's 44,101 / 46,000 / 47,999 Hz); rates
  other than the six listed above (the 12AX7 core's `prepare()` accepts any positive rate; the 6AS6 core's refuses host
  rates below about 1 kHz, where every tier is clamped to 32× and the plugin runs the 12AX7 path instead,
  `plugin/README.md`); and a live change of the host rate. The plugin's nulls ran at 44.1, 48 and 96 kHz.
- A working name, after which the IDs change (#75).
- P2 has no real-valve measurement behind it (#178).
- Octatrack effect-slot port: a cut-down table model (#23, open PR #92) and a DSP56300 cycle count (#24). Nothing has
  run on that hardware; by the estimate in `prototypes/fullstage/research/octatrack-budget.md` the full model does
  not fit a slot at any oversampling factor.

**CI**
- The Linux jobs (tests, the aliasing guards, ruff) run on pull requests (including drafts) and on pushes to main.
  The blocking macOS fullstage test on arm64 (#72, #85) runs only on pull requests that are ready for review and on
  manual dispatch; the blocking macOS plugin job (#22, #140) also runs on pushes to main. Both are skipped on draft
  PRs to save macOS minutes (#99). Open PRs as drafts while iterating; mark a PR ready for review to run the macOS
  jobs.

Nothing is signed with a developer identity or notarised; the builds carry ad-hoc signatures only
(`plugin/README.md`). The only publishing path is `.github/workflows/release.yml` (#141): pushing a `v*` tag builds and
checks both bundles as the plugin CI job does and publishes the zip and its SHA-256 file as a GitHub pre-release. A
manual dispatch of it is a dry run that keeps the files as a seven-day Actions artifact.

[m1]: https://github.com/pmsorhaindo/ModellingAudioProcessors/milestone/1
[i105]: https://github.com/pmsorhaindo/ModellingAudioProcessors/issues/105
[i113]: https://github.com/pmsorhaindo/ModellingAudioProcessors/issues/113
[i141]: https://github.com/pmsorhaindo/ModellingAudioProcessors/issues/141
[i144]: https://github.com/pmsorhaindo/ModellingAudioProcessors/issues/144
[i145]: https://github.com/pmsorhaindo/ModellingAudioProcessors/issues/145
[p149]: https://github.com/pmsorhaindo/ModellingAudioProcessors/pull/149

## Rules
- Circuit values in the prototypes are example values, not values from any commercial unit.
- No code, impulse responses or presets from commercial plugins.
- Third-party valve models and datasheets are fetched by scripts, not redistributed.

## Licence
The project's own code is MIT ([LICENSE](LICENSE)). Third-party SDKs keep their own licences; see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [docs/licensing-and-wrapper-plan.md](docs/licensing-and-wrapper-plan.md) (#22).

## Lint
CI runs `ruff check prototypes` (ruff 0.17.3; pyflakes and pycodestyle errors, 120 columns) as a blocking job. The
settings are in `ruff.toml`. To get the same check on every local commit, install the pre-commit hook once per
checkout: `pre-commit install` (pre-commit from Homebrew or pipx; `.pre-commit-config.yaml` pins the same ruff).
`pre-commit run --all-files` checks the whole tree.

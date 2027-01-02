# 6AS6 DK stage — the #102 circuit values, the #110 bias control, the #111 T / P1 / P2 modes and the #112 g1 grid current, validated against the same-model ngspice references (21 Nov 2026)

`python -m dk6as6.validate` → `results.json` (standard 8× and hq 16× at 0.1, 0.25, 0.45 and 0.6 mA; plain 4× at
0.45 mA for information); `python -m pytest -q dk6as6/tests spice6as6/tests` covers it (standard at all four currents,
hq at 0.1 and 0.6 mA, for CI time). **Standard (8×) and hq (16×) pass every criterion at all four currents**,
including the starved 0.1 mA, with the 12AX7 stage's criteria (`dk/validate.CRIT`, imported unchanged) against
reference (ii), ngspice running the same valve law. The bias control (#110) is in "Bias control" below; the Distortion switch's T / P1 / P2 wiring (#111) is in
"Modes (#111)" at the end (everything above it is P1, the default, unchanged by #111). History: #26 validated the same method on placeholder values
(the 12AX7 stage's passives, HT 300 V, Ra 100k, Rk 1.5k bypassed by 22 µF, g3 at 0 V); those are replaced here.

> **#104: the C++ port** (`cpp/dk6as6_core.h`, [cpp/README-6as6.md](../cpp/README-6as6.md)) reproduces every result
> file below through `dk6as6.validate` (`cpp/validate_cpp_6as6.py`, all 44 standard / hq settings: every criterion
> reads the same, every supported setting passes), with its own aliasing sweep and guard at 44.1 and 48 kHz.

> **#134: the stage's default resampler is #113's k140** (`stage.FIR = "k140"`, `stage.K140`; `Stage(fir="shipped")`
> keeps the earlier design). The validation records `results*.json` are re-run with it: every supported setting passes
> every criterion at standard and hq, as before. With the shipped FIR, P1 0.6 mA at 2 V and 44.1 kHz was over the
> aliasing gate from 19957 Hz up; with k140 it reads −162.9 dBc there (gate −118.3). The sweeps of the aliasing sections
> below (`aliasing*.json`, `lpf_aliasing.json`, `aliasing_quality.json`, `results_4x.json`, `resampler_study.json`)
> are the shipped-FIR records of #110–#113: the helpers that reproduce them name that design, and they are not re-run.
> `fit_comparison.json` (#102) was one too until #170, which regenerated it with k140 ("#51 vs #55 valve fit" below).
> The CI guard measures k140 ("Limits, baselines and the CI guard" below). Details:
> [cpp/README-6as6.md](../cpp/README-6as6.md), "Resampler" and "Antialiasing".

> **#167: the burst shift criterion compares the full-window shift at 29.0 ms** (`analysis.burst_shift`; CRIT
> unchanged). Before, it compared `min_vgk − rest`, which falls on the 30.0 ms sample in every reference, a window
> straddling the burst's end (1.6–14× the bias shift). Every committed record with a trajectory, the TIGHT checks and
> the ADAA research records, the C++ parity records and `fit_comparison.json` are rescored, and no status changed. The burst shift values quoted in the sections below
> are the records' at the time they were written, i.e. the straddle shift, except where marked #167: the P1 table
> under "Results vs criteria", the TIGHT tables, the #131 bound tables and the #154 grid-ADAA table. Current values and
> before / after: [dk/RESULTS.md](../dk/RESULTS.md), "Burst shift metric (#167)". The records keep the old number as
> `straddle_min_rel`.

> **#113 (Michael, 25 Dec 2026): the offered qualities are target internal rates** (Eco 8×, Standard 16×, HQ 32× at
> 44.1 / 48 kHz, scaled down at higher host rates) **and T with grid current is supported to 0.35 mA** (was 0.5).
> Standard meets the inaudibility criterion everywhere in the supported envelope for inputs below 20 kHz, HQ by
> ≥ +18.46 dB on the measured tone grid (`GRID_HZ`, up to 19,997 Hz; #217), Eco is held to a ratchet only: "Quality
> tiers (#113)" at the end. The "standard" / "hq" of the records below are the pre-#113 8× / 16× (`stage.QUALITY`).

> **#112: the default stage now models g1 grid current** (an unvalidated, borrowed Dempwolf–Zölzer law with a
> `grid_hardness` control; "Grid current (#112)" at the end). Every result above "Grid current (#112)" is the stage at
> `grid_hardness=0`, reproduced bit for bit. With grid current P1 is unchanged to rounding, and T is supported to
> 0.5 mA instead of 0.3 mA.
>
> **#131 (part a): bounds on that borrowed law.** DZ Table 1's other two measured 12AX7s (RSD-2, EHX-1), scaled the
> same way, are opt-in bounds (`Stage(grid_shape=...)`, experimental only); the default stays RSD-1, bit for bit.
> "Grid-current bounds (#131)" at the end has how far the T 0.45–0.6 mA results move.

## Circuit values (#102)
Copied from the #102 research pass
(https://github.com/pmsorhaindo/ModellingAudioProcessors/issues/102#issuecomment-7021775895, box lab
`lab/ohm/gyre-102-103`), with its source / inference labels. **No public schematic of the inspiring unit exists, so
every passive value here is inferred**; the topology claims rest on the manuals. Sources: S1 operating manual iss. 5
(2003), S2 Oct 2005 revision, S3 "Notes on principles and operation" (2010), S4 Mastering PLUS manual iss. 4, S5 Super 15
manual iss. 2 (2014), S6 UA plug-in manual, S7 SOS review (2003), S8 GroupDIY threads, S9 6AS6 / 5725 datasheets
(URLs in the issue comment).

| Item | Value in `circuit.VALUES` / `stage.py` | Source / inference (from #102) | Confidence |
|---|---|---|---|
| HT | 200 V | **Inferred.** S9 plate ratings: the plate reaches HT at cut-off, so ≤ 200 V keeps the 5725 inside its rating | low |
| Ra | 270 kΩ (HT/Ra ≈ 0.74 mA) | **Inferred** (E2/E3/E7): the THD minimum lands on the documented 0.25–0.3 mA (S2/S5) only when HT/Ra ≈ 0.6–0.95 mA | low–medium |
| Bias network | unbypassed rheostat cathode → ground, solved for a target cathode current over 0.1–0.6 mA, default 0.45 mA (S6's default) | Topology from S3/S6; "unbypassed" **inferred** from S5's PK modes and E4/E6 | medium (topology), low (values) |
| Ck | **removed** | Inferred (E4, E6) | medium |
| EC2 | 120 V, stiff | S9 typical operation | medium |
| P1 wiring | g3 → cathode (the default mode) | S8 **speculation**; the datasheet's standard pentode connection | low |
| T wiring (#111) | g2 + g3 → plate through Rstrap = 100 Ω, no screen supply | S8 **speculation** plus standard practice (#102) | low |
| P2 wiring (#111) | g3 → ground | **our hypothesis** (#102 E9) | low |
| Rg (g1 grid leak) | 1 MΩ | S9 maximum | medium |
| Cin, Cout | 100 nF | **Inferred** (HP corner of a few Hz) | low |
| Rl | 1 MΩ | the next-stage grid; the #102 Zout figures include a 1 MΩ load | — |
| Inter-electrode capacitances | GE ET-T706 p.1: g1 input 4 pF, g3 input 3.4 pF, output 3 pF, g1–p 0.02 pF, g1–g3 0.15 pF (unchanged values) | S9 | high |
| Overdrive "bias range" shift | not modelled | **Unsourced**; flagged for #110 | — |

Not in the #102 table, kept from the 12AX7 stage (our conventional round values, `dk/circuit.py`): the test bench's
source resistance **Rs 1 kΩ** and the grid stopper **Rgs 68 kΩ**. With Ig1 = 0 neither has a DC effect.

T and P2 are in "Modes (#111)"; live bias and mode changes are #115. The knob law (#110) is below.

**Placement of the g3 input capacitance (a modelling choice, not a value).** The datasheet's 3.4 pF is g3 to all
other electrodes (with the external shield). `fit6as6/results/6AS6_fit.inc` and #26 put it g3 → k. With g3 on the
cathode that is a short, and the cathode is then left with no capacitance to AC ground; ngspice 41's transient at the
#5 tolerances then fails at its first step ("timestep too small", at 5 ns; it runs with any capacitance from k to AC
ground, and with reltol 1e-3). Here it goes g3 → g2, the screen, which is at AC ground like the heater and the shield
the same 3.4 pF also faces. The DK stage uses the same placement. It sits at the cathode, whose small-signal impedance
(Rk ∥ 1/(dIk/dVk), from the valve Jacobian) is 4.8 kΩ at 0.1 mA to 0.9 kΩ at 0.6 mA, so with 3.4 pF its pole is at
9.8–52 MHz.

**Revisit (from the #102 comment, for Michael).** (1) HT/Ra: 250 V / 390k fits the THD-minimum positions slightly
better but exceeds the plate rating at cut-off; 200 V / 300–330k moves the P1 minimum to 0.20–0.21 mA. (2) Pure
rheostat vs a Thevenin (positive-voltage) cathode: S3's wording allows a divider; a stiff Thevenin cathode behaves
like the held cathode (high THD). (3) "P1 = odd harmonics" holds only in a narrow current band with these values.
(4) Overdrive bias shift: no source gives a number. (5) The P2 hypothesis relies on the fit's weak g3 cut-off region.

## What is simulated
`dk6as6/circuit.py`: the values above; screen g2 an ideal source at 120 V; g3 on the cathode (P1); no screen resistor.
**Valve: fit6as6 `dual_control` (#55)**, `model6as6.dual_ip_ig2` with `fit_results.json["dual_control"]`
(KR = 0.2737, XA = 0.5743), read from the fit's own JSON. Ig1 = Ig3 = 0 (no sheet gives grid current); cathode
current = Ip + Ig2. `dk6as6/pentode.py` is a scalar transcription with the analytic Jacobian; the tests check it
against `model6as6` to 1e-12 relative and the Jacobian against central differences.

Operating points at the reference currents (DK; ngspice agrees to ≤ 2.5e-9 relative):

| bias (target Ik) | knob (`bias_knob`) | Rk | Va | Vk = −Vg1k | Vg2k | Vak | Ip | Ig2 | gain at 1 kHz |
|---|---|---|---|---|---|---|---|---|---|
| 0.1 mA (starved; knob end) | 11.00 | 52.768 kΩ | 182.357 V | 5.2768 V | 114.723 V | 177.080 V | 0.06535 mA | 0.03465 mA | 6.986 dB |
| 0.25 mA | 5.89 | 19.129 kΩ | 156.988 V | 4.7824 V | 115.218 V | 152.206 V | 0.15930 mA | 0.09070 mA | 15.223 dB |
| 0.45 mA (default) | 2.61 | 9.8729 kΩ | 126.066 V | 4.4428 V | 115.557 V | 121.623 V | 0.27383 mA | 0.17617 mA | 19.869 dB |
| 0.6 mA (knob end) | 1.00 | 7.1112 kΩ | 105.751 V | 4.2667 V | 115.733 V | 101.484 V | 0.34907 mA | 0.25093 mA | 21.577 dB |

Vg3k = 0 exactly (P1). Ik hits its target to 1e-14 (DK) and 1e-9 (ngspice).

## Bias control (#110)
**What the control is.** The manuals describe one mechanism: the bias pot "varies the current through V2 by changing
the positive voltage on its cathode" and "all of the valve's current is flowing through" it (M-MP / M-S15 §2,
`prototypes/research/culture-vulture-controls.md`; S3 / S6 in #102); the meter reads that current. The #102 research
found that only an **unbypassed** rheostat reproduces the documented 0.2 % THD (its E6), so that is the circuit here:
Rk from cathode to ground, no Ck, Vk = Rk · Ik. The 12AX7-style Rk *scale* is gone (since #118). Since every source
specifies settings by the meter reading, the stage's `bias` parameter is that reading, the target Ik in mA, and Rk is
solved for it (`cathode_resistor`). Rk is fixed per run (`swap_bias` raises; smooth changes are #115).

**Knob law (`stage.knob_bias`, inverse `bias_knob`).** Ik = 0.6 mA · (0.1 / 0.6)^((knob − 1) / 10) on the panel's
1–11 scale. What is sourced and what is ours:

| element | value | basis |
|---|---|---|
| scale | 1–11 | SOS 2003: Drive and Bias "are calibrated from one to 11" |
| direction | reverse acting: advancing the knob lowers Ik | SOS 2003: "As the Bias control is advanced, the amount of current … falls"; UA: clockwise decreases current |
| range | 0.6 mA at 1, 0.1 mA at 11 | **inferred.** The documented range (SOS: ~0.6 mA "warm", < 0.1 mA "starves"; M-ORIG §3) put on the ends of the travel. No source gives the current at either end, and Overdrive's "Bias range" shift (S1/S7) has no number (not modelled) |
| taper | log in Ik (equal knob travel per current ratio) | **our choice**, no source gives a taper. The sources only describe the control by its meter reading, and their named settings sit at roughly equal ratios, crowded at the low end: < 0.1 starved, ~0.1–0.2 frequency doubling (P2), 0.2–0.4 normal, 0.25–0.3 lowest distortion, ~0.5 P2 null, ~0.6 warm. A log taper gives the 0.1–0.3 mA region, where most of those sit, 61 % of the travel; linear in Ik would give it 40 % |
| default | 0.45 mA (`BIAS_MA`, unchanged) | UA plug-in manual, Bias section: default knob 6 = 0.45 mA (https://help.uaudio.com/hc/en-us/articles/33542576197908-Thermionic-Culture-Vulture-Manual) |

**Known disagreement.** The UA plug-in manual (link above) gives the default as knob 6 = 0.45 mA. This law puts 0.45 mA at
knob 2.61 and gives 0.245 mA at knob 6. The obvious alternatives with the same ends miss it too: linear in Ik gives
0.35 mA at knob 6, and linear in Rk (a linear-taper rheostat) 0.167 mA. Matching it would mean shaping a law to that
one point, with end currents that no source gives. (The datum is also in
`prototypes/research/culture-vulture-controls.md`; the PR #120 review re-read the UA page and confirmed it.) So the
knob scale here is ours, not UA's.

**Bias meter (`stage.bias_point(bias_ma)`).** Returns Rk, Vk, Va, Ip, Ig2 and Ik at the DC operating point (the
stage's own solve; tested equal to `Stage.dc`, with Vk = Rk · Ik). Every knob position (`bias_sweep.json` "knobs"; THD
at 3 V peak output, standard 8×; Newton over `validate.py`'s own signals: the 0.05 / 0.5 / 2 / 8 V sines and the 4 V
burst: 0.82 M internal samples at standard and 1.63 M at hq per position):

| knob | Ik | Rk | Vk | Va | Ip | Ig2 | gain 1 kHz | THD at 3 V out | Newton non-conv. std / hq | max iterations std / hq |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 0.6000 mA | 7.11 kΩ | 4.2667 V | 105.75 V | 0.3491 mA | 0.2509 mA | 21.58 dB | 0.4945 % | 0 / 0 | 3 / 3 |
| 2 | 0.5016 mA | 8.73 kΩ | 4.3773 V | 118.77 V | 0.3008 mA | 0.2007 mA | 20.58 dB | 0.3431 % | 0 / 0 | 3 / 3 |
| 3 | 0.4193 mA | 10.70 kΩ | 4.4849 V | 130.55 V | 0.2572 mA | 0.1621 mA | 19.37 dB | 0.2313 % | 0 / 0 | 3 / 3 |
| 4 | 0.3505 mA | 13.09 kΩ | 4.5900 V | 140.96 V | 0.2187 mA | 0.1319 mA | 18.02 dB | 0.1445 % | 0 / 0 | 3 / 3 |
| 5 | 0.2930 mA | 16.02 kΩ | 4.6928 V | 150.02 V | 0.1851 mA | 0.1079 mA | 16.57 dB | 0.0730 % | 0 / 0 | 3 / 3 |
| 6 | 0.2449 mA | 19.57 kΩ | 4.7938 V | 157.82 V | 0.1562 mA | 0.0887 mA | 15.05 dB | 0.0132 % | 0 / 0 | 3 / 3 |
| 7 | 0.2048 mA | 23.90 kΩ | 4.8930 V | 164.47 V | 0.1316 mA | 0.0732 mA | 13.48 dB | 0.0530 % | 0 / 0 | 3 / 3 |
| 8 | 0.1712 mA | 29.16 kΩ | 4.9908 V | 170.13 V | 0.1106 mA | 0.0605 mA | 11.89 dB | 0.1135 % | 0 / 0 | 3 / 3 |
| 9 | 0.1431 mA | 35.55 kΩ | 5.0872 V | 174.92 V | 0.0929 mA | 0.0502 mA | 10.27 dB | 0.1779 % | 0 / 0 | 3 / 3 |
| 10 | 0.1196 mA | 43.32 kΩ | 5.1825 V | 178.96 V | 0.0779 mA | 0.0417 mA | 8.63 dB | 0.2488 % | 0 / 0 | 3 / 3 |
| 11 | 0.1000 mA | 52.77 kΩ | 5.2768 V | 182.36 V | 0.0653 mA | 0.0347 mA | 6.99 dB | 0.3294 % | 0 / 0 | 3 / 3 |

Against the documented range:
- **0.1–0.6 mA is reachable** with the #102 network: Rk 7.11–52.77 kΩ (the research's ~100 kΩ pot class; the solver's
  bracket is 0.5 kΩ–1 MΩ). Vk moves only 4.27–5.28 V over the whole 6:1 current range: with g1 at ground,
  Vg1k = −Vk sits near the valve's cut-off, where Ik is a steep function of Vg1k.
- **Lowest distortion.** At 3 V peak output the THD minimum on a 5 µA grid is **0.0102 % at 0.24 mA** (an H2 null
  between 0.235 and 0.245 mA; H3 −80.2 dBc there). That is just below the documented 0.25–0.3 mA (M-ORIG §2; 0.25 mA in
  M-MP / M-S15). Over 0.25–0.3 mA THD is 0.0185–0.0818 %, rising with current. The #102 comment's 0.24–0.25 mA for P1
  agrees; its HT/Ra choice (inferred) is what places the null.
- The documented spec point (M-MP p.10 / Super 15: 1 kHz, 0.25 mA, Function at **T**, 10 kΩ load, 0.2 % THD) is the
  whole unit's figure in T mode (#111). This stage in P1 at 0.25 mA gives 0.0185 % at 3 V peak out and 0.1468 % at
  2 V in / 11.5 V out (reference table below). Mode, level, load and the other two valves differ, so the two are not
  comparable; this is listed only so neither is read as the other.

## Method (what differs from the 12AX7 stage)
- **Ports.** The valve injects two currents (Ip a→k, Ig2 g2→k) but depends on four voltages (Vg1k, Vg2k, Vg3k, Vak),
  so the DK matrices use separate current and controlling-voltage incidences: K is 4×2 (`circuit.py`).
- **Newton on the currents** (`dk6as6/solver.py`): R(i) = i − i(p − K i), a 2×2 step with dR/di = I + J K. This is
  the same iteration as `dk/solver.py`'s voltage form restricted to v = p − K i, so TOL_V / TOL_F / MAX_IT /
  LS_MAX are the 12AX7 stage's, unchanged, and mean the same thing. Line search as in `dk/solver.py`, same #7
  non-convergence contract. No pnjlim (no grid-current exponential).
- **State as deviation from the operating point** (`stage.py` reset): with the absolute trapezoidal history state, the
  per-sample rounding of large DC entries is a constant error that (I − A)⁻¹ ≈ fs·τ amplifies (#26: 1.2 µV after
  100 ms of silence at hq, from the placeholder's 22 µF bypass cap). Running x − x_dc and i − i_dc makes silence an
  exact fixed point. With the #102 values (7 states: Cin, Cout and the five valve capacitances; no Ck): 1.3e-10 V
  (standard) and 1.7e-10 V (hq) at the output over the first 100 ms of silence.
- **Bias = target cathode current** (`stage.py`): `cathode_resistor()` runs Brent's method on log10 Rk over
  0.5 kΩ–1 MΩ, each step the stage's own DC solve (`operating_point()`, source-stepped). Ik falls monotonically with Rk
  (tested). Converged to ~1e-12 relative in Ik; ~0.01 s per bias. Rk is then fixed for the run (`swap_bias` raises).
- Reused unchanged from `dk/`: the resampler (`dk/resample.py`), Stage's process / latency / iteration_stats
  (subclass), the companion model, CRIT, the measurement code (`analysis.py`, `spice/run_refs.burst_metrics`).

## Reference (ii): `spice6as6/`
`spice6as6/run_refs.py` generates every netlist from `dk6as6/circuit.VALUES`, `circuit.PINS` (P1 wiring) and
`circuit.VALVE_CAPS`, the solved Rk (17 digits) and `spice/run_refs.SOLVER` (the 12AX7's tight #5 settings), with the
same analyses as #26 (.op; .ac 1 Hz–100 kHz + 20 Hz / 20 kHz edges; 1 kHz sines at 0.05 / 0.5 / 2 / 8 V peak for
500 ms; the 4 V burst). References: `reference_dual_{0.1,0.25,0.45,0.6}mA.json` (reference (ii); 0.1 and 0.6 mA
added for #110) and
`reference_r51_0.45mA.json` (the #51 fit, for `compare_fits`). Each records its bias and Rk; the tests check that the
DK stage still solves the same Rk (1e-9). Each is one uninterrupted `run_refs.py` run with conda-forge `ngspice=41`
(osx-64 build, under Rosetta on Apple silicon; `NGSPICE=...`). Since #126 the default on Apple silicon is a native arm64
ngspice 41, which reproduces the four P1 references within ≤ 2.9e-6 dB above −90 dBc, bit-identical op points
and AC, and every burst metric ≥ 3.2e4 below its `CRIT` limit (`spice/README.md`, *Native arm64 ngspice*). The valve subckts `models/6as6_{dual,r51}.inc` are
generated from `fit_results.json` with the `fit6as6/emit_spice.py` expressions (17-digit parameters and 2/π),
unchanged from #26 apart from the CG3 placement. `spice6as6/tests/test_netlists_6as6.py` checks every value, the
topology and P1 wiring, the solver settings, that the committed files are the generated ones, and **evaluates the
subckt's B-source expressions in Python against the DK valve law**.

**ngspice at rest at 0.6 mA (slow, not wrong).** The 0.6 mA burst reference took ~2 h against ~1 min at 0.1 mA. The
burst's first 10 ms are exact silence, and at the 0.6 mA operating point ngspice's transient chatters there: 0.1 ms
of silence takes 17 144 accepted and 5 713 rejected timepoints (~27 Newton iterations each) against 208 / 0 at
0.1 and 0.45 mA. The binding test is `vntol` (1e-9 V: with 1e-6 V the same 0.1 ms takes 208 / 0; reltol, abstol and
chgtol × 10 change nothing; TIGHT is no slower). A 0.05 V sine at 0.6 mA (the main analysis) runs normally
(231 / 2), so only the silent stretch before the burst is slow. ngspice accepts only converged timepoints, so the reference is valid at the unchanged #5
settings; it is only slow. We did not find the cause. The one difference we found is that at 0.6 mA
Vak = 101.5 V < 120 V, the only reference with Vak below the fit's `pwr(V(P,K)/120, XA)` normalisation point; the
expressions are smooth there, so that is not an explanation.

There is no reference (i): this repo's sources have no independent 6AS6 SPICE model.

## Results vs criteria (reference (ii), `results.json`)

| criterion (limit) | 0.1 mA std 8× | 0.1 mA hq 16× | 0.25 mA std 8× | 0.25 mA hq 16× | 0.45 mA std 8× (default) | 0.45 mA hq 16× | 0.6 mA std 8× | 0.6 mA hq 16× | 0.45 mA plain 4× (info) |
|---|---|---|---|---|---|---|---|---|---|
| op point, worst rel. of Va, Vk, Ia, Ig2, Ik, Vgk (< 0.001) | 7.6e-10 | 7.6e-10 | 1.2e-9 | 1.2e-9 | 1.4e-9 | 1.4e-9 | 2.5e-9 | 2.5e-9 | 1.4e-9 |
| small signal 20 Hz–20 kHz, stage alone (< 0.1 dB) | 0.000005 dB | 0.000001 dB | 0.00005 dB | 0.00001 dB | 0.00007 dB | 0.00002 dB | 0.00008 dB | 0.00002 dB | 0.00030 dB |
| small signal, whole chain incl. resampler (< 0.1 dB) | 0.00081 dB | 0.00109 dB | 0.00084 dB | 0.00110 dB | 0.00085 dB | 0.00110 dB | 0.00085 dB | 0.00110 dB | 0.00080 dB |
| H2–H5 worst tested dev, ref > −90 dBc (< 0.1 dB) | 0.00214 dB (H4, 2 V; 10 tested) | 0.00213 dB | 0.00069 dB (H4, 2 V; 9 tested) | 0.00068 dB | 0.00297 dB (H4, 2 V; 10 tested) | 0.00298 dB | 0.00350 dB (H4, 2 V; 10 tested) | 0.00351 dB | 0.00292 dB |
| burst shift (#167: at 29.0 ms) / trajectory (< 0.5 % / 0.5 %) | 0.0018 % / 0.0065 % | 0.0018 % / 0.0065 % | 0.0017 % / 0.0063 % | 0.0017 % / 0.0063 % | 0.0017 % / 0.0062 % | 0.0017 % / 0.0062 % | 0.0016 % / 0.0062 % | 0.0017 % / 0.0062 % | 0.0016 % / 0.0062 % |
| Newton: non-converged samples (sines + burst) | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Newton iterations mean / max (8 V sine) | 2.48 / 3 | 2.00 / 3 | 2.64 / 3 | 2.00 / 3 | 2.68 / 3 | 2.00 / 3 | 2.68 / 3 | 2.00 / 3 | 2.85 / 4 |
| CPU, pure Python, s per s (informational) | 10.7–13.2 | 19.8–21.9 | 9.7–11.2 | 19.5–19.7 | 9.7–11.4 | 19.3–19.6 | 9.7–11.4 | 19.2–19.4 | 4.8–5.9 |

Resampler latency and cost are unchanged from #26 (standard 72 samples / 1.500 ms, 143 / 143 MACs; hq 73 / 1.521 ms,
247 / 247). The 0.25 and 0.45 mA columns are the #118 results, reproduced exactly by this rerun (everything but CPU
time; the #118 table rounded the 0.25 mA standard shift, 0.0565 %, to 0.057 %). Untested harmonics (reference below
−90 dBc, the numerical floor): from −90 to −120 dBc they agree to ≤ 0.039 dB (H5 at 2 V, 0.6 mA, −102.4 dBc); below
that the reference is at its floor (worst 14.8 dB on H5 at 0.1 mA / 0.5 V, −175.2 dBc; 0.77 dB on H4 at 0.6 mA /
0.05 V, −164.0 dBc). At 0.25 mA and 0.05 V no harmonic is above the floor (H2 −95.9 dBc; DK within 0.0025 dB), so
that test case is skipped with that reason rather than passing vacuously; at 0.1 mA the stage has less feedback
(H2 −78.5 dBc at 0.05 V) and every amplitude is tested.

**Newton across the range.** Zero non-converged samples, at most 3 iterations, on these signals at all four
reference currents (table) and at every knob position 1–11, standard and hq ("Bias control" above). Silence stays a
fixed point at 0.1, 0.45 and 0.6 mA, standard and hq (`test_silence_has_no_startup_thump`, < 1 µV at the output over
the first 100 ms).

**Burst recovery τ is not tested** (`validate.py`). The old criterion measured the 22 µF bypass cap recharging
(τ 8.9 ms on the placeholder). With no Ck and no grid current there is no bias-shift memory: the cycle-mean Vgk
moves by −0.213 V (0.1 mA) / −0.235 V (0.25 mA) / −0.257 V (0.45 mA) / −0.271 V (0.6 mA) during the burst and returns with its end, leaving a coupling-cap
tail of ~0.18 mV (0.07 % of the shift, decaying with τ ≈ 0.1 s). ngspice's trace does not take that tail to 1/e within
the 120 ms window (`recovery_tau_s` = NaN in every reference), so the ratio is undefined; the DK trace crosses 1/e
at 66–67 ms only because its value at the 30.5 ms reference sample is 0.25 mV against ngspice's 0.18 mV (that sample
straddles the burst's end). The shift and the whole trajectory, which are well defined, agree to 0.057 % and
0.0063 %. The τ check comes back automatically if a reference defines one.
*Superseded by #112 (#124): recovery is now compared as the decay constant of that tail, fitted on full-window
cycle-mean samples over 31–118 ms, and agrees to ≤ 0.0053 % at every P1 current ("Grid current (#112)", "Burst
recovery measure").*

Harmonics of the 1 kHz sines (reference; DK equal to the digits shown), input drive in V peak:

| bias | drive | out H1 | H2 dBc | H3 dBc | H4 dBc | H5 dBc | THD % |
|---|---|---|---|---|---|---|---|
| 0.1 mA | 0.05 | 0.1118 V | −78.53 | −125.70 | −154.16 | −156.08 | 0.0118 |
| 0.1 mA | 0.5 | 1.117 V | −58.50 | −86.11 | −118.87 | −175.17 | 0.1190 |
| 0.1 mA | 2 | 4.460 V | −45.94 | −61.61 | −82.22 | −101.79 | 0.5117 |
| 0.1 mA | 8 | 16.54 V | −23.94 | −29.02 | −36.78 | −45.52 | 7.435 |
| 0.25 mA | 0.05 | 0.288 V | −95.88 | −121.06 | −155.26 | −157.20 | 0.0016 |
| 0.25 mA | 0.5 | 2.884 V | −76.22 | −81.26 | −116.01 | −149.39 | 0.0177 |
| 0.25 mA | 2 | 11.49 V | −72.71 | −56.80 | −79.20 | −98.02 | 0.1468 |
| 0.25 mA | 8 | 40.72 V | −24.75 | −25.29 | −34.70 | −45.73 | 8.170 |
| 0.45 mA | 0.05 | 0.492 V | −67.01 | −115.36 | −159.66 | −161.85 | 0.0446 |
| 0.45 mA | 0.5 | 4.922 V | −47.03 | −75.42 | −111.35 | −140.72 | 0.4456 |
| 0.45 mA | 2 | 19.54 V | −35.27 | −51.09 | −74.50 | −97.68 | 1.746 |
| 0.45 mA | 8 | 64.40 V | −41.16 | −21.45 | −31.83 | −49.41 | 8.903 |
| 0.6 mA | 0.05 | 0.5996 V | −60.10 | −112.89 | −164.03 | −177.22 | 0.0989 |
| 0.6 mA | 0.5 | 5.992 V | −40.12 | −72.90 | −104.14 | −137.46 | 0.9869 |
| 0.6 mA | 2 | 23.74 V | −28.35 | −48.65 | −67.73 | −102.41 | 3.841 |
| 0.6 mA | 8 | 74.99 V | −27.54 | −19.62 | −28.54 | −56.03 | 11.88 |

## TIGHT convergence of the references (`run_refs.py --convergence dual` → `spice6as6/convergence_dual_*mA.json`)
The dual references rerun with `run_refs.TIGHT` (reltol, abstol, vntol, chgtol / 10; time step and max step / 2)
and compared with the committed JSONs; ngspice 41, as the references. This is the 6AS6 record #102 asked for (the
12AX7 study's v3 result, `spice/RESULTS.md`, does not carry over).

| change under TIGHT | 0.1 mA | 0.25 mA | 0.45 mA | 0.6 mA |
|---|---|---|---|---|
| op point (Va, Vk, Ia, Ig2), relative | 0 | 0 (identical to the printed digits) | 0 | 0 |
| AC 1 Hz–100 kHz, max | 0 dB | 0 dB | 0 dB | 0 dB |
| H2–H5 with reference above −90 dBc, max | 1.1e-3 dB (H4, 2 V, −82.2 dBc) | 5.5e-4 dB (H4, 2 V, −79.2 dBc) | 7.6e-4 dB (H4, 2 V, −74.5 dBc) | 2.5e-4 dB (H4, 2 V, −67.7 dBc) |
| H2–H5 at −90 to −120 dBc, max | 0.044 dB (H4, 0.5 V, −118.9 dBc) | 0.0083 dB (H5, 2 V, −98.0 dBc) | 0.080 dB (H4, 0.5 V, −111.4 dBc) | 0.069 dB (H4, 0.5 V, −104.1 dBc) |
| burst shift (#167) / trajectory, relative | 7.6e-7 / 2.0e-7 | 4.4e-7 / 1.3e-7 | 2.9e-7 / 1.7e-7 | 2.3e-7 / 1.4e-7 |
| burst recovery: tail τ, relative (#124) | 4.7e-07 | 2.3e-07 | 1.9e-08 | 2.2e-07 |

Below −120 dBc the references are at their numerical floor (up to 5.5 dB: H5 at 0.05 V, 0.1 mA, −156.1 dBc), which is why
CRIT tests only above −90 dBc. So above −90 dBc the references are converged to ≤ 1.1e-3 dB (0.1 mA, H4 at 2 V; the
others < 1e-3 dB, as for the 12AX7 stage), 1 % of the 0.1 dB criterion, and the DK stage's worst tested deviation
(0.0035 dB) is a method difference, not reference error.

## Sanity check against the #102 research (`python -m dk6as6.bias_sweep` → `bias_sweep.json`)
The finer 0.2–0.3 mA rows are all in `bias_sweep.json`; three are shown. The research comment's numbers come from an independent static solve of the same valve law (box lab). The DK stage
(standard 8×, full circuit with coupling and valve capacitances), 1 kHz at **3 V peak output**:

| bias mA | Rk | Va | gain 1 kHz | drive for 3 V out | H2 dBc | H3 dBc | THD % |
|---|---|---|---|---|---|---|---|
| 0.1 | 52.77k | 182.36 V | 6.99 dB | 1.344 V | -49.7 | -68.8 | 0.3294 |
| 0.15 | 33.75k | 173.73 V | 10.69 dB | 0.876 V | -56.0 | -74.6 | 0.1604 |
| 0.2 | 24.53k | 165.27 V | 13.27 dB | 0.651 V | -64.5 | -78.3 | 0.0608 |
| 0.225 | 21.52k | 161.11 V | 14.31 dB | 0.578 V | -73.9 | -79.5 | 0.0227 |
| 0.235 | 20.50k | 159.45 V | 14.69 dB | 0.553 V | -84.7 | -80.0 | 0.0116 |
| 0.24 | 20.02k | 158.63 V | 14.87 dB | 0.542 V | -90.5 | -80.2 | 0.0102 |
| 0.245 | 19.57k | 157.81 V | 15.05 dB | 0.531 V | -80.7 | -80.4 | 0.0133 |
| 0.25 | 19.13k | 156.99 V | 15.22 dB | 0.520 V | -75.9 | -80.6 | 0.0185 |
| 0.275 | 17.20k | 152.92 V | 16.03 dB | 0.474 V | -66.1 | -81.4 | 0.0501 |
| 0.3 | 15.60k | 148.90 V | 16.76 dB | 0.436 V | -61.8 | -82.1 | 0.0818 |
| 0.35 | 13.12k | 141.04 V | 18.01 dB | 0.377 V | -56.8 | -83.0 | 0.1439 |
| 0.4 | 11.28k | 133.42 V | 19.03 dB | 0.336 V | -53.7 | -83.6 | 0.2065 |
| 0.45 | 9.87k | 126.07 V | 19.87 dB | 0.305 V | -51.3 | -84.0 | 0.2717 |
| 0.5 | 8.76k | 118.99 V | 20.56 dB | 0.281 V | -49.4 | -84.3 | 0.3408 |
| 0.6 | 7.11k | 105.75 V | 21.58 dB | 0.250 V | -46.1 | -84.9 | 0.4945 |

| research claim (#102) | DK |
|---|---|
| P1 Rk 52.8k at 0.1 mA, 19.1k at 0.25, 15.6k at 0.3, 7.1k at 0.6 | 52.77k, 19.13k, 15.60k, 7.11k (tested to 0.1k) |
| P1 THD minimum around 0.24–0.25 mA | minimum at 0.24 mA (0.0102 %) on a 5 µA grid over 0.2–0.3 mA (`bias_sweep.json`; the #118 table's 12-point grid put it at 0.25 mA, 0.0185 %) |
| THD 0.02–0.2 % at 3 V for 0.25–0.4 mA | 0.0185–0.2065 % |
| small-signal gain +11 to +17 dB at 0.15–0.3 mA | +10.69 to +16.76 dB |
| aliasing, 8× / 48 kHz / 8 V, worst −102 to −110 dBc (P1 0.12–0.45 mA) | −100.96 dBc (0.45 mA), −107.18 dBc (0.25 mA), −112.50 dBc (0.1 mA); −98.44 dBc at 0.6 mA, outside the research's range |
| aliasing at 2 V ≤ −130 dBc | −130.37 dBc (0.45 mA), −140.31 (0.1 mA), −147.99 dBc (0.25 mA); −123.59 dBc at 0.6 mA, outside the research's range |

The 0.45 mA aliasing figure is 1.2 dB above the research's −102.2 dBc for the same point (its filter table, "Off").
The DK stage includes the coupling and valve capacitances and the resampler, which the research's static law does
not, so the two are not expected to agree to 0.1 dB.

## Aliasing (`python -m dk6as6.aliasing` → `aliasing.json`; `dk6as6/tests/test_dk6as6_aliasing.py`)
`dk/aliasing.py`'s metric on the 6AS6 stage, standard 8×, FIR, 48 kHz, full sweep (1037–19037 Hz, 1 s windows,
1.25 s settle; the settle is longer than the 12AX7's, see `dk6as6/aliasing.py`). Worst total, every one at 19037 Hz:

| bias | 2 V | 8 V |
|---|---|---|
| 0.1 mA | −140.31 dBc (resampler −140.3, internal −217.8) | −112.50 dBc (internal −118.3, resampler −113.8) |
| 0.25 mA | −147.99 dBc (resampler −148.0, internal −223.2) | −107.18 dBc (internal −108.5, resampler −113.1) |
| 0.45 mA | −130.37 dBc (resampler −130.4, internal −210.6) | −100.96 dBc (internal −101.3, resampler −112.5) |
| 0.6 mA | −123.59 dBc (resampler −123.6, internal −205.3) | −98.44 dBc (internal −98.7, resampler −111.5) |

The worst point of the range is 0.6 mA (knob 1) at 8 V, −98.44 dBc: the least cathode feedback and the most
distortion (11.9 % THD). At 2 V every current is at the resampler's floor; internal (stage) aliasing is ≤ −205 dBc.
The 0.25 and 0.45 mA rows reproduce the #118 sweep exactly (all 76 records).

Limits (`aliasing.LIMIT_DBC`) are these plus `dk.aliasing.MARGIN_DB` (3 dB), rounded up to 0.1 dB, as for the 12AX7
stage. The test runs 19037 Hz in the 0.1 s CI window (within 0.11 dB of the full sweep) at 0.25 mA / 8 V,
0.45 mA / 2 V and 8 V, and 0.6 mA / 8 V (−98.45 dBc in the CI window). 4×, hq, 44.1 kHz, the post-filter on and the
resampler's stopband are in "Aliasing at every quality … (#113)" below (IIR is not offered, so not swept).

## Aliasing at every quality, the resampler's stopband, and the eco / quality decision (#113, 21 Nov 2026)
On the settled circuit (#102 values, #110 bias, #111 modes, #103 post-filter) and, since #112 (PR #128), the production
default stage with g1 grid current; revised after both PR #129 reviews. Files: `python -m dk6as6.aliasing_quality` →
`aliasing_quality.json` (the sweeps, the band-edge scan, the settle check, the model check), `python -m
dk6as6.validate_4x` → `results_4x.json`, `python -m dk6as6.resampler_study` → `resampler_study.json` (with
`resampler_cost.cpp`), `python -m dk6as6.aliasing_guard` (the CI guard; `aliasing_baseline.json`,
`aliasing_baseline_44100.json`). Tests: `dk6as6/tests/test_dk6as6_aliasing_quality.py` and
`test_dk6as6_aliasing_guard.py` (they read the committed results; the measurements take hours).
**Reproduce:** `python -m dk6as6.aliasing_quality reproduce [--workers N]` runs every measurement behind
`aliasing_quality.json` (`aliasing_quality.REPRODUCE`, 32 runs printed as they start; resumable, with separate JSONLs per
method and a resume key that includes the model, settle and window) and collects; `test_reproduce_plans_exactly…` checks
that it plans exactly the committed points.

### Which model (since #112)
The default `Stage` now has g1 grid current (`pentode.HARDNESS`), and T is supported to 0.5 mA with it (0.3 mA without).
Every record carries its `grid_hardness`:
- the cases supported without grid current (P1 0.1–0.6 mA, T 0.1–0.3 mA) were swept on the no-grid stage; the default
  stage reads the same at all 48 compared points (every factor and rate, P1 0.6 mA and T 0.3 mA, 2 and 8 V, 19037 /
  19937 Hz) to ≤ 4.4e-4 dB (largest at 4×, T 0.3 mA, 8 V), so these sweeps stand for the default stage;
- T 0.35 / 0.45 / 0.5 mA, supported only with grid current, are swept on the default stage (full grid, every factor
  and rate); at 8× / 48 kHz they reproduce #112's own sweeps (`aliasing_grid_T.json`) to ≤ 3.2e-6 dB at 86 points;
- the guard measures the default stage (`aliasing_guard.GRID_HARDNESS`, recorded in the baselines).

### Decision (the numbers are below)
> Superseded by Michael's decision of 25 Dec 2026: "Quality tiers (#113)" at the end of this file.

1. **Eco: Gyre does not offer an eco setting on the 6AS6 path (recommendation).** Plain 4× is accurate for the stage
   (every `dk/validate.CRIT` criterion at all seven references, worst small-signal error 0.00091 dB), and all its maxima
   are inside the 12AX7 eco budget (by ≥ 12.9 dB, band-edge scan included). But it raises the worst 8 V total over standard by 37.5 / 34.8 dB
   for P1 0.6 mA and 19.6 / 16.6 dB for T 0.5 mA with grid current (48 / 44.1 kHz); with grid current T 0.5 mA at 4× is
   **above the 12AX7 standard budget at both drives** (8 V −43.9 / −43.3 dBc against −48.6 / −46.8; 2 V −105.2 /
   −100.8 against −118.3); the post-filter at 4× misses its own discretisation tolerance (0.265 dB / 1.19° against
   `test_lpf.py`'s 0.15 dB / 0.35°); and what it buys is about half the stage's CPU (the 12AX7 C++ core: 0.53–0.56×).
2. **Standard stays 8× with no pre-warp.** 0.00085 dB worst small-signal error (`results.json`), and even 4× leaves only
   0.00091 dB, so a pre-warp has nothing to correct; no 6AS6 pre-warp was derived and the 12AX7's `PREWARP_HZ` is not
   used. Worst totals: 8 V −63.5 / −59.9 dBc (T 0.5 mA, grid current; 14.9 / 13.1 dB inside the gate), 2 V −123.6 /
   −119.2 dBc on the grid (P1 0.6 mA) and −120.5 / −117.1 dBc in the band-edge scan (44.1 kHz: 1.2 dB **above** the
   −118.3 dBc gate at 19987 Hz).
3. **hq stays 16×.** For the no-grid cases it reads the 64× ground truth to ≤ 0.014 dB at all 14 ground-truth points:
   the resampler's floor (8 V worst −111.5 / −105.4 dBc on the grid, −108.0 / −104.2 in the scan; internal share ≤
   −148.4 dBc). With grid current, T 0.5 mA at 8 V is still internal folding at 16× (−84.9 / −80.5 dBc, 21.9 / 17.5 dB
   inside the hq gate) and **23.5–30.4 dB above its 64× ground truth** (−104.7 to −116.5 dBc): 16× does not remove the
   grid-current law's folding (Michael's call, below). T 0.35 mA with grid current at 16× is the resampler's floor
   instead (−118.9 / −113.4 dBc, internal 28.7 / 25.0 dB below the resampler share).
4. **FIR resampler: k140 is the preferred candidate among the designs tested, for the conditions measured
   (recommendation, not implemented here).** Kaiser β = 14.47; first stage 123 taps at 48 kHz, 219 at 44.1 kHz; later
   stages 47 taps; ≥ 140.4 dB one-pass stopband against the shipped 89.3–94.2 dB.
   - The 108 supported-mode checkpoints (P1 0.1 / 0.6 mA, T 0.3 mA; 2 and 8 V; 16037 / 19037 / 19937 Hz; every factor,
     both rates; no-grid cases): never more than 0.005 dB above the shipped FIR; every 2 V point 20.7–56.5 dB lower;
     at 8 V 0–0.3 dB at 4×, 0–11.2 dB (P1) and 36.1–54.3 dB (T) at 8×, 35.9–56.1 dB at 16×.
   - With the shipped FIR, P1 0.6 mA (supported) at 2 V and 44.1 kHz reads **−117.1 dBc at 19987 Hz, above the
     −118.3 dBc gate at every factor** (measured); with k140 that point reads −163.7 dBc. Nothing here bounds the tones
     between the measured ones ("The band edge").
   - With grid current, the 8 V maxima of T 0.45–0.5 mA are internal folding at every factor (no resampler changes
     those), and so are T 0.35 mA's at 4× and 8×; T 0.35 mA at 16× (8 V) and every 2 V maximum at 8× and 16× are the
     resampler's share (at the 2 V maxima the internal share is ≥ 33.2 dB under the total; at other tones it comes
     within 5.1 dB, T 0.5 mA, 8×, 44.1 kHz, 19837 Hz, −150.6 dBc). k140 was not measured on the grid-current cases,
     so **its effect there remains open**.
   - P2 (current #55 fit, experimental): with k140 its full 2 V grid is inside the gate at both rates (−129.5 / −131.2
     dBc, from −89.0 / −91.7); its two measured 8 V points read −59.6 to −63.8 dBc at 8× and −106.2 to −116.6 dBc at 16×.
     Whether aliasing still keeps P2 experimental must be re-checked at both drives on the #123 refit.
   - Choice: the lowest-latency derived candidate with which every measured supported point and every measured P2 2 V
     point meets the gate with at least `dk.aliasing.MARGIN_DB` (3 dB), at both rates (written after the first k120 /
     k140 subset results, before the full P2 sweeps and the every-factor checkpoints). k120 fails it (P2 0.45 mA 2 V
     −109.9 dBc at 48 kHz); the review's k130 spot checks read −119.67 / −120.29 dBc (reviewer's measurement), so k130
     would fail it too. Implementing it changes every committed 6AS6 result and belongs with the C++ port (follow-up);
     the baselines and the guard are for the **shipped** resampler.

### Method
- `dk/aliasing.py`'s metric (coherent periodic-Hann 1 s window, total non-harmonic energy 20 Hz–20 kHz in dBc) after
  `dk6as6.aliasing.SETTLE_S` (1.25 s). The **grid** is the #6 tones (1037…19037 Hz) and a band-edge tone, 19937 Hz:
  the interpolator's image of a tone f is at fs − f, which nears the FIR's stopband edge as f nears 20 kHz. A
  **band-edge scan** (19237, 19437, 19637, 19831, 19837, 19987 Hz) covers the guard's cases (P1 0.6 mA, T 0.5 mA with
  grid current, T 0.3 mA at 8 V) at every factor, rate and drive.
- **Every case, setting, rate and drive is on the full 20-tone grid** (4×, 8×, 16×); 64× is the ground truth at 18
  points. P1 8× no-grid is `lpf_aliasing.json` (#119, the same function: 304 records reused; `verify-reuse` re-measures
  six bit for bit at both rates).
- The internal / resampler / other split is an attribution diagnostic (each bin credited to the lowest folding order,
  before the spectrum is looked at; the first review counted ~96 % of the band's bins given a harmonic origin at
  48 kHz, 16037 Hz, 1 s); the measured total is the evidence. "other" reads ≤ −184.1 dBc for the no-grid cases and ≤ −178.2 dBc for
  grid-current T; three of the
  deepest floors re-measured after 2.5 s instead of 1.25 s move by < 0.1 dB (`settle_check`).
- Each point is one stage run, decimated directly ("off") and through each post-filter position (`lpf_aliasing.measure`,
  which takes `quality`, `mode`, FIR designs and `grid_hardness`); "abs" is relative to the **unfiltered** fundamental.
- Gate (`aliasing.QUALITY_GATE_DBC`, PR #121's rule): the shipped 12AX7 stage's committed budget for the same setting,
  FIR and rate; 4× against the 12AX7's eco and, for the decision, its standard. An engineering budget measured on the
  #6 grid, not an audibility threshold.

### Plain 4× against the references (`results_4x.json`)
Every case passes every criterion (op, small-signal stage and chain, harmonics, burst, Newton):

| case | small-signal stage / chain, dB (CRIT 0.1) | worst tested harmonic, dB (CRIT 0.1) |
|---|---|---|
| P1 0.1 mA | 0.00002 / 0.00065 | 0.00219 |
| P1 0.25 mA | 0.00023 / 0.00076 | 0.00074 |
| P1 0.45 mA | 0.00030 / 0.00080 | 0.00292 |
| P1 0.6 mA | 0.00032 / 0.00082 | 0.00345 |
| T 0.1 mA | 0.00040 / 0.00041 | 0.00047 |
| T 0.25 mA | 0.00022 / 0.00076 | 0.00042 |
| T 0.35 mA | 0.00049 / 0.00091 | 0.00187 |

(T 0.1 / 0.25 / 0.35 mA bracket T's supported 0.1–0.3 mA, as for standard and hq.) The post-filter is a separate
question: its TPT SVF is pre-warped at `lpf.PREWARP_HZ` (15.7 kHz), the minimax for 8× rates. Against the analog
prototype, 20 Hz–20 kHz, its worst error is 0.0456–0.0638 dB at 8×, 0.0113–0.0158 dB at 16× and **0.188–0.265 dB /
0.89–1.19°** at 4× (both positions, both rates), above `test_lpf.py`'s 0.15 dB / 0.35°. `lpf.prewarp_minimax` over the
4× rates returns 15 696 Hz (−30.1 dB complex error), the same frequency, so re-choosing the pre-warp cannot fix it.

### Aliasing per setting and rate (`aliasing_quality.json`)
**48 kHz, 2 V**: worst over the 20-tone grid (the #6 tones and 19937 Hz), dBc, filter off (tone); [4k / 7k on: worst dB re the unfiltered fundamental]; a tone count is shown only where the grid is not complete
| case | 4x | standard | hq |
|---|---|---|---|
| P1 0.1 mA | -140.3 (19037) [-153.8 / -147.9] | -140.3 (19037) [-154.0 / -148.0] | -140.3 (19037) [-154.0 / -148.0] |
| P1 0.25 mA | -147.9 (19037) [-153.0 / -153.0] | -148.0 (19037) [-153.0 / -153.0] | -148.0 (19037) [-153.0 / -153.0] |
| P1 0.45 mA | -130.4 (19037) [-143.9 / -138.0] | -130.4 (19037) [-144.0 / -138.1] | -130.4 (19037) [-144.0 / -138.1] |
| P1 0.6 mA | -123.6 (19037) [-137.2 / -131.2] | -123.6 (19037) [-137.3 / -131.3] | -123.6 (19037) [-137.3 / -131.3] |
| T 0.1 mA | -140.7 (19037) [-154.3 / -148.3] | -140.7 (19037) [-154.4 / -148.5] | -140.7 (19037) [-154.5 / -148.5] |
| T 0.25 mA | -136.5 (19037) [-150.1 / -144.2] | -136.5 (19037) [-150.3 / -144.3] | -136.6 (19037) [-150.3 / -144.3] |
| T 0.3 mA | -135.0 (19037) [-148.6 / -142.7] | -135.0 (19037) [-148.7 / -142.8] | -135.0 (19037) [-148.8 / -142.8] |
| T 0.35 mA (grid current) | -133.3 (19037) [-146.9 / -141.0] | -133.3 (19037) [-147.1 / -141.1] | -133.4 (19037) [-147.1 / -141.1] |
| T 0.45 mA (grid current) | -129.3 (19037) [-142.9 / -137.0] | -129.3 (19037) [-143.0 / -137.1] | -129.3 (19037) [-143.1 / -137.1] |
| T 0.5 mA (grid current) | -105.2 (19937) [-112.3 / -111.5] | -126.8 (19037) [-140.5 / -134.6] | -126.8 (19037) [-140.6 / -134.6] |

**48 kHz, 8 V**: worst over the 20-tone grid (the #6 tones and 19937 Hz), dBc, filter off (tone); [4k / 7k on: worst dB re the unfiltered fundamental]; a tone count is shown only where the grid is not complete
| case | 4x | standard | hq |
|---|---|---|---|
| P1 0.1 mA | -60.6 (19937) [-74.7 / -69.5] | -109.0 (19937) [-117.1 / -113.2] | -113.8 (19037) [-123.7 / -121.3] |
| P1 0.25 mA | -61.0 (19937) [-76.7 / -70.4] | -103.0 (19937) [-110.6 / -106.8] | -113.1 (19037) [-120.9 / -120.5] |
| P1 0.45 mA | -61.9 (19937) [-71.4 / -68.5] | -99.4 (19937) [-106.8 / -103.2] | -112.5 (19037) [-117.6 / -117.6] |
| P1 0.6 mA | -59.5 (18037) [-66.2 / -65.2] | -97.0 (19937) [-103.8 / -100.7] | -111.5 (19037) [-115.9 / -115.9] |
| T 0.1 mA | -103.4 (19937) [-116.6 / -112.6] | -125.3 (19037) [-138.7 / -132.9] | -125.3 (19037) [-138.8 / -133.0] |
| T 0.25 mA | -96.2 (19937) [-106.7 / -105.2] | -121.1 (19037) [-134.6 / -128.8] | -121.1 (19037) [-134.6 / -128.8] |
| T 0.3 mA | -95.0 (19937) [-104.5 / -103.7] | -119.6 (19037) [-133.2 / -127.3] | -119.6 (19037) [-133.2 / -127.4] |
| T 0.35 mA (grid current) | -60.9 (19937) [-66.3 / -65.5] | -94.2 (19937) [-101.2 / -98.8] | -118.9 (19037) [-126.6 / -125.2] |
| T 0.45 mA (grid current) | -47.1 (19937) [-51.2 / -50.4] | -64.7 (19937) [-71.7 / -69.4] | -89.9 (19937) [-103.4 / -97.5] |
| T 0.5 mA (grid current) | -43.9 (19937) [-49.2 / -48.4] | -63.5 (19937) [-71.4 / -67.6] | -84.9 (19037) [-93.6 / -90.3] |

**44.1 kHz, 2 V**: worst over the 20-tone grid (the #6 tones and 19937 Hz), dBc, filter off (tone); [4k / 7k on: worst dB re the unfiltered fundamental]; a tone count is shown only where the grid is not complete
| case | 4x | standard | hq |
|---|---|---|---|
| P1 0.1 mA | -135.9 (19937) [-141.5 / -138.5] | -136.0 (19937) [-141.7 / -138.6] | -136.0 (19937) [-141.7 / -138.7] |
| P1 0.25 mA | -143.2 (19937) [-156.9 / -154.6] | -143.7 (19937) [-156.9 / -155.2] | -143.7 (19937) [-156.9 / -155.3] |
| P1 0.45 mA | -126.0 (19937) [-131.6 / -128.6] | -126.0 (19937) [-131.7 / -128.7] | -126.0 (19937) [-131.7 / -128.7] |
| P1 0.6 mA | -119.2 (19937) [-124.6 / -121.7] | -119.2 (19937) [-124.7 / -121.7] | -119.2 (19937) [-124.8 / -121.8] |
| T 0.1 mA | -136.4 (19937) [-141.7 / -138.8] | -136.5 (19937) [-141.9 / -138.9] | -136.5 (19937) [-142.0 / -138.9] |
| T 0.25 mA | -132.2 (19937) [-137.5 / -134.6] | -132.2 (19937) [-137.7 / -134.7] | -132.2 (19937) [-137.7 / -134.7] |
| T 0.3 mA | -130.7 (19937) [-136.0 / -133.0] | -130.7 (19937) [-136.1 / -133.1] | -130.7 (19937) [-136.2 / -133.1] |
| T 0.35 mA (grid current) | -129.0 (19937) [-134.3 / -131.4] | -129.0 (19937) [-134.4 / -131.4] | -129.0 (19937) [-134.5 / -131.5] |
| T 0.45 mA (grid current) | -124.9 (19937) [-130.3 / -127.3] | -124.9 (19937) [-130.4 / -127.4] | -124.9 (19937) [-130.4 / -127.4] |
| T 0.5 mA (grid current) | -100.8 (19937) [-109.5 / -107.0] | -122.5 (19937) [-127.9 / -124.9] | -122.5 (19937) [-128.0 / -124.9] |

**44.1 kHz, 8 V**: worst over the 20-tone grid (the #6 tones and 19937 Hz), dBc, filter off (tone); [4k / 7k on: worst dB re the unfiltered fundamental]; a tone count is shown only where the grid is not complete
| case | 4x | standard | hq |
|---|---|---|---|
| P1 0.1 mA | -61.3 (18037) [-71.3 / -67.7] | -99.1 (19937) [-111.0 / -106.4] | -108.4 (19937) [-116.2 / -112.8] |
| P1 0.25 mA | -60.1 (19937) [-67.3 / -65.1] | -93.1 (19937) [-107.0 / -101.7] | -107.8 (19937) [-116.5 / -113.0] |
| P1 0.45 mA | -56.9 (19937) [-65.0 / -62.6] | -91.8 (19937) [-107.6 / -101.6] | -107.0 (19937) [-119.9 / -115.2] |
| P1 0.6 mA | -56.0 (19937) [-62.9 / -60.7] | -90.8 (19037) [-103.9 / -98.2] | -105.4 (19937) [-119.1 / -114.6] |
| T 0.1 mA | -94.7 (19937) [-108.6 / -104.9] | -120.6 (19937) [-126.8 / -123.7] | -120.7 (19937) [-126.9 / -123.7] |
| T 0.25 mA | -92.0 (19937) [-106.3 / -102.5] | -116.4 (19937) [-122.5 / -119.4] | -116.5 (19937) [-122.5 / -119.4] |
| T 0.3 mA | -90.8 (19937) [-105.4 / -101.4] | -115.0 (19937) [-121.0 / -117.9] | -115.0 (19937) [-121.0 / -117.9] |
| T 0.35 mA (grid current) | -58.5 (19937) [-65.8 / -63.6] | -94.0 (18037) [-104.7 / -100.6] | -113.4 (19937) [-121.3 / -118.0] |
| T 0.45 mA (grid current) | -46.3 (19037) [-52.0 / -50.1] | -64.9 (18037) [-75.8 / -71.4] | -87.5 (19937) [-94.4 / -93.0] |
| T 0.5 mA (grid current) | -43.3 (19037) [-48.0 / -46.0] | -59.9 (19037) [-69.5 / -65.2] | -80.5 (19937) [-87.7 / -87.2] |

Reading the tables:
- **2 V.** For the no-grid cases every factor is on the resampler's floor (internal ≤ −197.0 dBc at 8× and 16×; at 4×
  at least 10 dB under the total above −160 dBc). With grid current T 0.5 mA's maximum at 4× is internal folding (−105.2 /
  −100.8 dBc); at 8× and 16× every grid-current maximum is the resampler's share (T 0.5 mA −126.8 / −122.5 dBc,
  internal ≥ 33.2 dB under it), though at other tones the internal share comes within 5.1 dB of the total.
- **8 V.** 4× is internal folding everywhere; 8× is internal folding for P1 and grid-current T; 16× is the resampler's
  floor for the no-grid cases and for T 0.35 mA with grid current (−118.9 / −113.4 dBc), and internal folding for
  T 0.45 / 0.5 mA with grid current (−89.9 / −84.9 dBc at 48 kHz).
- **The post-filter only lowers the absolute alias energy**, at every point above the analysis floor (0.006–29 dB).

### The band edge (`aliasing_quality.json` band_edge_scan)
Total dBc with the shipped FIR (19037 and 19937 Hz are grid tones):

| shipped FIR | 19037 | 19237 | 19437 | 19637 | 19831 | 19837 | 19937 | 19987 |
|---|---|---|---|---|---|---|---|---|
| P1 0.6 mA, 48 kHz, 4x, 2 V | -123.6 | -136.8 | -121.5 | -120.5 | -129.9 | -130.7 | -131.7 | -125.2 |
| P1 0.6 mA, 48 kHz, standard, 2 V | -123.6 | -136.8 | -121.5 | -120.5 | -129.9 | -130.7 | -131.7 | -125.2 |
| P1 0.6 mA, 48 kHz, hq, 2 V | -123.6 | -136.8 | -121.5 | -120.5 | -129.9 | -130.7 | -131.7 | -125.2 |
| P1 0.6 mA, 48 kHz, 4x, 8 V | -61.1 | -60.6 | -62.8 | -62.4 | -61.9 | -61.8 | -61.5 | -61.4 |
| P1 0.6 mA, 48 kHz, standard, 8 V | -98.4 | -96.7 | -98.4 | -98.5 | -97.9 | -97.8 | -97.0 | -96.5 |
| P1 0.6 mA, 48 kHz, hq, 8 V | -111.5 | -122.3 | -109.4 | -108.0 | -118.7 | -119.6 | -117.2 | -112.0 |
| P1 0.6 mA, 44.1 kHz, 4x, 2 V | -126.3 | -121.7 | -131.3 | -119.7 | -140.9 | -142.0 | -119.2 | -117.1 |
| P1 0.6 mA, 44.1 kHz, standard, 2 V | -126.3 | -121.7 | -131.4 | -119.8 | -142.7 | -144.7 | -119.2 | -117.1 |
| P1 0.6 mA, 44.1 kHz, hq, 2 V | -126.3 | -121.7 | -131.4 | -119.8 | -142.8 | -144.7 | -119.2 | -117.1 |
| P1 0.6 mA, 44.1 kHz, 4x, 8 V | -59.7 | -59.2 | -58.7 | -55.1 | -56.0 | -56.0 | -56.0 | -56.0 |
| P1 0.6 mA, 44.1 kHz, standard, 8 V | -90.8 | -91.9 | -93.3 | -93.2 | -92.1 | -92.0 | -91.2 | -90.9 |
| P1 0.6 mA, 44.1 kHz, hq, 8 V | -109.6 | -107.0 | -108.6 | -105.2 | -109.2 | -109.2 | -105.4 | -104.2 |
| T 0.5 mA (grid current), 48 kHz, 4x, 2 V | -109.9 | -104.9 | -105.2 | -105.1 | -105.2 | -105.2 | -105.2 | -105.2 |
| T 0.5 mA (grid current), 48 kHz, standard, 2 V | -126.8 | -140.1 | -124.8 | -123.7 | -133.1 | -134.0 | -135.0 | -128.4 |
| T 0.5 mA (grid current), 48 kHz, hq, 2 V | -126.8 | -140.2 | -124.8 | -123.7 | -133.1 | -134.0 | -135.0 | -128.4 |
| T 0.5 mA (grid current), 48 kHz, 4x, 8 V | -47.6 | -44.2 | -44.4 | -44.2 | -44.0 | -44.0 | -43.9 | -43.9 |
| T 0.5 mA (grid current), 48 kHz, standard, 8 V | -68.9 | -64.2 | -64.5 | -64.1 | -63.7 | -63.7 | -63.5 | -63.4 |
| T 0.5 mA (grid current), 48 kHz, hq, 8 V | -84.9 | -83.8 | -84.0 | -84.4 | -86.1 | -86.1 | -86.2 | -86.2 |
| T 0.5 mA (grid current), 44.1 kHz, 4x, 2 V | -105.2 | -105.2 | -105.2 | -100.4 | -100.8 | -100.8 | -100.8 | -100.8 |
| T 0.5 mA (grid current), 44.1 kHz, standard, 2 V | -129.6 | -124.9 | -134.7 | -123.0 | -147.6 | -150.6 | -122.5 | -120.4 |
| T 0.5 mA (grid current), 44.1 kHz, hq, 2 V | -129.6 | -124.9 | -134.7 | -123.0 | -148.3 | -152.2 | -122.5 | -120.4 |
| T 0.5 mA (grid current), 44.1 kHz, 4x, 8 V | -43.3 | -43.2 | -43.2 | -42.5 | -43.7 | -43.7 | -43.7 | -43.7 |
| T 0.5 mA (grid current), 44.1 kHz, standard, 8 V | -59.9 | -59.6 | -59.4 | -60.6 | -60.4 | -60.4 | -60.2 | -60.1 |
| T 0.5 mA (grid current), 44.1 kHz, hq, 8 V | -85.5 | -82.2 | -81.7 | -81.2 | -80.8 | -80.7 | -80.5 | -80.4 |

Between 19 and 20 kHz the floor moves by up to 27.6 dB from tone to tone, so the grid and the scan are samples, not a
maximum over the band. At 44.1 kHz, P1 0.6 mA, 2 V, standard, the resampler share follows the interpolator's image
rejection A(fs − f) with a fitted coefficient K = share + A(fs − f) (`resampler_study.band_edge_estimate`):

| tone, Hz | 15037 | 16037 | 17037 | 18037 | 19037 | 19237 | 19437 | 19637 | 19831 | 19837 | 19937 | 19987 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| K = share + A(fs − f), dB | -21.3 | -20.0 | -23.5 | -23.9 | -21.5 | -21.9 | -23.7 | -22.8 | 7.8 | -23.3 | -22.3 | -22.2 |

K stays within −23.9 to −20.0 dB except at 19831 Hz, where A has a notch and another path takes over (K = +7.8 dB;
the re-review's probe, reproduced). So max K − min A (−114.8 dBc for the shipped FIR, −160.4 dBc for k140) is an
**empirical estimate**, not a bound; no conclusion here rests on it. The guard covers the scan's measured tones.

### 64× ground truth
| point | 4× | 8× | 16× | 64× | 16× − 64×, dB | 64× internal |
|---|---|---|---|---|---|---|
| P1 0.6 mA, 48 kHz, 2 V, 16037 | -125.57 | -125.57 | -125.56 | -125.56 | -0.00 | -197.1 |
| P1 0.6 mA, 48 kHz, 2 V, 19037 | -123.60 | -123.59 | -123.59 | -123.59 | -0.00 | -205.3 |
| P1 0.6 mA, 48 kHz, 8 V, 16037 | -68.86 | -107.15 | -114.76 | -114.76 | 0.00 | -184.3 |
| P1 0.6 mA, 48 kHz, 8 V, 19037 | -61.12 | -98.44 | -111.50 | -111.50 | 0.00 | -199.4 |
| P1 0.6 mA, 48 kHz, 8 V, 19937 | -61.55 | -97.01 | -117.17 | -117.18 | 0.01 | -184.3 |
| P1 0.6 mA, 44.1 kHz, 8 V, 19037 | -59.74 | -90.83 | -109.62 | -109.63 | 0.00 | -189.1 |
| P1 0.6 mA, 44.1 kHz, 8 V, 19937 | -55.99 | -91.24 | -105.40 | -105.40 | 0.00 | -188.7 |
| T 0.3 mA, 48 kHz, 2 V, 16037 | -137.02 | -137.04 | -137.04 | -137.04 | 0.00 | -215.4 |
| T 0.3 mA, 48 kHz, 2 V, 19037 | -135.00 | -135.02 | -135.02 | -135.02 | 0.00 | -219.2 |
| T 0.3 mA, 48 kHz, 8 V, 16037 | -110.75 | -122.00 | -122.01 | -122.01 | 0.00 | -202.9 |
| T 0.3 mA, 48 kHz, 8 V, 19037 | -102.99 | -119.64 | -119.65 | -119.65 | 0.00 | -207.5 |
| T 0.3 mA, 48 kHz, 8 V, 19937 | -94.99 | -127.15 | -127.18 | -127.18 | 0.01 | -202.8 |
| T 0.3 mA, 44.1 kHz, 8 V, 19037 | -102.87 | -121.46 | -121.51 | -121.52 | 0.01 | -210.0 |
| T 0.3 mA, 44.1 kHz, 8 V, 19937 | -90.76 | -114.99 | -115.01 | -115.02 | 0.01 | -204.8 |
| T 0.5 mA (grid current), 48 kHz, 8 V, 19037 | -47.58 | -68.91 | -84.87 | -110.91 | 26.03 | -180.6 |
| T 0.5 mA (grid current), 48 kHz, 8 V, 19937 | -43.92 | -63.49 | -86.16 | -116.54 | 30.38 | -174.2 |
| T 0.5 mA (grid current), 44.1 kHz, 8 V, 19037 | -43.30 | -59.90 | -85.46 | -108.99 | 23.53 | -171.4 |
| T 0.5 mA (grid current), 44.1 kHz, 8 V, 19937 | -43.69 | -60.22 | -80.49 | -104.65 | 24.16 | -166.6 |

### The floor: the FIR resampler's stopband (`resampler_study.json`)
The shipped half-bands (Kaiser β = 9) are limited by β, not length: at 127 taps a larger β reaches about 157 dB. The
candidates are derived (`resampler_study.design_for`): for a target stopband A, β = 0.1102 (A − 8.7) (Kaiser's
formula, Oppenheim & Schafer, *Discrete-Time Signal Processing*, 3rd ed., Sec. 7.5, eq. 7.75, p. 542), and each stage
gets the shortest 4m + 3 length at least A dB down over its folding band with ≤ 0.005 dB passband ripple to 20 kHz.

| candidate | rate | first stage taps / beta | later taps / beta | one-pass stopband 4x / 8x / 16x, dB | chain ripple, dB | latency 4x / 8x / 16x, base samples | C++ MACs per sample 4x / 8x / 16x |
|---|---|---|---|---|---|---|---|
| shipped | 48 kHz | 127 / 9 | 23 / 9 | 92.8 / 94.2 / 94.2 | <= 1.1e-03 | 69 / 72 / 73 | 349 / 537 / 913 |
| shipped | 44.1 kHz | 215 / 9 | 23 / 9 | 89.3 / 90.1 / 90.1 | <= 1.1e-03 | 113 / 116 / 117 | 525 / 713 / 1089 |
| k120 | 48 kHz | 99 / 12.27 | 35 / 12.27 | 120.0 / 120.5 / 120.5 | <= 3.7e-05 | 58 / 62 / 64 | 341 / 625 / 1193 |
| k120 | 44.1 kHz | 179 / 12.27 | 35 / 12.27 | 120.0 / 120.5 / 120.5 | <= 3.1e-05 | 98 / 102 / 104 | 501 / 785 / 1353 |
| k140 | 48 kHz | 123 / 14.47 | 47 / 14.47 | 140.6 / 140.6 / 140.6 | <= 3.2e-06 | 73 / 79 / 82 | 437 / 817 / 1577 |
| k140 | 44.1 kHz | 219 / 14.47 | 47 / 14.47 | 140.4 / 140.4 / 140.4 | <= 2.9e-06 | 121 / 127 / 130 | 629 / 1009 / 1769 |
| k150 | 48 kHz | 131 / 15.57 | 51 / 15.57 | 150.4 / 150.4 / 150.4 | <= 1.1e-06 | 78 / 84 / 87 | 469 / 881 / 1705 |
| k150 | 44.1 kHz | 235 / 15.57 | 51 / 15.57 | 150.1 / 150.2 / 150.2 | <= 1.0e-06 | 130 / 136 / 139 | 677 / 1089 / 1913 |

Aliasing at the study's points, standard 8×, 1 s windows (dBc, filter off; the resampler share in brackets):

| point | rate | shipped | k120 | k140 | k150 |
|---|---|---|---|---|---|
| P2 0.1 mA 2 V 19037 | 48 kHz | -97.2 [-97.2] | -121.6 [-121.6] | -147.5 [-147.5] | -167.6 [-170.1] |
| P2 0.1 mA 2 V 16037 | 48 kHz | -99.1 [-99.1] | -118.1 [-118.1] | -137.7 [-137.7] | -158.0 [-158.2] |
| P2 0.25 mA 2 V 19037 | 48 kHz | -91.2 [-91.2] | -115.6 [-115.6] | -141.5 [-141.5] | -161.7 [-164.0] |
| P2 0.25 mA 2 V 16037 | 48 kHz | -93.1 [-93.1] | -112.1 [-112.1] | -131.7 [-131.7] | -152.0 [-152.2] |
| P2 0.45 mA 2 V 19037 | 48 kHz | -89.0 [-89.0] | -113.3 [-113.3] | -139.2 [-139.3] | -159.7 [-161.7] |
| P2 0.45 mA 2 V 16037 | 48 kHz | -90.9 [-90.9] | -109.9 [-109.9] | -129.5 [-129.5] | -149.9 [-150.0] |
| P2 0.6 mA 2 V 19037 | 48 kHz | -89.5 [-89.5] | -113.9 [-113.9] | -139.8 [-139.8] | -160.4 [-162.1] |
| P2 0.6 mA 2 V 16037 | 48 kHz | -91.5 [-91.5] | -110.5 [-110.5] | -130.1 [-130.1] | -150.5 [-150.6] |
| P2 0.25 mA 8 V 19037 | 48 kHz | -61.6 [-66.7] | -63.1 [-85.8] | -63.1 [-106.0] | -63.1 [-132.0] |
| P2 0.45 mA 8 V 19037 | 48 kHz | -63.5 [-75.0] | -63.8 [-94.1] | -63.8 [-114.4] | -63.8 [-140.5] |
| P1 0.6 mA 2 V 19037 | 48 kHz | -123.6 [-123.6] | -147.9 [-147.9] | -173.7 [-173.8] | -193.4 [-195.8] |
| P1 0.45 mA 2 V 19037 | 48 kHz | -130.4 [-130.4] | -154.6 [-154.6] | -180.3 [-180.4] | -200.0 [-201.9] |
| T 0.3 mA 2 V 19037 | 48 kHz | -135.0 [-135.0] | -159.3 [-159.3] | -185.2 [-185.2] | -206.5 [-207.3] |
| T 0.3 mA 8 V 19037 | 48 kHz | -119.6 [-119.6] | -143.7 [-143.7] | -168.6 [-168.6] | -186.3 [-190.0] |
| P2 0.1 mA 2 V 19037 | 44.1 kHz | -99.9 [-99.9] | -125.6 [-125.6] | -139.4 [-139.4] | -152.7 [-152.7] |
| P2 0.1 mA 2 V 16037 | 44.1 kHz | -109.7 [-109.7] | -145.2 [-145.3] | -146.1 [-146.1] | -158.0 [-158.2] |
| P2 0.25 mA 2 V 19037 | 44.1 kHz | -93.9 [-93.9] | -119.6 [-119.6] | -133.4 [-133.4] | -146.7 [-146.7] |
| P2 0.25 mA 2 V 16037 | 44.1 kHz | -103.7 [-103.7] | -139.2 [-139.2] | -140.1 [-140.1] | -152.0 [-152.2] |
| P2 0.45 mA 2 V 19037 | 44.1 kHz | -91.7 [-91.7] | -117.4 [-117.4] | -131.2 [-131.2] | -144.5 [-144.5] |
| P2 0.45 mA 2 V 16037 | 44.1 kHz | -101.4 [-101.4] | -136.8 [-136.8] | -137.8 [-137.8] | -149.8 [-150.0] |
| P2 0.6 mA 2 V 19037 | 44.1 kHz | -92.2 [-92.2] | -117.9 [-117.9] | -131.7 [-131.7] | -145.0 [-145.1] |
| P2 0.6 mA 2 V 16037 | 44.1 kHz | -102.0 [-102.0] | -137.2 [-137.2] | -138.4 [-138.4] | -150.3 [-150.5] |
| P2 0.25 mA 8 V 19037 | 44.1 kHz | -55.6 [-57.5] | -60.2 [-87.1] | -60.2 [-109.7] | -60.2 [-115.3] |
| P2 0.45 mA 8 V 19037 | 44.1 kHz | -58.7 [-65.9] | -59.6 [-95.5] | -59.6 [-118.0] | -59.6 [-123.7] |
| P1 0.6 mA 2 V 19037 | 44.1 kHz | -126.3 [-126.3] | -152.0 [-152.0] | -165.8 [-165.8] | -179.0 [-179.1] |
| P1 0.45 mA 2 V 19037 | 44.1 kHz | -133.1 [-133.1] | -158.8 [-158.8] | -172.5 [-172.5] | -185.8 [-185.9] |
| T 0.3 mA 2 V 19037 | 44.1 kHz | -137.8 [-137.8] | -163.5 [-163.5] | -177.2 [-177.2] | -190.6 [-190.6] |
| T 0.3 mA 8 V 19037 | 44.1 kHz | -121.5 [-121.5] | -147.6 [-147.7] | -161.5 [-161.9] | -170.8 [-174.9] |

Supported-mode k140 checkpoints at every factor (no-grid cases; dBc, filter off; shipped → k140):

| rate | setting | case, drive | 16037 Hz: shipped → k140 | 19037 Hz: shipped → k140 | 19937 Hz: shipped → k140 |
|---|---|---|---|---|---|
| 48 kHz | 4x | P1 0.1 mA, 2 V | -142.5 → -181.2 | -140.3 → -187.1 | -148.1 → -170.4 |
| 48 kHz | 4x | P1 0.1 mA, 8 V | -79.3 → -79.3 | -73.2 → -73.2 | -60.6 → -60.6 |
| 48 kHz | 4x | P1 0.6 mA, 2 V | -125.6 → -164.2 | -123.6 → -172.6 | -131.7 → -163.8 |
| 48 kHz | 4x | P1 0.6 mA, 8 V | -68.9 → -68.9 | -61.1 → -61.1 | -61.5 → -61.5 |
| 48 kHz | 4x | T 0.3 mA, 2 V | -137.0 → -175.6 | -135.0 → -185.1 | -143.1 → -178.6 |
| 48 kHz | 4x | T 0.3 mA, 8 V | -110.7 → -111.1 | -103.0 → -103.1 | -95.0 → -95.0 |
| 48 kHz | standard | P1 0.1 mA, 2 V | -142.5 → -181.2 | -140.3 → -190.0 | -148.1 → -183.9 |
| 48 kHz | standard | P1 0.1 mA, 8 V | -116.4 → -127.6 | -112.5 → -118.3 | -109.0 → -109.3 |
| 48 kHz | standard | P1 0.6 mA, 2 V | -125.6 → -164.2 | -123.6 → -173.7 | -131.7 → -167.2 |
| 48 kHz | standard | P1 0.6 mA, 8 V | -107.1 → -108.0 | -98.4 → -98.7 | -97.0 → -97.1 |
| 48 kHz | standard | T 0.3 mA, 2 V | -137.0 → -175.7 | -135.0 → -185.2 | -143.1 → -178.6 |
| 48 kHz | standard | T 0.3 mA, 8 V | -122.0 → -160.8 | -119.6 → -168.6 | -127.2 → -163.2 |
| 48 kHz | hq | P1 0.1 mA, 2 V | -142.5 → -181.2 | -140.3 → -190.0 | -148.1 → -183.9 |
| 48 kHz | hq | P1 0.1 mA, 8 V | -116.8 → -155.9 | -113.8 → -160.6 | -120.3 → -157.3 |
| 48 kHz | hq | P1 0.6 mA, 2 V | -125.6 → -164.2 | -123.6 → -173.7 | -131.7 → -167.2 |
| 48 kHz | hq | P1 0.6 mA, 8 V | -114.8 → -155.2 | -111.5 → -155.4 | -117.2 → -153.0 |
| 48 kHz | hq | T 0.3 mA, 2 V | -137.0 → -175.7 | -135.0 → -185.2 | -143.1 → -178.6 |
| 48 kHz | hq | T 0.3 mA, 8 V | -122.0 → -160.8 | -119.6 → -168.7 | -127.2 → -163.2 |
| 44.1 kHz | 4x | P1 0.1 mA, 2 V | -153.0 → -188.2 | -143.1 → -174.6 | -135.9 → -156.6 |
| 44.1 kHz | 4x | P1 0.1 mA, 8 V | -72.8 → -72.7 | -63.6 → -63.6 | -70.0 → -70.0 |
| 44.1 kHz | 4x | P1 0.6 mA, 2 V | -136.1 → -172.4 | -126.3 → -165.2 | -119.2 → -146.9 |
| 44.1 kHz | 4x | P1 0.6 mA, 8 V | -62.5 → -62.4 | -59.7 → -59.7 | -56.0 → -56.0 |
| 44.1 kHz | 4x | T 0.3 mA, 2 V | -147.5 → -183.9 | -137.8 → -177.2 | -130.7 → -180.6 |
| 44.1 kHz | 4x | T 0.3 mA, 8 V | -117.6 → -117.8 | -102.9 → -102.9 | -90.8 → -90.8 |
| 44.1 kHz | standard | P1 0.1 mA, 2 V | -153.0 → -189.3 | -143.1 → -182.5 | -136.0 → -192.4 |
| 44.1 kHz | standard | P1 0.1 mA, 8 V | -121.3 → -123.7 | -110.4 → -113.4 | -99.1 → -99.7 |
| 44.1 kHz | standard | P1 0.6 mA, 2 V | -136.1 → -172.4 | -126.3 → -165.8 | -119.2 → -175.6 |
| 44.1 kHz | standard | P1 0.6 mA, 8 V | -104.9 → -105.1 | -90.8 → -90.9 | -91.2 → -91.4 |
| 44.1 kHz | standard | T 0.3 mA, 2 V | -147.6 → -183.9 | -137.8 → -177.2 | -130.7 → -187.1 |
| 44.1 kHz | standard | T 0.3 mA, 8 V | -131.8 → -168.7 | -121.5 → -161.5 | -115.0 → -169.3 |
| 44.1 kHz | hq | P1 0.1 mA, 2 V | -153.0 → -189.3 | -143.1 → -182.5 | -136.0 → -192.4 |
| 44.1 kHz | hq | P1 0.1 mA, 8 V | -125.0 → -163.3 | -113.5 → -156.1 | -108.4 → -162.6 |
| 44.1 kHz | hq | P1 0.6 mA, 2 V | -136.1 → -172.4 | -126.3 → -165.8 | -119.2 → -175.6 |
| 44.1 kHz | hq | P1 0.6 mA, 8 V | -119.0 → -161.1 | -109.6 → -151.2 | -105.4 → -148.1 |
| 44.1 kHz | hq | T 0.3 mA, 2 V | -147.6 → -183.9 | -137.8 → -177.2 | -130.7 → -187.1 |
| 44.1 kHz | hq | T 0.3 mA, 8 V | -131.9 → -168.7 | -121.5 → -161.9 | -115.0 → -171.1 |

- **What limits P2 at 2 V is the interpolator, not the decimator.** At P2 0.45 mA, 2 V, 19037 Hz, 48 kHz: k140 up with
  the shipped decimator reads −133.7 dBc; the shipped interpolator with the k140 decimator reads −89.0, the shipped
  value. P2's strong second-order term mixes the tone with the interpolator's residual image at fs − f straight into
  the audio band, which is why higher oversampling (whose first stage is the same) does not help.
- **P2 with k140** (current fit): full 2 V grid (19 tones × 4 currents, the #6 tones) worst −129.5 dBc (0.45 mA,
  16037 Hz) at 48 kHz and −131.2 dBc (0.45 mA, 19037 Hz) at 44.1 kHz. At 8 V only 0.25 / 0.45 mA at 19037 Hz were
  measured: −59.6 to −63.8 dBc at 8× whatever the FIR (internal), and at hq −66.9 / −75.0 (48 kHz) and −57.7 / −65.9
  (44.1 kHz) with the shipped FIR (why PR #121 found hq no fix), −106.2 / −114.3 and −109.3 / −116.6 with k140.
- **Cost.** Latency and multiply-adds are in the design table (MACs counted as `cpp/dk_core.h`'s `FirHalfBand`
  implements them, zero taps included). Measured with `resampler_cost.cpp` (the core's `FirHalfBand`, mono double,
  `-O3`, candidates in alternating order, 11 rounds of 0.5 s per candidate, rate and factor on the shared M1; best of
  the rounds quoted because the medians are 1.0–2.2× the minima with other jobs running): shipped → k140, ns per base
  sample, 48 kHz 95.5 → 115.7 (4×), 162.2 → 205.6 (8×), 281.2 → 471.6 (16×); 44.1 kHz 132.6 → 155.0, 195.0 → 259.6,
  311.7 → 477.5: 1.17–1.68×, in line with the 1.20–1.73× multiply-add ratio. For scale, the whole 12AX7 C++ core at
  standard costs 2.55–2.97 µs per sample on the same M1 (`cpp/bench_apple_m1.json`); the 6AS6 core (#104) is not ported
  yet. Most of k140's extra work is in the later stages (47 taps at 2–8× the base rate); per-stage later lengths would
  recover part of it.

### Limits, baselines and the CI guard (`dk6as6/aliasing_guard.py`, CI jobs `aliasing (6as6, <rate> Hz)`)
> **#134:** the guard now measures k140, the stage's default, with the design in every key (`P1/0.6mA/standard/k140/2V`).
> Its keys are those below. Its limits and tones come from the k140 grid at those keys (`aliasing_guard_k140.json`,
> 29 tones including 19957 / 19977 / 19997 Hz, measured on the C++ core, which reads the same as this stage to 1.1e-5
> dB). Its baselines equal the C++ core's CI-window readings to ≤ 0.01 dB. Each limit also counts its tones'
> CI-window readings, because with k140 at 2 V the 0.1 s window's floor (−149.6 dBc) lies above the 1 s worst
> (−162.9 dBc). The table below is #113's shipped-FIR record. A CI tone that the 0.1 s window synthesises as the same
> bin as a higher CI tone of its key is left out (`aliasing_guard.ci_bin`): at 48 kHz 19987 Hz is bin 1999 of 4800, as
> 19997 Hz is, so it measured one signal twice. That leaves 16 points at 48 kHz and 21 at 44.1 kHz (from 21 and 21);
> the limits and the kept baselines are unchanged.

The guard measures the production default stage (grid current). Per rate the keys are each setting × drive's worst
supported case, and at standard / 8 V also the other mode's worst, so each mode keeps a key. Each key's limit is the
worst total over every tone measured there (the grid and the scan) + 3 dB, rounded up to 0.1 dB; its CI tones are the
highest (at most three, `MAX_TONES`) within 3 dB of that worst, which bounds CI time where a key is flat across the top
of the band (grid-current T). The per-tone ratchet is the #98 format (`format_version` 2, `values[key].tones[tone] =
{total_dbc, f_hz}`, 1.5 dB tolerance), in the 0.1 s CI window after the 1.25 s settle: 19 points at 48 kHz and 21 at
44.1 kHz, margins 2.97–5.60 dB. 4× is guarded although it is not a shipped setting. The limits are regression ceilings,
not a listening threshold; between the measured tones the guard measures nothing.

| rate | key | limit dBc | tone Hz: CI-window baseline dBc (margin dB) |
|---|---|---|---|
| 48 kHz | T/0.5mA/4x/fir/2V (grid current) | -101.8 | 19637: -105.15 (3.35); 19437: -105.15 (3.35); 19237: -104.87 (3.07) |
| 48 kHz | T/0.5mA/4x/fir/8V (grid current) | -40.8 | 19987: -43.88 (3.08); 19937: -43.92 (3.12); 19837: -44.02 (3.22) |
| 48 kHz | P1/0.6mA/standard/fir/2V | -117.4 | 19637: -120.53 (3.13); 19437: -121.46 (4.06) |
| 48 kHz | T/0.5mA/standard/fir/8V (grid current) | -60.3 | 19987: -63.39 (3.09); 19937: -63.48 (3.18); 19837: -63.66 (3.36) |
| 48 kHz | P1/0.6mA/standard/fir/8V | -93.5 | 19987: -96.49 (2.99); 19937: -96.98 (3.48); 19237: -97.65 (4.15) |
| 48 kHz | P1/0.6mA/hq/fir/2V | -117.4 | 19637: -120.53 (3.13); 19437: -121.46 (4.06) |
| 48 kHz | T/0.5mA/hq/fir/8V (grid current) | -80.7 | 19637: -84.37 (3.67); 19437: -84.04 (3.34); 19237: -83.79 (3.09) |
| 44.1 kHz | T/0.5mA/4x/fir/2V (grid current) | -97.3 | 19987: -100.75 (3.45); 19937: -100.77 (3.47); 19637: -100.45 (3.15) |
| 44.1 kHz | T/0.5mA/4x/fir/8V (grid current) | -39.4 | 19637: -42.67 (3.27); 19437: -43.18 (3.78); 19237: -43.22 (3.82) |
| 44.1 kHz | P1/0.6mA/standard/fir/2V | -114.1 | 19987: -117.07 (2.97); 19937: -119.00 (4.90); 19637: -119.70 (5.60) |
| 44.1 kHz | T/0.5mA/standard/fir/8V (grid current) | -56.4 | 19437: -59.41 (3.01); 19237: -59.65 (3.25); 19037: -59.89 (3.49) |
| 44.1 kHz | P1/0.6mA/standard/fir/8V | -87.8 | 19987: -90.85 (3.05); 19937: -91.22 (3.42); 19037: -90.84 (3.04) |
| 44.1 kHz | P1/0.6mA/hq/fir/2V | -114.1 | 19987: -117.07 (2.97); 19937: -119.00 (4.90); 19637: -119.69 (5.59) |
| 44.1 kHz | T/0.5mA/hq/fir/8V (grid current) | -77.3 | 19987: -80.36 (3.06); 19937: -80.48 (3.18); 19837: -80.73 (3.43) |

### Merge gate and CI headroom (#127)
- The workflow cannot block a merge (`main` has no branch protection or rulesets). The `ci gate` job runs
  `.github/scripts/ci_gate.py`: it reads every job of the run from the API (the `needs` context aggregates matrix legs,
  and a leg cancelled before a runner can leave that aggregate green, PR #129 re-review) and fails unless every expected
  job, each matrix leg by name, is present and passed (macOS may be skipped where it does not run), with no unlisted job.
  Its self-test covers eleven cases. **Making `ci gate` a required check on `main` is a repository setting for
  Michael.**
- #127 landed with #128 (the 6AS6 tests in four shards on Linux and macOS); this PR is rebased on it.
  On run 44914992226 (head b88779b): Linux fullstage 3:51, 6as6 stage 5:22, envelope 5:53, validation 3:53, rest 5:21; macOS fullstage 3:48, 6as6 stage 3:21, envelope 7:14, validation 4:14, rest 5:56, so at most 7:14 of 20:00 (36 %, within #127's 60 %); the 6AS6 guard jobs 9:18 (48 kHz) and 9:47 (44.1 kHz), 49 %.

### A/B samples (not committed; `~/Developer/MAP-wt-113-samples`)
A 3 s exponential chirp 4–20 kHz from silence, 48 kHz, every file in a pair at one gain (the reference at −1 dBFS),
with difference files (and +40 dB copies). P1 0.6 mA at 8 V: 4× − 16× is −73.4 dBFS below 18 kHz against a −4.4 dBFS
signal (−69 dB), 8× − 16× −95.3 dBFS (−91 dB). P2 0.45 mA at 2 V, shipped − k140 FIR: −96.7 dBFS below 18 kHz
(−85 dB re the signal); its −47.7 dBFS above 20 kHz is the two filters' different transition bands, not aliasing.
No listening test was run, and none is claimed; audibility stays open for production validation.

### For Michael (choices to revisit)
1. **No eco on the 6AS6 path.** With grid current, T 0.5 mA at 4× is above the 12AX7 standard budget at both drives.
2. **k140 soon.** The shipped FIR leaves a supported setting (P1 0.6 mA, 2 V, 44.1 kHz) above the gate at 19987 Hz.
3. **Grid-current T at 8 V.** T 0.45–0.5 mA is internal folding at every factor (8×: −64.7 / −63.5 dBc; 16×: −89.9 /
   −84.9 at 48 kHz) and 16× stays 23.5–30.4 dB above the 64× ground truth. All within the gates, but if aliasing should
   be lower there it needs more oversampling or another antialiasing method for the grid-current law (#104's ADAA
   question); the grid law itself is unvalidated (#112).
4. **k140 vs k150**: k150 lowers P2's 2 V floor another ~20 dB at 48 kHz and T's 8 V floor at 8× (−168.6 → −186.3 dBc),
   for +5 samples (8×, 48 kHz) and 8 % more multiply-adds.
5. **The plugin's Quality menu** (Eco / Standard / HQ for the 12AX7) for a 6AS6 Gyre without eco: #104 / #115.
6. **The 12AX7 path** has the same resampler and grid blind spot (limits −118.2 / −118.3 dBc on the #6 grid).

### Follow-ups (evidence above)
- Implement k140 for the 6AS6 path (Python stage and #104's C++), regenerate the 6AS6 results and baselines, and measure
  it on the grid-current T cases.
- Grid-current T folding at 16×: more oversampling or ADAA for the grid law (with #104), once the grid law is validated.
- Measure the 12AX7 stage at the band edge and with a k140-class resampler.
- A 4×-accurate post-filter, if eco is ever wanted.

## #51 vs #55 valve fit: harmonic profile (informational; `python -m dk6as6.compare_fits` → `fit_comparison.json`)
Same circuit, method, quality (standard 8×, the stage's default k140 resampler) and target current (0.45 mA, so Rk is
solved per fit: 9.8729 kΩ for #55, 9.8727 kΩ for #51); only the valve parameters change. **Each column passes every
criterion against its own same-model ngspice reference.**

| drive (V peak) | fit | H2 dBc | H3 dBc | H4 dBc | H5 dBc | THD % |
|---|---|---|---|---|---|---|
| 0.05 | #51 refit_51 | -69.67 | -117.54 | -157.64 | -160.19 | 0.03284 |
| 0.05 | #55 dual_control | -67.01 | -115.36 | -159.04 | -161.73 | 0.04462 |
| 0.5 | #51 refit_51 | -49.70 | -77.63 | -111.21 | -140.80 | 0.3276 |
| 0.5 | #55 dual_control | -47.03 | -75.42 | -111.32 | -140.87 | 0.4456 |
| 2 | #51 refit_51 | -38.08 | -53.18 | -74.48 | -95.29 | 1.266 |
| 2 | #55 dual_control | -35.27 | -51.09 | -74.50 | -97.70 | 1.746 |
| 8 | #51 refit_51 | -30.86 | -22.39 | -32.31 | -47.70 | 8.494 |
| 8 | #55 dual_control | -41.16 | -21.45 | -31.83 | -49.41 | 8.903 |

Operating point #51 / #55: Va 126.575 / 126.066 V, Vk 4.4427 / 4.4428 V, Ip 0.27194 / 0.27383 mA, Ig2 0.17806 /
0.17617 mA; 1 kHz gain 19.911 / 19.869 dB. The fits differ most in H2 (2.6–2.8 dB at 0.05–2 V, 10.3 dB at 8 V),
which depends on the g3 / plate share; with g3 on the cathode both run at Vg3k = 0, not in the fit's weak g3 cut-off
region. Neither fit has been checked against a measured 6AS6 stage; this table compares the fits, it does not rank
them.

**Regenerated with k140 (#170).** The table and `fit_comparison.json` are from
`nice -n 19 python -m dk6as6.compare_fits` (from `prototypes/fullstage`) at `b8dd835` (main, 4 Dec 2026) with this
change's `compare_fits.py` (the `fir` field and `entry()`; the numbers are the same as the unchanged producer's, below)
on an Apple M1, macOS 15.6.1 arm64, Python 3.15.2 with the pinned `requirements.txt` (NumPy 2.5.4, SciPy 1.18.1). The record now names
its resampler (`"fir": "k140"`). `dk6as6/tests/test_compare_fits.py` checks it without a rerun: its #55 column must be
`compare_fits.entry()` of the committed `results.json` row P1 0.45 mA standard (the same DK run), field for field, and
its `fir` the stage default; the #51 parameters must be `validate.PARAMS["r51"]` and the difference block must follow
from the two columns. A rerun or rescore of `results.json` that leaves this record behind fails that test; the pre-#170
record fails it, even relabelled k140. `--rescore` reruns with the record's own `fir` and refuses a record without one
(a pre-#170 copy must be labelled `"shipped"` by hand); the same file tests that on a stubbed rerun.

*The cause of the change:* the switch of the stage's default resampler from the shipped FIR to #113's k140 (#134,
commit `9a3a62a` on the #104 branch, merged as `c8d882a`, PR #133). The old record was made at #102 with the shipped FIR,
the default then. Reruns of `compare_fits.compare()` as committed at each commit (a detached worktree, the same Python
and pins), each compared field by field with the record (190 fields, the new `fir` aside; the burst block left out
where the run's format predates #124 / #167):

| run | vs the pre-#170 record | vs the #170 record |
|---|---|---|
| `256f64f` (main before #133), default FIR | identical | 72 fields differ |
| `3e07fde` (#104 branch, parent of `9a3a62a`), default FIR | identical | 72 fields differ |
| `9a3a62a` (#134: default → k140), default FIR | 72 fields differ | identical |
| `c8d882a` (#133 merged), default FIR | 72 fields differ | identical |
| `b8dd835` (HEAD), `validate.FIR = "shipped"` | identical, burst block included | — |
| `b8dd835` (HEAD), default FIR (k140) | — | identical, burst block included |

So nothing else between #102 and HEAD moved these numbers: with the shipped FIR, HEAD reproduces the old record to the
bit, and with k140, `9a3a62a` gives the new non-burst numbers to the bit. `3e07fde` is `9a3a62a`'s parent, so the
change is bounded to that one commit; these six runs are all that were made (no wider bisect). Before → after (shipped
FIR → k140):

| field | #51 refit_51 | #55 dual_control |
|---|---|---|
| AC max deviation, chain, vs own reference (dB) | 8.5e-4 → 7.5e-5 | 8.5e-4 → 7.1e-5 |
| harmonics max deviation, tested, vs own reference (dB) | 2.00e-3 → 1.86e-3 | 2.97e-3 → 2.83e-3 |
| largest H2–H5 change (dB) | 2.4e-4 (8 V H5: −47.69827 → −47.69803) | 2.6e-4 (8 V H5: −49.41504 → −49.41478) |
| largest THD change (relative) | 1.1e-5 (8 V: 8.49349 → 8.49358 %) | 1.2e-5 (8 V: 8.90294 → 8.90304 %) |
| H1 at 8 V (V peak) | 66.25572 → 66.25564 | 64.39544 → 64.39537 |
| burst shift min_rel (29.0 ms) | 1.60e-5 → 1.63e-5 | 1.63e-5 → 1.65e-5 |
| burst tail τ tau_rel | 6.9e-5 → 4.4e-5 | 2.7e-6 → 2.8e-5 |
| burst traj_rel | 6.19e-5 → 6.20e-5 | 6.21e-5 → 6.22e-5 |

The operating points (so Rk) and the 1 kHz gains do not change, to the bit. The largest change of a #55 − #51
difference is 8e-5 dB (8 V H2: −10.29674 → −10.29682 dB), so no conclusion above changes: at two decimals only two
cells of the table move (8 V #51 THD 8.493 → 8.494 %, 8 V #55 H5 −49.42 → −49.41 dBc), and both fits still pass every
criterion.

## Modes (#111)
The Distortion switch's T / P1 / P2, wired as `circuit.MODES` (one table for the DK netlist and the ngspice netlists).
The v1 mode set is the original unit's three positions, the issue's starting point; the Mastering Plus P3 and the
Super 15 PK / SQ positions are out of scope (no sourced reason to include one was found). The mode is fixed per run
(`Stage(mode=)`; smooth switching is #115). Rk is solved for the target current in each mode, so `bias` stays the
meter reading.

### Supported envelope (`stage.SUPPORTED_MA`; PR #121 review)
> **Since #112 this section describes the stage without grid current (`grid_hardness=0`,
> `stage.SUPPORTED_MA_NO_GRID`, `envelope.json`).** The default stage models g1 grid current, and with it T is
> supported to 0.5 mA, limited by the aliasing gate rather than the law ("Grid current (#112)", at the end).

`Stage` accepts a mode / bias only inside the supported envelope and raises `UnsupportedSettingError` outside it;
`experimental=True` runs any setting with an `ExperimentalWarning` (`Stage.supported` records which). A setting is
supported only where all three hold:
1. **in the law** (`python -m dk6as6.envelope` → `envelope.json`): for host signals bounded by 8 V peak (validate.py's
   largest drive), g1 never goes positive (the valve law has no grid current and no positive-g1 data; that is #112)
   and the plate never goes below the cathode. Both are read on the **interpolated internal-rate** voltages the solver
   sees, not the host signal: the interpolator's onsets overshoot (an 8 V 18 kHz sine from silence reaches 8.63 V,
   PR #121 re-review). The stimulus class: tones at 20, 50, 100, 200, 500 Hz and 1, 2, 5, 10, 15, 18, 20 kHz, each from
   silence at sine phase (a slope onset) and at cosine phase (a full 8 V step onset), gated off at a peak (a step
   offset), at standard 8× and hq 16×. The worst case everywhere is the step onset at 20–200 Hz;
2. **validated:** passing same-model ngspice references (`status() == "passed"`, standard and hq) at or bracketing
   each end of the range (`test_committed_validation_every_supported_setting_passes`);
3. **aliasing:** within `aliasing.QUALITY_GATE_DBC` at every supported current (below).

Worst excursion over the whole stimulus class (both qualities):

| mode, bias | max Vg1k | where | min Vak | in the law |
|---|---|---|---|---|
| P1 0.1 mA | −4.347 V | hq, 100 Hz step onset | 148.2 V | yes |
| P1 0.6 mA | −3.170 V | hq, 20 Hz step onset | 30.2 V | yes |
| T 0.1 mA | −6.131 V | hq, 100 Hz step onset | 138.5 V | yes |
| T 0.25 mA | −2.064 V | hq, 100 Hz step onset | 63.6 V | yes |
| T 0.3 mA | −0.855 V | hq, 100 Hz step onset | 35.1 V | yes |
| T 0.35 mA | **+0.298 V** | 100 Hz step onset (standard and hq); also positive on the 18 kHz slope onset (+0.080 V) | 3.8 V | **no** |

| mode | supported | why it ends there |
|---|---|---|
| P1 | 0.1–0.6 mA (the documented range) | holds all three over the whole range, with ≥ 3.17 V of g1 margin |
| T | **0.1–0.3 mA** | at 0.35 mA an 8 V step onset takes g1 to +0.30 V; the top end (0.3 mA, 0.85 V of margin) lies between the passing 0.25 and 0.35 mA references (no reference at 0.3 mA: one would be another multi-hour run, #125) |
| P2 | **none: experimental only** | our wiring hypothesis on the fit's weakest g3 region (with the #51 fit its doubling vanishes; refit is #123), its 2 V aliasing fails the gate at every current, and its 0.6 mA burst τ fails CRIT. *Since #123 / #178: the tested g3 refits do not settle P2, and Michael decided (#178, 3 Dec 2026) that P2 is a voiced mode on #55 for v0.1, labelled as a modelling choice; its support waits on the aliasing gate (#113 / #146). The τ failure was resolved by #124; the aliasing figure is for the shipped FIR, and the default k140 resampler is measured in "g3 cut-off refit and P2 (#123)".* |

**Runtime guard.** The derivation covers its stimulus class only; larger inputs, or adversarial inter-sample peaks,
are not covered. So `Stage.process_internal` also counts every internal sample with Vg1k > 0 or Vak < 0
(`Stage.out_of_law`, `out_of_law_block`) and raises `OutOfLawWarning` for a block that has any, in every mode and
whether supported or not. It is a counter and a comparison per sample (realtime-safe, no change to the numerics;
P1's results are unchanged). Tested on the re-review's reproduction and on T just above its envelope.

Within T's envelope the DC point still extrapolates the fit in Vg2: Vg2k = 165 V at 0.1 mA and > 140 V below
~0.2 mA (the fit covers 60–140 V), and Vg3k = Vg2k is far above the fitted +12 V everywhere (where the share
saturates; "Where each mode sits in the fit"). That is disclosed, as P1's Vg1k = −5.28 V at 0.1 mA (just below the
fitted −5 V) has been since #110, not hidden behind the envelope. Panel consequence: in T the Bias knob's 0.3–0.6 mA
travel (knob 1 to 4.87) is not available; how the panel should handle that is #115 / Michael's call.

### What the sources say, and the wirings considered
**No source states how T, P1 or P2 is wired.** What is documented is each mode's character:
- T: "triode 'T' (even harmonics)" (M-ORIG §2); "The 'T' position provides a triode configuration, which generates
  mainly even-order harmonics" (SOS 2003). The whole-unit spec point is in T (M-MP p.10 / M-S15: 1 kHz, 0.25 mA,
  Function at T, 10 kΩ load, 0.2 % THD).
- P1: "pentode 'P1' (odd harmonics)" (M-ORIG §2); "a pentode configuration which creates odd-order harmonics" (SOS).
  "The P1 mode was also distinctly noisier than the triode mode" (SOS).
- P2: "an unusual version of pentode … more drastic distortion at high bias settings, especially when 'overdrive'
  is selected … frequency doubling effect" (M-ORIG §2), frequency doubling at 0.15–0.2 mA (M-ORIG §3);
  "far more drastic distortion effects, especially when used with high bias settings" and "Strangely, the P2 mode
  was also the quietest of all" (SOS); UA: P2 "unusual wiring", quieter than T / P1, polarity may invert at
  extremes, and no slight HF roll-off with the filter off (all as recorded in
  `prototypes/research/culture-vulture-controls.md`; the UA page returned HTTP 403 on 20 Nov 2026, so it was not
  re-read). The Mastering Plus manual puts frequency doubling on P2 / P3 "around 0.1mA" (M-MP p.6). "High bias" is
  low current on this reverse-acting control.

The only wiring-level statements found are forum speculation (GroupDIY, read 20 Nov 2026; S8 in #102):
- thread 42421, tardishead, 23 Dec 2010: "So in triode mode the screen grid and suppressor grid would be tied to
  the plate." and "P1 the suppessor to cathode and the screen through a resistor to B+" — "I would imagine", "Not
  sure about the Pentode 2 mode".
- thread 27906, Sorr, 30 May 2008, not identified as this unit ("I have forgotten the effect of the second pentode
  mode"): "The second pentode mode could alter the screen volts (probably lower)." and "It could also disconnect
  the screen bypass cap?"
- thread 42421, 0dbfs, 23 Dec 2010, from a photo: "Looks like the bias pot is dual ganged with the meter in series."

| mode | wiring | basis | label | confidence | status |
|---|---|---|---|---|---|
| T | **g2 + g3 strapped to the plate through 100 Ω (`Rstrap`), no screen supply** | tardishead (speculation); the 100 Ω stopper is #102's standard-practice value | inferred (speculation + practice) | low | **v1** |
| T | g2 → plate, g3 → cathode | the other common triode strapping [our note] | inferred | low | not implemented: in this model it differs only in how Ik splits between plate and screen, which are tied (below) |
| P1 | **g3 → cathode, g2 at a stiff 120 V** | tardishead (g3 → cathode); 120 V is the GE / Raytheon typical screen voltage (S9) | inferred | low | **v1, the default, unchanged since #118** |
| P1 | g3 → cathode, g2 through a dropping resistor to B+ | tardishead (speculation) | inferred | low | not implemented: no source gives the resistor or a bypass |
| P2 | **g3 → ground (so Vg3k = −Vk), g2 at the stiff 120 V** | #102 E9: of the hypotheses tried, the only one showing all three documented traits | **our hypothesis** | low | **v1** |
| P2 | lower screen volts, or the screen bypass removed | Sorr (speculation, not this unit) | hypothesis | very low | #102 E9 tried a 1 MΩ unbypassed and a 470k bypassed screen: neither shows the traits |
| P2 | g3 → g1 (signal on g3) | research note [our hypothesis] | hypothesis | very low | #102 E9: fails the traits |
| P2 | g3 → plate | — | hypothesis | — | #102 E9: no DC solution |

CG3 placement (a modelling choice, not a value): the 3.4 pF g3 input capacitance goes g3 → k in T and P2, as in
`fit6as6/results/6AS6_fit.inc`; only P1, where g3 is the cathode, keeps #118's g3 → g2. No mode shorts a valve
capacitance (tested). The ngspice subckt therefore comes in two variants, `models/6as6_dual.inc` (P1, unchanged)
and `models/6as6_dual_cg3k.inc` (T, P2), generated from the same expressions.

### Operating points and small signal (`python -m dk6as6.modes` → `modes.json`; DK, standard 8×)
Rk is solved for the target cathode current in each mode, so `bias` stays the meter reading (Ik = Ip + Ig2). In T
the whole of Ik flows through Ra (the screen is on the plate side), so Va falls by Ra = 270 V per mA against ~150 V
per mA in P1 (only Ip flows in Ra there).

| mode | bias | Rk | Va | Vk | Vg2k | Vg3k | Ip | Ig2 | gain 1 kHz | polarity | 20 kHz re 1 kHz |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P1 | 0.1 mA | 52.768 kΩ | 182.36 V | 5.277 V | 114.72 V | 0.000 V | 0.0653 mA | 0.0347 mA | 6.99 dB | inverting | -0.000 dB |
| P1 | 0.25 mA | 19.129 kΩ | 156.99 V | 4.782 V | 115.22 V | 0.000 V | 0.1593 mA | 0.0907 mA | 15.22 dB | inverting | -0.003 dB |
| P1 | 0.45 mA | 9.873 kΩ | 126.07 V | 4.443 V | 115.56 V | 0.000 V | 0.2738 mA | 0.1762 mA | 19.87 dB | inverting | -0.004 dB |
| P1 | 0.6 mA | 7.111 kΩ | 105.75 V | 4.267 V | 115.73 V | 0.000 V | 0.3491 mA | 0.2509 mA | 21.58 dB | inverting | -0.004 dB |
| T | 0.1 mA | 80.168 kΩ | 173.00 V | 8.017 V | 164.98 V | 164.980 V | 0.0707 mA | 0.0293 mA | 6.18 dB | inverting | +0.005 dB |
| T | 0.25 mA | 21.499 kΩ | 132.50 V | 5.375 V | 127.12 V | 127.118 V | 0.1766 mA | 0.0734 mA | 15.49 dB | inverting | -0.003 dB |
| T | 0.45 mA | 5.895 kΩ | 78.50 V | 2.653 V | 75.83 V | 75.834 V | 0.3173 mA | 0.1327 mA | 22.22 dB | inverting | -0.010 dB |
| T | 0.6 mA | 1.581 kΩ | 38.00 V | 0.949 V | 37.03 V | 37.033 V | 0.4211 mA | 0.1789 mA | 26.32 dB | inverting | -0.019 dB |
| P2 | 0.1 mA | 52.581 kΩ | 189.87 V | 5.258 V | 114.74 V | -5.258 V | 0.0375 mA | 0.0625 mA | -7.36 dB | non-inverting | -0.003 dB |
| P2 | 0.25 mA | 19.057 kΩ | 174.05 V | 4.764 V | 115.24 V | -4.764 V | 0.0961 mA | 0.1539 mA | -4.78 dB | non-inverting | -0.005 dB |
| P2 | 0.45 mA | 9.831 kΩ | 155.12 V | 4.424 V | 115.58 V | -4.424 V | 0.1662 mA | 0.2838 mA | -1.09 dB | non-inverting | -0.006 dB |
| P2 | 0.6 mA | 7.079 kΩ | 142.73 V | 4.247 V | 115.75 V | -4.247 V | 0.2121 mA | 0.3879 mA | 1.92 dB | non-inverting | -0.006 dB |

- **T reaches 0.1–0.6 mA** with Rk 80.2–1.58 kΩ (#102: "T 80k down to 1.6k"; tested). **P2** needs nearly P1's Rk
  (52.6–7.08 kΩ), since its screen takes the current its plate loses.
- **P2 is the quiet mode**, as documented (UA, SOS): its small-signal gain is 14–20 dB below P1's at every current
  (−7.4 to +1.9 dB against +7.0 to +21.6 dB). #102 E9 gave −4 to −6 dB at 0.15–0.3 mA; the DK stage gives −6.24 to
  −3.98 dB there.
- **P2 is non-inverting** where P1 and T invert: with g3 on ground, Vg3k = −Vk, so a rise on g1 raises Vk and cuts
  the plate's share faster than it raises the cathode current. UA records that P2's polarity "may invert at
  extremes"; here it is inverted relative to P1 / T at small signal at every current. This is a property of the hypothesis, not a
  measurement.
- **HF roll-off.** The UA manual records a slight HF roll-off with the filter off except in P2. The stage alone
  rolls off by at most 0.019 dB at 20 kHz in every mode (T at 0.6 mA), so if the unit's roll-off is real it comes
  from somewhere this stage does not model (the filter's "off" position, the output stage or #103's network), not
  from the mode wiring.

### Harmonic profile (1 kHz, 0.5 / 2 / 8 V peak in; `modes.json` has 0.05–8 V at ten currents)
"even − odd" is the energy of H2 + H4 over H3 + H5.

| mode | bias | 0.5 V: H2 / H3 dBc, THD | 2 V | 8 V | even − odd at 0.5 / 2 / 8 V |
|---|---|---|---|---|---|
| T | 0.1 mA | -58.4 / -96.8, 0.121 % | -46.2 / -72.6, 0.489 % | -32.4 / -45.8, 2.46 % | +38.4 / +26.4 / +13.4 dB |
| T | 0.25 mA | -53.9 / -94.3, 0.203 % | -41.7 / -70.0, 0.821 % | -27.8 / -42.5, 4.16 % | +40.4 / +28.3 / +14.7 dB |
| T | 0.45 mA | -46.6 / -96.4, 0.47 % | -34.4 / -71.5, 1.92 % | -14.5 / -23.7, 20.2 % | +49.8 / +37.1 / +9.3 dB |
| T | 0.6 mA | -38.2 / -68.2, 1.23 % | -18.2 / -22.7, 16.4 % | -8.1 / -26.2, 40.3 % | +30.0 / +4.0 / +16.6 dB |
| P1 | 0.1 mA | -58.5 / -86.1, 0.119 % | -45.9 / -61.6, 0.512 % | -23.9 / -29.0, 7.43 % | +27.6 / +15.7 / +5.2 dB |
| P1 | 0.25 mA | -76.2 / -81.3, 0.0177 % | -72.7 / -56.8, 0.147 % | -24.8 / -25.3, 8.17 % | +5.0 / -15.0 / +0.9 dB |
| P1 | 0.45 mA | -47.0 / -75.4, 0.446 % | -35.3 / -51.1, 1.75 % | -41.2 / -21.4, 8.9 % | +28.4 / +15.8 / -9.9 dB |
| P1 | 0.6 mA | -40.1 / -72.9, 0.987 % | -28.4 / -48.6, 3.84 % | -27.5 / -19.6, 11.9 % | +32.8 / +20.3 / -5.4 dB |
| P2 | 0.1 mA | -13.7 / -59.1, 20.5 % | -1.8 / -33.5, 81.3 % | 17.8 / 2.9, 829 % | +45.4 / +31.7 / +14.8 dB |
| P2 | 0.25 mA | -8.5 / -52.7, 37.8 % | 4.1 / -28.1, 161 % | 36.9 / 13.1, 7.45e+03 % | +44.2 / +32.3 / +22.9 dB |
| P2 | 0.45 mA | -7.7 / -45.6, 41 % | 6.3 / -20.5, 207 % | 25.4 / -18.5, 1.98e+03 % | +37.9 / +26.8 / +27.8 dB |
| P2 | 0.6 mA | -9.0 / -44.0, 35.5 % | 5.7 / -18.2, 194 % | 21.3 / -15.7, 1.23e+03 % | +35.0 / +23.9 / +26.1 dB |

- **T is even-dominant at every current and drive** (even − odd +4.0 to +57 dB over the whole grid), as documented
  ("even harmonics", M-ORIG; "mainly even-order harmonics", SOS). Tested (`test_mode_harmonic_character`).
- **P1 is not reliably "odd"**, as #102 already found: H3 leads only near the H2 null (0.25 mA at 2 V: −15 dB) and
  at 8 V from 0.3 mA up. Not asserted in the tests.
- **P2 doubles the frequency.** H2 ≥ H1 from 1.5 V at 0.2–0.6 mA, from 2 V at 0.15 mA and from 3 V at 0.1 mA; above
  2–6 V the fundamental *falls* as the drive rises (the "inverted dynamics" of M-MP's P2 / M-S15's SQ3):

  | P2 bias | H2 ≥ H1 from (drive grid 0.05–8 V) | H1 peaks at | H1 there |
  |---|---|---|---|
  | 0.1 mA | 3 V | 4 V | 1.241 V |
  | 0.15 mA | 2 V | 4 V | 1.362 V |
  | 0.2 mA | 1.5 V | 4 V | 1.362 V |
  | 0.25 mA | 1.5 V | 4 V | 1.293 V |
  | 0.3 mA | 1.5 V | 3 V | 1.267 V |
  | 0.35 mA | 1.5 V | 3 V | 1.264 V |
  | 0.4 mA | 1.5 V | 3 V | 1.273 V |
  | 0.45 mA | 1.5 V | 2 V | 1.313 V |
  | 0.5 mA | 1.5 V | 2 V | 1.437 V |
  | 0.6 mA | 1.5 V | 6 V | 2.009 V |

  Against the sources: frequency doubling appears, but **not specifically at the documented currents** (0.15–0.2 mA,
  M-ORIG §3; "around 0.1mA", M-MP p.6): the model doubles at every current, and needs *more* drive at 0.1 mA than at
  0.45 mA. Likewise the documented "more drastic distortion at high bias settings" (low current) is the reverse
  here: P2's THD at 0.5 V is 20.5 % at 0.1 mA and 41 % at 0.45 mA. No unit has been measured, so neither is a match
  or a mismatch to the inspiring unit, only to its manuals' wording.
- **P2 depends on the fit's g3 toe** (measured in #123: "g3 cut-off refit and P2 (#123)" below). With the #51 parameters (`refit_51`, the same data with KR = 0, XA = 1) the same
  P2 circuit gives +4.6 to +5.8 dB more small-signal gain and **no doubling at 2 V** (H2 −4.4 / −2.2 / −0.4 dBc at
  0.15 / 0.25 / 0.45 mA, against +0.8 / +4.1 / +6.3 dBc with `dual_control`; scratch run, not committed). The
  mechanism (g1 and g3 acting on the plate current in opposite directions through Vk) is structural; its size is
  not settled by the fit.

### Where each mode sits in the fit (`modes.json` "swing" / "outside_fit"; fit ranges from `fit6as6/README.md`)
The #55 fit's data cover Ec2 60–140 V, Ec1 −5…0 V, Ec3 about −9…+12 V (to −14 V only at Ec2 = 120 V, Ec1 = −2 V),
Eb 20–435 V, with no positive-g1 data and no grid current (Ig1 = Ig3 = 0 here).

| | P1 | T | P2 |
|---|---|---|---|
| Vg3k | 0 (the fitted Ec3 = 0 families) | = Vg2k: +37…+165 V at rest, +17…+186 V on the 1 kHz sines while the stage stays physical (below): far above +12 V | = −Vk: −5.26 (0.1 mA) to −4.25 V (0.6 mA) at rest; −7.0…−2.6 V at 2 V, −12.4…−0.0 V at 8 V |
| what the fit does there | fitted | the share saturates at FMAX (z ≫ 0) and the KR term is off, so Ik = Ik0(Vg1k, Vg2k): Koren's law in g1 and g2 | the g3 cut-off toe, the fit's weakest region: toe points at Ec3 −4.7…−8 V read 1.5–3.1× high (#25; up to 2.4× for #51, not re-measured for #55); gm(g3) bias +3 % at −6…0 V, +74 % below −6 V; Ik drop past cut-off one fitted fraction (KR = 0.27) |
| Vg2k | 108–120 V (EC2 − Vk) | **> 140 V below ~0.2 mA** (165 V at 0.1 mA), **< 60 V above ~0.52 mA** (37 V at 0.6 mA), at rest | 108–120 V |
| Vg1k | −5.28 V at rest at 0.1 mA, i.e. just below the lowest fitted Ec1 at ≤ 0.15 mA (as since #110) | −8.0 V at rest at 0.1 mA; **positive** at 0.4 mA / 8 V, 0.45 mA / 8 V, 0.5 mA / 4 V, 0.6 mA / 2 V (below) | as P1 |
| Ic3 needed? | no: g3 is the cathode | not to first order: a real g3 current would flow into the same strapped node, and only the plate / screen split behind the 100 Ω Rstrap would change (Rstrap · Ig2 ≤ 18 mV at rest) | **no**: Vg3k = −Vk ≤ 0 always (Vk = Rk · Ik ≥ 0), so g3 never collects current |
| g3 refit needed? | no | no | **probably**, before P2's numbers are relied on (previous section). *#123 did it: the refit does not settle P2 and is not adopted ("g3 cut-off refit and P2 (#123)")* |

**T at high current and drive leaves the valve law entirely.** With Rk down to 1.6 kΩ there is little cathode
feedback, so g1 goes positive, and with g2 strapped to the plate the Koren term (floored at Vg2 = 1 mV) still
conducts as Vg2k reaches 0: E1 → Vg1 for a positive g1, so the screen keeps drawing current with the plate at or below
the cathode and the plate is driven far negative. Lowest Vak and highest Vg1k over the 1 kHz sines:

| T, bias | 0.5 V in | 2 V | 4 V | 8 V |
|---|---|---|---|---|
| 0.25 mA | Vg1k ≤ -5.18 V, Vak ≥ 124 V | Vg1k ≤ -4.60 V, Vak ≥ 114 V | Vg1k ≤ -3.85 V, Vak ≥ 100 V | Vg1k ≤ -2.44 V, Vak ≥ 72 V |
| 0.35 mA | Vg1k ≤ -3.69 V, Vak ≥ 97 V | Vg1k ≤ -2.93 V, Vak ≥ 82 V | Vg1k ≤ -1.96 V, Vak ≥ 61 V | Vg1k ≤ -0.16 V, Vak ≥ 17 V |
| 0.4 mA | Vg1k ≤ -2.99 V, Vak ≥ 83 V | Vg1k ≤ -2.15 V, Vak ≥ 65 V | Vg1k ≤ -1.07 V, Vak ≥ 40 V | **Vg1k ≤ +0.57 V, Vak ≥ -24 V** |
| 0.45 mA | Vg1k ≤ -2.33 V, Vak ≥ 69 V | Vg1k ≤ -1.40 V, Vak ≥ 48 V | Vg1k ≤ -0.21 V, Vak ≥ 18 V | **Vg1k ≤ +0.70 V, Vak ≥ -100 V** |
| 0.5 mA | Vg1k ≤ -1.70 V, Vak ≥ 55 V | Vg1k ≤ -0.67 V, Vak ≥ 30 V | **Vg1k ≤ +0.54 V, Vak ≥ -12 V** | **Vg1k ≤ +0.88 V, Vak ≥ -213 V** |
| 0.6 mA | Vg1k ≤ -0.53 V, Vak ≥ 26 V | **Vg1k ≤ +0.57 V, Vak ≥ -29 V** | **Vg1k ≤ +0.95 V, Vak ≥ -259 V** | **Vg1k ≤ +1.56 V, Vak ≥ -746 V** |

A real valve would draw grid current there (clamping g1 near 0 V through Rgs and the coupling network), and no
electrode below the cathode collects electrons; this model has neither. **These T settings (≥ 0.4 mA at 8 V,
≥ 0.5 mA at 4 V, 0.6 mA from 2 V) are not physical**, whatever the DK and ngspice agreement below says (both run
the same law). On these 1 kHz steady-state sines T stays at Vg1k ≤ −0.16 V and Vak ≥ 17 V up to 0.35 mA at every drive
up to 8 V; with tone onsets from silence the limit is 0.3 mA ("Supported envelope"). Fixing it needs
either a g1 grid-current model for the 6AS6 (no sheet gives one) or a positive-screen-voltage condition on the
cathode current: both change the #55 valve law, so they are left to Michael (below), not invented here.


### Validation against the same-model ngspice references (`dk/validate.CRIT` unchanged)
References `spice6as6/reference_dual_{T,P2}_{0.1,0.25,0.45,0.6}mA.json` and `reference_dual_T_0.35mA.json` (added for
the top of T's envelope; 2.5 h, of which ~2 h is the burst's silent start, as #120's 0.6 mA): ngspice 41, the conda-forge osx-64 build of
#118 / #120 (under Rosetta), `spice/run_refs.SOLVER` unchanged, the netlists generated from `circuit.VALUES` and
`circuit.MODES` (`stage_6as6_{T,P2}.cir` are the committed 0.45 mA copies). Each took 1.3–2.4 h, all eight run
side by side (`run_refs.py dual/T dual/P2`); none needed the solver settings touched. `python -m dk6as6.validate`
→ `results_T.json`, `results_P2.json` (P1's `results.json` is unchanged, CPU time apart; it and `aliasing.json` were
regenerated by this branch and compared).

**T**

| criterion | 0.1 mA std 8× | 0.1 mA hq 16× | 0.25 mA std 8× | 0.25 mA hq 16× | 0.35 mA std 8× | 0.35 mA hq 16× | 0.45 mA std 8× | 0.45 mA hq 16× | 0.6 mA std 8× | 0.6 mA hq 16× |
|---|---|---|---|---|---|---|---|---|---|---|
| op point, worst rel. (< 0.001) | 1.8e-09 | 1.8e-09 | 1.1e-09 | 1.1e-09 | 2.8e-09 | 2.8e-09 | 1.5e-09 | 1.5e-09 | 7.9e-09 | 7.9e-09 |
| small signal, stage (< 0.1 dB) | 0.00010 dB | 0.00002 dB | 0.00005 dB | 0.00001 dB | 0.00012 dB | 0.00003 dB | 0.00019 dB | 0.00005 dB | 0.00035 dB | 0.00009 dB |
| small signal, whole chain (< 0.1 dB) | 0.00076 dB | 0.00108 dB | 0.00084 dB | 0.00110 dB | 0.00088 dB | 0.00111 dB | 0.00092 dB | 0.00112 dB | 0.00101 dB | 0.00114 dB |
| H2–H5 worst tested, ref > −90 dBc (< 0.1 dB) | 0.00048 dB (H2, 0.05 V; 8 tested) | 0.00050 dB (H5, 8 V; 8 tested) | 0.00037 dB (H4, 8 V; 8 tested) | 0.00036 dB (H4, 8 V; 8 tested) | 0.00180 dB (H5, 8 V; 9 tested) | 0.00178 dB (H5, 8 V; 9 tested) | 0.00390 dB (H4, 2 V; 5 tested; 8 V not compared: exp cap) | 0.00391 dB (H4, 2 V; 5 tested; 8 V not compared: exp cap) | 0.00016 dB (H2, 0.05 V; 3 tested; 2 V, 8 V not compared: exp cap) | 0.00016 dB (H2, 0.05 V; 3 tested; 2 V, 8 V not compared: exp cap) |
| burst shift / trajectory (< 0.5 % / 0.5 %) | 0.067 % / 0.0075 % | 0.067 % / 0.0075 % | 0.069 % / 0.0076 % | 0.068 % / 0.0076 % | 0.069 % / 0.0077 % | 0.069 % / 0.0077 % | 0.070 % / 0.0077 % | 0.069 % / 0.0077 % | not compared: exp cap (1.25 % / 15.84 %) | not compared: exp cap (1.25 % / 15.84 %) |
| Newton non-converged (sines + burst) | 0 (max 3 it.) | 0 (max 3 it.) | 0 (max 3 it.) | 0 (max 3 it.) | 0 (max 3 it.) | 0 (max 3 it.) | 0 (max 4 it.) | 0 (max 4 it.) | 0 (max 6 it.) | 0 (max 5 it.) |
| status (validate.status) | **passed** | **passed** | **passed** | **passed** | **passed** | **passed** | inconclusive, unsupported | inconclusive, unsupported | inconclusive, unsupported | inconclusive, unsupported |

**P2**

| criterion | 0.1 mA std 8× | 0.1 mA hq 16× | 0.25 mA std 8× | 0.25 mA hq 16× | 0.45 mA std 8× | 0.45 mA hq 16× | 0.6 mA std 8× | 0.6 mA hq 16× |
|---|---|---|---|---|---|---|---|---|
| op point, worst rel. (< 0.001) | 1.7e-09 | 1.7e-09 | 2.7e-09 | 2.7e-09 | 2.4e-09 | 2.4e-09 | 2.6e-09 | 2.6e-09 |
| small signal, stage (< 0.1 dB) | 0.00006 dB | 0.00001 dB | 0.00009 dB | 0.00002 dB | 0.00011 dB | 0.00003 dB | 0.00011 dB | 0.00003 dB |
| small signal, whole chain (< 0.1 dB) | 0.00084 dB | 0.00110 dB | 0.00087 dB | 0.00111 dB | 0.00087 dB | 0.00111 dB | 0.00087 dB | 0.00111 dB |
| H2–H5 worst tested, ref > −90 dBc (< 0.1 dB) | 0.02467 dB (H4, 0.5 V; 12 tested) | 0.02468 dB (H4, 0.5 V; 12 tested) | 0.03942 dB (H4, 0.5 V; 12 tested) | 0.03944 dB (H4, 0.5 V; 12 tested) | 0.04881 dB (H4, 0.5 V; 13 tested) | 0.04882 dB (H4, 0.5 V; 13 tested) | 0.06713 dB (H4, 0.5 V; 13 tested) | 0.06714 dB (H4, 0.5 V; 13 tested) |
| burst shift / trajectory (< 0.5 % / 0.5 %) | 0.059 % / 0.0066 % | 0.059 % / 0.0066 % | 0.058 % / 0.0064 % | 0.058 % / 0.0064 % | 0.057 % / 0.0063 % | 0.057 % / 0.0064 % | 0.057 % / 0.0063 %; τ 53 % (**> 1 %**; tail fit 0.03 %) | 0.056 % / 0.0063 %; τ 53 % (**> 1 %**; tail fit 0.03 %) |
| Newton non-converged (sines + burst) | 0 (max 3 it.) | 0 (max 3 it.) | 0 (max 3 it.) | 0 (max 3 it.) | 0 (max 3 it.) | 0 (max 3 it.) | 0 (max 3 it.) | 0 (max 3 it.) |
| status (validate.status) | **passed**, unsupported | **passed**, unsupported | **passed**, unsupported | **passed**, unsupported | **passed**, unsupported | **passed**, unsupported | failed, unsupported | failed, unsupported |

- **Statuses** (`validate.status`): a case is `passed` only if every criterion passed, `failed` if any failed, and
  `inconclusive` if a criterion could not be compared (it reads `None`). A non-pass is never counted as a pass, and
  `python -m dk6as6.validate` fails if any *supported* setting is not `passed`. Unsupported settings are run as
  experimental and recorded with `"supported": false`.
  - *Inconclusive: ngspice's exp() cap* (T 0.45 and 0.6 mA, outside T's envelope). ngspice 41 clamps a B-source
    `exp()` argument at 227.9559 (checked: `ln(1+exp(300))` evaluates to 227.9559), so the subckt's Koren term
    `ln(1 + exp(KP (1/MU + Vg1k/max(Vg2k, 1 mV))))` stops being the DK law (an exact softplus) once Vg1k / Vg2k passes
    ~1.5: a positive g1 over a screen near 0 V. `validate.exp_capped` detects it on exactly the unphysical cases
    (0.45 mA / 8 V, 0.6 mA / 2 and 8 V, the 0.6 mA burst), never inside any supported envelope (tested). There the two
    laws disagree (up to 13.8 dB in H1; burst shift 1.25 %, trajectory 15.8 % at 0.6 mA), so those criteria are not
    compared and the cases are `inconclusive`. Emitting a stable softplus in the subckt and regenerating would make the
    reference agree, but only about a stage that is outside the valve law anyway (it would not make these settings
    supported); it is left for the C++ port's reference work.
  - *Failed: P2's recovery τ at 0.6 mA* (CRIT's 1 %: DK 41.7 ms against ngspice 87.8 ms). This is the only finite τ
    among the P1 and P2 references, and the metric, not the stage, is what differs: it starts from the 30.5 ms sample,
    whose cycle mean still straddles the burst's end (ngspice +0.110 mV, DK +0.187 mV above rest), and takes 1/e of
    that. From 31 ms on the two tails agree to ≤ 0.28 % at every current, and a log-linear fit over 31–118 ms gives the
    same decay constant to ≤ 0.03 % (`tail_tau_fit_rel`; 87.61 ms ngspice, 87.58 ms DK). The criterion and the shared
    metric (`spice/run_refs.burst_metrics`, also the 12AX7 stage's and P1's) are left as they are, the case is
    `failed`, and CI carries it: `test_p2_0p6mA_burst_recovery_tau_crit` is a strict xfail (it turns CI red if it
    starts passing) beside `test_p2_0p6mA_burst_shift_trajectory_and_tail`, which passes. P2 is unsupported anyway.
    *Resolved by #112 (#124): with the full-window tail τ as the recovery criterion P2 0.6 mA passes (0.031 %); the
    xfail is now a real assertion ("Grid current (#112)", "Burst recovery measure").*
- **P2's H4 at 0.5 V** is the largest tested deviation of any mode (0.025–0.067 dB, rising with current; P1 and T
  ≤ 0.004 dB), within the 0.1 dB criterion. TIGHT does not reduce it: it moves the reference the other way at every
  current (#125, below). The analysis window is a plausible explanation, supported but not quantified by longer-window
  scratch runs (below).
- **Newton:** zero non-converged samples on the 0.05 / 0.5 / 2 / 8 V sines and the 4 V burst in every mode at every
  current, standard and hq; at most 3 iterations in P1, P2 and T up to 0.35 mA, 4 in T at 0.45 mA, 6 at 0.6 mA (the
  unphysical cases). Same contract as `dk6as6/solver.py` / #7; nothing in the solver changed.
- **Silence:** `test_silence_has_no_startup_thump` (< 1 µV over 100 ms) passes in all three modes at 0.1, 0.45 and
  0.6 mA, standard and hq.
- **CI** runs P1 as before, T at standard at 0.25 mA (its highest reference inside the envelope), the P2 0.6 mA burst,
  the envelope's onset checks, and checks the
  committed `results_*.json` statuses; `python -m dk6as6.validate` runs every mode at every bias, standard and hq.

### TIGHT convergence of the new references (`spice6as6/convergence_dual_{T,P2}_*mA.json`, #125)
`run_refs.TIGHT` (reltol, abstol, vntol, chgtol / 10; time step and max step / 2) against each committed reference, as
for P1. Status per mode and reference current (`run_refs.MODE_BIASES`; P2 has no 0.35 mA reference). Each missing
record is listed with its reason in `run_refs.TIGHT_NOT_RUN`, and `test_every_dual_reference_has_a_tight_status`
fails if a reference has neither a complete record nor a reason. Where TIGHT fails (T 0.1–0.35 mA) the references
have the weaker **time-step-only** check instead (below), never counted as TIGHT:

| mode | 0.1 mA | 0.25 mA | 0.35 mA | 0.45 mA | 0.6 mA |
|---|---|---|---|---|---|
| T | TIGHT **failed**: first step (below); time-step-only done (25 min) | TIGHT **failed**: first step; time-step-only done (25 min) | TIGHT **failed**: first step; time-step-only done (83 min) | done (#121) | **out of range** (below) |
| P2 | done (41 min) | done (48 min) | no reference | done (42 min) | done (59 min) |

Command and toolchain (2 Dec 2026, #125; one ngspice at a time, `nice -n 19`, the default 4 h `NGSPICE_TIMEOUT_S`;
`out_tight/` staged and published through `spice/publish.py`):

```sh
cd prototypes/fullstage
nice -n 19 python spice6as6/run_refs.py --convergence dual/P2:0.1 dual/P2:0.6 dual/P2:0.25 dual/P2:0.45
```

with the native arm64 ngspice 41 that #126 makes the default on Apple Silicon (`spice/build_ngspice.sh`). The P2
0.25 / 0.45 mA records are whole reruns: they replace #121's main-analysis-only records (`burst: null`, killed 3.5 h
in under Rosetta); they reproduce those records' main analyses to ≤ 1.3e-4 dB above −90 dBc, with the op point
and AC identical. T 0.45 mA is #121's record (conda-forge osx-64 ngspice 41 under Rosetta), unchanged. Wall times
are main + burst. A bare `--convergence dual/T` now skips the `TIGHT_NOT_RUN` cases and prints why.

| change under TIGHT | T 0.45 mA | P2 0.1 mA | P2 0.25 mA | P2 0.45 mA | P2 0.6 mA |
|---|---|---|---|---|---|
| op point, AC | 0 / 0 dB | 0 / 0 dB | 0 / 0 dB | 0 / 1e-8 dB | 0 / 0 dB |
| H2–H5 with reference above −90 dBc, max | 8.2e-3 dB (H4, 2 V, −80.0 dBc) | 1.1e-2 dB (H4, 0.5 V, −72.1 dBc) | 3.4e-3 dB (H5, 2 V, −68.5 dBc) | 3.2e-3 dB (H3, 0.05 V, −85.6 dBc) | 2.6e-3 dB (H4, 0.5 V, −74.3 dBc) |
| DK stage's worst tested deviation (standard), for scale | 3.8e-3 dB (H4, 2 V) | 2.5e-2 dB (H4, 0.5 V) | 3.9e-2 dB (H4, 0.5 V) | 4.9e-2 dB (H4, 0.5 V) | 6.7e-2 dB (H4, 0.5 V) |
| H2–H5 at −90 to −120 dBc, max | 0.025 dB (H4, 0.5 V, −116.5 dBc) | 5.7e-4 dB (H3, 0.05 V, −98.9 dBc) | 0.15 dB (H5, 0.5 V, −103.1 dBc) | 0.077 dB (H5, 0.5 V, −96.3 dBc) | 0.072 dB (H5, 0.5 V, −96.1 dBc) |
| burst shift (#167) / trajectory, relative | 3.4e-6 / 1.0e-7 | 4.9e-7 / 5.2e-8 | 3.5e-7 / 7.3e-8 | 2.7e-7 / 3.2e-8 | 2.3e-7 / 6.4e-8 |
| burst recovery: tail τ (#124), relative | 4.3e-8 | 2.1e-7 | 2.2e-7 | 9.1e-8 | 1.2e-6 |

- **Every completed record is inside CRIT** with room: above −90 dBc the references move by ≤ 1.1e-2 dB against the
  0.1 dB criterion (9× margin at the closest, P2 0.1 mA), the op point and AC not at all, the burst by ≤ 3.4e-6 against 5e-3 / 1e-2 / 5e-3.
  No committed reference was changed.
- **But at T 0.45 mA and P2 0.1 mA the reference's sensitivity to TIGHT is of the same order as the DK deviation.**
  Signed, on the same harmonic (change under TIGHT; DK stage minus reference): T 0.45 mA H4 at 2 V −8.2e-3 dB;
  −3.8e-3 dB. P2 0.1 mA H4 at 0.5 V +1.1e-2 dB; −2.5e-2 dB. A finite change under tighter settings is a sensitivity,
  not a bound on the reference's error, and it does not split the DK deviation into reference and method parts. So at
  these two points the DK deviation cannot be called a method difference below ~1e-2 dB. Both are well inside the
  criterion. (P1's references move ≤ 1.1e-3 dB.)
- **T 0.6 mA: out of range, not run.** It is above T's supported envelope with or without grid current
  (`stage.SUPPORTED_MA` T 0.1–0.5 mA; without grid current, the model these `dual` references run, 0.1–0.3 mA), so it
  validates nothing the stage ships. Its TIGHT burst would also be slow: its silent lead-in did not finish 1 ms in
  120 s (the silent-start chatter of "ngspice at rest at 0.6 mA", above).
- **T 0.1 / 0.25 / 0.35 mA: TIGHT aborts at ngspice's first time steps.** These are T's supported (no-grid) currents
  and the bracket above them, so this is the gap that matters. The references themselves run at the unchanged #5
  settings; nothing was loosened. Every TIGHT transient that aborts does so within its first ~10 ns:

  | T, TIGHT | 0.05 V sine | 0.5 V sine | 2 V sine | 8 V sine | 4 V burst (silent lead-in) |
  |---|---|---|---|---|---|
  | 0.1 mA | aborts | aborts | aborts | aborts | aborts |
  | 0.25 mA | aborts | aborts | aborts | aborts | aborts |
  | 0.35 mA | runs | aborts | aborts | aborts | no abort, but 5 ms of the silence not done in 11 min |
  | 0.45 mA (#121) | runs | runs | runs | runs | runs |

  ```
  doAnalyses: TRAN:  Timestep too small; time = 2.5252e-09, timestep = 4.97252e-19: trouble with node "in1"
  tran simulation(s) aborted
  ```
  (T 0.25 mA, 0.05 V sine; the native arm64 build gives the same abort as #121's Rosetta one.) Through the command
  itself (`run_refs.py --convergence dual/T:0.1`, `dual/T:0.25`, `dual/T:0.35`, 2 Dec 2026): T 0.1 and 0.25 mA fail
  in 1 s, every sine aborting as above; T 0.35 mA runs its 0.05 V sine and aborts the other three (6.5 min). `run()`
  raises and nothing is published. The sine table's burst column is from scratch runs. **Diagnosis** (scratch
  runs of the generated netlists, first 1–5 ms; ngspice 41 source, `src/spicelib/analysis/`):
  - *It is the truncation-error (LTE) test, not Newton.* With the LTE test switched off (`.options trtol=1e9`, a
    diagnostic only) T 0.25 mA's TIGHT sine and burst run, so Newton converges at every step. `method=gear` and
    `xmu=0.1` abort the same way. The node ngspice names is the last one to fail any Newton iteration's convergence test
    (`maths/ni/niconv.c`, `CKTtroubleNode`), not the cause of the rejection.
  - *It takes the charge tolerances together.* Over all 16 combinations (T 0.25 mA, 0.05 V sine) of the four tolerances at SOLVER or TIGHT
    (TIGHT step), it aborts only with reltol 1e-7 **and** chgtol 1e-17 **and** abstol 1e-15 or vntol 1e-10. ngspice's
    LTE tolerance for a capacitor is max(abstol + reltol·|i|, reltol·max(|q|, chgtol)/Δt) (`cktterr.c`). For a
    capacitor at rest (q, i ≈ 0) that is abstol and reltol·chgtol: TIGHT divides the charge term by 100
    (1e-22 → 1e-24 C), not by 10.
  - *What it rejects is a fixed step at t = 0, not signal.* The silent burst aborts too. The first transient points
    move the cathode by ~4e-8 V from the `.op` solution and back (5.37479449 → 5.37479445 V at T 0.25 mA, within
    Newton's reltol·Vk), and the valve capacitances couple that onto the input coupling cap: V(in1) − V(gl) steps by
    ~1.3e-15 V, ~1.3e-22 C on Cin (2.6e-16 V at T 0.45 mA, which runs). The LTE estimate is a divided difference of
    the charge, so a fixed step reads as an error growing as 1/Δt²: once it exceeds the tolerance no time step passes,
    and the step is cut to `delmin` (here ~5e-19 s) at the first point after t = 0.
  - *Not fixed: no sourced setting removes it.* Keeping chgtol at SOLVER's 1e-16 (so reltol·chgtol is 10× tighter,
    like the other tolerances) only raises the threshold 10×. T 0.35 mA's four sines then run, but T 0.25 mA still
    aborts on the 8 V sine and T 0.1 mA on 0.5 / 2 / 8 V. That would change what TIGHT means without completing the
    set, so it was not adopted. Michael chose the 12AX7 study's time-step-only variant instead (PR #176), below.

- **TIGHT does not reduce P2's H4 deviation at 0.5 V; it widens it.** Signed, on that harmonic at 0.1 / 0.25 / 0.45 /
  0.6 mA: TIGHT moves the reference by +1.1e-2 / +1.2e-3 / +8.8e-4 / +2.6e-3 dB, and the DK stage sits −0.025 /
  −0.039 / −0.049 / −0.067 dB from it, so against the TIGHT run the DK stage is −0.036 / −0.041 / −0.050 / −0.070 dB
  away (#125, PR #176 review). These are sensitivities, not error bounds, and they do not decompose the deviation.
  It is not the DK time step (standard and hq agree to 1e-5 dB). A plausible explanation is the analysis window: P2
  rectifies strongly (H2 −8.5 dBc at 0.5 V), so the 0.1 s coupling caps are still settling, and the DK's input
  starts through the interpolator's ramp where ngspice's starts abruptly. Scratch runs support it without
  quantifying it: the same reference reads H3 0.04 dB and H5 5.7 dB apart over 0.3–0.4 s and 0.4–0.5 s, and the DK's
  H4 moves by 0.037 dB from a 0.5 s to a 1 s sine. A setup limit for strongly rectifying modes, within the criterion;
  not changed here.

#### The weaker time-step-only check at T 0.1 / 0.25 / 0.35 mA (`convergence_dual_T_*mA_step.json`, #125)
**This is not TIGHT.** `run_refs.STEP_ONLY` = `spice/run_refs.TIGHT["step"]` (the 12AX7 study's variant, `spice/RESULTS.md`
v3): the committed `SOLVER` tolerances (reltol 1e-6, abstol 1e-14, vntol 1e-9, chgtol 1e-16) with TIGHT's halved time
step and max step (0.25 µs). It shows how much the references move when the **time step** is halved. It says nothing
about the solver **tolerances**: TIGHT's tighter tolerances are the part that aborts at t = 0, and no record here tests them.
Each record carries `"variant": "step"` and a `"check"` text saying so, and has its own file name, so it cannot be
read as a TIGHT record (`test_step_only_records_are_labelled_and_inside_crit`). Same comparison as TIGHT
(`run_refs.convergence(..., variant="step")`), the same toolchain and conditions as the P2 runs (native arm64
ngspice 41, one at a time, `nice -n 19`), 2–3 Dec 2026:

```sh
cd prototypes/fullstage
nice -n 19 python spice6as6/run_refs.py --convergence-step     # = dual/T:0.1 dual/T:0.25 dual/T:0.35
```

Every analysis gets past t = 0 (probes before the runs: 1 ms of each sine and burst, 0.1 ms of the T 0.35 mA burst,
whose silent lead-in is as slow at the reference's own settings: 22 857 timepoints in 0.1 ms at either step).

| change under the time-step-only check | T 0.1 mA | T 0.25 mA | T 0.35 mA |
|---|---|---|---|
| op point, AC | 0 / 0 dB | 0 / 0 dB | 0 / 0 dB |
| H2–H5 with reference above −90 dBc, max | 2.3e-4 dB (H5, 8 V, −69.5 dBc) | 1.5e-4 dB (H3, 8 V, −42.5 dBc) | 1.1e-2 dB (H4, 2 V, −89.2 dBc) |
| DK stage's worst tested deviation (standard), for scale | 5.3e-4 dB (H4, 8 V) | 5.0e-4 dB (H4, 8 V) | 2.0e-3 dB (H5, 8 V) |
| H2–H5 at −90 to −120 dBc, max | 0.016 dB (H4, 2 V, −97.3 dBc) | 0.020 dB (H5, 2 V, −117.9 dBc) | 0.012 dB (H5, 2 V, −118.7 dBc) |
| burst shift (#167) / trajectory, relative | 2.2e-6 / 9.4e-8 | 2.3e-6 / 1.0e-7 | 3.9e-6 / 1.5e-7 |
| burst recovery: tail τ (#124), relative | 8.1e-7 | 1.1e-7 | 5.9e-8 |
| wall time (main + burst) | 25 min | 25 min | 83 min |

- **Halving the step moves the references far less than CRIT** at all three currents: the op point and AC not
  at all, the harmonics above −90 dBc 443× / 654× / 9× less than the 0.1 dB criterion (0.1 / 0.25 / 0.35 mA), the
  burst by ≤ 3.9e-6 against 5e-3 / 1e-2 / 5e-3.
- **At 0.1 and 0.25 mA halving the step moves the reference less than the DK stage deviates from it** (largest
  above-floor change 2.3e-4 / 1.5e-4 dB; DK's worst tested deviation 5.3e-4 / 5.0e-4 dB). That is the sensitivity to
  one halving, not an extrapolated bound on the reference's time-step error, so it is consistent with, but does not
  establish, a DK deviation that is not reference time-step error.
- **The tolerances are not checked at these currents**, and cannot be with these settings (the first-step abort
  above). For T, only 0.45 mA has a full TIGHT record.
- **At 0.35 mA the reference is more sensitive than the DK deviation:** halving the step moves H4 at 2 V
  (−89.2 dBc, just above CRIT's −90 dBc floor) by −1.1e-2 dB, while the DK stage sits +6.8e-4 dB from the reference
  there (+1.2e-2 dB from the halved-step run). That sensitivity is 5× the DK stage's worst tested deviation at this
  current (2.0e-3 dB), so on that harmonic the DK figure cannot be attributed below ~1e-2 dB, as at T 0.45 / P2 0.1 mA
  under TIGHT; still 9× inside the criterion. 0.35 mA brackets T's supported no-grid top (0.3 mA); it is not itself
  supported.

### Aliasing (`python -m dk6as6.aliasing` → `aliasing_{T,P2}.json`; 8× FIR, 48 kHz, full sweep, 1 s windows)
Worst total over the sweep (1037–19037 Hz):

| mode | 0.1 mA, 2 V | 0.1 mA, 8 V | 0.25 mA, 2 V | 0.25 mA, 8 V | 0.45 mA, 2 V | 0.45 mA, 8 V | 0.6 mA, 2 V | 0.6 mA, 8 V |
|---|---|---|---|---|---|---|---|---|
| P1 | -140.31 | -112.50 | -147.99 | -107.18 | -130.37 | -100.96 | -123.59 | -98.44 |
| T | -140.73 | -125.25 | -136.55 | -121.08 | -129.32 | -56.71 (18037 Hz) | -55.38 | -54.77 (18037 Hz) |
| P2 | -97.25 | -81.21 (16037 Hz) | -91.24 | -61.55 | -89.01 | -63.50 | -89.53 | -65.77 |

(dBc; worst tone 19037 Hz unless shown. P1 is #120's sweep, reproduced byte for byte. T swept since the review at
0.3 mA, the top of its envelope: −135.02 dBc at 2 V, −119.64 dBc at 8 V; and at 0.35 mA: −133.35 / −117.98 dBc. CI checks
the regression baselines at T 0.3 mA / 8 V and P2 0.25 mA / 8 V, and the gate on the committed sweeps.)

- **Two separate things** (PR #121 review). `aliasing.LIMIT_DBC` (the full sweep's worst + 3 dB, as for P1) are
  regression baselines: chosen from the measurements, they show reproducibility, not quality. The quality gate is
  `aliasing.QUALITY_GATE_DBC`, the shipped 12AX7 stage's committed budget for the same setting, filter and drive
  (`dk/aliasing.LIMIT_DBC["standard", "fir"]`: −118.3 dBc at 2 V, −48.6 dBc at 8 V, #6 / #96), which no 6AS6 result
  chose. It is an engineering budget, not an audibility threshold: the repo has no calibrated listening criterion
  and #96 explicitly declined to invent a dBc cutoff for "inaudible", so neither does this. Every supported setting
  must meet it (`test_every_supported_setting_meets_the_quality_gate`).
- **P1 and T (to 0.3 mA) meet the gate** with room: T ≤ −135.0 dBc at 2 V and ≤ −119.6 dBc at 8 V (all at the
  resampler floor; internal ≤ −188 dBc), better than P1 at the same currents. T's unphysical cases are at −55 to
  −57 dBc; they are outside the envelope, and their baselines are a regression ratchet only.
- **P2 fails the gate at 2 V at every current** (−89.0 to −97.3 dBc against −118.3), which is one reason it is
  experimental only (`test_p2_fails_the_quality_gate`). *(Shipped FIR. On the stage's default k140 resampler, since #134, P2 meets the gate at both drives: "g3 cut-off refit and P2 (#123)".)* At 2 V it is all resampler (internal ≤ −171 dBc); at 8 V
  (−61.5 to −81.2 dBc) internal and resampler are both large. hq (16×) removes the internal part (0.25 mA / 8 V:
  internal −63.1 → −127.1 dBc) but not the resampler part (−66.7 → −66.9 dBc; 0.45 mA / 2 V −89.0 dBc at both;
  scratch run), so higher oversampling is not a demonstrated fix.
- **Supplementary, output-relative** (`python -m dk6as6.aliasing --output-relative` →
  `aliasing_output_relative.json`): the dBc denominator is the fundamental, which P2's doubling suppresses at 1 kHz,
  so the same alias total was also taken relative to the stage's whole in-band output (fundamental + harmonics,
  20 Hz–20 kHz) at every worst tone. At those tones (16–19 kHz) every harmonic is above 20 kHz, so the in-band output
  *is* the fundamental and the two figures are equal in every mode (harmonics +0.00 dB re H1). **P2's poor figures
  are therefore not a denominator effect**: its 19 kHz alias energy is −61.5 to −97 dB below everything the stage puts
  in the audio band.

### g3 cut-off refit and P2 (#123)
**Outcome: the refit is not adopted, P2 stays on #55, and P2 stays experimental for now.** None of the tested refits
settles P2. Michael has since decided the sourcing question (#178, 3 Dec 2026): P2 is a voiced mode, not a sourced one
(below). Its support status waits on the aliasing gate (#113 / #146).
- **Refit:** `fit6as6/README.md`, "g3 cut-off refit (issue #123)"; `fit6as6/g3_refit.py` → `results/g3_refit.json`.
- **P2 across fits:** `python -m dk6as6.p2_fit_sensitivity` → `p2_fit_sensitivity.json`; tested in
  `dk6as6/tests/test_p2_fit_sensitivity.py`.
- **What changed in the code:** nothing in the stage, the solver or the valve law. No new ngspice reference was
  needed, because P2's parameters did not change.

**The refit, in short** (fit6as6 README for the tables).
- **Region:** every digitised Raytheon current point with Ec3 < 0 (1324). P2 keeps Vg3k = −Vk ≤ 0.
- **Fit:** the g3-side parameters (MU3, V3C, S3, P3, RI, KR, XA) on the region's share of the #55 fit set (1139
  points), with the cathode-current law held at #55.
- **Metric:** RMS of ln((model + 0.02 mA)/(sheet + 0.02 mA)), fit.py's residual.
- **Over the region** the refit beats #55 (0.163 → 0.153; held-out screen 0.160 → 0.147; held-out gm(g3) 0.341 →
  0.316), and #55 beats #51 (0.213).
- **In P2's own window** (the sheet points at Ec1 ≤ −3 V, all p.11 top) the refit is worse than #55: 0.142 → 0.195,
  and held-out gm(g1) there 0.199 → 0.277.
- **On P2's balance:** at Ec1 = −4 V, Ec3 = −4…−5 V the sheet's gm(g3)/gm(g1) is 0.16–0.23. #51, #55, the refit and
  three variants all read 1.5–1.7× that. A fit to P2's window alone gets within 13 %, but with KR and XA on their
  bounds and the rest of the region lost (0.356).
- **Ig3 / Ic3 is not needed** (#112: add it only if a v1 mode needs it). At rest Vg3k = −Vk = −Rk·Ik < 0, and in
  every measured P2 run (`modes.json`, 0.1–0.6 mA, 1 kHz sines up to 8 V) Vg3k stays at or below −0.01 V. That is
  the model over the tested envelope, not a proof for every signal: the valve capacitances could in principle take
  the cathode briefly below ground. The sheet's Ic3 data are at Ec3 = +0.5…+2 V only, so there is nothing to fit a
  negative-g3 current from anyway.

**Why P2 is so sensitive.** At its operating point the plate current per input volt comes through two paths. One is
g1 itself, gm1·(1 − a). The other is the cathode: Vg1k, Vg2k and Vg3k all fall by vk, giving −(gm2 + gm3)·a, where
a = vk/vin = Rk·gk1 / (1 + Rk·Σgk) ≈ 0.83–0.87 (`paths` in the record; the valve law at the operating point with the
plate held, an approximation). P2's gain is their difference. For #55 at 0.45 mA that is +43.6 − 47.8 µA/V. Over the
whole-region fits the two cancel to within 10–39 % of the g1 path. So a 10–20 % change in gm(g3)/gm(g1) moves P2 by
several dB, and the sheets give that ratio only to 10–25 % (fit6as6 README).

**P2 with each parameter set** (DK P2 stage, standard 8×, 48 kHz, grid_hardness 0 as #111, Rk solved per set; 1 kHz
small-signal gain / H2 at 2 V in dBc / lowest drive on 0.5, 1.5, 2, 3, 4 V with H2 ≥ H1):

| set (fit6as6 region RMS log; P2 window) | 0.1 mA | 0.15 mA | 0.2 mA | 0.25 mA | 0.45 mA | 0.6 mA |
|---|---|---|---|---|---|---|
| #51 `refit_51` (0.213; 0.170) | −3.1 dB / −6.2 / 4 V | −1.1 / −4.4 / 4 V | +0.3 / −3.1 / 3 V | +1.4 / −2.2 / 3 V | +4.7 / −0.4 / 3 V | +6.7 / −0.2 / 3 V |
| **#55 `dual_control`, the stage (0.163; 0.142)** | −7.4 dB / −1.8 / 3 V | −6.2 / +0.8 / 2 V | −5.5 / +2.7 / 1.5 V | −4.8 / +4.1 / 1.5 V | −1.1 / +6.3 / 1.5 V | +1.9 / +5.7 / 1.5 V |
| `g3_refit` (0.153; 0.195) | −6.0 dB / −3.9 / 4 V | −4.4 / −1.7 / 3 V | −3.4 / −0.2 / 3 V | −2.5 / +1.0 / 2 V | +0.8 / +3.1 / 2 V | +3.1 / +3.1 / 2 V |
| `per_curve` (0.156; 0.169) | −5.9 dB / −3.4 / 3 V | −4.3 / −1.3 / 3 V | −3.3 / +0.3 / 2 V | −2.4 / +1.5 / 2 V | +1.2 / +3.3 / 2 V | +3.7 / +3.0 / 2 V |
| `with_gm` (0.158; 0.208) | −4.2 dB / −5.3 / 4 V | −2.3 / −3.4 / 3 V | −1.0 / −2.1 / 3 V | +0.1 / −1.2 / 3 V | +3.6 / +0.3 / 2 V | +5.7 / +0.2 / 2 V |
| `cathode_free` (0.155; 0.153) | −4.8 dB / −4.7 / 4 V | −2.8 / −3.0 / 3 V | −1.4 / −1.8 / 3 V | −0.3 / −1.0 / 3 V | +3.3 / +0.2 / 2 V | +5.6 / +0.1 / 2 V |
| `p2_window` (0.356; 0.088), **inverting** | −24.8 dB / +25.9 / 0.5 V | −12.9 / +9.7 / 1.5 V | −8.2 / +6.5 / 1.5 V | −5.6 / +5.3 / 1.5 V | −3.2 / +5.9 / 1.5 V | −7.8 / +9.2 / 0.5 V |

- **Among the like-quality fits** (`like_quality()`: #55 and the four whole-region refits, all with region RMS log
  ≤ #55's 0.163), the small-signal gain spreads by 3.2–4.9 dB at each current and H2 at 2 V by 3.5–6.1 dB. At
  0.15–0.25 mA some of them double at 2 V and some do not. None inverts.
- **With the poorer fits as well,** the spreads are wider: gain 7.0–21.7 dB, H2 at 2 V 6.7–32.1 dB.
  - #51 (region 0.213) never doubles at 2 V; #55 does from 0.15 mA.
  - The window-only fit (`p2_window`, region 0.356) makes P2 inverting. It gets there by giving up the rest of the
    region, so it shows a window-fit sensitivity, not a polarity ambiguity among equally good fits.
- **What holds in every set.** Every set doubles the frequency (H2 ≥ H1) by 4 V at every current, and no set has a
  Newton failure. The doubling is structural; its onset and P2's gain depend on the fit.
- **Scope.** These are the fits tried here (five refits with several weighting and data choices). They show that the
  tested fits do not settle P2, not that no possible fit could. The sheet's own 10–25 % consistency at P2's point is
  why a better fit to the same sheet would not obviously help.
- **#55's column is #111's P2** (`modes.json`): Rk and gain identical, H2 at 2 V within 3e-5 dB (the k140 FIR since
  #134). This is what the stage runs.

**Validation, rerun 3 Dec 2026** (`python -m dk6as6.validate P2`, current code, the committed #121 references
`spice6as6/reference_dual_P2_{0.1,0.25,0.45,0.6}mA.json`). All eight cases (0.1 / 0.25 / 0.45 / 0.6 mA, standard 8×
and hq 16×) are `passed`, unsupported. Every number in `results_P2.json` reproduced exactly; only the CPU timings
differ, so the file was not rewritten. That includes 0.6 mA, whose recovery τ has passed since #124 (full-window tail
τ). The table in "Validation against the same-model ngspice references" is the #121 record; its 0.6 mA "failed" is
superseded by #124. TIGHT is complete for all four (#125). ngspice wall time in #123: none.

**Aliasing against the engineering gate** (`aliasing.QUALITY_GATE_DBC`: −118.3 dBc at 2 V, −48.6 dBc at 8 V).
- **The two resamplers.** `aliasing_P2.json` above is the "shipped" FIR, which every committed limit and baseline
  uses. The stage's own default has been k140 since #134.
- **On the default resampler:** `python -m dk6as6.aliasing --modes P2 --fir k140` → `aliasing_P2_k140.json` (#123;
  standard 8×, 48 kHz, the #6 tone sweep, 1 s windows; read by no limit or guard). Worst total over the sweep, in dBc:

  | resampler, drive (gate) | 0.1 mA | 0.25 mA | 0.45 mA | 0.6 mA | source of the worst |
  |---|---|---|---|---|---|
  | **k140 (default), 2 V** (−118.3) | **−137.74** (16037 Hz) | **−131.74** (16037 Hz) | **−129.54** (16037 Hz) | **−130.09** (16037 Hz) | resampler (internal ≤ −163.9) |
  | **k140 (default), 8 V** (−48.6) | **−86.95** (18037 Hz) | **−63.14** (19037 Hz) | **−63.82** (19037 Hz) | **−65.99** (19037 Hz) | internal folding (resampler ≤ −106.0) |
  | shipped FIR, 2 V (`aliasing_P2.json`, #121) | −97.25 | −91.24 | −89.01 | −89.53 | resampler |
  | shipped FIR, 8 V | −81.21 (16037 Hz) | −61.55 | −63.50 | −65.77 | both |

  - **On k140, P2 meets the gate at both drives at every reference current.** The smallest margin is 11.2 dB at 2 V
    (0.45 mA) and 14.5 dB at 8 V (0.25 mA). The 2 V worst agrees with #113's k140 grid (−129.5 dBc).
  - **On the shipped FIR, the 2 V figures stay above the gate**, as recorded in #121
    (`test_p2_fails_the_quality_gate`).
  - **At 8 V the two resamplers read within 0.2–5.7 dB.** It is internal folding there, and hq (16×) is what
    removes that (#113).
  - **Tests and timing.** `test_p2_meets_the_quality_gate_with_k140` checks the record.
    `test_p2_k140_worst_8v_tone_live` re-measures its worst 8 V point in the CI window (−63.11 against −63.14 dBc).
    At 2 V the 0.1 s CI window cannot resolve P2 below about −115 dBc, so 2 V is checked on the record only. The
    sweep took about 45 min (3 workers, `nice -n 19`).

- **#113 / #146.** Since #134, k140 is the default of the Python stage, of the C++ core (`DEFAULT_FIR`) and of the
  CI aliasing guard. The shipped FIR survives only in the committed sweep records and their regression limits
  (`aliasing*.json`, `LIMIT_DBC`). PR #146 (draft, needs Michael) proposes an audibility criterion in place of this dBc
  gate. It reports that P2 fails that criterion at 8 V (0.25 mA, and 0.45 mA at 44.1 kHz) at every factor up to 64×,
  from the k140 resampler's band-edge share. This PR changes no resampler or quality decision.

**Michael's decision on P2 (#178, 3 Dec 2026, option 3), recorded here as he asked.** "Ship P2 as a voiced, not
sourced mode for v0.1 with the current fit labelled as a modelling choice; measure a real 6AS6 later."
- P2 runs the #55 fit (`dual_control`), unchanged by #123. Its wiring (#111) and its g1/g3 balance are modelling
  choices, not sourced values, and the UI and docs label it so. The UI labelling is panel work (#105 / #115); this PR
  only touches the docs.
- Measuring a real 6AS6 at P2's operating point is a later upgrade, kept open on #178 (no separate issue).
- The sourcing question is therefore settled and needs no further decision for P2.

**P2's status now: experimental** (`stage.WHY_UNSUPPORTED["P2"]`). Its support waits on the aliasing gate,
#113 / PR #146, which is Michael's separate open decision.
- On the stage's default k140 resampler, P2 meets the engineering dBc gate at both drives at every reference current
  (above).
- It does not meet it on the shipped FIR, the resampler of the #111 records.
- It fails PR #146's proposed audibility criterion at 8 V (0.25 mA, and 0.45 mA at 44.1 kHz) at every factor up to
  64×.
- This PR does not promote P2, change its flag or envelope, or touch the #146 decision.

### For Michael
1. **T is supported only to 0.3 mA without grid current.** Above it an 8 V step onset takes g1 positive, and from 0.4 mA a steady 8 V drive
   also drives the plate below the cathode (−55 dBc aliasing). Making 0.3–0.6 mA usable in T needs a positive-g1 /
   grid-current treatment (#112) or a screen-voltage condition in the #55 law (no data for either). The Bias knob in
   T (knob 1 to 4.87) is a panel question (#115). The runtime guard flags any excursion in the meantime.
   *#112 adopted the borrowed g1 grid-current model (unvalidated, labelled); with it, the default, T is supported
   to 0.5 mA: "Grid current (#112)" below.*
2. **P2 is experimental only:** our hypothesis, the fit's weakest region (the #51 parameters remove its doubling at
   2 V; refit #123), its doubling not confined to the documented 0.15–0.2 mA and its distortion growing with current
   against the manuals, and its 2 V aliasing above the gate (the resampler's stopband; not fixed by hq). (Its 0.6 mA
   burst τ failure was the metric: resolved by #112, #124.)
   *#123: the tested g3 refits do not settle P2. Fits of the g3 region as good as #55 move its gain by 3.2–4.9 dB and
   its 2 V doubling on and off; P2 stays on #55. Your #178 decision (3 Dec 2026): P2 is a voiced mode for v0.1,
   labelled as a modelling choice, with a real 6AS6 measured later. Its support waits on the aliasing gate (#113 /
   #146); on the default k140 resampler it meets the dBc gate ("g3 cut-off refit and P2 (#123)").*
3. **The burst τ metric** started on a sample that straddles the burst's end, and read the padded trace end: #124,
   resolved for the 6AS6 stage by #112.
4. **TIGHT** (#125): complete for P2 at every reference current and T at 0.45 mA, all inside CRIT. T 0.1 / 0.25 /
   0.35 mA abort at ngspice's first TIGHT time steps (the truncation-error test against a ~1e-22 C charge step at
   t = 0; diagnosed above, no sourced fix). As Michael decided on PR #176, they have the weaker time-step-only check
   instead, inside CRIT; their tolerances remain unchecked. T 0.6 mA is out of range.
5. **The Rosetta ngspice hang** is #126; every call now has a wall-clock timeout with kill and a bounded reap.
   **macOS fullstage headroom** is #127.
6. **T wiring alternative** (g3 → cathode instead of the plate) and **P1 with a screen resistor** were not built;
   neither has a sourced value.
7. **#119's LPF** (`dk6as6/lpf.py`, `RESULTS-lpf.md`) forwards `mode=` to this Stage, but its measured evidence is P1
   only; T / P2 through the filter are not measured.

## Grid current (#112)
**Decision: the stage models g1 grid current by default, with an explicitly unvalidated law and a "grid hardness"
control** (`Stage(grid_hardness=)`, `pentode.HARDNESS` = 1; 0 is the #111 stage bit for bit: the same 2-port
circuit and solver, `results.json` reproduced exactly). Everything above this section is grid hardness 0 unless it
says otherwise. Basis: Michael asked for accuracy first, and for #112 to lean toward modelling grid current. A real
6AS6 draws g1 current as g1 nears the cathode. Ig1 = 0 is a known error wherever g1 gets there, and in T above
0.35 mA it made the stage unphysical (g1 to +1.56 V, the plate to −746 V; "Modes", above).

### The law (`dk6as6/pentode.py`: `grid()`, `grid_current()`, `currents_grid()`)
- `Ig1 = Gg · (softplus(Cg·Vg1k)/Cg)^ξ`: Dempwolf & Zölzer, *A physically-motivated triode model for circuit
  simulations*, DAFx-11, eq. (11) (https://www.dafx.de/paper-archive/2011/Papers/76_e.pdf; the equation and Table 1
  were re-read from the paper for #112). It is C∞ (softplus), so Newton sees continuous Jacobians and needs no
  junction limiting.
- **ξ = 1.314, Cg = 9.901 /V: DZ's 12AX7 RSD-1 values** (Table 1; `dk/triode.DZ_12AX7_RSD1`, imported), i.e. the
  12AX7's shape of onset. **Borrowed, not 6AS6 data.**
- **Gg = hardness × 1.2808 × 6.177e-4 = 7.912e-4 A/V^ξ** at hardness 1. **1.2808 = `pentode.PERVEANCE_RATIO`, the
  ratio of the two fitted cathode coefficients:** the 6AS6 fit's 2/KG1 = 2.872e-3 A/V^1.49 (#55 `dual_control`, where
  Ik0 = (2/KG1)·E1^EX) over RSD-1's G = 2.242e-3 A/V^1.26. They are compared at 1 V of effective control voltage,
  where the different exponents drop out. **Assumption (ours): grid current scales with cathode emission at the
  12AX7's grid geometry.** It is a guess to replace with a measurement. Hardness is the control for that guess, not a
  fitted value.
- **No 6AS6 grid-current data exists to check it.** No reviewed 6AS6 / 5725 sheet has positive-g1 curves
  (`research/6as6-datasheets.md`). Mullard M8196 pp. D1–D3, re-read for #112, give only reverse grid current
  (≤ 0.1 µA at Vg1 = −2 V, Rg1 = 100 kΩ; ≤ 1 µA at Vh = 7.5 V, Vg1 = −10 V) and no forward spot value.
- **DZ's Ig0 (8.025e-8 A, "added due to stability reasons") is left out.** It is a constant, not a current law, and
  through the 1.07 MΩ grid circuit it would move the grid DC by −86 mV at cut-off.
- **Where it enters: out of the fit's cathode current, before the plate/screen split**, as recommended in
  `research/grid-current.md`: Ip = (Ik − Ig1)·f, Ig2 = (Ik − Ig1)·(1 − f), with Ik and the share f the #55 law's.
  The cathode current is unchanged (Ik = Ip + Ig2 + Ig1, tested), and Ig1 depends on Vg1k only, as DZ measured for
  the 12AX7 ("only small dependency on the anode voltage").
- Values (Vg1k → Ig1): −1 V 87 pA, −0.5 V 58 nA, −0.16 V 4.3 µA, 0 V 24.0 µA, +0.5 V 0.32 mA, +1 V 0.79 mA, +2 V
  1.97 mA. With the 68k stopper, 24 µA at Vg1k = 0 is already a 1.6 V drop, so the grid clamps within ~0.1–0.2 V
  of the cathode.
- **The law's limit, kept visible rather than patched:** where the screen is near the cathode and g1 slightly
  negative, the Koren-form Ik falls below DZ's sub-zero grid tail, so Ik − Ig1 < 0 (negative plate and screen
  current). DZ state the same kind of limit for their triode ("V_g > 0 and small anode voltages, say V_a < 20 V, the
  results are obviously not correct"). A smooth clamp would be a new, invented law, so there is none. Instead the
  supported envelope requires Ip, Ig2 ≥ 0 (next section).
- **Tests** (`dk6as6/tests/test_pentode.py`): `currents_grid` against `reference_grid` (model6as6.dual_ip_ig2 for Ik
  and f, DZ eq. (11) in numpy) to 1e-12. Ip and Ig2 are differences, so, as `dk/tests/test_triode.py`'s Ia = Ik − Ig,
  their error is taken relative to the sum of magnitudes. Also tested: the Jacobian against central differences;
  cathode-current conservation; and hardness 0 equal to `currents()` exactly. Ig3 stays 0: no v1 mode needs it (#111).

### DK and ngspice
- **DK:** a third valve current port g → k (`circuit.nli(grid=True)`), so K is 4×3, and a 3×3 Newton step
  (`solver.solve_grid`; Cramer, J's g1 row is (dIg1/dVg1k, 0, 0, 0)). TOL_V / TOL_F / MAX_IT / LS_MAX and the
  non-convergence contract are unchanged. With hardness 0 the stage builds the #111 2-port circuit and calls the #111
  `solve()`: P1 / T / P2 outputs are bit-identical (checked against `results.json`'s 2 V and 8 V harmonics).
- **ngspice:** model `dualg` (`spice6as6/run_refs.py`) is a new subckt, `models/6as6_dualg{,_cg3k}.inc`, with
  `Bg1 G1 K` (softplus written overflow-free as max(x,0)+ln(1+exp(−|x|))) and Bp / Bg2 carrying (Ik − Ig1)·share.
  **The `dual` subckts and every #111 reference are unchanged** (regenerated byte-identical; tested). The operating
  point also writes ig1 = (v(gl) − v(g))/Rgs. `test_grid_subckt_is_the_dk_valve_law_with_grid_current` evaluates the
  three B-sources in Python against `currents_grid`.
- **Static Ig–Vgk sweep** (`python -m dk6as6.grid static` → `grid.json` "static"; ngspice `.dc` of the dualg subckt,
  Vg1k −3…+2 V in 50 mV, at (Vg2k, Vg3k, Vak) = (120, 0, 150) V and (50, 50, 50) V): DK and ngspice agree on Ig1, Ip
  and Ig2 to within 2.5 % of ngspice's own Newton tolerance on source currents (reltol·|I| + abstol). In plain
  numbers: Ig1 to 1.0e-8 relative where it is above 1e-15 A, and Ip / Ig2 to ≤ 1.5e-8 of Ik.

### What it does to the envelope (`python -m dk6as6.grid envelope` → `grid.json` "envelope"; DK, standard 8×)
**P1: nothing measurable.** Its unbypassed Rk (7–53 kΩ) keeps g1 at or below −3.28 V on every signal up to 8 V peak,
1 kHz or any onset to 19 kHz, so Ig1 ≤ 1.2e-23 A. With grid current on, P1's outputs differ from the #111 stage only
by rounding (the CI cases below, and P1's references).

**T: the grid current is what keeps T physical above 0.35 mA.** Here are the highest Vg1k, the lowest Vak and the THD
over the last 100 cycles of a 0.5 s, 1 kHz sine, with grid current (compare "Modes", "T at high current and drive"
above, without it):

| T, bias | 2 V | 4 V | 6 V | 8 V |
|---|---|---|---|---|
| 0.1 mA | −7.57 V, 159 V, 0.5 % | −7.14 V, 154 V, 1.0 % | −6.74 V, 148 V, 1.6 % | −6.34 V, 142 V, 2.5 % |
| 0.25 mA | −4.60 V, 114 V, 0.8 % | −3.85 V, 100 V, 1.7 % | −3.13 V, 86 V, 2.8 % | −2.44 V, 72 V, 4.2 % |
| 0.35 mA | −2.93 V, 82 V, 1.2 % | −1.96 V, 61 V, 2.5 % | −1.04 V, 40 V, 4.0 % | −0.25 V, 19 V, 6.0 % |
| 0.4 mA | −2.15 V, 65 V, 1.5 % | −1.07 V, 40 V, 3.1 % | −0.22 V, 18 V, 4.8 % | −0.08 V, 15 V, 7.3 % |
| 0.45 mA | −1.40 V, 48 V, 1.9 % | −0.29 V, 20 V, 3.8 % | −0.10 V, 15 V, 5.4 % | −0.04 V, 14 V, 10.0 % |
| 0.5 mA | −0.67 V, 30 V, 2.6 % | −0.13 V, 16 V, 3.9 % | −0.05 V, 14 V, 6.8 % | −0.01 V, 13 V, 13.3 % |
| 0.6 mA | −0.15 V, 16 V, 4.1 % | −0.06 V, 14 V, 6.4 % | −0.02 V, 13 V, 10.2 % | +0.02 V, 12 V, 19.4 % |

(All 10 currents 0.1–0.6 mA are in `grid.json`; up to 0.3 mA Ig1 < 3e-12 A and nothing changes.) Without grid current
the same 0.6 mA / 8 V point reached g1 = +1.56 V, the plate −746 V and 40.4 % THD. With it, g1 is clamped at
≤ +0.02 V, the plate stays ≥ 12 V above the cathode and Ip + Ig2 ≥ 0.88 µA. Newton: 0 non-converged, at most 4
iterations.

**Tone onsets** (PR #121's review case: an 8 V zero-phase sine from silence, 30 ms, at 1037 / 5037 / 10037 / 15037 /
18037 / 19037 Hz, standard and hq, at every supported current of P1 and T): **every one stays in the law** (plate above
the cathode, Ip + Ig2 > 0). The review's T 0.35 mA / 18 kHz case, which took g1 to +0.0797 V without grid current,
now peaks at −0.129 V (standard and hq). The worst onset of all, T 0.6 mA at 18 kHz, takes g1 to +0.20 V, the plate
down to 6.8 V and Ip + Ig2 down to 0.95 µA. Newton converges on every sample, but **T's onsets at 0.35–0.6 mA take up
to 15 iterations at standard (up to 11 at hq)**, against at most 6 in P1 and on any 1 kHz signal: the grid current
switching on within a few samples at 15–19 kHz. That cost is a real-time budget item for the C++ port (#104), not a
correctness issue (MAX_IT = 50).

**Fidelity caveat for T above ~0.35 mA at high drive.** The plate swings down to 7–20 V while g1 is near or just above
0 V. That is below the #55 fit's lowest plate voltage (Eb 20 V), it uses the Koren law's extrapolation to Ec1 ≥ 0
(the fit has Ec1 ≤ 0), and it is the corner where DZ say their own law is "obviously not correct" for a triode
(Vg > 0, Va < 20 V). It is in the law as defined here (plate above the cathode, Ip, Ig2 ≥ 0), as T 0.35 mA without grid
current was (Vak ≥ 16.8 V) when #111 supported it, but **it is model extrapolation, not data**.

**#121's stimulus class with grid current** (`python -m dk6as6.envelope --grid` → `envelope_grid.json`: 8 V peak tones
at 20 Hz–20 kHz from silence, sine-phase slope onsets and cosine-phase step onsets, step offsets, standard and hq, on
the interpolated internal-rate voltages; in the law = plate above the cathode, Ip + Ig2 ≥ 0, every sample converged):
**every T current 0.1–0.6 mA is in the law, and so are P1's ends**. The runtime guard counts no sample in any of the
528 runs.

| T, bias | worst Vg1k (stimulus) | min Vak | min Ip + Ig2 | without grid current (`envelope.json`) |
|---|---|---|---|---|
| 0.3 mA | −0.855 V (100 Hz step, hq) | 35.1 V | 37 µA | −0.85 V: in the law |
| 0.35 mA | **−0.078 V** (20 / 100 Hz step) | 14.5 V | 36 µA | **+0.298 V: out** |
| 0.4 mA | +0.051 V (20 Hz step) | 11.1 V | 17 µA | out |
| 0.45 mA | +0.114 V | 9.5 V | 5.3 µA | out |
| 0.5 mA | +0.156 V | 8.4 V | 1.6 µA | out |
| 0.55 mA | +0.187 V | 7.6 V | 0.56 µA | out |
| 0.6 mA | +0.210 V | 6.8 V | 0.22 µA | out |

So with grid current the law no longer limits T: the step onset that ended #121's envelope at 0.3 mA (+0.30 V at
0.35 mA) is clamped to −0.08 V. **T's top with grid current, 0.5 mA, is set by the aliasing gate** (below). Ip + Ig2
shrinks toward zero with current (0.22 µA at 0.6 mA). That margin depends on the borrowed grid law, so the guard
stays on.

**The runtime guard (`Stage.out_of_law`, `OutOfLawWarning`, #121) changes with the law in force.** Without grid
current (hardness 0) it is #121's, unchanged: g1 positive or the plate below the cathode. With grid current a positive
g1 is what the grid law models, so it is no longer an excursion. The guard counts the grid law's own limits instead:
the plate below the cathode, or Ip + Ig2 < 0 (Ik < Ig1, the grid current exceeding the cathode current that feeds
it). Tested both ways: `test_t_leaves_the_law_just_above_its_envelope` without grid current;
`test_grid_current_keeps_that_onset_in_the_law` and `test_supported_envelope_stays_in_the_law`, at both hardnesses.

**Where T's envelope ends: steady state across the band** (`python -m dk6as6.grid hf` → `grid.json` "hf"; T at
0.35–0.6 mA every 50 µA, 4 / 6 / 8 V peak, tones 1037–19037 Hz every 2 kHz, 0.4 s from silence). The 1 kHz and onset
checks above are not enough. **Every T setting 0.35–0.6 mA at 4 / 6 / 8 V and every tone stays in the law, with no
unconverged sample, no Newton restart and at most 15 iterations.** At 0.6 mA / 8 V the plate stays ≥ 6.9 V above the
cathode and Ip + Ig2 ≥ 0.47 µA.

*History (PR #128 review).* The first version of `currents_grid` rebuilt the plate share as Ip / Ik. Where Ik
underflows in cut-off (a screen strapped near the cathode, g1 below it), that division gave a NaN or discontinuous
Jacobian. Newton visited that region on single samples of steady 6–8 V, 13–19 kHz tones at T 0.5–0.6 mA, hit MAX_IT,
and needed a restart (55–57 iterations). With the share and its gradient taken straight from the fit
(`pentode.cathode_share`) those stalls are gone: 0 restarts over the 180 runs of this scan and the 212 envelope runs
above. The restart stays, as a safety net with a fixed contract. **`Stage.process_internal`, grid path only, via
`solver.solve_grid_restarts`:** if the extrapolated warm start does not converge, restart from the previous sample's
currents, then from the operating point, summing the iterations. If none converges, keep the candidate with the
smallest finite residual over all three starts and count the sample as not converged. A singular, non-finite or
overflowing step ends an attempt instead of raising (`dk6as6/tests/test_dk6as6_grid.py`: a live rescued-sample
regression against an independent solve, and the review's failure case, which checks that selection). Worst case per
sample is 3 × MAX_IT iterations; none of the measured signals needs a second start. The C++ port (#104) should budget
from the measured ≤ 15 (≤ 18 with the EHX-1 bound shape: "Grid-current bounds (#131)" below).

### Validation against the same-model ngspice references (`dk/validate.CRIT` unchanged; `results_grid[_T].json`)
References `spice6as6/reference_dualg_{0.1,0.25,0.45}mA.json` (P1) and `reference_dualg_T_{0.1,0.25,0.35,0.45,0.5,0.6}mA.json`
(T): ngspice 41 (the conda-forge osx-64 build under Rosetta, as #118 / #120 / #121), `spice/run_refs.SOLVER` unchanged,
the netlists generated as before with the dualg subckt. **Run with `run_refs.py --split 6`**: 'main' as six ngspice
calls (.op/.ac, one per sine, the burst), the same analyses (`test_split_main_is_the_same_analyses`). This was needed
to keep each call bounded. The machine was shared with other sessions' jobs at load averages of 100–400, so each
ngspice got ~15–22 % of a core, and a sine took 50–62 min of wall clock against #111's 15–35. Two earlier attempts
(one ngspice call per 'main', then split under a 1 h cap) were stopped by hand after ~25 min, once the CPU rate showed
they could not finish under 1 h. The runs that made the references used a 3 h `NGSPICE_TIMEOUT_S` cap per call; the
longest call took 61.5 min. **P1 0.6 mA has no dualg reference** (below). `python -m dk6as6.validate --grid` → `results_grid.json`
(P1) and `results_grid_T.json`.

| criterion (limit) | P1 0.1 | P1 0.25 | P1 0.45 | T 0.1 | T 0.25 | T 0.35 | T 0.45 | T 0.5 (T's top) | T 0.6 (unsupported) |
|---|---|---|---|---|---|---|---|---|---|
| op point, worst rel. (< 0.001) | 7.6e-10 | 1.2e-9 | 1.4e-9 | 1.8e-9 | 1.1e-9 | 2.8e-9 | 1.5e-9 | 3.2e-9 | 6.8e-9 |
| small signal, stage / chain (< 0.1 dB) | 0.00000 / 0.00081 | 0.00005 / 0.00084 | 0.00007 / 0.00085 | 0.00010 / 0.00076 | 0.00005 / 0.00084 | 0.00012 / 0.00088 | 0.00019 / 0.00092 | 0.00023 / 0.00094 | 0.00035 / 0.00101 |
| H2–H5 worst tested (< 0.1 dB) | 0.00214 (H4, 2 V) | 0.00069 (H4, 2 V) | 0.00297 (H4, 2 V) | 0.00050 (H5, 8 V) | 0.00040 (H4, 8 V) | 0.00055 (H5, 8 V) | 0.00382 (H4, 2 V) | 0.00134 (H4, 2 V; 10 tested) | 0.00275 (H2, 2 V; 13 tested) |
| burst shift / trajectory (< 0.5 % / 0.5 %) | 0.058 % / 0.0065 % | 0.056 % / 0.0063 % | 0.056 % / 0.0062 % | 0.067 % / 0.0075 % | 0.069 % / 0.0076 % | 0.069 % / 0.0077 % | 0.069 % / 0.0076 % | 0.055 % / 0.0061 % | 0.036 % / 0.0039 % |
| recovery: tail τ (< 1 %; #124) | 0.0053 % | 0.0051 % | 0.0003 % | 0.0039 % | 0.0015 % | 0.0007 % | 0.0002 % (107.1 ms) | 0.0000 % (105.8 ms) | 0.0000 % (102.5 ms) |
| Newton non-converged / max it. | 0 / 3 | 0 / 3 | 0 / 3 | 0 / 3 | 0 / 3 | 0 / 3 | 0 / 4 | 0 / 4 | 0 / 4 |
| status | **passed** | **passed** | **passed** | **passed** | **passed** | **passed** | **passed** | **passed** | **passed**, unsupported (aliasing) |

(Standard 8×; **hq 16× passes every criterion at every one of these currents too**, with the same figures to ±0.00003 dB.) Above 0.35 mA the T comparison is complete for the first time. Without grid current T 0.45 / 0.6 mA
were "inconclusive": ngspice's exp() cap made the reference a different law there. With grid current g1 never gets
far enough positive for the cap (no case is `spice_exp_capped`), and every harmonic and the burst are compared.

**P1 0.6 mA, the top of P1's envelope, is validated by equivalence rather than by a dualg reference.** On every
validate.py signal P1 at 0.6 mA draws Ig1 ≤ 1.2e-23 A (g1 ≤ −3.28 V). That is nine orders below ngspice's abstol (1e-14
A), so the dualg circuit there is the dual one, and the dual 0.6 mA reference passes (`results.json`).
`test_p1_grid_current_is_negligible` checks the DK side: grid on and off agree to 1e-12 relative at 0.6 mA / 8 V
(measured 5e-15). A dualg 0.6 mA run was tried: its op/AC and sine pieces finished, but its burst (#120's silent-start chatter) was
killed at the 3 h cap, so it is not committed.

### Burst recovery measure (#124, resolved for the 6AS6 stage; PR #128 review)
The shared `spice/run_refs.burst_metrics` crossing τ (time from the 30.5 ms sample to 1/e of its deviation) misread
two ways. Its start sample's cycle mean straddles the burst's end (P2 0.6 mA: 52.5 % off, #124). It also searches the
cycle mean up to the end of the 120 ms trace, where `np.convolve(..., "same")` pads with zeros. Wherever the true 1/e
crossing lies beyond the trace it returns the padded edge: **89.0 ms in every grid-current T case, the 0.002 %
"agreement" this PR first reported**. The same DK burst at T 0.5 mA captured for 250 ms crosses at 106.0 ms (105.87 ms
from 31 ms on full-window samples).

**The measure now (`dk6as6/validate.py`, `burst_compare`, documented there).** Both quantities use only the stored
0.5 ms trajectory: the cycle mean at 0–118.5 ms, every sample a full one-cycle window inside the trace. Both start at
31 ms, the first sample whose window has left the burst:
- **tail τ, the criterion** (CRIT's `burst_tau_rel`, 1 %, unchanged): the decay constant of a log-linear fit of
  |Vgk − rest| over 31–118 ms. It is defined in every case: the ~0.07 % coupling-cap tail without grid current, grid
  blocking with it.
- **cross τ, reported:** 1/e of the 31 ms deviation on the same samples, "unobserved" if it lies past the trace.
- **the padded crossing,** kept in every record as `padded_tau_s` for information only.

**Every 6AS6 burst comparison was re-scored** from the committed DK records and references (`python -m dk6as6.validate
--rescore`, no new simulation). Tail τ, DK against ngspice:
- P1: 0.0003–0.0053 %.
- T without grid current, 0.1–0.45 mA: ≤ 0.0039 % (0.6 mA is not compared: ngspice's exp() cap).
- P2: 0.0039–0.031 %.
- With grid current, P1 ≤ 0.0053 % and T ≤ 0.0039 %.

Every cross τ is unobserved in the 120 ms trace (every tail decays with τ ≈ 87–114 ms), except P2 0.6 mA's DK one
(87.5 ms). **The only status that changed: P2 0.6 mA, failed → passed** (both qualities; still unsupported). Its strict
xfail is now a real assertion (`test_p2_0p6mA_burst_passes_crit_with_the_full_window_recovery_measure`).
`test_burst_recovery_measure_is_not_the_padded_trace_end` runs that T 0.5 mA burst for 250 ms. It checks that the
tail τ of the 120 ms run matches the crossing actually observed in the long run (105.84 vs 105.87 ms, within 1 %),
and that the padded 89 ms does not. The 12AX7 stage's validation (`dk/validate.py`) still uses the shared crossing.
Its bypass-cap recovery (τ ≈ 9 ms) crosses 1/e far inside the trace, so it does not read the padding, but it starts
on the same straddling sample: left to #124.
*Shared by #124. The tail τ is now `analysis.tail_tau`, defined and documented there, and `burst_compare` /
`burst_ok` are `dk/validate`'s, used by both stages (`dk/RESULTS.md`, "Burst recovery metric (#124)"). The fit window
now ends at the recovery's first e-fold if that comes before 118 ms, so that the 12AX7's tail, which crosses rest, has
a decay constant. No 6AS6 4 V reference reaches 1/e by 118 ms, so every number above is unchanged, bit for bit.
`results_4x.json`, which this rescore had not covered, is now compared (≤ 0.0052 %). The only 6AS6 value that moves is
the experimental RSD-2 T 0.35 mA 8 V bound ("8 V burst", below).*

### What the grid current changes (DK standard, ngspice agreeing to the digits shown; `python -m dk6as6.grid tables`)
**4 V, 1 kHz burst (10–30 ms): grid DC (cycle-mean Vgk), V.** "No grid" is the #111 stage. Raw shift and trajectory,
and the tail τ above (DK and ngspice equal to the digits shown).

| T, bias | | rest | shift (min − rest) | at 30 / 35 / 50 / 118.5 ms | tail τ |
|---|---|---|---|---|---|
| 0.35 mA | no grid | −3.9416 | −0.682 | −4.624 / −3.940 / −3.941 / −3.941 | 111.9 ms |
| 0.35 mA | grid | −3.9416 | −0.682 | −4.624 / −3.940 / −3.941 / −3.941 | 111.9 ms |
| 0.45 mA | no grid | −2.6527 | −0.843 | −3.496 / −2.651 / −2.651 / −2.652 | 109.1 ms |
| 0.45 mA | grid | −2.6527 | **−0.855** | −3.508 / **−2.662 / −2.661 / −2.657** | 107.1 ms |
| 0.5 mA | grid (no no-grid reference) | −2.0543 | −1.184 | −3.238 / −2.292 / −2.260 / −2.162 | 105.8 ms |
| 0.6 mA | no grid (ngspice; DK not comparable: exp cap) | −0.9488 | −1.102 | −2.051 / −0.950 / −0.950 / −0.949 | 106.0 ms |
| 0.6 mA | grid | −0.9488 | **−2.189** | −3.138 / **−1.969 / −1.830 / −1.401** | 102.5 ms |

**This is the blocking the issue asked for.** Without grid current the grid DC only follows the unbypassed cathode
during the burst and returns with its end (to < 2 mV at 35 ms). With it, at 0.45 mA the burst's positive peaks charge
Cin through the grid, leaving the grid 9–10 mV low at 35–50 ms and 4 mV low at 118.5 ms. At 0.6 mA it is 1.02 V low at
35 ms and still 0.45 V low at 118.5 ms, recovering with the Cin / grid-leak time constant (tail fit ~0.1 s; Cin 100 nF
into Rg 1 MΩ). The shift itself doubles (−2.19 V against −1.10 V). In P1 (every current) and T up to 0.35 mA the 4 V
burst draws no grid current (Ig1 < 1e-11 A), so the burst is the #111 one to the printed digits (P1 0.1 / 0.25 /
0.45 mA shifts −0.213 / −0.235 / −0.257 V, as above).

**THD vs drive (1 kHz, validate.py's amplitudes), % — with grid current / without:**

| bias | 0.05 V | 0.5 V | 2 V | 8 V |
|---|---|---|---|---|
| P1 0.1 / 0.25 / 0.45 mA | identical (0.0118 / 0.0016 / 0.0446) | identical (0.119 / 0.0177 / 0.446) | identical (0.512 / 0.147 / 1.746) | identical (7.435 / 8.170 / 8.903) |
| T 0.1 / 0.25 mA | identical | identical | identical | identical (2.463 / 4.162) |
| T 0.35 mA | 0.0296 / 0.0296 | 0.297 / 0.297 | 1.201 / 1.201 | **5.991 / 6.103** (H3 −40.8 vs −43.6, H5 −52.5 vs −63.8 dBc) |
| T 0.45 mA | 0.0469 / 0.0469 | 0.470 / 0.470 | 1.916 / 1.916 | **10.03 / 20.24** (no-grid DK; ngspice 12.33, exp-capped: neither is physical) |
| T 0.5 mA (grid only) | 0.0618 | 0.619 | 2.554 | 13.25 |
| T 0.6 mA | **0.1202 / 0.1221** | **1.098 / 1.226** (H4 −68.0 vs −97.6 dBc) | **4.085 / 16.40** (ngspice 7.86, capped) | **19.36 / 40.35** (ngspice 29.46, capped) |

("Identical": to ≤ 5e-7 dB on any harmonic, the largest on harmonics at the −150 dBc floor.) The grid current matters
where g1 gets within ~1 V of the cathode: T at ≥ 0.35 mA. There it **halves the 8 V distortion of the no-grid law at
0.45–0.6 mA** (which drove g1 to +0.7…+1.6 V and the plate below the cathode). At T 0.6 mA, where g1 rests at −0.95 V,
the grid current's exponential onset also **adds H4/H5 at moderate drive** (0.5 V: H4 −68.0 dBc against −97.6, H5
−74.8 against −117.6). That is a prediction of the borrowed DZ shape, the part of this law least supported by 6AS6 data.

**T's "mainly even harmonics" at 8 V.** With grid current T at 8 V clips on the grid from 0.45 mA: g1 is clamped near
0 V and the plate runs down to ~10 V. That brings H3 within 2 dB of H2 (0.45 mA: H2 −22.6, H3 −24.5 dBc; 0.5 mA:
−20.4 / −21.6). Without grid current those settings were not physical. Up to 2 V everywhere, and at 8 V up to 0.35 mA,
T stays even-dominant by over 10 dB (`test_mode_harmonic_character` asserts that). The manuals' "T: mainly even
harmonics" is not level-specific, so this is reported as a model prediction (`test_t_grid_clipping_at_8v_is_not_even_dominant`
pins it), not counted against T's envelope.

### Aliasing with grid current (`python -m dk6as6.aliasing --grid` → `aliasing_grid[_T].json`; 8× FIR, 48 kHz)
`dk/aliasing.py`'s metric, the #121 quality gate unchanged (`aliasing.QUALITY_GATE_DBC`, the shipped 12AX7 stage's
budget: −118.3 dBc at 2 V, −48.6 dBc at 8 V). Full 19-tone sweeps at T 0.45, 0.5 and 0.6 mA. At the other currents
only the five top tones (15037–19037 Hz) were swept: every full sweep of this stage so far has had its worst tone
there. Worst total, dBc:

| | 2 V | 8 V | gate |
|---|---|---|---|
| P1 0.1 / 0.25 / 0.45 / 0.6 mA | −140.31 / −147.99 / −130.37 / −123.59 | −112.50 / −107.18 / −100.96 / −98.44 | pass; equal to the no-grid sweep to the 0.01 dB printed |
| T 0.1 mA | −140.73 | −125.25 | pass (= no grid) |
| T 0.25 mA | −136.55 | −121.08 | pass (= no grid) |
| T 0.35 mA | −133.35 | **−95.03** (internal; no grid −117.98) | pass |
| T 0.45 mA (full) | −129.32 | **−66.14** (internal) | pass |
| **T 0.5 mA (full; T's top)** | −126.84 | **−63.92** at 17037 Hz (internal) | **pass** |
| T 0.55 mA | **−109.66** (internal) | −60.33 | **fails at 2 V** |
| T 0.6 mA (full) | **−87.49** (internal) | −57.26 | **fails at 2 V** |

(Without grid current T 0.45 / 0.6 mA read −56.7 / −54.8 dBc at 8 V, but that stage was not physical.) **The grid
current costs aliasing, inside the stage, where it switches on.** Its exponential onset (softplus with Cg = 9.9 /V)
makes high harmonics that 8× oversampling folds back. At 8 V, T 0.35–0.5 mA rises from the resampler floor (−118 to
−121 dBc) to −64…−95 dBc. That is within the gate's −48.6 dBc, the 12AX7 stage's own budget (that stage also models
grid current), but it is the largest aliasing of any supported 6AS6 setting. At 2 V it stays at the resampler floor to
0.5 mA. From 0.55 mA g1 rests within ~1.3 V of the cathode (−0.95 V at 0.6 mA), so a 2 V signal already reaches the
onset and the internal aliasing passes the gate (−109.7 / −87.5 dBc). **That, not the law, ends T's envelope at
0.5 mA** (`test_t_above_its_grid_envelope_fails_the_quality_gate`). hq (16×) would lower the internal part; it is not
measured here, and the gate is defined at standard. The repo has no audibility criterion (#96), and this does not
invent one. Regression baselines: `aliasing.LIMIT_DBC_GRID` (worst + 3 dB). CI re-measures P1 0.6 mA and T 0.5 mA on
the k140 resampler (`aliasing_guard.py`), and every supported setting on the C++ core (`cpp/aliasing_6as6.py`). Every grid sweep record carries Newton's unconverged count: zero everywhere.

## Grid-current bounds (#131, part a; every grid-current number here is estimated, unvalidated)
**Question:** #112's grid law borrows its shape (ξ, Cg) and, by a perveance scaling, its strength (Gg) from one
measured 12AX7, Dempwolf & Zölzer's RSD-1. The 6AS6 positive-g1 measurement that would replace it is parked (#131: no
tube available). How far do the #112 / #113 results move if the borrowed shape is instead one of the other two 12AX7s
the same paper measured?

**Basis.** Dempwolf & Zölzer, *A physically-motivated triode model for circuit simulations*, DAFx-11
(https://www.dafx.de/paper-archive/2011/Papers/76_e.pdf), **Table 1, "Individually fitted parameters for 12AX7
triodes", columns RSD-1, RSD-2 and EHX-1, rows G, Gg, ξ, Cg** (re-read from the PDF for #131; all eight rows of each
column are in `dk/triode.py`, `DZ_12AX7_RSD1/RSD2/EHX1`, and `test_table1_columns_are_the_papers` pins them). Each
column is scaled the way #112 scaled RSD-1: **Gg = hardness × (2/KG1) / G × Gg** of that column, with ξ and Cg as
printed (`pentode.grid(shape=...)`, `test_bounds_are_scaled_as_the_nominal`).

| shape (Table 1 column) | G, A/V^γ | Gg, A/V^ξ | ξ | Cg, /V | ratio (2/KG1)/G | 6AS6 Gg (hardness 1) |
|---|---|---|---|---|---|---|
| **RSD-1 (nominal, the #112 default)** | 2.242e-3 | 6.177e-4 | 1.314 | 9.901 | 1.2808 | 7.912e-4 |
| RSD-2 (bound) | 2.173e-3 | 5.911e-4 | 1.358 | 11.76 | 1.3215 | 7.811e-4 |
| EHX-1 (bound) | 1.371e-3 | 3.263e-4 | 1.156 | 11.99 | 2.0945 | 6.834e-4 |

**How the bounds are selected (and what does not change).** `pentode.GRID_SHAPES` / `GRID_BOUNDS`,
`Stage(grid_shape="RSD-2" | "EHX-1")` (also `operating_point`, `cathode_resistor`, `bias_point`, and the measurement
functions of `grid.py`, `envelope.py`, `aliasing.py`); ngspice models `dualg_rsd2` / `dualg_ehx1` (`run_refs.py`,
their own subckts `models/6as6_dualg_{rsd2,ehx1}_cg3k.inc`, T only); `validate.py --bounds`. **A bound has no supported
envelope**: `Stage(grid_shape=bound)` raises `UnsupportedSettingError` unless `experimental=True`. **The nominal path is
main's bit for bit** (`dk6as6/tests/test_dk6as6_grid_bounds.py`): `pentode.GRID` and every committed record's grid dict
are #112's exactly (no new key), the nominal subckts and netlists regenerate byte-identical, and the default stage and
an explicit `grid_shape="RSD-1"` give the same samples bit for bit, and reproduce main's committed T 0.5 mA onset
(`grid.json`) and burst trajectory and Rk (`results_grid_T.json`) exactly on macOS arm64, where those records were made
(on CI's Linux, whose numpy differs in the last ulps, the onset to 1e-12 relative and the burst trajectory to
1e-8 V, against Newton's 1e-6 V tolerance).

**Ig1 (A) at Vg1k: these are not two-sided bounds, and the curves cross** (corrected after the PR #139 review).
RSD-1 has the softest onset (Cg 9.9 /V against ~12), so far below the cathode both bounds draw less current (RSD-2
1/27 of RSD-1 at −1 V). **RSD-2 stays below RSD-1 up to +1.34 V.** **EHX-1 crosses above RSD-1 at −66.5 mV and back
below at +383 mV**, so in that window it draws *more* (+1.5 % at −50 mV, +5.4 % at 0 V). At +0.5 V all three agree
within 5 %, and at +2 V EHX-1 is 23 % lower. Which shape "starts conducting first" therefore depends on the current
taken as the onset, so the comparison is tied to a stated threshold (Vg1k at which Ig1 reaches it, mV; bisection on
`pentode.grid_current`):

| onset threshold | RSD-1 | RSD-2 | EHX-1 |
|---|---|---|---|
| 1 µA | −278.3 | −203.8 | −262.0 |
| 10 µA | −85.9 | −42.3 | −84.3 |
| 20 µA (illustrative, ~1.4 V across the 68k stopper) | −19.2 | +15.9 | **−22.9** |

So EHX-1 reaches 20 µA 3.8 mV before RSD-1, and at 1 µA or 10 µA it is later. The 0.2–0.3 V earlier onset that the
6Ж2П datasheet hints at (#131 write-up) is far outside this spread. It is **131b's** opt-in sensitivity test, not
covered here.

| Vg1k | RSD-1 | RSD-2 | EHX-1 |
|---|---|---|---|
| −1.5 V | 1.3e-13 | 1.09e-15 | 3.62e-14 |
| −1 V | 8.71e-11 | 3.19e-12 | 3.70e-11 |
| −0.5 V | 5.79e-8 | 9.34e-9 | 3.78e-8 |
| −0.16 V | 4.28e-6 | 1.94e-6 | 3.89e-6 |
| −0.05 V | 1.466e-5 | 9.06e-6 | 1.488e-5 |
| 0 V | 2.40e-5 | 1.67e-5 | 2.53e-5 |
| +0.5 V | 3.19e-4 | 3.05e-4 | 3.07e-4 |
| +1 V | 7.91e-4 | 7.81e-4 | 6.83e-4 |
| +2 V | 1.97e-3 | 2.00e-3 | 1.52e-3 |

At rest the shapes move nothing. T's operating points (Rk, Vg1k, Vak) agree to 4 digits at 0.35–0.55 mA. At 0.6 mA,
where g1 rests at −0.949 V, Ig1 at rest is 0.17 nA (RSD-1), 7.2 pA (RSD-2) and 75 pA (EHX-1), and Rk differs by
≤ 1.7e-4 (`grid_bounds.json` "law").

**Files.** `python -m dk6as6.grid_bounds [law] [envelope] [aliasing]` → `grid_bounds.json` (bounds only; the nominal
numbers are the committed #112 / #113 records, which the same functions reproduce); `python spice6as6/run_refs.py
--split 6 dualg_rsd2/T dualg_ehx1/T` → `spice6as6/reference_dualg_{rsd2,ehx1}_T_{0.45,0.5,0.6}mA.json` (ngspice 41,
`spice/run_refs.SOLVER` unchanged); `python -m dk6as6.validate --bounds` → `results_grid_{rsd2,ehx1}_T.json` (re-run with #134's k140 resampler, like the
nominal `results_grid_T.json`; `grid.py` / `envelope.py` name the shipped FIR their records were made with, and
`grid_bounds.py` keeps #113's shipped-FIR guard keys, tones and limits, `GUARD_T_KEYS`, with those keys' nominal
baseline values in `grid_bounds_nominal_guard.json`, so the guard table below still reproduces);
`python -m dk6as6.grid_bounds tables` prints every table below. The machine was shared (load 90–180), so no timing is
reported.

### Method check: DK against each bound's own ngspice reference (`dk/validate.CRIT` unchanged)
**All 12 cases pass every criterion** (T 0.45 / 0.5 / 0.6 mA × RSD-2 / EHX-1 × standard / hq). These settings are
experimental, so the results are recorded, not counted as supported passes. Standard 8×:

| criterion (limit) | RSD-2 0.45 | RSD-2 0.5 | RSD-2 0.6 | EHX-1 0.45 | EHX-1 0.5 | EHX-1 0.6 |
|---|---|---|---|---|---|---|
| op point, worst rel. (< 0.001) | 1.5e-9 | 3.2e-9 | 6.6e-9 | 1.5e-9 | 3.2e-9 | 7.9e-9 |
| small signal, stage / chain (< 0.1 dB) | 0.00019 / 0.00019 | 0.00023 / 0.00023 | 0.00035 / 0.00035 | 0.00019 / 0.00019 | 0.00023 / 0.00023 | 0.00035 / 0.00035 |
| H2–H5 worst tested (< 0.1 dB) | 0.00369 (H4, 2 V; 9 tested) | 0.00088 (H4, 2 V; 10) | 0.00702 (H2, 2 V; 13) | 0.00374 (H4, 2 V; 9) | 0.00107 (H4, 2 V; 10) | 0.00290 (H2, 2 V; 13) |
| burst shift / trajectory (< 0.5 % / 0.5 %) | 0.070 % / 0.0077 % | 0.056 % / 0.0062 % | 0.036 % / 0.0039 % | 0.069 % / 0.0077 % | 0.055 % / 0.0061 % | 0.036 % / 0.0039 % |
| recovery: tail τ (< 1 %) | 0.0002 % | 0.0000 % | 0.0000 % | 0.0000 % | 0.0000 % | 0.0000 % |
| Newton non-converged / max it. | 0 / 4 | 0 / 4 | 0 / 4 | 0 / 4 | 0 / 4 | 0 / 4 |

So the DK solver handles the sharper bound onsets (Cg ~12 /V) as accurately as the nominal one. In the result tables
below, DK and ngspice agree to the digits shown.

### How far T 0.45–0.6 mA moves (DK standard 8×, 48 kHz)
**4 V, 1 kHz burst: grid DC (cycle-mean Vgk), V** (`results_grid[_rsd2|_ehx1]_T.json`):

| T, bias | shape | rest | shift (min − rest) | at 30 / 35 / 50 / 118.5 ms | tail τ |
|---|---|---|---|---|---|
| 0.45 mA | RSD-1 | −2.6527 | −0.854 | −3.507 / −2.662 / −2.661 / −2.657 | 107.1 ms |
| 0.45 mA | RSD-2 | −2.6527 | −0.848 | −3.500 / −2.655 / −2.655 / −2.654 | 106.3 ms |
| 0.45 mA | EHX-1 | −2.6527 | −0.853 | −3.505 / −2.660 / −2.659 / −2.656 | 107.0 ms |
| 0.5 mA | RSD-1 | −2.0543 | −1.183 | −3.238 / −2.292 / −2.260 / −2.162 | 105.8 ms |
| 0.5 mA | RSD-2 | −2.0543 | −1.162 | −3.217 / −2.272 / −2.243 / −2.153 | 105.9 ms |
| 0.5 mA | EHX-1 | −2.0543 | −1.182 | −3.236 / −2.290 / −2.259 / −2.161 | 105.8 ms |
| 0.6 mA | RSD-1 | −0.9488 | −2.188 | −3.137 / −1.969 / −1.830 / −1.401 | 102.5 ms |
| 0.6 mA | RSD-2 | −0.9488 | −2.165 | −3.114 / −1.948 / −1.811 / −1.391 | 102.6 ms |
| 0.6 mA | EHX-1 | −0.9488 | −2.189 | −3.138 / −1.970 / −1.831 / −1.401 | 102.5 ms |

**The peak shift and the tail τ move by ≤ 2 %; the residual blocking after the burst does not** (corrected after the
PR #139 review). The shift moves by ≤ 23 mV and ≤ 1.8 % (RSD-2; 0.5 mA: 21 mV, 1.8 %; 0.6 mA: 23 mV, 1.1 %) and the tail τ by ≤ 0.8 ms
(0.7 %). The residual blocking (Vgk − rest after the burst), mV:

| T, bias | at 35 ms: RSD-1 / RSD-2 / EHX-1 | at 118.5 ms: RSD-1 / RSD-2 / EHX-1 |
|---|---|---|
| 0.45 mA | −8.98 / −2.75 / −7.32 | −4.12 / −1.25 / −3.35 |
| 0.5 mA | −237.6 / −218.0 / −235.9 | −108.0 / −99.1 / −107.2 |
| 0.6 mA | −1020.3 / −998.8 / −1021.3 | −451.9 / −442.5 / −452.4 |

At 35 ms it moves by up to 21.5 mV (0.6 mA, RSD-2), which is 2.1 % of the blocking there, 8.25 % at 0.5 mA (19.6 mV),
and 69 % at 0.45 mA, where the blocking itself is only 9 mV (6.2 mV). EHX-1 stays within 2 mV of RSD-1 in every column of both tables.
RSD-2 draws the least current below +1.34 V, so it blocks least.

**THD vs drive, 1 kHz, %** (H2 / H3 / H4 dBc where they move):

| T, bias | shape | 0.05 V | 0.5 V | 2 V | 8 V |
|---|---|---|---|---|---|
| 0.45 mA | RSD-1 / RSD-2 / EHX-1 | 0.04691 (all) | 0.4697 (all) | 1.916 (all) | 10.03 / 9.992 / 10.05 |
| 0.5 mA | RSD-1 / RSD-2 / EHX-1 | 0.06179 (all) | 0.6192 (all) | 2.554 / 2.558 / 2.556 | 13.25 / 13.20 / 13.28 |
| 0.6 mA | RSD-1 | 0.1202 | 1.098 (H4 −68.0, H5 −74.8) | 4.086 | 19.36 |
| 0.6 mA | RSD-2 | 0.1220 | 1.206 (H4 −83.6, H5 −87.5) | 4.078 | 19.33 |
| 0.6 mA | EHX-1 | 0.1212 | 1.142 (H4 −71.3, H5 −77.4) | 4.139 | 19.39 |

THD moves by ≤ 0.05 percentage points at 8 V and ≤ 0.004 at 2 V up to 0.5 mA, and by ≤ 0.11 at 0.6 mA (0.5 V). Some
low-level harmonics move more: at 0.5 mA, 2 V, H5 is −110.4 / −94.8 / −103.0 dBc.

**1 kHz tones, last 100 cycles of 0.5 s** (max Vg1k, min Vak, THD; `grid_bounds.json` "envelope" tones; RSD-1 from
`grid.json`, which has no 0.55 mA tone):

| T, bias | drive | RSD-1 | RSD-2 | EHX-1 |
|---|---|---|---|---|
| 0.45 mA | 4 V | −0.29 V, 20.2 V, 3.81 % | −0.25 V, 19.1 V, 3.94 % | −0.28 V, 20.0 V, 3.84 % |
| 0.45 mA | 8 V | −0.04 V, 13.5 V, 10.03 % | +0.00 V, 12.5 V, 9.99 % | −0.04 V, 13.6 V, 10.05 % |
| 0.5 mA | 4 V | −0.13 V, 16.0 V, 3.95 % | −0.09 V, 14.6 V, 4.02 % | −0.13 V, 15.8 V, 3.98 % |
| 0.5 mA | 8 V | −0.01 V, 12.9 V, 13.25 % | +0.02 V, 12.0 V, 13.20 % | −0.01 V, 13.1 V, 13.28 % |
| 0.55 mA | 8 V | — | +0.04 V, 11.6 V, 16.41 % | +0.00 V, 12.7 V, 16.48 % |
| 0.6 mA | 2 V | −0.15 V, 16.4 V, 4.09 % | −0.10 V, 15.0 V, 4.08 % | −0.15 V, 16.2 V, 4.14 % |
| 0.6 mA | 8 V | +0.02 V, 12.3 V, 19.36 % | +0.05 V, 11.4 V, 19.33 % | +0.01 V, 12.5 V, 19.39 % |

(Up to 6 V at 0.35–0.4 mA and up to 2 V at 0.45–0.5 mA the three are equal to the digits shown; all 24 points per
shape are in the file.)

**In the law (#121's stimulus class with grid current, `envelope.excursion`, 288 runs per shape, standard and hq):
every T current 0.35–0.6 mA stays in the law with both bounds**, with no guard count and no unconverged sample. Worst
max Vg1k, min Vak, min Ip + Ig2:

| T, bias | RSD-1 (`envelope_grid.json`) | RSD-2 | EHX-1 |
|---|---|---|---|
| 0.35 mA | −0.078 V, 14.5 V, 36 µA | −0.043 V, 13.5 V, 36 µA | −0.077 V, 14.5 V, 36 µA |
| 0.45 mA | +0.114 V, 9.5 V, 5.3 µA | +0.137 V, 8.8 V, 5.6 µA | +0.103 V, 9.8 V, 5.3 µA |
| 0.5 mA | +0.156 V, 8.4 V, 1.6 µA | +0.176 V, 7.7 V, 1.7 µA | +0.144 V, 8.7 V, 1.6 µA |
| 0.55 mA | +0.187 V, 7.6 V, 0.56 µA | +0.207 V, 7.0 V, 0.58 µA | +0.175 V, 7.9 V, 0.56 µA |
| 0.6 mA | +0.210 V, 6.8 V, 0.22 µA | +0.229 V, 6.2 V, 0.23 µA | +0.198 V, 7.1 V, 0.22 µA |

**Onsets and the steady-state band scan** (`grid._onset` at T 0.35–0.6 mA × 6 tones × standard / hq; `grid._hf` at
0.35–0.6 mA × 4 / 6 / 8 V × 10 tones): every run is in the law and converges on every sample with no restart. **Newton
takes up to 18 iterations with EHX-1** (standard; at 0.5–0.6 mA, 10–19 kHz), against ≤ 15 for RSD-1 and ≤ 14 for
RSD-2. EHX-1 has the largest Cg with the smallest ξ, so its onset is the sharpest switch in a few samples. **Scope:**
the 1 kHz tones, onsets and band scan record iterations and restarts. The stimulus-class runs (above) and the aliasing
runs (below) record only unconverged samples (none) and the guard count (none, stimulus class), so 18 is the largest
count *observed* in the recorded runs, not a bound over every run here.

**Aliasing** (`aliasing.measure`, 1 s window after 1.25 s, 8× FIR, 48 kHz; the five top tones, and the full 19-tone
sweep at T 0.5 mA; RSD-1 from `aliasing_grid_T.json`). Worst total, dBc (gate `aliasing.QUALITY_GATE_DBC`):

| T, bias, drive | gate | RSD-1 | RSD-2 | EHX-1 |
|---|---|---|---|---|
| 0.45 mA, 2 V | −118.3 | −129.32 (resampler) | −129.32 | −129.32 |
| 0.45 mA, 8 V | −48.6 | −66.14 (internal) | −63.92 | −65.12 |
| **0.5 mA, 2 V (full)** | −118.3 | **−126.84** (resampler) | **−126.78** | **−126.81** |
| **0.5 mA, 8 V (full)** | −48.6 | **−63.92** at 17037 Hz (internal) | **−62.47** at 17037 Hz | **−63.22** at 17037 Hz |
| 0.55 mA, 2 V | −118.3 | **−109.66 (fails)** | **−96.92 (fails)** | **−104.44 (fails)** |
| 0.55 mA, 8 V | −48.6 | −60.33 | −58.99 | −59.70 |
| 0.6 mA, 2 V | −118.3 | **−87.49 (fails)** | **−84.25 (fails)** | **−85.86 (fails)** |
| 0.6 mA, 8 V | −48.6 | −57.26 | −56.31 | −56.81 |

**The CI guard's T keys** (`aliasing_guard.CI`, its 0.1 s CI window and tones, both rates; worst tone, dBc; RSD-1 is
the committed baseline):

| rate, key | limit | RSD-1 | RSD-2 (worst Δ vs baseline) | EHX-1 (worst Δ) |
|---|---|---|---|---|
| 48 kHz, T/0.5mA/4x/2V | −101.8 | −104.87 | −119.32 (−14.2 dB) | −108.68 (−3.8) |
| 48 kHz, T/0.5mA/4x/8V | −40.8 | −43.88 | −43.31 (+0.6) | −43.59 (+0.3) |
| 48 kHz, T/0.5mA/standard/8V | −60.3 | −63.39 | **−60.90 (+2.5)** | −62.26 (+1.1) |
| 48 kHz, T/0.5mA/hq/8V | −80.7 | −83.79 | −82.11 (**+1.7**) | −82.92 (+0.9) |
| 44.1 kHz, T/0.5mA/4x/2V | −97.3 | −100.45 | −115.20 (−14.5) | −104.40 (−3.9) |
| 44.1 kHz, T/0.5mA/4x/8V | −39.4 | −42.67 | −42.37 (+0.5) | −42.48 (+0.3) |
| 44.1 kHz, T/0.5mA/standard/8V | −56.4 | −59.41 | −58.12 (+1.3) | −58.79 (+0.6) |
| 44.1 kHz, T/0.5mA/hq/8V | −77.3 | −80.36 | −78.61 (**+1.7**) | −79.53 (+0.8) |

Every bound point is inside the guard's absolute limits. With RSD-2 the 48 kHz standard 8 V key keeps only 0.6 dB of
its 3 dB margin, and three keys read more than the ratchet's 1.5 dB above the nominal baseline. The guard measures the
nominal stage only (`aliasing_guard.GRID_HARDNESS`, shape RSD-1), so none of this changes CI. It does mean that
**changing the default shape would need new baselines**, and with RSD-2 the standard 8 V limit too.

### What this means for the #112 / #113 claims
- **T's envelope end (0.5 mA), at the measured points:** at standard 8×, 48 kHz, T 0.5 mA passes the quality gate with
  every shape at both drives (2 V by ≥ 8.4 dB, 8 V by ≥ 13.8 dB), and T 0.55 mA fails it at 2 V with every shape. The
  0.5 mA end set by the 2 V gate therefore does not move between these shapes. The margin at 0.55 mA does move:
  −96.9 to −109.7 dBc against the −118.3 dBc gate. The law limits (plate above the cathode, Ip + Ig2 ≥ 0, converged)
  hold with each shape at every T current measured, 0.35–0.6 mA. **Not re-measured with the bounds:** T below 0.35 mA
  (law) and below 0.45 mA (aliasing), 44.1 kHz except the guard's keys, and 4× / 16× except the guard's T 0.5 mA keys.
  So this is not a re-derivation of the whole 0.1–0.5 mA envelope per shape. (The bounds-only follow-up below re-runs
  the burst, blocking, recovery and THD checks at T 0.1–0.5 mA and both rates, and the aliasing under #113's
  inaudibility criterion at 8×–64×; the law and stimulus-class checks below 0.35 mA are still not re-run.)
- **Blocking and recovery** (#112's "this is the blocking the issue asked for"): the peak shift and the ~0.1 s tail τ
  move by ≤ 2 % across the bounds. The residual blocking after the burst moves by up to 21.5 mV at 35 ms (8.25 % at
  0.5 mA), so it is shape-dependent in size. That blocking happens, and how it recovers, is common to the whole
  borrowed law family. It is still not a 6AS6 measurement.
- **THD and "halves the 8 V distortion" at 0.45–0.6 mA:** 8 V THD moves by ≤ 0.05 points, so that claim stands. **The
  H4 / H5 that the grid onset adds at T 0.6 mA, 0.5 V does not stand as a number:** H4 is −68.0 / −83.6 / −71.3 dBc
  (15.6 dB spread) and H5 −74.8 / −87.5 / −77.4. #112 already called it "a prediction of the borrowed DZ shape, the
  part of this law least supported by 6AS6 data". The bounds show it is the most shape-sensitive result here, at an
  unsupported setting.
- **8× aliasing with grid current (#113):** at the measured 8 V points (8×, 48 kHz, T 0.45–0.6 mA) the bounds only
  make the internal folding worse, by up to 2.2 dB (T 0.45 mA, RSD-2: −63.92 against −66.14 dBc) and 1.45 dB at T's
  top (0.5 mA, RSD-2: −62.47 dBc, still 13.9 dB inside the gate). The 2 V maxima at 0.45–0.5 mA do not move (they are
  the resampler's). #113's "internal folding at every factor" at 8 V is confirmed for the bounds only where it was
  measured: T 0.5 mA at 4×, 8× and 16× on the guard's tones at both rates (0.1 s CI window; internal ≥ 20 dB above the
  resampler share at every one), and T 0.45–0.6 mA at 8×. #113's figures are the nominal's and stay as stated, with up
  to +2.2 dB of shape uncertainty at the measured 8 V points.
- **Newton budget for the C++ port (#104):** "budget from the measured ≤ 15" becomes **≤ 18, the largest count observed**
  with the bounds (EHX-1; tones, onsets and band scan, the runs that record iterations). It stays far below MAX_IT = 50,
  and none of those runs needed a restart.
- **What the bounds cannot say.** All three are 12AX7s, and all three are scaled by the same perveance assumption. A
  real 6AS6 could differ in ways Table 1 does not span: the onset voltage, the grid / plate current division, or a
  different Gg scaling. The columns' onsets differ by only a few to ~75 mV, depending on the threshold (EHX-1 is
  3.8 mV *earlier* than RSD-1 at 20 µA, later at 1 µA and 10 µA). A 6AS6 that conducts 0.2–0.3 V earlier (the 6Ж2П
  hint) lies well outside that spread. That is #131b. T-mode aliasing with these bounds is #132. The positive-g1
  measurement stays parked in #131. **Every grid-current result stays labelled "estimated, unvalidated."**

## Grid-current bounds over T 0.1–0.5 mA under the inaudibility criterion (#131, bounds only; estimated, unvalidated)
**Question (Michael, 23 Nov 2026).** Draft PR #146 (the #113 rework) proposes capping T with grid current at
0.35 mA, because with the nominal RSD-1 constants T above 0.35 mA fails #113's inaudibility criterion at 16×. Before
that decision: which part of T's supported 0.1–0.5 mA still holds under **every published bound** on the borrowed
grid law, at 44.1 and 48 kHz, and how much do the #128 burst, blocking, recovery, THD and aliasing results move, at
8 V? The T-mode cap stays at 0.5 mA meanwhile. **RSD-1 stays the nominal (shipped) constants. Nothing here changes
the stage, the C++ core, the plugin or CI's guard.**

**Bounds.** Only published fits of the same form, scaled as #112 / PR #128 scaled RSD-1 (`pentode.grid(shape=...)`,
the section above): Dempwolf & Zölzer, DAFx-11, Table 1, **RSD-2 and EHX-1**. No other fit of this form was found
that is published and readable. Dempwolf, Holters & Zölzer, *A triode model for guitar amplifier simulation with
individual parameter fitting*, AES Convention 131 (2011), paper 8507, gives per-tube parameter sets, but it is
paywalled and was not read, so none of its values is used. The 6Ж2П onset figure, Ayumi's law and Spangenberg's
current division (#131's 21 Nov comment) are not fits of this form and are not used as bounds. The opt-in
onset-shift check (old "131b") is not part of this report.

**Criterion and signals: PR #146's, unchanged.** `dk6as6/inaudible.py` is #146's file byte for byte (head 1c0a7f4,
pinned by SHA-256 in the tests). Every product in 20 Hz–20 kHz must be below −100 dBFS **and** ≥ 10 dB under
Terhardt's threshold of hearing, read from the unwindowed DFT (0 dBFS = the output's peak; a 0 dBFS sine = 105 dB SPL,
an assumption). Each point is an 8 V (or 2 V) sine on a coherent bin near one of #146's 29 grid tones, 1.25 s settle,
1 s window, k140 resampler. A margin ≥ 0 dB passes, and a setting passes only if all 29 tones do.

**Every statement below is about the sampled points.** Biases: 0.1, 0.25, 0.3, 0.35, 0.375, 0.4, 0.45, 0.5 mA, and at 16×
also 0.31–0.34 mA (PR #151 review). Tones: #146's 29. A pass at two sampled biases or tones does not prove a pass
between them. The review found two failures between grid points, recorded below.

**Method** (`python -m dk6as6.grid_bounds_inaudible`, → `grid_bounds_inaudible.json`):
- **Engine.** The C++ 6AS6 core (main's `cpp/dk6as6_core.h`) through `test_core_6as6 cli`, built from patched
  *copies* (`SCREEN_PATCH`): `MAX_OS` 64 and `later_[5]` as #146's screen, and `grid()`'s Table 1 column replaced by the
  shape's. The committed core is untouched.
  - *RSD-1 build:* reproduces #146's committed C++ records exactly (3 of 3 points to 1e-4 dB). #146's nominal T
    records at 0.1–0.5 mA, filter off and 4k, are therefore reused (tagged `source: PR #146 1c0a7f4`); this study
    runs the nominal points #146 did not.
  - *Bound builds:* match `Stage(grid_shape=bound)` to ≤ 1e-9 of the peak per sample and Rk to 1e-13 at both rates
    (`test_screen_runs_the_bound_as_the_python_stage`, live).
- **Every cell of the decision table is measured** (PR #151 review). The machine was shared (load 100–290 on 8 cores),
  so the screen ran in stages:
  - First 16× at every bias, then 32× / 64× where the factor below failed, and 8× where 16× passed.
  - Then "fill": every remaining 32× and 64× setting of the table (102 settings), so no cell is inferred from
    another factor. In the 127 settings that pass at both a factor and its double, the higher factor is never more
    than 0.0006 dB worse.
  - Then 16× at 0.31–0.34 mA ("fine"), and 2 V at 16× with the 4k filter ("2v4k").
  - A failing setting stops at its first failing tone (tones run worst-first in the nominal's order), so its cell is
    an upper bound on its worst margin (`≤`). A passing setting has all 29 tones.
- **Post-filter positions.** Off, and 4k (#146: the worst position for every T key). 7k is not screened; nor is 8×
  with the 4k filter.
- **Python confirmation.** Every deciding point, i.e. the worst tone at the top bias that holds and at the first that
  fails, per bound, rate, factor (16×, 32×) and position, is re-run on the Python stage (table at the end).

### The smallest margin per setting, T, 8 V (dB; negative = fails; `≤`: fail-fast upper bound; —: not run)
| rate | factor | post-filter | shape | 0.1 | 0.25 | 0.3 | 0.35 | 0.375 | 0.4 | 0.45 | 0.5 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 48 kHz | 8× | off | RSD-1 | +54.8 | +50.5 | +49.0 | -22.5 | -40.9 | -45.1 | -51.9 | -53.7 |
| 48 kHz | 8× | off | RSD-2 | +54.8 | +50.5 | +49.0 | ≤ -13.4 | — | — | — | — |
| 48 kHz | 8× | off | EHX-1 | +54.8 | +50.5 | +49.0 | ≤ -21.3 | ≤ -41.4 | — | — | — |
| 48 kHz | 16× | off | RSD-1 | +54.8 | +50.5 | +49.0 | +34.3 | +3.7 | -12.4 | -23.3 | -28.6 |
| 48 kHz | 16× | off | RSD-2 | +54.8 | +50.5 | +49.0 | +27.1 | ≤ -0.7 | ≤ -13.0 | ≤ -26.3 | ≤ -29.0 |
| 48 kHz | 16× | off | EHX-1 | +54.8 | +50.5 | +49.0 | +40.8 | +3.7 | ≤ -13.2 | ≤ -24.8 | ≤ -29.0 |
| 48 kHz | 16× | 4k | RSD-1 | +32.8 | +32.4 | +32.1 | +13.0 | ≤ -17.6 | ≤ -33.8 | -44.7 | ≤ -50.0 |
| 48 kHz | 16× | 4k | RSD-2 | +32.8 | +32.4 | +32.1 | +5.7 | ≤ -22.1 | ≤ -34.4 | ≤ -47.7 | ≤ -50.4 |
| 48 kHz | 16× | 4k | EHX-1 | +32.8 | +32.4 | +32.1 | +18.8 | ≤ -14.7 | ≤ -34.6 | ≤ -46.2 | ≤ -50.4 |
| 48 kHz | 32× | off | RSD-1 | +54.8 | +50.5 | +49.0 | +49.5 | +45.5 | +35.7 | +13.0 | +3.2 |
| 48 kHz | 32× | off | RSD-2 | +54.8 | +50.5 | +49.0 | +48.8 | +42.8 | +22.3 | +6.0 | ≤ -5.7 |
| 48 kHz | 32× | off | EHX-1 | +54.8 | +50.5 | +49.0 | +49.4 | +45.2 | +30.5 | +9.9 | ≤ -0.4 |
| 48 kHz | 32× | 4k | RSD-1 | +32.8 | +32.4 | +32.2 | +32.5 | +25.5 | +15.4 | -7.3 | ≤ -17.1 |
| 48 kHz | 32× | 4k | RSD-2 | +32.8 | +32.4 | +32.2 | +34.4 | +22.5 | +2.0 | ≤ -14.3 | ≤ -26.0 |
| 48 kHz | 32× | 4k | EHX-1 | +32.8 | +32.4 | +32.2 | +32.6 | +25.2 | +10.2 | ≤ -10.4 | ≤ -20.7 |
| 48 kHz | 64× | off | RSD-1 | +54.8 | +50.5 | +49.0 | +49.5 | +45.5 | +44.2 | +36.6 | +29.9 |
| 48 kHz | 64× | off | RSD-2 | +54.8 | +50.5 | +49.0 | +48.8 | +45.1 | +44.1 | +37.0 | +30.2 |
| 48 kHz | 64× | off | EHX-1 | +54.8 | +50.5 | +49.0 | +49.4 | +45.2 | +44.1 | +36.6 | +29.9 |
| 48 kHz | 64× | 4k | RSD-1 | +32.8 | +32.4 | +32.2 | +32.5 | +25.5 | +24.5 | +24.3 | +20.0 |
| 48 kHz | 64× | 4k | RSD-2 | +32.8 | +32.4 | +32.2 | +34.4 | +25.2 | +24.1 | +24.7 | +20.3 |
| 48 kHz | 64× | 4k | EHX-1 | +32.8 | +32.4 | +32.2 | +32.6 | +25.2 | +24.2 | +24.4 | +20.0 |
| 44.1 kHz | 8× | off | RSD-1 | +47.2 | +42.9 | +41.4 | -20.3 | -35.2 | -50.2 | -44.5 | -57.4 |
| 44.1 kHz | 8× | off | RSD-2 | +47.2 | +42.9 | +41.4 | ≤ -23.2 | — | — | — | — |
| 44.1 kHz | 8× | off | EHX-1 | +47.2 | +42.9 | +41.4 | ≤ -12.5 | — | — | — | — |
| 44.1 kHz | 16× | off | RSD-1 | +47.2 | +42.9 | +41.4 | +25.7 | -6.7 | -15.3 | -25.2 | -29.5 |
| 44.1 kHz | 16× | off | RSD-2 | +47.2 | +42.9 | +41.4 | +19.9 | ≤ -11.3 | ≤ -18.9 | ≤ -30.1 | ≤ -32.2 |
| 44.1 kHz | 16× | off | EHX-1 | +47.2 | +42.9 | +41.4 | +20.1 | ≤ -9.4 | ≤ -17.2 | ≤ -27.5 | ≤ -30.8 |
| 44.1 kHz | 16× | 4k | RSD-1 | +28.6 | +24.4 | +22.9 | +9.8 | ≤ -22.6 | ≤ -32.9 | -43.6 | ≤ -49.1 |
| 44.1 kHz | 16× | 4k | RSD-2 | +28.6 | +24.4 | +22.9 | ≤ -0.4 | ≤ -27.2 | ≤ -33.3 | ≤ -46.8 | ≤ -49.5 |
| 44.1 kHz | 16× | 4k | EHX-1 | +28.6 | +24.4 | +22.9 | +2.8 | ≤ -25.2 | ≤ -33.7 | ≤ -45.2 | ≤ -49.5 |
| 44.1 kHz | 32× | off | RSD-1 | +47.2 | +42.9 | +41.4 | +42.0 | +47.4 | +27.6 | +7.1 | -3.6 |
| 44.1 kHz | 32× | off | RSD-2 | +47.2 | +42.9 | +41.4 | +41.2 | +34.7 | +15.8 | +0.6 | ≤ -9.2 |
| 44.1 kHz | 32× | off | EHX-1 | +47.2 | +42.9 | +41.4 | +41.9 | +42.2 | +22.9 | +4.6 | ≤ -6.1 |
| 44.1 kHz | 32× | 4k | RSD-1 | +28.7 | +24.4 | +22.9 | +23.6 | +27.9 | +7.7 | -12.8 | ≤ -23.5 |
| 44.1 kHz | 32× | 4k | RSD-2 | +28.7 | +24.4 | +22.9 | +22.8 | +14.9 | ≤ -4.0 | ≤ -19.3 | ≤ -29.0 |
| 44.1 kHz | 32× | 4k | EHX-1 | +28.7 | +24.4 | +22.9 | +23.4 | +22.4 | +3.0 | ≤ -15.3 | ≤ -25.9 |
| 44.1 kHz | 64× | off | RSD-1 | +47.3 | +42.9 | +41.4 | +42.0 | +47.4 | +47.1 | +36.6 | +29.9 |
| 44.1 kHz | 64× | off | RSD-2 | +47.3 | +42.9 | +41.4 | +41.2 | +47.4 | +47.0 | +37.0 | +30.2 |
| 44.1 kHz | 64× | off | EHX-1 | +47.3 | +42.9 | +41.4 | +41.9 | +47.6 | +47.1 | +36.6 | +29.9 |
| 44.1 kHz | 64× | 4k | RSD-1 | +28.7 | +24.4 | +22.9 | +23.6 | +29.1 | +28.6 | +24.3 | +20.0 |
| 44.1 kHz | 64× | 4k | RSD-2 | +28.7 | +24.4 | +22.9 | +22.8 | +29.0 | +28.2 | +24.7 | +16.0 |
| 44.1 kHz | 64× | 4k | EHX-1 | +28.7 | +24.4 | +22.9 | +23.5 | +29.1 | +28.4 | +24.4 | +20.0 |

### Which T region holds under every bound (8 V; every sampled bias up to it passes, all 29 tones; all measured)
| rate | factor | post-filter | holds to (mA): RSD-1 / RSD-2 / EHX-1 | under every shape |
|---|---|---|---|---|
| 48 kHz | 8× | off | 0.3 / 0.3 / 0.3 | 0.3 mA |
| 48 kHz | 16× | off | 0.375 / 0.35 / 0.375 | 0.35 mA |
| 48 kHz | 16× | 4k | 0.35 / 0.35 / 0.35 | 0.35 mA |
| 48 kHz | 32× | off | 0.5 / 0.45 / 0.45 | 0.45 mA |
| 48 kHz | 32× | 4k | 0.4 / 0.4 / 0.4 | 0.4 mA |
| 48 kHz | 64× | off | 0.5 / 0.5 / 0.5 | 0.5 mA |
| 48 kHz | 64× | 4k | 0.5 / 0.5 / 0.5 | 0.5 mA |
| 44.1 kHz | 8× | off | 0.3 / 0.3 / 0.3 | 0.3 mA |
| 44.1 kHz | 16× | off | 0.35 / 0.35 / 0.35 | 0.35 mA |
| 44.1 kHz | 16× | 4k | 0.35 / 0.3 / 0.35 | 0.3 mA |
| 44.1 kHz | 32× | off | 0.45 / 0.45 / 0.45 | 0.45 mA |
| 44.1 kHz | 32× | 4k | 0.4 / 0.375 / 0.4 | 0.375 mA |
| 44.1 kHz | 64× | off | 0.5 / 0.5 / 0.5 | 0.5 mA |
| 44.1 kHz | 64× | 4k | 0.5 / 0.5 / 0.5 | 0.5 mA |

The lowest passing factor per bias:

| rate | post-filter | shape | lowest passing factor at 0.1 / 0.25 / 0.3 / 0.35 / 0.375 / 0.4 / 0.45 / 0.5 mA (≤: the factor below not measured) |
|---|---|---|---|
| 48 kHz | off | RSD-1 | 8× / 8× / 8× / 16× / 16× / 32× / 32× / 32× |
| 48 kHz | off | RSD-2 | 8× / 8× / 8× / 16× / 32× / 32× / 32× / 64× |
| 48 kHz | off | EHX-1 | 8× / 8× / 8× / 16× / 16× / 32× / 32× / 64× |
| 48 kHz | 4k | RSD-1 | ≤ 16× / ≤ 16× / ≤ 16× / ≤ 16× / 32× / 32× / 64× / 64× |
| 48 kHz | 4k | RSD-2 | ≤ 16× / ≤ 16× / ≤ 16× / ≤ 16× / 32× / 32× / 64× / 64× |
| 48 kHz | 4k | EHX-1 | ≤ 16× / ≤ 16× / ≤ 16× / ≤ 16× / 32× / 32× / 64× / 64× |
| 44.1 kHz | off | RSD-1 | 8× / 8× / 8× / 16× / 32× / 32× / 32× / 64× |
| 44.1 kHz | off | RSD-2 | 8× / 8× / 8× / 16× / 32× / 32× / 32× / 64× |
| 44.1 kHz | off | EHX-1 | 8× / 8× / 8× / 16× / 32× / 32× / 32× / 64× |
| 44.1 kHz | 4k | RSD-1 | ≤ 16× / ≤ 16× / ≤ 16× / ≤ 16× / 32× / 32× / 64× / 64× |
| 44.1 kHz | 4k | RSD-2 | ≤ 16× / ≤ 16× / ≤ 16× / 32× / 32× / 64× / 64× / 64× |
| 44.1 kHz | 4k | EHX-1 | ≤ 16× / ≤ 16× / ≤ 16× / ≤ 16× / 32× / 32× / 64× / 64× |

### Between 0.3 and 0.35 mA at 16× (PR #151 review)
The bounds start to move the margins between 0.3 and 0.35 mA. At 0.31–0.34 mA every shape passes at both rates and in
both positions; at 0.34 mA the bounds differ from the nominal by ≤ 2.7 dB (48 kHz, 4k). The drop happens just below
0.35 mA. The review measured two counterexamples there with this study's signals and criterion, and they are
recorded here on both engines (`counterexamples`): RSD-2 fails where the nominal passes.

| 16×, 8 V: rate | post-filter | shape | 0.3 | 0.31 | 0.32 | 0.33 | 0.34 | 0.35 mA |
|---|---|---|---|---|---|---|---|---|
| 48 kHz | off | RSD-1 | +49.0 | +48.6 | +48.3 | +48.0 | +48.0 | +34.3 |
| 48 kHz | off | RSD-2 | +49.0 | +48.6 | +48.3 | +47.9 | +47.7 | +27.1 |
| 48 kHz | off | EHX-1 | +49.0 | +48.6 | +48.3 | +48.0 | +47.9 | +40.8 |
| 48 kHz | 4k | RSD-1 | +32.1 | +32.1 | +32.0 | +32.2 | +35.4 | +13.0 |
| 48 kHz | 4k | RSD-2 | +32.1 | +32.1 | +32.0 | +31.9 | +32.8 | +5.7 |
| 48 kHz | 4k | EHX-1 | +32.1 | +32.1 | +32.0 | +32.1 | +34.6 | +18.8 |
| 44.1 kHz | off | RSD-1 | +41.4 | +41.0 | +40.7 | +40.4 | +40.4 | +25.7 |
| 44.1 kHz | off | RSD-2 | +41.4 | +41.0 | +40.7 | +40.3 | +40.1 | +19.9 |
| 44.1 kHz | off | EHX-1 | +41.4 | +41.0 | +40.7 | +40.4 | +40.3 | +20.1 |
| 44.1 kHz | 4k | RSD-1 | +22.9 | +22.5 | +22.2 | +21.9 | +21.9 | +9.8 |
| 44.1 kHz | 4k | RSD-2 | +22.9 | +22.5 | +22.2 | +21.8 | +21.6 | ≤ -0.4 |
| 44.1 kHz | 4k | EHX-1 | +22.9 | +22.5 | +22.2 | +21.8 | +21.8 | +2.8 |

| engine | shape | rate | factor | post-filter | bias | tone | margin (dB) | worst product |
|---|---|---|---|---|---|---|---|---|
| cpp | RSD-1 | 44.1 kHz | 16× | 4k | 0.349 | 19693 | +4.63 | 3348 Hz (internal) |
| python | RSD-1 | 44.1 kHz | 16× | 4k | 0.349 | 19693 | +4.63 | 3348 Hz (internal) |
| cpp | RSD-2 | 44.1 kHz | 16× | 4k | 0.349 | 19693 | -0.41 | 3348 Hz (internal) |
| python | RSD-2 | 44.1 kHz | 16× | 4k | 0.349 | 19693 | -0.41 | 3348 Hz (internal) |
| cpp | RSD-1 | 44.1 kHz | 16× | 4k | 0.3499 | 19637 | +11.57 | 1332 Hz (internal) |
| python | RSD-1 | 44.1 kHz | 16× | 4k | 0.3499 | 19637 | +11.57 | 1332 Hz (internal) |
| cpp | RSD-2 | 44.1 kHz | 16× | 4k | 0.3499 | 19637 | -0.03 | 1332 Hz (internal) |
| python | RSD-2 | 44.1 kHz | 16× | 4k | 0.3499 | 19637 | -0.03 | 1332 Hz (internal) |

On the refined bias grid, 16× holds T under every shape to:

| 16×, 8 V: rate | post-filter | holds to over the refined grid (mA): RSD-1 / RSD-2 / EHX-1 | under every shape |
|---|---|---|---|
| 48 kHz | off | 0.375 / 0.35 / 0.375 | 0.35 mA |
| 48 kHz | 4k | 0.35 / 0.35 / 0.35 | 0.35 mA |
| 44.1 kHz | off | 0.35 / 0.35 / 0.35 | 0.35 mA |
| 44.1 kHz | 4k | 0.35 / 0.34 / 0.35 | 0.34 mA |

So at 44.1 kHz with the 4k filter, 16× holds under every bound to **0.34 mA** on this grid, and fails by 0.349 mA
(RSD-2, an off-grid tone).

### 2 V
Every 2 V setting run passes. **The smallest 2 V margin is +29.7 dB**: RSD-2 at 44.1 kHz, 16×, 4k, 0.5 mA. With the
filter off the bounds pass by ≥ +48.2 dB (44.1 kHz) and ≥ +55.8 dB (48 kHz). 8 V decides every region above.

| rate | factor | post-filter | shape | worst 2 V margin (dB), biases |
|---|---|---|---|---|
| 48 kHz | 8× | off | RSD-1 | +55.3 at 0.5 mA (8 biases; all pass: True) |
| 48 kHz | 16× | off | RSD-1 | +55.9 at 0.5 mA (8 biases; all pass: True) |
| 48 kHz | 16× | off | RSD-2 | +55.8 at 0.5 mA (3 biases; all pass: True) |
| 48 kHz | 16× | off | EHX-1 | +55.8 at 0.5 mA (3 biases; all pass: True) |
| 48 kHz | 16× | 4k | RSD-1 | +43.8 at 0.5 mA (6 biases; all pass: True) |
| 48 kHz | 16× | 4k | RSD-2 | +43.7 at 0.5 mA (3 biases; all pass: True) |
| 48 kHz | 16× | 4k | EHX-1 | +43.8 at 0.5 mA (3 biases; all pass: True) |
| 48 kHz | 32× | off | RSD-1 | +55.9 at 0.5 mA (8 biases; all pass: True) |
| 48 kHz | 32× | 4k | RSD-1 | +45.1 at 0.45 mA (5 biases; all pass: True) |
| 48 kHz | 64× | off | RSD-1 | +61.4 at 0.375 mA (1 biases; all pass: True) |
| 44.1 kHz | 8× | off | RSD-1 | +45.2 at 0.5 mA (8 biases; all pass: True) |
| 44.1 kHz | 16× | off | RSD-1 | +48.3 at 0.5 mA (8 biases; all pass: True) |
| 44.1 kHz | 16× | off | RSD-2 | +48.2 at 0.5 mA (3 biases; all pass: True) |
| 44.1 kHz | 16× | off | EHX-1 | +48.2 at 0.5 mA (3 biases; all pass: True) |
| 44.1 kHz | 16× | 4k | RSD-1 | +29.8 at 0.5 mA (6 biases; all pass: True) |
| 44.1 kHz | 16× | 4k | RSD-2 | +29.7 at 0.5 mA (3 biases; all pass: True) |
| 44.1 kHz | 16× | 4k | EHX-1 | +29.8 at 0.5 mA (3 biases; all pass: True) |
| 44.1 kHz | 32× | off | RSD-1 | +48.3 at 0.5 mA (8 biases; all pass: True) |
| 44.1 kHz | 32× | 4k | RSD-1 | +32.3 at 0.45 mA (5 biases; all pass: True) |
| 44.1 kHz | 64× | off | RSD-1 | +53.9 at 0.375 mA (1 biases; all pass: True) |

### How much the aliasing results move
- **At the sampled 0.1, 0.25 and 0.3 mA: nothing.** Every bound reads the nominal's margin to ≤ 1e-4 dB at every
  factor and position measured. At 0.31–0.34 mA (16×): ≤ 2.7 dB. Just below 0.35 mA RSD-2 fails where the nominal
  passes (above).
- **0.35 mA and up: the bounds move the internal folding by up to 13.5 dB**, mostly downwards. Where both are
  measured in full, the largest shifts are:
  - RSD-2 at 32×: −13.5 dB (48 kHz, 0.4 mA, off and 4k); −13.0 / −12.6 dB at 44.1 kHz, 0.375 mA.
  - RSD-2 at 16×, 0.35 mA: −7.2 dB (48 kHz, off and 4k).
  - EHX-1 at 16×, 0.35 mA: −7.0 dB at 44.1 kHz with 4k, but +6.5 / +5.9 dB at 48 kHz (off / 4k). The shapes cross
    (above), so a bound is not "worse" everywhere.
- **Where a bound fails a sampled setting the nominal passes** (all internal folding, all confirmed on the Python
  stage):

  | setting (8 V) | RSD-1 | bound |
  |---|---|---|
  | 48 kHz, 16×, off, 0.375 mA | +3.7 | RSD-2 −0.7 |
  | 44.1 kHz, 16×, 4k, 0.35 mA | +9.8 | RSD-2 −0.4 |
  | 44.1 kHz, 32×, 4k, 0.4 mA | +7.7 | RSD-2 −4.0 |
  | 48 kHz, 32×, off, 0.5 mA | +3.2 | RSD-2 −5.7, EHX-1 −0.4 |

  No bound passes a sampled setting the nominal fails.
- **The nominal's own 32× claim needs the post-filter qualifier.** PR #146's "32× would hold T to 0.45 mA, and
  0.5 mA at 48 kHz only" holds with the filter off. With the 4k filter, even RSD-1 holds only to 0.4 mA at 32×
  (0.45 mA: −7.3 dB at 48 kHz, −12.8 dB at 44.1 kHz; #146's own records).
- **The tightest passes under a bound:** RSD-2 at 44.1 kHz, 32×, off, 0.45 mA (+0.56 dB); RSD-2 at 48 kHz, 32×, 4k,
  0.4 mA (+1.97 dB); EHX-1 at 44.1 kHz, 16×, 4k, 0.35 mA (+2.78 dB). These are fit-sensitive points. #146's guard
  ratchet is 1.5 dB.

### Python confirmation of every deciding point (`parity` in `grid_bounds_inaudible.json`)
32 points: per bound, rate, factor (16×, 32×) and post-filter position, the worst tone at the top bias that holds
and at the first that fails, re-run on the Python stage (`Stage(grid_shape=bound)`). Every one gives the C++ margin
to 0.0000 dB (4 decimals) and the same worst product, with Rk equal to 1e-13. No verdict changes. The 64× points
(measured minimum +16.0 dB) and the 0.31–0.34 mA points are screen-only. The two counterexamples are on both engines
(above), and agree to 0.01 dB.

| shape | rate | factor | post-filter | bias | tone | python | C++ | diff (dB) |
|---|---|---|---|---|---|---|---|---|
| EHX-1 | 44.1 kHz | 16× | 4k | 0.35 | 19637 | +2.78 | +2.78 | +0.0000 |
| EHX-1 | 44.1 kHz | 16× | 4k | 0.375 | 19997 | -25.20 | -25.20 | +0.0000 |
| EHX-1 | 44.1 kHz | 16× | off | 0.35 | 19997 | +20.09 | +20.09 | +0.0000 |
| EHX-1 | 44.1 kHz | 16× | off | 0.375 | 19997 | -9.35 | -9.35 | +0.0000 |
| EHX-1 | 44.1 kHz | 32× | 4k | 0.4 | 19831 | +3.03 | +3.03 | +0.0000 |
| EHX-1 | 44.1 kHz | 32× | 4k | 0.45 | 19831 | -15.28 | -15.28 | +0.0000 |
| EHX-1 | 44.1 kHz | 32× | off | 0.45 | 19831 | +4.56 | +4.56 | +0.0000 |
| EHX-1 | 44.1 kHz | 32× | off | 0.5 | 19831 | -6.10 | -6.10 | +0.0000 |
| EHX-1 | 48 kHz | 16× | 4k | 0.35 | 19237 | +18.81 | +18.81 | +0.0000 |
| EHX-1 | 48 kHz | 16× | 4k | 0.375 | 19637 | -14.66 | -14.66 | +0.0000 |
| EHX-1 | 48 kHz | 16× | off | 0.375 | 19237 | +3.73 | +3.73 | +0.0000 |
| EHX-1 | 48 kHz | 16× | off | 0.4 | 19637 | -13.25 | -13.25 | +0.0000 |
| EHX-1 | 48 kHz | 32× | 4k | 0.4 | 19987 | +10.19 | +10.19 | +0.0000 |
| EHX-1 | 48 kHz | 32× | 4k | 0.45 | 19987 | -10.39 | -10.39 | +0.0000 |
| EHX-1 | 48 kHz | 32× | off | 0.45 | 19987 | +9.90 | +9.90 | +0.0000 |
| EHX-1 | 48 kHz | 32× | off | 0.5 | 19987 | -0.44 | -0.44 | +0.0000 |
| RSD-2 | 44.1 kHz | 16× | 4k | 0.3 | 19997 | +22.85 | +22.85 | +0.0000 |
| RSD-2 | 44.1 kHz | 16× | 4k | 0.35 | 19637 | -0.39 | -0.39 | +0.0000 |
| RSD-2 | 44.1 kHz | 16× | off | 0.35 | 19997 | +19.92 | +19.92 | +0.0000 |
| RSD-2 | 44.1 kHz | 16× | off | 0.375 | 19997 | -11.31 | -11.31 | +0.0000 |
| RSD-2 | 44.1 kHz | 32× | 4k | 0.375 | 19831 | +14.90 | +14.90 | +0.0000 |
| RSD-2 | 44.1 kHz | 32× | 4k | 0.4 | 19831 | -4.01 | -4.01 | +0.0000 |
| RSD-2 | 44.1 kHz | 32× | off | 0.45 | 19831 | +0.56 | +0.56 | +0.0000 |
| RSD-2 | 44.1 kHz | 32× | off | 0.5 | 19831 | -9.17 | -9.17 | +0.0000 |
| RSD-2 | 48 kHz | 16× | 4k | 0.35 | 19637 | +5.73 | +5.73 | +0.0000 |
| RSD-2 | 48 kHz | 16× | 4k | 0.375 | 19637 | -22.12 | -22.12 | +0.0000 |
| RSD-2 | 48 kHz | 16× | off | 0.35 | 19637 | +27.11 | +27.11 | +0.0000 |
| RSD-2 | 48 kHz | 16× | off | 0.375 | 19637 | -0.73 | -0.73 | +0.0000 |
| RSD-2 | 48 kHz | 32× | 4k | 0.4 | 19987 | +1.97 | +1.97 | +0.0000 |
| RSD-2 | 48 kHz | 32× | 4k | 0.45 | 19987 | -14.26 | -14.26 | +0.0000 |
| RSD-2 | 48 kHz | 32× | off | 0.45 | 19987 | +6.03 | +6.03 | +0.0000 |
| RSD-2 | 48 kHz | 32× | off | 0.5 | 19987 | -5.68 | -5.68 | +0.0000 |

### Burst, blocking and recovery at 8 V, 48 and 44.1 kHz (PR #151 review; DK standard / hq against each shape's own 8 V ngspice reference)
#128's burst is 4 V (below); the issue asks for these checks at 8 V, and the stimulus matters (the review:
RSD-2 at 0.35 mA, 44.1 kHz, shifts by −0.68 V at 4 V and −1.44 V at 8 V; those are the pre-#167 straddle values, the
29.0 ms shift is −0.049 V and −0.225 V). So each shape has an 8 V burst reference
at T 0.1–0.5 mA: `python spice6as6/run_refs.py --burst8 <model>/T:<bias>` → `reference_<model>_T_<bias>mA_burst8V.json`
(`run_refs.run_burst`). These are the same netlist, Rk, ngspice 41 and `SOLVER` as the main references, with only the
burst amplitude changed (1 kHz, 10–30 ms, 120 ms), plus the op point, which matches the main reference to 1e-9. The DK
side is `validate.burst(amp=8)` and `validate.burst_compare` / `burst_ok`, unchanged (`dk/validate.CRIT`: shift 0.5 %,
trajectory 0.5 %, tail τ 1 %), with the op point against the reference: `python -m dk6as6.grid_bounds_burst --burst8`
→ `results_grid_bounds_T_burst8V.json`. **Every case passes every criterion at both rates, standard and hq**:
shift ≤ 0.0055 % (#167; ≤ 0.079 % as the straddle shift), trajectory ≤ 0.0087 %, tail τ ≤ 0.44 % of the reference's (largest over every case; 0.45 % before #124's fit window; before #171's exact cycle mean the 44.1 kHz shift, straddle shift and trajectory read up to 0.065 %, 0.14 % and 0.11 %). EHX-1's 0.35 mA 8 V reference took 3 h 54 min (a
first attempt hit `run_refs.NGSPICE_TIMEOUT_S`, 4 h, and was re-run with `NGSPICE_TIMEOUT_S=36000`; the other 14 took
15–17 min, all 15 started together).

**48 kHz, 8 V burst**

| T, bias | shape | rest | shift at 29 ms | at 30 / 35 / 50 / 118.5 ms | tail τ | residual at 35 / 118.5 ms, mV | vs ngspice (std / hq) |
|---|---|---|---|---|---|---|---|
| 0.1 mA | RSD-1 | -8.0168 | -0.140 | -8.697 / -8.016 / -8.016 / -8.016 | 116.1 ms | 1.03 / 0.50 | passed / passed |
| 0.1 mA | RSD-2 | -8.0168 | -0.140 | -8.697 / -8.016 / -8.016 / -8.016 | 116.1 ms | 1.03 / 0.50 | passed / passed |
| 0.1 mA | EHX-1 | -8.0168 | -0.140 | -8.697 / -8.016 / -8.016 / -8.016 | 116.1 ms | 1.03 / 0.50 | passed / passed |
| 0.25 mA | RSD-1 | -5.3748 | -0.184 | -6.503 / -5.372 / -5.372 / -5.373 | 115.4 ms | 2.75 / 1.34 | passed / passed |
| 0.25 mA | RSD-2 | -5.3748 | -0.184 | -6.503 / -5.372 / -5.372 / -5.373 | 115.4 ms | 2.75 / 1.34 | passed / passed |
| 0.25 mA | EHX-1 | -5.3748 | -0.184 | -6.503 / -5.372 / -5.372 / -5.373 | 115.4 ms | 2.75 / 1.34 | passed / passed |
| 0.35 mA | RSD-1 | -3.9416 | -0.232 | -5.390 / -3.947 / -3.947 / -3.944 | 107.3 ms | -5.81 / -2.67 | passed / passed |
| 0.35 mA | RSD-2 | -3.9416 | -0.225 | -5.384 / -3.942 / -3.942 / -3.942 | 69.6 ms | -0.25 / -0.07 | passed / passed |
| 0.35 mA | EHX-1 | -3.9416 | -0.230 | -5.389 / -3.946 / -3.945 / -3.944 | 106.6 ms | -4.41 / -2.02 | passed / passed |
| 0.45 mA | RSD-1 | -2.6527 | -1.316 | -5.318 / -3.452 / -3.346 / -3.017 | 106.3 ms | -799.17 / -364.37 | passed / passed |
| 0.45 mA | RSD-2 | -2.6527 | -1.291 | -5.297 / -3.433 / -3.330 / -3.009 | 106.3 ms | -780.67 / -356.01 | passed / passed |
| 0.45 mA | EHX-1 | -2.6527 | -1.318 | -5.320 / -3.454 / -3.348 / -3.018 | 106.3 ms | -801.09 / -365.24 | passed / passed |
| 0.5 mA | RSD-1 | -2.0543 | -2.036 | -5.500 / -3.413 / -3.230 / -2.666 | 104.6 ms | -1358.66 / -611.56 | passed / passed |
| 0.5 mA | RSD-2 | -2.0543 | -2.011 | -5.479 / -3.394 / -3.214 / -2.658 | 104.6 ms | -1340.15 / -603.32 | passed / passed |
| 0.5 mA | EHX-1 | -2.0543 | -2.039 | -5.504 / -3.416 / -3.233 / -2.667 | 104.6 ms | -1361.90 / -613.00 | passed / passed |

**44.1 kHz, 8 V burst**

| T, bias | shape | rest | shift at 29 ms | at 30 / 35 / 50 / 118.5 ms | tail τ | residual at 35 / 118.5 ms, mV | vs ngspice (std / hq) |
|---|---|---|---|---|---|---|---|
| 0.1 mA | RSD-1 | -8.0168 | -0.140 | -8.697 / -8.016 / -8.016 / -8.016 | 116.1 ms | 1.03 / 0.50 | passed / passed |
| 0.1 mA | RSD-2 | -8.0168 | -0.140 | -8.697 / -8.016 / -8.016 / -8.016 | 116.1 ms | 1.03 / 0.50 | passed / passed |
| 0.1 mA | EHX-1 | -8.0168 | -0.140 | -8.697 / -8.016 / -8.016 / -8.016 | 116.1 ms | 1.03 / 0.50 | passed / passed |
| 0.25 mA | RSD-1 | -5.3748 | -0.184 | -6.503 / -5.372 / -5.372 / -5.373 | 115.4 ms | 2.75 / 1.34 | passed / passed |
| 0.25 mA | RSD-2 | -5.3748 | -0.184 | -6.503 / -5.372 / -5.372 / -5.373 | 115.4 ms | 2.75 / 1.34 | passed / passed |
| 0.25 mA | EHX-1 | -5.3748 | -0.184 | -6.503 / -5.372 / -5.372 / -5.373 | 115.4 ms | 2.75 / 1.34 | passed / passed |
| 0.35 mA | RSD-1 | -3.9416 | -0.232 | -5.390 / -3.947 / -3.947 / -3.944 | 107.3 ms | -5.81 / -2.67 | passed / passed |
| 0.35 mA | RSD-2 | -3.9416 | -0.225 | -5.384 / -3.942 / -3.942 / -3.942 | 69.6 ms | -0.25 / -0.07 | passed / passed |
| 0.35 mA | EHX-1 | -3.9416 | -0.230 | -5.389 / -3.946 / -3.945 / -3.944 | 106.6 ms | -4.41 / -2.02 | passed / passed |
| 0.45 mA | RSD-1 | -2.6527 | -1.316 | -5.318 / -3.452 / -3.346 / -3.017 | 106.3 ms | -799.17 / -364.38 | passed / passed |
| 0.45 mA | RSD-2 | -2.6527 | -1.291 | -5.297 / -3.433 / -3.330 / -3.009 | 106.3 ms | -780.68 / -356.01 | passed / passed |
| 0.45 mA | EHX-1 | -2.6527 | -1.318 | -5.320 / -3.454 / -3.348 / -3.018 | 106.3 ms | -801.09 / -365.24 | passed / passed |
| 0.5 mA | RSD-1 | -2.0543 | -2.036 | -5.500 / -3.413 / -3.230 / -2.666 | 104.6 ms | -1358.66 / -611.56 | passed / passed |
| 0.5 mA | RSD-2 | -2.0543 | -2.011 | -5.479 / -3.394 / -3.214 / -2.658 | 104.6 ms | -1340.15 / -603.32 | passed / passed |
| 0.5 mA | EHX-1 | -2.0543 | -2.039 | -5.503 / -3.416 / -3.233 / -2.667 | 104.6 ms | -1361.90 / -613.00 | passed / passed |

**What moves at 8 V.**
- **0.1–0.25 mA:** no blocking (Vgk 1.0–2.8 mV *above* rest at 35 ms, the coupling-cap tail), identical across shapes.
- **0.35 mA:** the onset. The nominal blocks by 5.8 mV at 35 ms (2.7 mV at 118.5 ms; tail τ 107 ms), EHX-1 by
  4.4 mV, but RSD-2 barely blocks (0.25 mV). Its tail is near zero, so its fitted τ (70 ms) describes a residual about a twentieth the
  size; ngspice agrees with it to 0.44 %. It is the only 6AS6 reference whose tail reaches 1/e of its 31 ms value
  inside the trace (at 100.5 ms), so #124's fit window (the first e-fold) ends there: 69.6 ms, against 68.4 ms
  over 31–118 ms.
- **0.45–0.5 mA: real blocking**, 0.78–1.36 V at 35 ms. The bounds move the peak shift by ≤ 21 mV (≤ 0.8 %), the
  residual by ≤ 19 mV (≤ 2.4 %) and the tail τ by < 0.1 ms, against the nominal (RSD-2 blocks least,
  as at 4 V).
- **44.1 vs 48 kHz:** the same to the digits shown in every column but three cells (0.01 mV in two residuals, 1 mV at
  30 ms in one); before #171's exact cycle mean they differed by up to 1 mV and 0.1 ms.

### Burst (4 V, #128's), blocking, recovery and THD over 0.1–0.5 mA, 48 and 44.1 kHz (DK standard 8×, against each shape's own ngspice reference)
New same-model ngspice references for each bound at T 0.1 / 0.25 / 0.35 mA (`run_refs.BOUND_BIASES["T"]` is now
the nominal's `GRID_BIASES["T"]`, 0.1–0.6 mA). They were made with the same ngspice 41 and `spice/run_refs.SOLVER`
as #131a's; re-running #131a's RSD-2 T 0.45 mA reference with this toolchain reproduced the committed JSON in every
number. 48 kHz: `python -m dk6as6.validate --bounds` → `results_grid_{rsd2,ehx1}_T.json` (the committed 0.45–0.6 mA
entries reproduce exactly). 44.1 kHz: `python -m dk6as6.grid_bounds_burst` → `results_grid_bounds_T_44100.json`
(`validate.run`, unchanged, at 44.1 kHz, the same references, signals and `dk/validate.CRIT`).
**Every case passes every criterion** at both rates, standard and hq (experimental settings, recorded, not counted as
supported passes). The THD table includes the 8 V sine (1 kHz, 0.5 s). EHX-1's T 0.35 mA reference took 3 h 52 min
for its burst (the others 10–30 min; inside `run_refs.NGSPICE_TIMEOUT_S`, 4 h).

**48 kHz** (`python -m dk6as6.grid_bounds tables`, burst part):

| T, bias | shape | rest | shift at 29 ms | at 30 / 35 / 50 / 118.5 ms | tail τ | vs ngspice (std / hq) |
|---|---|---|---|---|---|---|
| 0.1 mA | RSD-1 | -8.0168 | -0.032 | -8.328 / -8.016 / -8.017 / -8.017 | 112.9 ms | passed / passed |
| 0.1 mA | RSD-2 | -8.0168 | -0.032 | -8.328 / -8.016 / -8.017 / -8.017 | 112.9 ms | passed / passed |
| 0.1 mA | EHX-1 | -8.0168 | -0.032 | -8.328 / -8.016 / -8.017 / -8.017 | 112.9 ms | passed / passed |
| 0.25 mA | RSD-1 | -5.3748 | -0.042 | -5.904 / -5.374 / -5.374 / -5.374 | 113.9 ms | passed / passed |
| 0.25 mA | RSD-2 | -5.3748 | -0.042 | -5.904 / -5.374 / -5.374 / -5.374 | 113.9 ms | passed / passed |
| 0.25 mA | EHX-1 | -5.3748 | -0.042 | -5.904 / -5.374 / -5.374 / -5.374 | 113.9 ms | passed / passed |
| 0.35 mA | RSD-1 | -3.9416 | -0.049 | -4.624 / -3.940 / -3.941 / -3.941 | 111.9 ms | passed / passed |
| 0.35 mA | RSD-2 | -3.9416 | -0.049 | -4.624 / -3.940 / -3.941 / -3.941 | 111.9 ms | passed / passed |
| 0.35 mA | EHX-1 | -3.9416 | -0.049 | -4.624 / -3.940 / -3.941 / -3.941 | 111.9 ms | passed / passed |
| 0.45 mA | RSD-1 | -2.6527 | -0.074 | -3.507 / -2.662 / -2.661 / -2.657 | 107.1 ms | passed / passed |
| 0.45 mA | RSD-2 | -2.6527 | -0.066 | -3.500 / -2.655 / -2.655 / -2.654 | 106.3 ms | passed / passed |
| 0.45 mA | EHX-1 | -2.6527 | -0.072 | -3.505 / -2.660 / -2.659 / -2.656 | 107.0 ms | passed / passed |
| 0.5 mA | RSD-1 | -2.0543 | -0.382 | -3.238 / -2.292 / -2.260 / -2.162 | 105.8 ms | passed / passed |
| 0.5 mA | RSD-2 | -2.0543 | -0.356 | -3.217 / -2.272 / -2.243 / -2.153 | 105.9 ms | passed / passed |
| 0.5 mA | EHX-1 | -2.0543 | -0.379 | -3.236 / -2.290 / -2.259 / -2.161 | 105.8 ms | passed / passed |
| 0.6 mA | RSD-1 | -0.9488 | -1.379 | -3.137 / -1.969 / -1.830 / -1.401 | 102.5 ms | passed / passed |
| 0.6 mA | RSD-2 | -0.9488 | -1.351 | -3.114 / -1.948 / -1.811 / -1.391 | 102.6 ms | passed / passed |
| 0.6 mA | EHX-1 | -0.9488 | -1.380 | -3.138 / -1.970 / -1.831 / -1.401 | 102.5 ms | passed / passed |

| T, bias | residual blocking (Vgk - rest), mV, at 35 ms: RSD-1 / RSD-2 / EHX-1 | at 118.5 ms |
|---|---|---|
| 0.1 mA | 0.35 / 0.35 / 0.35 | 0.17 / 0.17 / 0.17 |
| 0.25 mA | 0.81 / 0.81 / 0.81 | 0.39 / 0.39 / 0.39 |
| 0.35 mA | 1.24 / 1.24 / 1.24 | 0.59 / 0.59 / 0.59 |
| 0.45 mA | -8.98 / -2.75 / -7.32 | -4.12 / -1.25 / -3.35 |
| 0.5 mA | -237.63 / -218.03 / -235.87 | -107.97 / -99.08 / -107.17 |
| 0.6 mA | -1020.34 / -998.81 / -1021.27 | -451.89 / -442.49 / -452.36 |

| T, bias | shape | 0.05 V | 0.5 V | 2 V | 8 V |
|---|---|---|---|---|---|
| 0.1 mA | RSD-1 | 0.01206 % (H2 -78.4, H3 -135.4, H4 -153.9) | 0.1207 % (H2 -58.4, H3 -96.8, H4 -133.1) | 0.4887 % (H2 -46.2, H3 -72.6, H4 -97.3) | 2.463 % (H2 -32.4, H3 -45.8, H4 -57.8) |
| 0.1 mA | RSD-2 | 0.01206 % (H2 -78.4, H3 -135.4, H4 -153.9) | 0.1207 % (H2 -58.4, H3 -96.8, H4 -133.1) | 0.4887 % (H2 -46.2, H3 -72.6, H4 -97.3) | 2.463 % (H2 -32.4, H3 -45.8, H4 -57.8) |
| 0.1 mA | EHX-1 | 0.01206 % (H2 -78.4, H3 -135.4, H4 -153.9) | 0.1207 % (H2 -58.4, H3 -96.8, H4 -133.1) | 0.4887 % (H2 -46.2, H3 -72.6, H4 -97.3) | 2.463 % (H2 -32.4, H3 -45.8, H4 -57.8) |
| 0.25 mA | RSD-1 | 0.02027 % (H2 -73.9, H3 -133.1, H4 -153.1) | 0.2028 % (H2 -53.9, H3 -94.3, H4 -128.9) | 0.8211 % (H2 -41.7, H3 -70.0, H4 -93.0) | 4.162 % (H2 -27.8, H3 -42.5, H4 -52.9) |
| 0.25 mA | RSD-2 | 0.02027 % (H2 -73.9, H3 -133.1, H4 -153.1) | 0.2028 % (H2 -53.9, H3 -94.3, H4 -128.9) | 0.8211 % (H2 -41.7, H3 -70.0, H4 -93.0) | 4.162 % (H2 -27.8, H3 -42.5, H4 -52.9) |
| 0.25 mA | EHX-1 | 0.02027 % (H2 -73.9, H3 -133.1, H4 -153.1) | 0.2028 % (H2 -53.9, H3 -94.3, H4 -128.9) | 0.8211 % (H2 -41.7, H3 -70.0, H4 -93.0) | 4.162 % (H2 -27.8, H3 -42.5, H4 -52.9) |
| 0.35 mA | RSD-1 | 0.02964 % (H2 -70.6, H3 -134.6, H4 -152.5) | 0.2966 % (H2 -50.6, H3 -96.2, H4 -125.3) | 1.201 % (H2 -38.4, H3 -71.9, H4 -89.2) | 5.991 % (H2 -24.6, H3 -40.8, H4 -55.2) |
| 0.35 mA | RSD-2 | 0.02964 % (H2 -70.6, H3 -134.6, H4 -152.5) | 0.2966 % (H2 -50.6, H3 -96.2, H4 -125.3) | 1.201 % (H2 -38.4, H3 -71.9, H4 -89.2) | 6.038 % (H2 -24.5, H3 -42.0, H4 -52.0) |
| 0.35 mA | EHX-1 | 0.02964 % (H2 -70.6, H3 -134.6, H4 -152.5) | 0.2966 % (H2 -50.6, H3 -96.2, H4 -125.3) | 1.201 % (H2 -38.4, H3 -71.9, H4 -89.2) | 6.001 % (H2 -24.5, H3 -41.1, H4 -54.4) |
| 0.45 mA | RSD-1 | 0.04691 % (H2 -66.6, H3 -138.6, H4 -151.6) | 0.4697 % (H2 -46.6, H3 -96.4, H4 -116.4) | 1.916 % (H2 -34.4, H3 -71.5, H4 -80.0) | 10.03 % (H2 -22.6, H3 -24.5, H4 -33.5) |
| 0.45 mA | RSD-2 | 0.04691 % (H2 -66.6, H3 -138.6, H4 -151.6) | 0.4697 % (H2 -46.6, H3 -96.4, H4 -116.4) | 1.916 % (H2 -34.4, H3 -71.5, H4 -80.0) | 9.992 % (H2 -22.6, H3 -24.6, H4 -33.4) |
| 0.45 mA | EHX-1 | 0.04691 % (H2 -66.6, H3 -138.6, H4 -151.6) | 0.4697 % (H2 -46.6, H3 -96.4, H4 -116.4) | 1.916 % (H2 -34.4, H3 -71.5, H4 -80.0) | 10.05 % (H2 -22.6, H3 -24.4, H4 -33.4) |
| 0.5 mA | RSD-1 | 0.06179 % (H2 -64.2, H3 -124.5, H4 -150.8) | 0.6192 % (H2 -44.2, H3 -83.9, H4 -109.3) | 2.554 % (H2 -31.9, H3 -59.3, H4 -74.0) | 13.25 % (H2 -20.4, H3 -21.6, H4 -30.9) |
| 0.5 mA | RSD-2 | 0.06179 % (H2 -64.2, H3 -124.5, H4 -150.8) | 0.6192 % (H2 -44.2, H3 -83.9, H4 -109.3) | 2.558 % (H2 -31.8, H3 -59.1, H4 -72.9) | 13.2 % (H2 -20.4, H3 -21.6, H4 -30.7) |
| 0.5 mA | EHX-1 | 0.06179 % (H2 -64.2, H3 -124.5, H4 -150.8) | 0.6192 % (H2 -44.2, H3 -83.9, H4 -109.3) | 2.556 % (H2 -31.9, H3 -59.2, H4 -73.5) | 13.28 % (H2 -20.4, H3 -21.5, H4 -30.7) |
| 0.6 mA | RSD-1 | 0.1202 % (H2 -58.4, H3 -113.3, H4 -140.0) | 1.098 % (H2 -39.2, H3 -67.9, H4 -68.0) | 4.086 % (H2 -47.6, H3 -29.8, H4 -33.2) | 19.36 % (H2 -16.8, H3 -18.7, H4 -26.2) |
| 0.6 mA | RSD-2 | 0.122 % (H2 -58.3, H3 -108.5, H4 -149.2) | 1.206 % (H2 -38.4, H3 -72.0, H4 -83.6) | 4.078 % (H2 -57.1, H3 -30.1, H4 -33.0) | 19.33 % (H2 -16.8, H3 -18.7, H4 -26.1) |
| 0.6 mA | EHX-1 | 0.1212 % (H2 -58.3, H3 -110.6, H4 -145.6) | 1.142 % (H2 -38.8, H3 -76.8, H4 -71.3) | 4.139 % (H2 -48.3, H3 -29.8, H4 -33.0) | 19.39 % (H2 -16.8, H3 -18.7, H4 -26.1) |

**44.1 kHz** (`python -m dk6as6.grid_bounds_burst --tables`): the same as 48 kHz to the digits shown, except the
RSD-2 tail τ at 0.45 mA (106.4 against 106.3 ms). (Before #171 the 30 ms trajectory point also differed, by 1 mV: the
44.1 kHz cycle-mean leak, "Exact one-period cycle mean (#171)" in `dk/RESULTS.md`. Before #167 the shift column, then
the 30.0 ms straddle, also differed, by ≤ 0.63 mV; the 29.0 ms shift agrees to 0.07 mV.) Rest,
residual blocking and THD agree to the digits shown, apart from a few harmonics below −150 dBc (0.1 dB):

| T, bias | shape | rest | shift at 29 ms | at 30 / 35 / 50 / 118.5 ms | tail τ | vs ngspice (std / hq) |
|---|---|---|---|---|---|---|
| 0.1 mA | RSD-1 | -8.0168 | -0.032 | -8.328 / -8.016 / -8.017 / -8.017 | 112.9 ms | passed / passed |
| 0.1 mA | RSD-2 | -8.0168 | -0.032 | -8.328 / -8.016 / -8.017 / -8.017 | 112.9 ms | passed / passed |
| 0.1 mA | EHX-1 | -8.0168 | -0.032 | -8.328 / -8.016 / -8.017 / -8.017 | 112.9 ms | passed / passed |
| 0.25 mA | RSD-1 | -5.3748 | -0.042 | -5.904 / -5.374 / -5.374 / -5.374 | 113.9 ms | passed / passed |
| 0.25 mA | RSD-2 | -5.3748 | -0.042 | -5.904 / -5.374 / -5.374 / -5.374 | 113.9 ms | passed / passed |
| 0.25 mA | EHX-1 | -5.3748 | -0.042 | -5.904 / -5.374 / -5.374 / -5.374 | 113.9 ms | passed / passed |
| 0.35 mA | RSD-1 | -3.9416 | -0.049 | -4.624 / -3.940 / -3.941 / -3.941 | 111.9 ms | passed / passed |
| 0.35 mA | RSD-2 | -3.9416 | -0.049 | -4.624 / -3.940 / -3.941 / -3.941 | 111.9 ms | passed / passed |
| 0.35 mA | EHX-1 | -3.9416 | -0.049 | -4.624 / -3.940 / -3.941 / -3.941 | 111.9 ms | passed / passed |
| 0.45 mA | RSD-1 | -2.6527 | -0.074 | -3.507 / -2.662 / -2.661 / -2.657 | 107.1 ms | passed / passed |
| 0.45 mA | RSD-2 | -2.6527 | -0.066 | -3.500 / -2.655 / -2.655 / -2.654 | 106.4 ms | passed / passed |
| 0.45 mA | EHX-1 | -2.6527 | -0.072 | -3.505 / -2.660 / -2.659 / -2.656 | 107.0 ms | passed / passed |
| 0.5 mA | RSD-1 | -2.0543 | -0.382 | -3.238 / -2.292 / -2.260 / -2.162 | 105.8 ms | passed / passed |
| 0.5 mA | RSD-2 | -2.0543 | -0.356 | -3.217 / -2.272 / -2.243 / -2.153 | 105.9 ms | passed / passed |
| 0.5 mA | EHX-1 | -2.0543 | -0.379 | -3.236 / -2.290 / -2.259 / -2.161 | 105.8 ms | passed / passed |

**What moves (4 V burst, THD).**
- **0.1–0.35 mA: the 4 V burst does not block.** After the burst Vgk sits 0.35–1.24 mV *above* rest at 35 ms: the
  coupling-cap tail, not grid blocking. The bounds read the nominal to the digits shown in every burst column.
- **THD at 0.1–0.35 mA** is the nominal's to 4 significant figures, except 8 V at 0.35 mA: 5.991 % (RSD-1) against
  6.038 % (RSD-2) and 6.001 % (EHX-1), with H4 −55.2 against −52.0 / −54.4 dBc. That is where the 8 V tone starts to
  reach the grid onset.
- **0.45–0.5 mA** move as #131a reported: the peak shift and the tail τ by ≤ 2 %, the residual blocking by up to
  19.6 mV (0.5 mA, RSD-2, 8.25 %), and 8 V THD by ≤ 0.05 points.

### What this means for the #146 decision (estimated, unvalidated)
- **Which T region holds under all bounds** (sampled biases and tones; every cell measured; 8 V decides, every 2 V
  setting passes, minimum +29.7 dB):

  | factor | filter off, 48 / 44.1 kHz | 4k filter, 48 / 44.1 kHz |
  |---|---|---|
  | 8× | 0.3 / 0.3 mA | not run |
  | 16× | 0.35 / 0.35 mA | 0.35 / **0.34** mA (0.3 on the main grid) |
  | 32× | 0.45 / 0.45 mA | **0.4 / 0.375** mA |
  | 64× | **0.5 / 0.5 mA** | **0.5 / 0.5 mA** |

- **Only 64× holds the whole supported 0.1–0.5 mA under every bound**, at both rates and both post-filter positions,
  on every sampled bias and tone (all 96 settings measured; minimum +16.0 dB, RSD-2 at 44.1 kHz, 4k, 0.5 mA). That
  includes the 0.35–0.5 mA region Michael wants to keep. #146 measured the same for the nominal.
- **#146's proposed cap (16×, T to 0.35 mA) does not hold under every bound**: with the 4k post-filter at 44.1 kHz,
  RSD-2 fails T 0.35 mA by 0.4 dB, and 0.349 mA by 0.4 dB with an off-grid tone. On the sampled grid, 16× holds every
  bound to 0.34 mA in every position at both rates, and to 0.35 mA with the filter off.
- **32× (#146's hq) holds 0.45 mA only with the filter off.** With the 4k filter it holds 0.4 mA (48 kHz) and
  0.375 mA (44.1 kHz) under all bounds. With the filter off, 0.5 mA fails at 32× under every bound and rate, except
  the nominal at 48 kHz (+3.2 dB).
- **Fit sensitivity.** At the sampled 0.1–0.3 mA the borrowed law does not matter (aliasing ≤ 1e-4 dB; the 4 V and
  8 V bursts at 0.1 / 0.25 mA and THD at 0.1 / 0.25 mA identical). From about 0.34 mA up, aliasing margins move by up to 13.5 dB between published fits, and
  the 8 V blocking by up to 19 mV (2.4 %), with its onset at 0.35 mA fit-dependent. So any cap or factor chosen near
  a boundary there rests on which 12AX7 the law borrows. The fits are not a 6AS6 measurement and need not span one
  (#131a's caveats above). The real-tube measurement stays the deferred follow-up on #131.
- **Not covered:** the 7k post-filter position (#146: 4k is the worst for every T key); P1 / P2 (no bound references;
  P1 draws no grid current); inputs above 20 kHz (#147); 8× with the 4k filter; tones and biases between the sampled
  ones. Nothing here changes the shipped constants, the stage, the C++ core, CI's guard or `stage.SUPPORTED_MA`.
  **Every grid-current number here stays labelled "estimated, unvalidated."**

## Feasibility of a fuller Holters stateful ADAA (#153)

**Not viable for eco through T 0.5 mA at 8 V with the published formulations examined.**
The parallel split preserves the coupled solve. The reduction to three coordinates
preserves the integral, and tabulation of that integral only changes its cost.
Output-only ADAA leaves the state's aliasing largely untreated. The four-node 8×
kernels from #136 passed the three focused probes at T 0.30 mA at both rates but
failed probes across the sampled 0.35–0.5 mA range. The 0.30 mA result applies to
the tested tones. The assessment uses the existing circuit and nominal RSD-1 grid
law, which is estimated and unvalidated against a real 6AS6.

### What the two papers allow

- Holters's DAFx-19 paper (Birmingham, UK, 2–6 September 2019), §3, assumes a scalar
  argument for the nonlinear terms. The diode examples treat the **solution** of the
  delay-free loop as the function to antialias. Equations (9)–(12) average the linear
  terms too, and recalculate the system at two-thirds of its running rate to compensate
  the extra half-sample of feedback delay. [Conference paper](https://www.dafx.de/paper-archive/2019/DAFx2019_paper_4.pdf)
- The extended article, *Applied Sciences* 2020, 10(1), 20 (published 18 December 2019),
  §§2–4, permits parallel functions of different linear projections of state and input.
  Its efficiency argument requires independently evaluable functions of scalar or
  low-dimensional arguments. For a vector argument the integral in (2) is along the
  segment between consecutive input vectors. Section 2 describes tabulating either
  the endpoint pairs or the antiderivative along each line. Equations (12)–(13)
  explicitly allow reusing the same solved function for state and output.
  [Journal article](https://doi.org/10.3390/app10010020),
  [author's university PDF](https://www.hsu-hh.de/ant/wp-content/uploads/sites/699/2020/10/applsci-10-00020-v2.pdf)
- #136 already used that shared-function case. With the DC offsets implicit, it
  integrated the **joint** current solution `i(p)` along the segment in
  `p = p_dc + Gx + Hu`, using the result in both `C i` and `F i`. It applied the
  same kernel to the linear contributions and retimed the DK coefficients. It used
  the box of Holters (2), (16)–(19) and the triangle of Parker et al., §3.
  [#136 implementation and results at 1499f67](https://github.com/pmsorhaindo/ModellingAudioProcessors/blob/1499f6755dd1a97f880d116017c48acd23993a53/prototypes/fullstage/dk6as6/RESULTS.md#state-space-antiderivative-antialiasing-136),
  [Parker, Zavalishin and Le Bivic, DAFx-16](https://www.dafx.de/paper-archive/2016/dafxpapers/20-DAFx-16_paper_41-PN.pdf)

### What can be split in this circuit

The DK loop is `v = p - K i`, `i = (Ip, Ig2, Ig1)`, with the three currents
evaluated at the **same solved** port voltages. In [pentode.py](pentode.py), the
grid law is scalar in the solved `Vg1k`, but `Vg1k` also depends on `Ip` and
`Ig2` through the grid row of `K`. The valve law makes the coupling mutual.
`Ip = (Ik - Ig1) f` and `Ig2 = (Ik - Ig1)(1 - f)`, with a voltage-dependent
plate share `f`. Subtracting a scalar grid term from an independently solved
plate/screen map would therefore change both the voltage solve and the current
partition. Feeding back the solved `Vg1k` as a scalar Holters argument would
violate (8)–(9), which use linear combinations of previous state and present input.

Counting three output currents as three parallel functions still gives each
function the same implicit solve. Integrating each current separately and summing
its fixed matrix weights gives exactly the same result as integrating the whole
vector before applying `C` or `F`. With the same kernel, rates and quadrature,
that rearrangement cannot improve the #136 alias margins or remove any Newton
solve. Integrating only the output as in journal (15) leaves aliases already
generated in the state update. The grid-only experiment is tracked in
[#154](https://github.com/pmsorhaindo/ModellingAudioProcessors/issues/154).

There is an exact coordinate reduction. The fourth voltage coordinate is
redundant in [circuit.py](circuit.py). `Vg3k` is zero in P1, equals `Vg2k` in T,
and equals `Vg2k - EC2` in experimental P2. These wiring constraints carry over
to `p`. With the ideal supplies held fixed, the three remaining controlling
voltage incidence rows lie in the span of the capacitor incidence rows. In P1
the g3 capacitor to the stiff screen supplies the cathode direction. In T the
g3 capacitor supplies the screen-to-cathode direction. In P2 it supplies the
cathode-to-ground direction. The other two directions come from g1-to-cathode
and plate-to-cathode. The inverse conductance on the free nodes is positive
definite, so these three independent rows give rank three for the DK map from
capacitor histories into the controlling voltages. Applying the rank factoring
of Holters and Zölzer, §II, to this affine input reduces the vector from four
coordinates to three. If the circuit equation is written in the paper's
`q = q0 + Qp + Fq z` form using `q = (v, i)` and `z = i`, the current
block of `Fq` is the identity. Hence eliminating directions along `Fq` cannot
remove any direction of the independent `p` coordinates, whose current block
is zero. [Holters and Zölzer, EUSIPCO 2016, §II](https://www.eurasip.org/Proceedings/Eusipco/Eusipco2016/papers/1570255150.pdf)

A numerical check on the stock 8× circuit at 8 V, T 0.5 mA, 19,037 Hz
confirms that all three reduced coordinates matter in the conducting region.
For the device Jacobian `J = di/dv` and the basis `Q` that duplicates the
screen coordinate onto g3 in T, the implicit derivative is
`di/dp_reduced = (I + JK)^-1 JQ`. At peak grid voltage in the final 10 ms
of a 60 ms render its smallest singular value was 1.70 / 1.73 µA/V
(44.1 / 48 kHz). This full rank precludes factoring the joint current map through a
single lower-dimensional argument in these neighborhoods. The solved grid current's
screen-coordinate sensitivity was −0.312 / −0.319 µA/V, with the other reduced
coordinates held fixed. The gradient near `Vg1k = -0.2 V` and the one at peak grid
voltage are nearly parallel. The angle between them is 4.9 × 10⁻⁵ rad at 44.1 kHz
and 1.1 × 10⁻⁵ rad at 48 kHz. This two-point comparison measures local alignment.
The accuracy of approximating the solved grid current by a single fixed projection
over the trajectory remains untested. Both traces had zero solver misses and zero
samples outside the valve law.

The affine reduction commutes with straight-line interpolation. It leaves the
integral and hence the exact filter output unchanged. The proposed tabulations
would still need six endpoint coordinates or five coordinates for a
line-parameterized antiderivative, per matrix set. At T 0.5 mA, the recorded
ADAA2 + 8× result is close to oversampling alone at 16×, which also misses the
strict gate by about 29 dB at each rate. Even a zero-cost exact lookup would
retain the converged aliasing of the same integral, including the 29.40 dB
shortfall on the decisive 48 kHz probe. A CPU gain at that alias level would
still leave the configuration outside the gate. Parker et al.,
§2.1, point to higher-order **input reconstruction** to suppress interpolation
images, but derive the method using linear segments. Their §6 integrator
fusion addresses a different feedback structure. The Lagrange method cited by
Holters uses scalar input values as interpolation nodes (Bilbao et al., WASPAA
2017, §§3–4). The papers supply no corresponding multivariate reconstruction
and feedback update for this coupled DK stage. There is no additional aliasing
prototype or C++ port from #153. [Parker et al., DAFx-16](https://www.dafx.de/paper-archive/2016/dafxpapers/20-DAFx-16_paper_41-PN.pdf),
[Bilbao, Esqueda and Välimäki, WASPAA 2017](https://aaltodoc.aalto.fi/bitstreams/ac1aa7ee-731c-43e3-b763-723ddda08246/download)

### Recorded alias, CPU and accuracy evidence

The table uses the 29 #146 tones at 8 V and T 0.5 mA with the post-filter off.
The existing test scores in-band non-harmonic DFT bins after 1.25 s settling.
The limit at each bin is the tighter of −100 dBFS and 10 dB below the hearing
threshold. Positive margin passes. Each rate column gives worst / median
strict margin. The candidate allowance column adds 3 dB to the strict worst
case across the two rates. This is a hypothetical relaxation, including of the
absolute limit where it dominates.

| Configuration | 44.1 kHz (dB) | 48 kHz (dB) | Worst with +3 dB (dB) | T cycles / host sample | T cost vs 8× / 16× |
|---|---:|---:|---:|---:|---:|
| OS 8× | −57.38 / −38.01 | −53.73 / −37.60 | −54.38 | 25,500 | 1.00× / 0.57× |
| OS 16× | −29.50 / −15.33 | −28.64 / −12.88 | −26.50 | 44,725 | 1.75× / 1.00× |
| ADAA1 + 8×, four nodes | −27.41 / −13.01 | −32.87 / −11.17 | −29.87 | 98,384 | 3.86× / 2.20× |
| ADAA2 + 8×, four nodes | −28.75 / −13.72 | −29.15 / −10.37 | −26.15 | 100,404 | 3.94× / 2.24× |

These are #136's recorded measurements. CPU is from the matched #20 / #67
harness, Apple M1, 48 kHz, mono, 64-sample blocks, 8 V peak, k140. The matched
run used per-process cycle counts on a heavily loaded host. Its one-minute
load average rose from 65.9 to 129.9 during the run. The
separate lightly loaded control-only run took 41.8% / 74.2% of one core in T
at 8× / 16× and 42.5% / 75.8% in P1 0.45 mA. In the matched P1 benchmark,
the four-node box cost 3.93× / 2.24× and the triangle 3.94× / 2.24× vs
8× / 16×. [#136 JSON at 1499f67](https://github.com/pmsorhaindo/ModellingAudioProcessors/blob/1499f6755dd1a97f880d116017c48acd23993a53/prototypes/fullstage/dk6as6/adaa_results.json)

At 48 kHz the 3,260 Hz product on the 19,037 Hz probe sets the triangle's
−29.15 dB margin. Its level is −90.815 dBFS against a −119.967 dBFS limit.
At both 16 and 32 integration nodes the product is −90.570 dBFS (−29.40 dB
margin), which rules out inadequate quadrature as the cause of the failure on
this probe. The −3.03 dB result in #136 belongs to P1 0.6 mA, 44.1 kHz. At
T 0.5 mA the 8× box and triangle also exceeded the ±0.1 dB small-signal
ngspice chain criterion at both rates (errors −0.156 / −0.133 dB and
−0.203 / −0.172 dB respectively at 20 kHz).
[#136 results and validation](https://github.com/pmsorhaindo/ModellingAudioProcessors/blob/1499f6755dd1a97f880d116017c48acd23993a53/prototypes/fullstage/dk6as6/RESULTS.md#state-space-antiderivative-antialiasing-136)

The prior measurements include lower oversampling factors, all 29 tones at the
P1 and T upper endpoints for the two four-node 8× kernels, and three probes at
each of 12 sampled P1 and T biases. T includes 0.35, 0.375, 0.4, 0.45 and
0.5 mA. That coverage rejects the tested configurations. It does not constitute
a full sweep of every tone at every bias. The nominal supported ranges remain
P1 0.1–0.6 mA and T 0.1–0.5 mA. PR #151 documents sensitivity to the borrowed
grid-current fit and PR #150 documents rate-switch transients. Those are
separate tests of other paths toward the #146 decision.
[Grid-current bounds](https://github.com/pmsorhaindo/ModellingAudioProcessors/pull/151),
[Rate-switch study](https://github.com/pmsorhaindo/ModellingAudioProcessors/pull/150)

<details>
<summary>Reproduce the implicit-map dependence check</summary>

Run from `prototypes/fullstage` with its Python requirements installed.

```sh
python - <<'PY'
import numpy as np
from dk6as6.pentode import currents_grid
from dk6as6.stage import Stage

basis = np.eye(3)[[0, 1, 1, 2]]
for fs in (44100, 48000):
    stage = Stage(fs, mode="T", bias=0.5)
    time = np.arange(round(0.06 * fs)) / fs
    ports = stage.process(8 * np.sin(2 * np.pi * 19037 * time),
                          record=("vgk", "vg2k", "vak"))["_internal"]
    names = ("vgk", "vg2k", "vg2k", "vak")
    voltages = np.column_stack([ports[name][-stage.fs // 100:] for name in names])
    grid = voltages[:, 0]
    gradients = []
    for index in (np.argmin(abs(grid + 0.2)), np.argmax(grid)):
        v = voltages[index]
        J = np.asarray(currents_grid(*v, stage.par, stage.grid)[3])
        derivative = 1e6 * np.linalg.solve(np.eye(3) + J @ stage.m["K"], J @ basis)
        gradients.append(derivative[2])
        print(fs, v[0], np.linalg.svd(derivative, compute_uv=False), derivative[2])
    near_onset, peak = gradients
    angle = np.arctan2(np.linalg.norm(np.cross(near_onset, peak)), near_onset @ peak)
    print("gradient angle (rad)", angle,
          "solver misses", stage.nonconv, "out of law", stage.out_of_law)
PY
```

</details>

## State-space antiderivative antialiasing (#136)

**Recommendation for #146:** leave ADAA out of eco, standard and hq on the evidence below.
The experiment leaves the T envelope at 0.5 mA. The host-rate quality settings are still
8× standard and 16× hq. This result informs the oversampling decision in #146 and the
separate rate-switch measurements in #148.

### Implementation

The Python prototype leaves the fitted device law and circuit values in place. At each
internal-rate step the DK matrices produce the four-vector `p = p_dc + Gx + Hu`. The nonlinear
map is the full implicit current solution `i(p)`, including grid current in the nominal
configuration. The antialiased state update and output both take the weighted integral of
`i(p)` along the straight segment from the preceding `p` to the current one. The same kernel
averages the linear input and state terms. This is Holters’s state-space method, equations
(2) and (16)–(19). [Holters, *Antiderivative Antialiasing for Stateful Systems*](https://doi.org/10.3390/app10010020)

ADAA1 uses the unit-width box. ADAA2 uses the triangular kernel of Parker, Zavalishin and Le
Bivic, §3, which is expressible with second antiderivatives. It retains one weighted half of
the preceding interval. Integrated against a linear input, the two kernels give the FIRs
`[1/2, 1/2]` and `[1/6, 2/3, 1/6]`. Their nominal extra output delays are ½ and 1 internal
sample respectively. Following Holters’s feedback-delay compensation, the companion matrices
are designed at the internal rate divided by 1.5 or 2 respectively. The feedback substitution
preserves low-frequency timing and changes the high-frequency response. [Parker, Zavalishin and
Le Bivic, *Reducing the Aliasing of Nonlinear Waveshaping Using Continuous-Time Convolution*](https://www.dafx.de/paper-archive/details/vem_XXF5qBbfiWOH2RVVAA)

Gauss–Legendre quadrature evaluates the antiderivative integral in normalized sample time.
The map has vector input and an implicit solve, so the prototype solves the full map at each
quadrature node. The normalized parameterization handles coincident endpoints without
division by a voltage difference. The measurements use updated DK state and actual audio
renders. The native renderer uses the existing C++ solver and k140 resampler for offline
screening and CPU measurements. Python parity tests check reset, streaming, linearized
response, and the native renderer’s output and grid/screen voltages.

### Aliasing

The metric and test tones come from #146 at `1c0a7f4`. The tests use the k140 FIR and nominal
RSD-1 grid-current shape, 1.25 s of settling and a 1 s coherent, unwindowed DFT. The measured
output peak is full scale. At each non-harmonic bin from 20 Hz through 20 kHz, the limit is
the tighter of −100 dBFS and 10 dB below the threshold of hearing at the bin, using 105 dB SPL
for a full-scale sine. Positive margin passes. Folded lines that coincide with true harmonics
share the same bin and cannot be resolved by this test. [PR #146, metric and calibration](https://github.com/pmsorhaindo/ModellingAudioProcessors/pull/146)

The matched comparison uses 8 V, 44.1 and 48 kHz, filter off, P1 0.6 mA and T 0.35 and
0.5 mA. Each row uses the same five probes (14,037, 17,037, 19,037, 19,937 and 19,997 Hz).
The per-point alias level is its loudest non-harmonic bin. The per-point margin is its
smallest margin to the limit at the product’s own frequency. They can occur at different
frequencies. The evidence file records each deciding frequency and level.

At four nodes, both 8× candidates passed the five P1 0.6 mA probes at both rates. T
0.35 mA still missed by at least 5.5 dB. At T 0.5 mA the 48 kHz, 19,037 Hz probe is
decisive. The 20th harmonic folds to 3,260 Hz at 8×. The four-node box and triangle leave
it at −87.09 and −90.82 dBFS respectively, against a limit of −119.97 dBFS. The 32-node
triangle reads −90.57 dBFS at the same bin. Across the two orders, two rates and two
T 0.5 mA convergence probes (19,037 and 19,997 Hz), the margins at 16 and 32 nodes
agree within 0.001 dB. The post-filters also fail on these hot probes. At 48 kHz and
19,037 Hz, the four-node triangle misses the gate by 29.15 dB with the filter off,
42.55 dB at 7k and 48.32 dB at 4k. Those figures are relative to each output’s peak.

The four-node 8× triangle also ran at three upper-band probes (19,037, 19,937 and
19,997 Hz) at every P1 and supported T bias on the #146 grid. Worst T margins at 44.1 /
48 kHz, respectively, were −5.47 / −8.28 dB at 0.35 mA, −17.92 / −20.91 dB at 0.375 mA,
−14.67 / −19.42 dB at 0.4 mA, −24.90 / −26.19 dB at 0.45 mA, and −23.44 / −29.15 dB
at 0.5 mA. Both modes cleared these three probes at the lower tested currents.

Both four-node 8× kernels also ran on all 29 in-band #146 tones at each of two edge biases
and both rates. The oversampling-only rows use #146’s scored records for the same points.
Entries give worst / median margin in dB, with the filter off.

| Mode and bias | Rate | OS only 8× | OS only 16× | ADAA1 + 8×, four nodes | ADAA2 + 8×, four nodes |
|---|---:|---:|---:|---:|---:|
| P1 0.6 mA | 44.1 kHz | −21.26 / +3.04 | +34.29 / +43.12 | +0.43 / +32.58 | −3.03 / +34.29 |
| P1 0.6 mA | 48 kHz | −21.10 / +8.01 | +34.29 / +48.70 | +7.97 / +34.28 | +4.79 / +35.75 |
| T 0.5 mA | 44.1 kHz | −57.38 / −38.01 | −29.50 / −15.33 | −27.41 / −13.01 | −28.75 / −13.72 |
| T 0.5 mA | 48 kHz | −53.73 / −37.60 | −28.64 / −12.88 | −32.87 / −11.17 | −29.15 / −10.37 |

The 19,437 Hz probe at 44.1 kHz catches the triangle’s P1 failure. Its 2,934 Hz
product is −116.36 dBFS and the hearing limit there is −119.39 dBFS. On T 0.5 mA the
triangle improves the median against 16× at both rates, while the worst margins are
within 0.75 dB of 16× and fail at both rates.

### Same-model ngspice agreement

The validation uses the repository’s 48 kHz reference protocol and existing
`dk/validate.CRIT` tolerances. The stored `dual` (grid off) references cover P1,
T and experimental P2 at 0.1, 0.25, 0.45 and 0.6 mA. The `dualg` references add
nominal grid current for P1 through 0.45 mA and include T 0.35 and 0.5 mA. Fresh
ngspice 41 operating-point and AC runs cover nominal-grid P1 0.6 mA and the four
P2 reference biases. The transient comparisons at those five settings use their
grid-off references. These are simulations of the existing fit and inferred circuit.
The borrowed control-grid law is estimated and unvalidated against a 6AS6.

The expected AC droop is present at both rates. At T 0.5 mA, 8×, chain error at
20 kHz is −0.156 / −0.133 dB for ADAA1 and −0.203 / −0.172 dB for ADAA2
(44.1 / 48 kHz). The gate is ±0.1 dB. Fresh nominal-grid ngspice for P1 0.6 mA gives
−0.128 dB (box) and −0.166 dB (triangle) at 48 kHz. This is independent of the
quadrature node count in the small-signal limit.

### CPU and matched configurations

The #20/#67 harness uses the same 2 s guitar phrase, warm-up, round-robin passes and
block timing with the production controls and the offline ADAA renderer. This run
uses Apple M1, Apple clang 17 `-O3`, 48 kHz, 8 V peak, mono, 64-sample blocks, and
P1 0.45 mA / T 0.5 mA. The 8× and 16× controls ran alongside the ADAA rows for
three timed passes. The 2× and 4× controls ran alongside their own 8× and 16×
controls for five passes. Cycles per host sample are the medians from the harness’s
process counters. The host was heavily loaded during these runs, with the benchmark
on CPU for roughly one quarter to one third of wall time. The cycles and paired
ratios are the CPU comparison here. The initial 11-pass control-only run read
42.5% / 41.8% of a core at 8× and 75.8% / 74.2% at 16× (P1 / T, wall-time metric).

The table combines the 30 matched alias probes per row and the maximum
small-signal chain error and H2–H5 error over supported settings with full
same-model ngspice references. At T 0.5 mA and 8 V, 1 kHz, the ngspice THD is
13.2507%. The four-node box and triangle at 8× give 13.2488% and 13.2478%.
The raw record includes THD at each reference drive and the tone-burst comparisons.

| Configuration | Nodes | Loudest alias worst / median (dBFS) | Gate margin worst / median (dB) | Cycles per host sample P1 / T | Cost vs 8× P1 / T | Cost vs 16× P1 / T | ngspice max AC / harmonic error (dB) |
|---|---:|---:|---:|---:|---:|---:|---:|
| OS only 2× | — | −28.42 / −37.53 | −85.97 / −71.35 | 8.1k/7.8k | 0.31 / 0.30 | 0.17 / 0.17 | 0.005 / 0.004 |
| OS only 4× | — | −44.92 / −61.41 | −74.80 / −52.36 | 14.3k/14.0k | 0.55 / 0.54 | 0.30 / 0.30 | <0.001 / 0.004 |
| OS only 8× | — | −61.31 / −97.04 | −53.73 / −16.58 | 26.3k/25.5k | 1.00 / 1.00 | 0.57 / 0.57 | <0.001 / 0.004 |
| OS only 16× | — | −82.42 / −148.72 | −28.64 / +39.55 | 46.2k/44.7k | 1.76 / 1.75 | 1.00 / 1.00 | <0.001 / 0.004 |
| ADAA1 + 2× | 2 | −36.60 / −53.72 | −79.90 / −59.54 | 14.6k/14.7k | 0.55 / 0.58 | 0.32 / 0.33 | 2.220 / 0.091 |
| ADAA1 + 2× | 4 | −43.14 / −58.57 | −69.37 / −53.41 | 27.5k/28.1k | 1.05 / 1.10 | 0.60 / 0.63 | 2.220 / 0.091 |
| ADAA2 + 2× | 2 | −36.25 / −46.18 | −79.44 / −61.90 | 14.9k/14.7k | 0.57 / 0.58 | 0.32 / 0.33 | 3.159 / 0.128 |
| ADAA2 + 2× | 4 | −40.12 / −51.87 | −69.65 / −58.69 | 27.4k/27.2k | 1.04 / 1.07 | 0.59 / 0.61 | 3.159 / 0.128 |
| ADAA1 + 4× | 2 | −53.93 / −76.81 | −65.81 / −34.81 | 27.5k/27.6k | 1.05 / 1.08 | 0.60 / 0.62 | 0.514 / 0.023 |
| ADAA1 + 4× | 4 | −62.37 / −77.93 | −57.37 / −33.38 | 54.2k/52.2k | 2.07 / 2.05 | 1.17 / 1.17 | 0.514 / 0.023 |
| ADAA2 + 4× | 2 | −55.37 / −78.40 | −64.37 / −37.18 | 28.0k/27.6k | 1.07 / 1.08 | 0.61 / 0.62 | 0.671 / 0.033 |
| ADAA2 + 4× | 4 | −59.04 / −77.60 | −52.34 / −32.28 | 53.7k/52.3k | 2.05 / 2.05 | 1.16 / 1.17 | 0.671 / 0.033 |
| ADAA1 + 8× | 2 | −72.68 / −108.13 | −40.58 / −4.99 | 53.6k/52.7k | 2.04 / 2.07 | 1.16 / 1.18 | 0.133 / 0.006 |
| ADAA1 + 8× | 4 | −85.64 / −111.46 | −32.87 / +0.31 | 103.3k/98.4k | 3.93 / 3.86 | 2.24 / 2.20 | 0.133 / 0.006 |
| ADAA2 + 8× | 2 | −73.38 / −108.86 | −42.59 / −5.58 | 54.2k/53.9k | 2.06 / 2.12 | 1.17 / 1.21 | 0.172 / 0.008 |
| ADAA2 + 8× | 4 | −86.21 / −111.41 | −29.15 / −1.35 | 103.4k/100.4k | 3.94 / 3.94 | 2.24 / 2.24 | 0.172 / 0.008 |

The eight-node results below use the common 18-point subset of the matched grid
(17,037, 19,937 and 19,997 Hz).

| Configuration | Nodes | Points | Worst / median margin (dB) | Cost vs 16× P1 / T |
|---|---:|---:|---:|---:|
| ADAA1 + 8× | 8 | 18 | −28.83 / −4.41 | 4.12 / 4.10 |
| ADAA2 + 8× | 8 | 18 | −23.82 / −4.24 | 4.12 / 4.21 |
| OS only 16× | — | 18 | −28.64 / +38.18 | 1.00 / 1.00 |
| OS only 8× | — | 18 | −53.73 / −16.58 | 0.57 / 0.57 |

ADAA at 2× or 4× loses to oversampling alone on the worst margin at comparable
CPU. With 8×, two nodes cost 1.16–1.21× the 16× control and have worse margins.
Four nodes get close to the 16× control on the worst hot-T margin at 2.20–2.24×
the cycles. Eight nodes cost 4.10–4.21× the cycles and still fail. Every tested
order and factor also exceeds the 0.1 dB AC gate. These runs support keeping the
candidate in the research code.

On the full 48 kHz, T 0.5 mA, 19,037 Hz run, the Python four-node triangle and
the offline native renderer identify the same 3,260 Hz product, with margins
within 0.0001 dB and maximum host-rate waveform difference of 2 µV. Both solves
complete with zero convergence misses and no out-of-law samples.

### Measurement coverage

The four-node screen adds three upper-band probes at all 12 P1 and supported T
grid biases, both rates and all six ADAA order/factor combinations (432 points).
The two 8× variants also cover the full 29-tone grid at P1 0.6 mA and T 0.5 mA.
Supplementary runs include both low-pass positions at T 0.5 mA, the two edge biases
at 2 V, and P2 at 8 V at its four experimental bias points. The two-node comparison
uses the 30 matched probes in the table. Eight nodes at 2× and 4× were tested as
quadrature diagnostics. Their worst margins were −70.23 and −57.54 dB for ADAA1,
and −70.16 and −52.66 dB for ADAA2. The 16- and 32-node runs are integration checks
on the deciding 8× probes.

The sweep covers these sampled biases, drives, tones and positions. The
convergence checks and failing products suffice to reject the tested candidates.
An exhaustive sweep of every combination in #146 would extend the recorded coverage.

### Reproduction

From `prototypes/fullstage`:

```sh
adaa_work=$(mktemp -d)
c++ -std=c++17 -O3 -ffp-contract=off -shared -fPIC dk6as6/adaa_screen.cpp -o "$adaa_work/adaa-screen.so"
python -m dk6as6.adaa_measure --lib "$adaa_work/adaa-screen.so" \
  --out "$adaa_work/focus.jsonl" --cases P1:0.6 T:0.35 T:0.5 --drives 8 \
  --tones 14037 17037 19037 19937 19997
python -m dk6as6.adaa_validate --lib "$adaa_work/adaa-screen.so" --out "$adaa_work/validation.jsonl"
python -m cpp.bench --core 6as6 --flags '-O3 -DDK6AS6_BENCH_ADAA' --reps 3 \
  --only P1_0.45mA_8V_b64_x1,T_0.5mA_8V_b64_x1 --out "$adaa_work/cpu.json"
python -m pytest -q dk6as6/tests/test_dk6as6_adaa.py dk6as6/tests/test_dk6as6_inaudible.py
```

`adaa_measure` supports `--nodes`, `--rates`, `--lpfs` and `--resume`. Omitting
`--tones` selects all 29 #146 probes below 20 kHz. The validation also accepts a
`--reference-dir` for additional same-model reference JSON from `spice6as6.run_refs`.
The benchmark restriction above includes diagnostic rows beyond the configurations
timed in the evidence file.

[Per-point evidence and benchmark records](adaa_results.json)

## Grid-current-only antiderivative antialiasing (#154)

Keep the grid-only ADAA prototype in research. At T 0.5 mA, the best tested
configuration, ADAA2 + 16×, misses the strict gate by **24.41 dB at 44.1 kHz**
and **24.20 dB at 48 kHz**. It still misses by **21.41 / 21.20 dB** under a
hypothetical 3 dB allowance. ADAA2 + 8× misses by **54.85 / 50.70 dB**.
The supported T range remains 0.1–0.5 mA.

### Grid branch and solver

The frozen-history branch has one voltage input, $v=V_{gk}$, with the
existing $I_{g1}=G_g[\operatorname{softplus}(C_g v)/C_g]^{\xi}$ law.
RSD-1 is the nominal 12AX7 fit borrowed in #112 and scaled there by the
6AS6 cathode-perveance ratio. It remains **estimated and unvalidated**
for a physical 6AS6. The prototype splines the branch current on a
1/256 V grid from −4 to +32 V and integrates the same spline twice. It
treats the branch current below −4 V as zero (less than 10⁻²⁵ A for the
three borrowed fits at −4 V). The instantaneous loaded-law table seeds
the scalar root. The measurement records any upper-table excursion.

ADAA1 is the first divided difference of the first antiderivative.
ADAA2 is twice the second divided difference of the second
antiderivative. These follow Parker, Zavalishin and Le Bivic §2 and
Bilbao et al. §§II–III, equations (14) and (15). The latter is Bilbao’s
three-input formula. The two-point near-equality case uses the
midpoint expansion of equation (17) with its quadratic term. When
the second difference’s outer denominator is ill-conditioned, the
prototype uses the Genocchi–Hermite simplex integral over the three input
voltages, including the coincident-input limits of equations (18)–(20).
The derivative uses the weight of the current voltage in the same
integral. [Julian D. Parker, Vadim Zavalishin and Efflam Le Bivic, DAFx-16](https://www.dafx.de/paper-archive/2016/dafxpapers/20-DAFx-16_paper_41-PN.pdf),
[Stefan Bilbao, Fabián Esqueda, Julian D. Parker and Vesa Välimäki, IEEE Signal Processing Letters 24(7), 1049–1053](https://doi.org/10.1109/LSP.2017.2675541),
[Carl de Boor, Divided Differences, equation (52)](https://pages.cs.wisc.edu/~deboor/sat/papers/2/2.pdf)

The two-current Newton solve uses the usual DK port relation. Given trial
plate and screen currents, form $q_r=p_r-K_{r0}I_p-K_{r1}I_{g2}$.
Eliminate the grid-current unknown by solving the scalar load line
$q_0=v+K_{02}I_{g1}^{AA}(v)$ with the accepted grid-voltage history held
fixed. The branch slope returned to the solver is
$dI_{g1}^{AA}/dq_0=g/(1+K_{02}g)$, where $g=dI_{g1}^{AA}/dv$.
This keeps the grid feedback implicit while reducing the multivariate
Newton system from three currents to two. The same grid current is
stamped into the network and subtracted from the instantaneous
cathode current before the ordinary plate/screen split, so
$I_p+I_{g2}+I_{g1}=I_k$. The grid history advances once per completed sample.
All DK matrices, plate and screen laws, and resampling operate at the
ordinary oversampled rate. The branch memory can make
$I_{g1}^{AA}>I_k$ when the instantaneous cathode current falls. The
original model guard counts this condition, and the prototype
retains the computed currents for measurement.

The Python prototype has an order-zero control. On 1,200 internal
samples at T 0.5 mA, 48 kHz, 8× and 19,037 Hz, it agrees with the
ordinary solve within 1 nV at the output. The offline C++ renderer
uses the same tables and core equations for long sweeps and timing.
The shipping C++ core and plugin are unaffected.

### Aliasing at 8 V

Use the exact #146 criterion from #136. The k140 FIR runs with the
post-filter off. The unwindowed 1 s DFT follows 1.25 s of settling,
with the measured output peak as full scale. At each non-harmonic bin
from 20 Hz to 20 kHz the gate is the tighter of −100 dBFS and 10 dB
below the hearing threshold, assuming 105 dB SPL at full scale.
An alias that overlaps a true harmonic shares its bin. The 29-tone
grid runs from 1,037 through 19,997 Hz. The sampled P1 biases span
0.1–0.6 mA and the sampled T biases span 0.1–0.5 mA. The documented
supported envelope covers P1 and T. [PR #146, measurement method](https://github.com/pmsorhaindo/ModellingAudioProcessors/pull/146)

The table gives the smallest margin over the 29 probes at each rate
for T 0.5 mA. Positive margin passes. For these rows, allowing 3 dB
on the hearing threshold alone while retaining −100 dBFS gives the
same worst margins as allowing 3 dB on both terms. The allowance is
a hypothetical comparison and leaves the strict gate in force.

| Configuration | Rate (kHz) | Input (Hz) | Product (Hz) | Product (dBFS) | Limit (dBFS) | Strict margin (dB) | Margin with 3 dB (dB) |
|---|---:|---:|---:|---:|---:|---:|---:|
| OS only 4× | 44.1 | 19,977 | 3,393 | -44.93 | -119.96 | -75.03 | -72.03 |
| OS only 4× | 48 | 19,437 | 2,370 | -48.04 | -117.01 | -68.97 | -65.97 |
| ADAA1 + 4× | 44.1 | 19,237 | 3,267 | -41.62 | -119.97 | -78.35 | -75.35 |
| ADAA1 + 4× | 48 | 19,437 | 2,370 | -44.55 | -117.01 | -72.46 | -69.46 |
| ADAA2 + 4× | 44.1 | 15,037 | 4,044 | -53.87 | -118.21 | -64.34 | -61.34 |
| ADAA2 + 4× | 48 | 15,037 | 3,481 | -54.40 | -119.88 | -65.49 | -62.49 |
| OS only 8× | 44.1 | 19,437 | 2,934 | -62.01 | -119.39 | -57.38 | -54.38 |
| OS only 8× | 48 | 19,997 | 4,057 | -64.42 | -118.15 | -53.73 | -50.73 |
| ADAA1 + 8× | 44.1 | 19,437 | 2,934 | -61.53 | -119.39 | -57.85 | -54.85 |
| ADAA1 + 8× | 48 | 19,997 | 4,057 | -62.44 | -118.15 | -55.71 | -52.71 |
| ADAA2 + 8× | 44.1 | 19,437 | 2,934 | -64.54 | -119.39 | -54.85 | -51.85 |
| ADAA2 + 8× | 48 | 19,037 | 3,260 | -69.27 | -119.97 | -50.70 | -47.70 |
| OS only 16× | 44.1 | 19,637 | 1,332 | -83.24 | -112.74 | -29.50 | -26.50 |
| OS only 16× | 48 | 19,637 | 2,157 | -87.34 | -115.98 | -28.64 | -25.64 |
| ADAA1 + 16× | 44.1 | 19,997 | 5,705 | -86.45 | -113.24 | -26.79 | -23.79 |
| ADAA1 + 16× | 48 | 19,637 | 2,157 | -89.83 | -115.98 | -26.15 | -23.15 |
| ADAA2 + 16× | 44.1 | 18,037 | 2,157 | -91.57 | -115.98 | -24.41 | -21.41 |
| ADAA2 + 16× | 48 | 19,637 | 2,157 | -91.78 | -115.98 | -24.20 | -21.20 |

The loudest non-harmonic bin and the smallest hearing margin can occur at
different frequencies. Each cell below gives the worst and median per-tone
loudest product in dBFS. All orders at a given setting use the listed number
of tones. The full 29-tone grid covers P1 0.6 mA and T 0.375, 0.4, 0.45 and
0.5 mA. The other supported bias settings use five common high-band probes
(14,037, 17,037, 19,037, 19,937 and 19,997 Hz). This yields 3,240 nominal
measurements after matching the tone sets. The remaining frequencies at
the five-tone settings are outside the reported sweep.

The control cells combine fresh renders with 336 archived #146 scores
from head `1c0a7f4`. The 570 repeated control points agree to
within 0.000129 dB on strict margin. The per-tone records tag archival
scores with their source.

The decisive 48 kHz ADAA2 + 8× probe at 19,037 Hz puts the folded
20th harmonic at 3,260 Hz. Python and the native screen found the
same bin and agreed within 0.000001 dB. Both counted 140 out-of-law
internal samples over the render. The Python trace identifies them
as negative plate-to-cathode voltage. At T 0.5 mA, ADAA2 + 4× also
hits the model guard at both rates. Every scored render completed
without a convergence failure or an upper-table excursion.
Doubling the spline resolution to 1/512 V kept the same deciding
bin and changed the margin by less than 0.000001 dB on four hot-T
probes spanning both orders, rates and the 8× and 16× factors.

**4× oversampling**

| Mode | Bias (mA) | Rate (kHz) | Tones | OS only | ADAA1 | ADAA2 |
|---|---:|---:|---:|---:|---:|---:|
| P1 | 0.1 | 44.1 | 5 | -64.89 / -72.86 | -64.89 / -72.86 | -64.89 / -72.86 |
| P1 | 0.1 | 48 | 5 | -61.29 / -73.56 | -61.29 / -73.56 | -61.29 / -73.56 |
| P1 | 0.25 | 44.1 | 5 | -62.16 / -63.17 | -62.16 / -63.17 | -62.16 / -63.17 |
| P1 | 0.25 | 48 | 5 | -61.38 / -71.32 | -61.38 / -71.32 | -61.38 / -71.32 |
| P1 | 0.45 | 44.1 | 5 | -58.52 / -62.19 | -58.52 / -62.19 | -58.52 / -62.19 |
| P1 | 0.45 | 48 | 5 | -62.03 / -65.85 | -62.03 / -65.85 | -62.03 / -65.85 |
| P1 | 0.6 | 44.1 | 29 | -57.93 / -69.04 | -57.93 / -69.04 | -57.93 / -69.04 |
| P1 | 0.6 | 48 | 29 | -61.77 / -71.60 | -61.77 / -71.60 | -61.77 / -71.60 |
| T | 0.1 | 44.1 | 5 | -94.96 / -104.36 | -94.96 / -104.36 | -94.96 / -104.36 |
| T | 0.1 | 48 | 5 | -103.75 / -115.49 | -103.75 / -115.49 | -103.75 / -115.49 |
| T | 0.25 | 44.1 | 5 | -92.05 / -102.96 | -92.05 / -102.96 | -92.05 / -102.96 |
| T | 0.25 | 48 | 5 | -96.73 / -105.54 | -96.73 / -105.54 | -96.73 / -105.54 |
| T | 0.3 | 44.1 | 5 | -90.69 / -103.46 | -90.69 / -103.46 | -90.69 / -103.46 |
| T | 0.3 | 48 | 5 | -95.58 / -103.31 | -95.58 / -103.31 | -95.58 / -103.31 |
| T | 0.35 | 44.1 | 5 | -60.52 / -62.91 | -72.65 / -74.07 | -85.56 / -87.01 |
| T | 0.35 | 48 | 5 | -62.89 / -65.15 | -74.79 / -76.03 | -87.12 / -87.89 |
| T | 0.375 | 44.1 | 29 | -50.75 / -65.89 | -55.41 / -63.22 | -59.43 / -70.50 |
| T | 0.375 | 48 | 29 | -55.40 / -66.69 | -58.75 / -63.96 | -62.48 / -73.89 |
| T | 0.4 | 44.1 | 29 | -51.73 / -59.49 | -50.50 / -55.60 | -53.90 / -65.08 |
| T | 0.4 | 48 | 29 | -57.39 / -62.12 | -52.42 / -56.84 | -57.00 / -67.83 |
| T | 0.45 | 44.1 | 29 | -48.67 / -54.29 | -44.83 / -49.48 | -48.66 / -58.28 |
| T | 0.45 | 48 | 29 | -49.50 / -57.78 | -45.52 / -53.16 | -51.40 / -60.02 |
| T | 0.5 | 44.1 | 29 | -44.91 / -52.37 | -41.58 / -47.83 | -50.91 / -56.17 |
| T | 0.5 | 48 | 29 | -46.37 / -53.95 | -42.12 / -55.82 | -53.75 / -55.58 |

**8× oversampling**

| Mode | Bias (mA) | Rate (kHz) | Tones | OS only | ADAA1 | ADAA2 |
|---|---:|---:|---:|---:|---:|---:|
| P1 | 0.1 | 44.1 | 5 | -100.98 / -114.54 | -100.98 / -114.54 | -100.98 / -114.54 |
| P1 | 0.1 | 48 | 5 | -110.25 / -120.80 | -110.25 / -120.80 | -110.25 / -120.80 |
| P1 | 0.25 | 44.1 | 5 | -93.89 / -105.55 | -93.89 / -105.55 | -93.89 / -105.55 |
| P1 | 0.25 | 48 | 5 | -103.37 / -111.07 | -103.37 / -111.07 | -103.37 / -111.07 |
| P1 | 0.45 | 44.1 | 5 | -92.01 / -97.30 | -92.01 / -97.30 | -92.01 / -97.30 |
| P1 | 0.45 | 48 | 5 | -99.46 / -103.18 | -99.46 / -103.18 | -99.46 / -103.18 |
| P1 | 0.6 | 44.1 | 29 | -91.61 / -109.93 | -91.61 / -109.93 | -91.61 / -109.93 |
| P1 | 0.6 | 48 | 29 | -97.05 / -118.08 | -97.05 / -118.08 | -97.05 / -118.08 |
| T | 0.1 | 44.1 | 5 | -156.38 / -156.41 | -156.38 / -156.41 | -156.38 / -156.41 |
| T | 0.1 | 48 | 5 | -156.37 / -156.40 | -156.37 / -156.40 | -156.37 / -156.40 |
| T | 0.25 | 44.1 | 5 | -156.00 / -156.02 | -156.00 / -156.02 | -156.00 / -156.02 |
| T | 0.25 | 48 | 5 | -155.99 / -156.01 | -155.99 / -156.01 | -155.99 / -156.01 |
| T | 0.3 | 44.1 | 5 | -155.76 / -155.78 | -155.76 / -155.78 | -155.76 / -155.78 |
| T | 0.3 | 48 | 5 | -155.76 / -155.77 | -155.76 / -155.77 | -155.76 / -155.77 |
| T | 0.35 | 44.1 | 5 | -96.55 / -98.57 | -97.79 / -99.43 | -113.83 / -117.09 |
| T | 0.35 | 48 | 5 | -97.04 / -97.51 | -101.27 / -103.30 | -119.42 / -122.65 |
| T | 0.375 | 44.1 | 29 | -78.75 / -88.49 | -75.63 / -94.81 | -87.75 / -93.63 |
| T | 0.375 | 48 | 29 | -79.08 / -93.09 | -82.61 / -100.98 | -89.34 / -98.05 |
| T | 0.4 | 44.1 | 29 | -67.33 / -80.98 | -73.74 / -84.04 | -75.01 / -87.65 |
| T | 0.4 | 48 | 29 | -72.33 / -85.26 | -79.52 / -85.59 | -76.81 / -96.12 |
| T | 0.45 | 44.1 | 29 | -66.51 / -73.04 | -68.25 / -74.85 | -64.23 / -79.89 |
| T | 0.45 | 48 | 29 | -66.94 / -75.45 | -68.89 / -78.18 | -69.85 / -83.05 |
| T | 0.5 | 44.1 | 29 | -61.31 / -69.55 | -61.53 / -71.61 | -60.04 / -73.75 |
| T | 0.5 | 48 | 29 | -64.42 / -72.62 | -62.38 / -74.62 | -69.27 / -75.22 |

**16× oversampling**

| Mode | Bias (mA) | Rate (kHz) | Tones | OS only | ADAA1 | ADAA2 |
|---|---:|---:|---:|---:|---:|---:|
| P1 | 0.1 | 44.1 | 5 | -147.56 / -147.58 | -147.56 / -147.58 | -147.56 / -147.58 |
| P1 | 0.1 | 48 | 5 | -147.56 / -147.57 | -147.56 / -147.57 | -147.56 / -147.57 |
| P1 | 0.25 | 44.1 | 5 | -150.55 / -150.56 | -150.55 / -150.56 | -150.55 / -150.56 |
| P1 | 0.25 | 48 | 5 | -150.54 / -150.56 | -150.54 / -150.56 | -150.54 / -150.56 |
| P1 | 0.45 | 44.1 | 5 | -152.63 / -155.41 | -152.63 / -155.41 | -152.63 / -155.41 |
| P1 | 0.45 | 48 | 5 | -152.85 / -160.69 | -152.85 / -160.69 | -152.85 / -160.69 |
| P1 | 0.6 | 44.1 | 29 | -147.94 / -148.73 | -147.94 / -148.73 | -147.94 / -148.73 |
| P1 | 0.6 | 48 | 29 | -147.94 / -148.73 | -147.94 / -148.73 | -147.94 / -148.73 |
| T | 0.1 | 44.1 | 5 | -156.38 / -156.42 | -156.38 / -156.42 | -156.38 / -156.42 |
| T | 0.1 | 48 | 5 | -156.37 / -156.41 | -156.37 / -156.41 | -156.37 / -156.41 |
| T | 0.25 | 44.1 | 5 | -156.00 / -156.02 | -156.00 / -156.02 | -156.00 / -156.02 |
| T | 0.25 | 48 | 5 | -155.99 / -156.01 | -155.99 / -156.01 | -155.99 / -156.01 |
| T | 0.3 | 44.1 | 5 | -155.77 / -155.78 | -155.77 / -155.78 | -155.77 / -155.78 |
| T | 0.3 | 48 | 5 | -155.76 / -155.77 | -155.76 / -155.77 | -155.76 / -155.77 |
| T | 0.35 | 44.1 | 5 | -138.82 / -150.75 | -146.90 / -154.47 | -155.49 / -160.65 |
| T | 0.35 | 48 | 5 | -149.71 / -150.26 | -157.90 / -165.20 | -159.65 / -165.17 |
| T | 0.375 | 44.1 | 29 | -106.21 / -125.33 | -112.19 / -133.76 | -123.36 / -138.81 |
| T | 0.375 | 48 | 29 | -116.52 / -136.70 | -117.92 / -138.18 | -129.89 / -145.04 |
| T | 0.4 | 44.1 | 29 | -97.92 / -113.27 | -104.63 / -117.19 | -107.86 / -122.19 |
| T | 0.4 | 48 | 29 | -103.33 / -117.94 | -107.65 / -123.83 | -111.64 / -128.14 |
| T | 0.45 | 44.1 | 29 | -87.43 / -101.11 | -89.00 / -102.83 | -96.92 / -106.64 |
| T | 0.45 | 48 | 29 | -91.86 / -106.90 | -94.70 / -107.44 | -99.64 / -109.48 |
| T | 0.5 | 44.1 | 29 | -82.42 / -94.73 | -86.16 / -96.26 | -90.45 / -96.31 |
| T | 0.5 | 48 | 29 | -86.27 / -99.40 | -89.23 / -100.09 | -91.04 / -100.88 |

### Grid-law sensitivity at T 0.5 mA

The RSD-2 and EHX-1 bounds are borrowed 12AX7 fits, estimated and
unvalidated for the 6AS6. Each entry is the worst strict margin in
dB over 18,037, 19,037, 19,437, 19,637 and 19,997 Hz at 8 V, with the
post-filter off. The sensitivity probes fail under both bounds and
leave the nominal RSD-1 constants in place. [PR #151, grid-current bounds](https://github.com/pmsorhaindo/ModellingAudioProcessors/pull/151)

| Grid fit | Configuration | 44.1 kHz | 48 kHz |
|---|---|---:|---:|
| RSD-2 | OS only 8× | -58.04 | -55.83 |
| RSD-2 | ADAA1 + 8× | -59.06 | -57.49 |
| RSD-2 | ADAA2 + 8× | -57.08 | -52.37 |
| RSD-2 | OS only 16× | -32.23 | -28.98 |
| RSD-2 | ADAA1 + 16× | -29.83 | -29.31 |
| RSD-2 | ADAA2 + 16× | -26.90 | -26.78 |
| EHX-1 | OS only 8× | -57.74 | -54.69 |
| EHX-1 | ADAA1 + 8× | -58.73 | -56.81 |
| EHX-1 | ADAA2 + 8× | -55.65 | -51.20 |
| EHX-1 | OS only 16× | -30.77 | -29.01 |
| EHX-1 | ADAA1 + 16× | -28.66 | -28.15 |
| EHX-1 | ADAA2 + 16× | -26.21 | -26.07 |

### Same-model ngspice agreement

The comparison uses `dk/validate.CRIT` with the committed nominal-grid
ngspice records at P1 0.1, 0.25 and 0.45 mA and T 0.1, 0.25, 0.35, 0.45
and 0.5 mA. These are the eight supported settings with complete
`dualg` references. The checks cover the DC operating point, a DC
linearization over 20 Hz–20 kHz, harmonics from the existing 1 kHz
drive sweep, and the 4 V tone burst and tail. The AC calculation
applies the two- or three-tap equal-weight response to the grid
slope alone. The burst aligns to the upsampler delay because the
linear and plate/screen paths use current-sample voltages.

The ngspice T 0.5 mA THD at 8 V and 1 kHz is 13.25074%.
The chain AC tolerance and the H2–H5 tolerance are each 0.1 dB.
ADAA2 + 4× exceeds the harmonic limit at T 0.35 mA at both sample
rates. All other configurations pass these comparisons. Burst
columns give the maximum relative shift, trajectory and tail errors
across the two sample rates. The shift is #167's (29.0 ms; rescored
from re-renders that reproduce every other field). Before #167 it read
0.163% / 0.137% / 0.138% at 4× / 8× / 16×. The 44.1 kHz rows were
re-rendered for #171's exact one-period cycle mean (`rerun_cycle_mean.py
grid-adaa`; every row reproduces its committed one with the old mean
first). Before #171 the burst column read 0.376% / 0.032% / 0.018% at
4× (all three configurations), 0.067–0.073% / 0.237% / 0.018% at 8×
and 0.078% / 0.049% / 0.018% at 16×: the 4× shift and the 8× / 16×
trajectory maxima were the 44.1 kHz cycle-mean leak (the trajectory's
in its first samples, whose rounded windows held a different share of
the record than the references': 0.0 ms at 8×, 0.5 ms at 16×).

| Configuration | Largest AC chain error (dB), 44.1 / 48 | Largest H2–H5 error (dB), 44.1 / 48 | T 0.5 mA THD (%), 44.1 / 48 | Largest burst errors | Settings passing |
|---|---:|---:|---:|---:|---:|
| OS only 4× | 0.0012 / 0.0010 | 0.0032 / 0.0037 | 13.25097 / 13.25096 | 0.012% / 0.010% / 0.017% | 16/16 |
| ADAA1 + 4× | 0.0012 / 0.0010 | 0.0720 / 0.0624 | 13.25296 / 13.25273 | 0.033% / 0.010% / 0.017% | 16/16 |
| ADAA2 + 4× | 0.0012 / 0.0010 | 0.2135 / 0.1840 | 13.25720 / 13.25639 | 0.077% / 0.010% / 0.017% | 14/16 |
| OS only 8× | 0.0003 / 0.0002 | 0.0032 / 0.0037 | 13.25098 / 13.25097 | 0.012% / 0.009% / 0.018% | 16/16 |
| ADAA1 + 8× | 0.0003 / 0.0002 | 0.0238 / 0.0209 | 13.25177 / 13.25168 | 0.015% / 0.009% / 0.018% | 16/16 |
| ADAA2 + 8× | 0.0003 / 0.0002 | 0.0654 / 0.0569 | 13.25311 / 13.25285 | 0.026% / 0.009% / 0.018% | 16/16 |
| OS only 16× | 0.0001 / 0.0001 | 0.0032 / 0.0037 | 13.25098 / 13.25097 | 0.013% / 0.009% / 0.018% | 16/16 |
| ADAA1 + 16× | 0.0001 / 0.0001 | 0.0089 / 0.0080 | 13.25132 / 13.25128 | 0.013% / 0.009% / 0.018% | 16/16 |
| ADAA2 + 16× | 0.0001 / 0.0001 | 0.0222 / 0.0195 | 13.25181 / 13.25171 | 0.013% / 0.009% / 0.018% | 16/16 |

### CPU versus ordinary oversampling

The #20/#67 harness timed 2 s of its 8 V peak guitar phrase in mono,
64-sample blocks at 48 kHz, with one warm-up and five round-robin
passes. It ran the ordinary engine and the offline ADAA adapter in
one binary on Apple M1 with Apple clang 17, `-O3 -ffp-contract=off`.
The host was heavily loaded and scheduled work across performance
and efficiency cores. Median CPU-on fractions were 0.54–0.70, so
the comparison uses median process-counter cycles per host sample.
The raw results include timing and core residency.

| Configuration | Cycles per host sample, P1 0.45 / T 0.5 mA | Cost vs 8×, P1 / T | Cost vs 16×, P1 / T |
|---|---:|---:|---:|
| OS only 4× | 13,946 / 13,484 | 0.54× / 0.53× | 0.31× / 0.30× |
| ADAA1 + 4× | 11,677 / 15,332 | 0.46× / 0.60× | 0.26× / 0.34× |
| ADAA2 + 4× | 11,972 / 16,567 | 0.47× / 0.65× | 0.27× / 0.37× |
| OS only 8× | 25,622 / 25,346 | 1.00× / 1.00× | 0.57× / 0.57× |
| ADAA1 + 8× | 21,776 / 28,007 | 0.85× / 1.10× | 0.48× / 0.63× |
| ADAA2 + 8× | 21,955 / 30,358 | 0.86× / 1.20× | 0.49× / 0.68× |
| OS only 16× | 44,989 / 44,484 | 1.76× / 1.76× | 1.00× / 1.00× |
| ADAA1 + 16× | 38,950 / 49,058 | 1.52× / 1.94× | 0.87× / 1.10× |
| ADAA2 + 16× | 39,041 / 53,050 | 1.52× / 2.09× | 0.87× / 1.19× |

At T 0.5 mA, ADAA2 + 8× improves the worst margin over plain 8× by
2.53 / 3.03 dB at 44.1 / 48 kHz for 1.20× its cycles. It uses 0.68×
the cycles of plain 16× and has worst margins 25.35 / 22.06 dB lower.
ADAA2 + 16× improves on plain 16× by 5.09 / 4.44 dB for 1.19× its
cycles. The cheaper P1 timings do not resolve the hot-T failures.
No measured configuration reaches the full-envelope gate at a cost
that warrants a core port.

### Reproduction

Run from `prototypes/fullstage` with the repository’s NumPy/SciPy environment and a C++17 compiler.

```sh
grid_work=$(mktemp -d)
export GRID_ADAA_WORK="$grid_work"
python - <<'PY'
import os
from pathlib import Path

from dk6as6.grid_adaa_measure import build_screen, tables
from dk6as6.pentode import GRID_SHAPES

work = Path(os.environ["GRID_ADAA_WORK"])
for shape in GRID_SHAPES:
    build_screen(work / f"{shape}.so", shape)
for mode, bias in (("P1", 0.45), ("T", 0.5)):
    for factor in (4, 8, 16):
        with (work / f"{mode}_{bias}mA_x{factor}.bin").open("wb") as out:
            for table in tables(work / "RSD-1.so", 48000, factor, mode, bias):
                table.tofile(out)
PY

python -m dk6as6.grid_adaa_measure --lib "$grid_work/RSD-1.so" --out "$grid_work/nominal.jsonl" \
  --cases P1:0.6 T:0.375 T:0.4 T:0.45 T:0.5
python -m dk6as6.grid_adaa_measure --lib "$grid_work/RSD-1.so" --out "$grid_work/nominal.jsonl" \
  --cases P1:0.1 P1:0.25 P1:0.45 T:0.1 T:0.25 T:0.3 T:0.35 --tones 14037 17037 19037 19937 19997
for shape in RSD-2 EHX-1; do
    python -m dk6as6.grid_adaa_measure --lib "$grid_work/$shape.so" --shape "$shape" \
      --out "$grid_work/bounds.jsonl" --cases T:0.5 \
      --configs os8 os16 a1x8 a2x8 a1x16 a2x16 --tones 18037 19037 19437 19637 19997
done
python -m dk6as6.grid_adaa_validate --lib "$grid_work/RSD-1.so" --out "$grid_work/ngspice.jsonl"
DK6AS6_GRID_ADAA_TABLES="$grid_work" python -m cpp.bench --core 6as6 \
  --flags '-O3 -ffp-contract=off -DDK6AS6_BENCH_GRID_ADAA' \
  --reps 5 --only P1_0.45mA_8V_b64_x1,T_0.5mA_8V_b64_x1 --out "$grid_work/cpu.json"
python -m pytest -q dk6as6/tests/test_dk6as6_grid_adaa.py
```

[Per-tone alias scores, benchmark output, validation and numerical checks](grid_adaa_results.json)

## Quality tiers (#113): Michael's decision of 25 Dec 2026

**What is settled** (Michael, 25 Dec 2026; implemented here, measured on the C++ core the plugin links):
- The 6AS6 qualities are **target internal rates**, so higher host rates scale the factor down
  (`cpp/dk6as6_core.h` `tier_os`, `stage.tier_os`; the plugin's Quality menu):

  | tier | 44.1 / 48 kHz | 88.2 / 96 kHz | 176.4 / 192 kHz | internal rate at 48 kHz | bar (inputs below 20 kHz) |
  |---|---:|---:|---:|---:|---|
  | Eco | 8× | 4× | 2× | 384 kHz | the measured baseline, 1.5 dB regression ratchet (not the criterion) |
  | Standard | 16× | 8× | 4× | 768 kHz | the inaudibility criterion (margin ≥ 0) |
  | HQ | 32× | 16× | 8× | 1536 kHz | the criterion with ≥ +18.5 dB to spare on `GRID_HZ` up to 19,997 Hz (#217); heavy CPU, a render tier |

  The factor is the power of two nearest the target in log2 (fs × os within a factor √2 of it), in [2, `MAX_OS`];
  `MAX_OS` is 32 (16 before). All three use the k140 resampler (`DEFAULT_FIR`).
- **T with grid current is supported to 0.35 mA** (it was 0.5 mA): `stage.SUPPORTED_MA`, `dk6as6::envelope`, the
  plugin's `kTBiasCapMa`. T 0.35–0.6 mA still runs with `experimental=True`. Records made before #113 keep their own
  `supported` flags; `stage.SUPPORTED_MA_RECORDS` / `supported_record()` is the envelope they were checked against.
- **P2 stays experimental.** It is not part of any tier's bar (its 8 V failures are in "g3 cut-off refit and P2").
- **Inputs between 20 kHz and Nyquist are #147**, tracked separately: every bar here is for tones below 20 kHz.

**Criterion** (`dk6as6/inaudible.py`, metric 3, unchanged from PR #146 / #131): every alias product in 20 Hz–20 kHz
below −100 dBFS and ≥ 10 dB under Terhardt's threshold of hearing (Terhardt 1979, in Painter & Spanias 2000, eq. 1),
0 dBFS = the analysed output's own peak, a 0 dBFS sine = 105 dB SPL (an assumption, SMPTE RP 200; module docstring).
The margin of a point is the smallest over its products.

**Method** (`python -m cpp.inaudible_6as6 sweep / highrates / collect / table` → `cpp/inaudible_6as6.json`, 7,812
points). The C++ core (`test_core_6as6 cli`: libm law, mono, 256-sample blocks, k140) at each tier's factor; P1 0.1 /
0.25 / 0.45 / 0.6 mA and T 0.1 / 0.25 / 0.35 mA (the supported envelope's ends and references), grid current on
(nominal RSD-1 law); 2 and 8 V peak; post-filter off, 4k and 7k (each output's own peak is the reference, so a filter
can lower the margin); 29 coherent tones (`dk.aliasing.SWEEP_HZ` plus the band edge to 19,997 Hz); 44.1 and 48 kHz;
from the DC operating point, 1.25 s settle, then a 1 s window. Run on Michael's MacBook Air (Apple M1) on 26 Dec 2026,
branch of this PR. 0 non-converged and 0 out-of-law samples. The Python stage is the same model: PR #146 confirmed 33
deciding points on it to ≤ 2e-4 dB, and this sweep reproduces #146's C++ figures at the points both measured
(Standard's +9.82 dB and HQ's +18.46 dB below, to 0.01 dB).

### Results at 44.1 and 48 kHz (smallest margin over every supported setting, position and tone)

| tier | factor | bar | fs | drive | smallest margin | at | worst product | points at or above 0 dB |
|---|---:|---|---:|---:|---:|---|---|---:|
| Eco | 8× | ratchet | 48 kHz | 2 V | +30.02 dB | P1 0.6 mA, 4k, 19,997 Hz | −130.0 dBFS at 20 Hz (settling) | 609 / 609 |
| Eco | 8× | ratchet | 48 kHz | 8 V | **−41.62 dB** | T 0.35 mA, 4k, 19,037 Hz | −78.3 dBFS at 3,260 Hz (internal) | 414 / 609 |
| Eco | 8× | ratchet | 44.1 kHz | 2 V | +26.37 dB | P1 0.6 mA, 4k, 19,997 Hz | −144.3 dBFS at 4,106 Hz (resampler) | 609 / 609 |
| Eco | 8× | ratchet | 44.1 kHz | 8 V | **−41.31 dB** | P1 0.6 mA, 4k, 19,437 Hz | −78.1 dBFS at 2,934 Hz (internal) | 395 / 609 |
| Standard | 16× | ≥ 0 | 48 kHz | 2 V | +30.06 dB | P1 0.6 mA, 4k, 19,997 Hz | −130.1 dBFS at 20 Hz (settling) | 609 / 609 |
| Standard | 16× | ≥ 0 | 48 kHz | 8 V | +12.95 dB | T 0.35 mA, 4k, 19,637 Hz | −128.9 dBFS at 2,157 Hz (internal) | 609 / 609 |
| Standard | 16× | ≥ 0 | 44.1 kHz | 2 V | +26.45 dB | P1 0.6 mA, 4k, 19,997 Hz | −144.4 dBFS at 4,106 Hz (resampler) | 609 / 609 |
| Standard | 16× | ≥ 0 | 44.1 kHz | 8 V | **+9.82 dB** | T 0.35 mA, 4k, 19,997 Hz | −123.1 dBFS at 5,705 Hz (internal) | 609 / 609 |
| HQ | 32× | ≥ 18.5 | 48 kHz | 2 V | +30.07 dB | P1 0.6 mA, 4k, 19,997 Hz | −130.1 dBFS at 20 Hz (settling) | 609 / 609 |
| HQ | 32× | ≥ 18.5 | 48 kHz | 8 V | +23.95 dB | P1 0.1 mA, 4k, 19,997 Hz | −124.0 dBFS at 20 Hz (settling) | 609 / 609 |
| HQ | 32× | ≥ 18.5 | 44.1 kHz | 2 V | +26.47 dB | P1 0.6 mA, 4k, 19,997 Hz | −144.4 dBFS at 4,106 Hz (resampler) | 609 / 609 |
| HQ | 32× | ≥ 18.5 | 44.1 kHz | 8 V | **+18.46 dB** | P1 0.1 mA, 4k, 19,997 Hz | −136.4 dBFS at 4,106 Hz (resampler) | 609 / 609 |

Smallest margin per setting at 8 V (worst of both rates, every position and tone):

| setting | Eco 8× | Standard 16× | HQ 32× |
|---|---:|---:|---:|
| P1 0.1 mA | −31.49 | +18.44 | +18.46 |
| P1 0.25 mA | −34.06 | +18.91 | +18.93 |
| P1 0.45 mA | −37.29 | +21.72 | +24.57 |
| P1 0.6 mA | −41.31 | +17.95 | +25.12 |
| T 0.1 mA | +28.55 | +28.64 | +28.66 |
| T 0.25 mA | +24.30 | +24.38 | +24.40 |
| T 0.35 mA | −41.62 | +9.82 | +23.55 |

- **Standard meets the criterion at every point** (both rates, drives, positions, tones): smallest +9.82 dB (T
  0.35 mA, 8 V, 44.1 kHz, 4k), internal folding from the grid-current onset. The envelope's T cap is what keeps it
  there: at 16× T 0.375 / 0.4 / 0.5 mA read +3.7 / −12.4 / −28.6 dB at 48 kHz (PR #146, nominal).
- **HQ meets the criterion on the grid with ≥ +18.46 dB to spare.** Its tightest point is P1 0.1 mA, 8 V, 44.1 kHz,
  4k, 19,997 Hz: the second harmonic folded by the decimator to 4,106 Hz at −136.4 dBFS, i.e. the k140 resampler's
  stopband floor, which oversampling does not move (Standard reads +18.44 dB at the same point). That is the very
  point behind PR #146's "32× passes by ≥ +18.5 dB" (its table: "+18.5, 4106, −136.4, resampler"), shown there to
  one decimal. **The guard therefore holds HQ to +18.5 dB at that stated precision, margin ≥ 18.45 dB
  (`stage.HQ_BAR_DB`)**, and every HQ point passes it; against a literal 18.50 this one point is 0.04 dB short.
  **Michael accepted that reading on PR #213 (27 Dec 2026, Option 1):** +18.46 dB satisfies "HQ passes by
  ≥ +18.5 dB" read at one decimal, and HQ keeps 32× with k140; no stronger 44.1 kHz first stage for this difference.
- **HQ's claim is stated on the measured tone grid, `GRID_HZ` (`dk6as6.grid_bounds_inaudible`), up to 19,997 Hz.**
  Above the grid's top tone there is a counterexample at 44.1 kHz, one tone at 19,999 Hz; the rest of 19,997 Hz to
  20 kHz is not measured, and nothing is claimed there. #217 measured, on the C++ core
  (`test_core_6as6 cli`, libm, mono, k140, HQ 32×, 8 V, 4k, 1.25 s settle, 1 s window; Apple M1, 28 Dec 2026),
  P1 0.1 mA at +18.46 dB at 19,997 Hz and **+18.33 dB at 19,999 Hz** (the k140 resampler's floor at 4,102 Hz), 0.12 dB
  under the bar; 48 kHz reads +23.95 dB at both. **Michael decided on #217 (29 Dec 2026):** state the claim up to
  19,997 Hz and keep k140 as is, with no extra resampler rejection or latency at 44.1 kHz. The point still meets the
  criterion itself (margin ≥ 0) with 18.3 dB to spare.
- **Eco does not meet the criterion at 8 V**, by up to 41.6 dB (P1 at every bias and T 0.35 mA; internal folding
  around 3 kHz), and meets it at 2 V everywhere (≥ +26.4 dB) and in T 0.1 / 0.25 mA at 8 V. That is the relaxed
  bar of decision 4: Eco is held only to its measured margins (the guard's ratchet), not to inaudibility.
- **Grid-law sensitivity** (#131, estimated, unvalidated): under the published bound RSD-2, Standard with the 4k
  filter at 44.1 kHz misses T 0.35 mA by 0.4 dB ("Grid-current bounds over T 0.1–0.5 mA under the inaudibility
  criterion"); with the nominal law used everywhere here it passes by +9.82 dB. The real-tube measurement stays the
  deferred follow-up on #131.

### Higher host rates (spot check; `highrates`)

P1 0.6 mA and T 0.35 mA (the tightest settings at 8 V), 8 V, every position, tones 1,037 / 3,037 / 7,037 / 9,037 /
13,037 / 19,037 / 19,997 Hz, at the scaled factors. Smallest margin (dB):

| fs | Eco | Standard | HQ |
|---:|---:|---:|---:|
| 44.1 kHz | −26.82 (8×) | +9.82 (16×) | +23.55 (32×) |
| 48 kHz | −41.62 (8×) | +24.03 (16×) | +25.12 (32×) |
| 88.2 kHz | −26.72 (4×) | +9.92 (8×) | +25.18 (16×) |
| 96 kHz | −41.52 (4×) | +24.14 (8×) | +25.18 (16×) |
| 176.4 kHz | −26.72 (2×) | +9.92 (4×) | +25.19 (8×) |
| 192 kHz | −41.52 (2×) | +24.13 (4×) | +25.19 (8×) |

At the same internal rate the margins match the 44.1 / 48 kHz family's to 0.1 dB, so scaling the factor by the host
rate keeps each tier's aliasing. This is a spot check on the same tones, not the full grid; k140 was derived for 44.1
and 48 kHz and other rates use its 48 kHz first stage (`dk_core.h` `K140_FIR`), and the 6AS6 stage has no ngspice
comparison at these rates (README, "Not done").

**Host rates without their own design: see "Host rates without their own design (#214)"** below. Before #214 an
unlisted rate ran the 48 kHz first stage, which does not fit a rate below 48 kHz (−74.06 dB at 44,101 Hz, Standard).

### Host rates without their own design (#214)

**The rule.** A host rate runs the first-stage half-band of its highest design rate at or below it
(`dk/resample.py` `first_stage_rate`, `cpp/dk_core.h` `first_fir_rate`; both resamplers, k140 and the shipped FIR,
Python and C++). A half-band designed at rate r has its passband edge at 20 kHz × fs / r and its stopband edge at
(r − 20 kHz) × fs / r, so it fits fs's own edges exactly when fs ≥ r, and the highest such r is the shortest design
that fits. So 44,100–47,999 Hz run the 44.1 kHz stage (k140 219 taps, shipped 215), 48 kHz and up the 48 kHz stage
(as before), and below 44.1 kHz the 44.1 kHz stage with its edges scaled (no claim; below). Tests: every k140 stage
meets k140's own spec (≥ 140 dB one-pass over its folding band, ≤ 0.005 dB to 20 kHz) at 13 rates from 44.1 to
192 kHz, where the old rule's stage read 43.0 dB at 44,101 Hz; C++/Python parity of the rate, taps and geometry for
both designs at 21 rates × 5 factors.

**Measured** (`cpp/unlisted_rates.py`, records `cpp/unlisted_rates.json`; C++ core via `test_core_6as6 cli`, libm,
mono, k140, `dk6as6/inaudible.py` metric 3, 1.25 s settle, 1 s window; every supported setting, drive and position per
tier, on that key's committed guard tones at 44.1 and 48 kHz plus `HIGH_TONES`; `before` = the same harnesses built
from the parent commit, on the guard tones plus 19,037 / 19,997 Hz; M1, 28 Dec 2026). 44.1 / 48 kHz rows: the
committed #113 sweep (their design is unchanged; the CI guards re-measure them on this branch):

| fs | tier (os) | margin | worst product | margin before | latency (before) |
|---:|---|---:|---|---:|---:|
| 44,100 | Eco (8×) / Standard (16×) / HQ (32×) | −41.31 / +9.82 / +18.46 | Standard: −123.1 dBFS at 5,705 Hz (internal) | = | 127 / 130 / 131 (2.88–2.97 ms) |
| 44,101 | Eco / Standard / HQ | −41.32 / **+9.86** / **+18.64** | Standard: −123.1 dBFS at 5,721 Hz (internal) | −78.72 / −78.65 / −78.63 (resampler, 4,107 Hz) | 127 / 130 / 131 (79 / 82 / 83) |
| 46,000 | Eco / Standard / HQ | −40.06 / **+18.79** / **+23.95** | Standard: −137.6 dBFS at 3,889 Hz (internal) | −40.06 / −32.54 / −32.52 (resampler, 6,006 Hz) | 127 / 130 / 131 (79 / 82 / 83) |
| 47,999 | Eco / Standard / HQ | −41.63 / **+13.00** / **+23.95** | Standard: −128.9 dBFS at 2,141 Hz (internal) | −41.63 / +13.00 / +23.95 | 127 / 130 / 131 (79 / 82 / 83) |
| 48,000 | Eco / Standard / HQ | −41.62 / +12.95 / +23.95 | Standard: −128.9 dBFS at 2,157 Hz (internal) | = | 79 / 82 / 83 (1.65–1.73 ms) |

The measured unlisted rates (44,101 / 46,000 / 47,999 Hz) now meet each tier's bar (Standard ≥ 0, HQ ≥ 18.45 dB) on
these tones, the same tone-grid claim #113 makes at 44.1 / 48 kHz; other rates in 44.1–48 kHz rest on the rule's
band-edge argument (and the k140 spec test), not on a measurement. The claim does not extend past the grid's top tone
(19,997 Hz): between it and 20 kHz HQ reads under its bar at 44.1 kHz itself (+18.33 dB at 19,999 Hz, P1 0.1 mA, 8 V,
4k; +18.35 at 44,100.5 Hz and +18.50 at 44,101 Hz on the same design, PR #215 review), which is #113's grid: Michael
kept the claim to it and k140 as is (#217, 29 Dec 2026). A live regression (`test_unlisted_rate_live`, CI) re-measures
Standard and HQ at 44,101 and 46,000 Hz, where the old rule failed. Eco reads −40.06 to −41.63 dB, as at 44.1 / 48 kHz
(−41.31 / −41.62; it has no absolute bar). Its worst products are internal again, as at the design rates; before, the
resampler leaked at 44,101 and 46,000 Hz on every tier. 47,999 Hz was within its bars before (+13.00), and the 48 kHz
stage misses fitting it by 1 Hz of band; it now runs the 44.1 kHz stage, at +48 samples (1.0 ms) of latency, by the rule
rather than by a threshold. At 88.2–192 kHz the selected design is unchanged, so the spot check above stands (parity
test: the same geometry). The 12AX7 path, on its C++ core (`test_core cli`, libm, the shipped FIR,
`dk.aliasing.SWEEP_HZ`, the total-dBc metric of its budget): at 44,101 Hz Standard / HQ 2 V read −121.7 / −122.5 dBc
against −112.6 / −112.5 before, back under the 44.1 kHz budget (−118.3 / −118.2); at 46,000 Hz −124.3 / −124.3 (before
−118.8); at 8 V and on Eco the 12AX7 is limited by internal folding, unchanged (within its 44.1 kHz budget at
44,101–47,999 Hz: Eco −68.2 / −29.7 dBc against −65.9 / −29.6; Standard 8 V −47.5 against −46.8; HQ 8 V −64.6 against
−63.0). Every point: 0 non-converged, 0 out-of-law samples (6,319 records).

**Below 44.1 kHz (a proposal; Michael may want to revisit it).** No design fits: the band a half-band must protect is
0–20 kHz with its stopband from fs − 20 kHz, which is below fs / 2 when fs < 40 kHz, and a half-band is −6 dB at fs / 2
by construction. So a product just above fs / 2 folds to just below it, inside 20 Hz–20 kHz, whatever the length: at
32 kHz, 8,037 Hz's 2nd harmonic (16,074 Hz) lands at 15,926 Hz, −32.3 dBFS on the 6AS6 (T 0.35 mA, 8 V, Standard
32×: **−67.68 dB**, before −68.37) and −28.6 dBc on the 12AX7 (identical at 8× and 16×, so not internal). The proposal
is the claim-free path the rule gives: the sharpest design (44.1 kHz's) with its edges scaled, flat to
20 kHz × fs / 44.1 kHz (10.0 kHz at 22.05 kHz, 14.5 kHz at 32 kHz), no aliasing claim, documented. Evidence that it is
the better of the two designs there (6AS6 Eco / Standard, same tones on both builds, plus every `SWEEP_HZ` tone for the
two tightest settings, filter off): the smallest margin over products below the scaled edge (a diagnostic, not the
criterion) is +14.74 / +30.35 dB at 32 kHz (before +3.78 / −28.42) and +26.11 / +34.52 dB at 22.05 kHz (before −26.95 / −37.51);
the criterion itself (every product to fs / 2) reads −67.68 dB at 32 kHz (before −68.37) and −11.27 dB at 22.05 kHz
(before −37.51). The cost is +48 samples (+1.5 ms at 32 kHz, +2.2 ms at 22.05 kHz). Alternatives for Michael: refuse
the 6AS6 path or warn below 44.1 kHz, or a first stage that is not a half-band (stopband from fs / 2) for these rates,
at more latency and CPU; neither is done here.

**CPU** (`cpp/bench_rates.cpp`, record `cpp/unlisted_rates_cpu.json`: the stereo stages Gyre runs, the fast law, vector
lanes, 64-sample blocks, P1 0.45 mA / 12AX7 bias 1, bench_common's phrase at 2 / 1.4 V peak; thread CPU time / audio
duration, % of one core, median of 9 round-robin passes; M1 MacBook Air, 1-minute load average 4.5 at the start and 1.2
at the end, desktop apps open, not pinned; one run): the longer first stage costs the 6AS6 +0.25–0.66 points of one
core at 44,101–47,999 Hz, 0.31–2.30 % relative; the largest is Eco at 46,000 Hz, 28.76 → 29.42 % (+0.66 points,
+2.30 %; PR #215 review). Standard reads 50.06 → 50.31 % at 44,101 Hz and HQ 96.80 → 97.20 %. The
12AX7 at 44,101 Hz reads as at 44,100 Hz (Standard 12.99 % against 12.98 %), its first stage 215 taps against 127.

### The CI guard (`cpp/inaudible_6as6.py guard`, jobs `aliasing (6as6 C++ core, 48000 / 44100 Hz)`)

Per rate, for each tier × setting × drive × post-filter position, the tone with the smallest margin in
`cpp/inaudible_6as6.json` (126 points per rate), re-measured with the full 1.25 s settle and 1 s window. Standard must
reach margin ≥ 0, HQ ≥ 18.45 dB (above, on `GRID_HZ` up to 19,997 Hz), Eco nothing absolute; every point must read within 1.5 dB of its committed
margin (`cpp/inaudible_6as6_baseline[_44100].json`, written from the libm mono path); and any point with a
non-converged or out-of-law sample fails whatever its margin (as #104's guard; PR #213 review). `--update-baseline`
refuses a Standard or HQ point under its bar, and any point with such a sample. A second step runs the same keys on the fast law and the two-lane kernel, what
the plugin runs: locally both rates read the baselines exactly (largest difference 0.0000 dB, 0 failing; 58–60 s per
rate on 7 workers). It replaces #104's dBc guard in CI (`cpp/aliasing_6as6.py`, whose records and baselines stay).
The Python stage's dBc guard (`dk6as6/aliasing_guard.py`, jobs `aliasing (6as6, …)`) still runs on its pre-#113 keys,
T 0.5 mA included as experimental, as a regression ratchet on the model.

### CPU

`cpp/RESULTS-cpu-6as6.md`, "The #113 quality tiers": at 48 kHz on the M1, stereo Fast, 64-sample block, steady state,
Eco took 27% of the callback, Standard 55% and HQ 109% (1.11 / 2.26 / 4.43 Mcycles per call); HQ ran over the period
on every call, so it is a render tier there.

### Reproduction

From `prototypes/fullstage`: `python -m cpp.inaudible_6as6 sweep --workers N` (resumable JSONL under
`.dispatch/scratch`; about 4 h on the loaded M1 with 6 workers), `highrates`, `collect`, `table` (prints the tables
above), `guard --fs 48000|44100 [--math fast --stereo]`. Tests: `cpp/tests/test_cpp_inaudible_6as6.py` (coverage of
the grid, each tier's bar on every point, the guard's keys and baselines from the sweep, the comparison's failures on
synthetic margins, one live point against its baseline); the tier table in `dk6as6/tests/test_dk6as6_stage.py` and
`cpp/test_core_6as6.cpp` (`test_tiers`).

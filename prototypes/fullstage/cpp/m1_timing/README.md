# M1 timing of the shipping stages, and the v0.1 default Quality (#143)

The #143 figures are the **quiet-window run of 1 Dec 2026** (first section). An idle rerun of the same harness on
26 Dec 2026 (#194, records in `idle_20261226/`) passed `m1_spread.py`'s clean test on 119 of 120 configurations and
ran 0.94–0.96× of the 1 Dec times. It is written up with the live stereo timing in
[`RESULTS-cpu-6as6.md`](../RESULTS-cpu-6as6.md#idle-rerun-26-dec-2026-194). The 27 Nov runs below it were taken on a
loaded Mac; they are kept as they were measured, for the record and for the cycle-based estimate that they checked.

## Quiet-window run, 1 Dec 2026 (the #143 figures)

**Near-quiet, not idle.** Michael authorised closing every unneeded app for this run (decision
`map-162-quiet-m1-window-close-apps`).
- **Left running:** Grok Bot, as instructed; its GPU and renderer used 10–40 % of a core. Also an unsaved Ableton Live
  12 window (~3–4 %), not quit for fear of losing work, and Granola, which ignored two quit requests (< 1 %).
- **System daemons:** `suggestd` often 70 % and more, WindowServer 30–40 %, `maild` ~16 %.
- **1-minute load:** 2.6–3.9 on 8 cores during the #143 runs, and up to 3.9 / 4.7 for the #163 run, whose second half
  overlapped PR #161's review work.

Against the 27 Nov runs, the timing thread was on a CPU 98–99 % of the wall time, and at least 98.8 % of its cycles
(median pass) ran on P-cores. The two runs agree to within 1.00–1.04× on every configuration.
- The P-cores held 3.06–3.09 GHz, about 3 % under the 3.15–3.17 GHz of the idle 13 Nov record. Several cores were
  busy, and on this machine the P-cluster clock falls when more of its cores are active.
- By `cpp/m1_spread.py`'s strict clean test, 0 of the 60 configurations pass. All 120 rows fail on the clock alone
  (< 3.1 GHz), and 6 of them also on worst-pass P-core residency (0.91–0.95). The threshold was set on the idle
  record before this run and is not moved to fit it.
- Read these as **the best M1 timing this machine gives with only the owner's essential apps running**. No idle
  6AS6 run exists to compare with, so how far they are from a fully idle M1 is not measured.
- **Accepted for now.** Michael accepted these near-quiet runs as #143's M1 timing on 1 Dec 2026, "for now"
  (`map-162-accept-near-quiet-timing`), knowing they miss the clean test as written: P-cores at 3.06–3.09 GHz
  against the 3.1 GHz criterion, load 2.6–3.9. A clean idle rerun can come later and would replace them.
- **What was timed, and what ships now.** These runs time `dk6as6::Stage`, the shipping stage at b79b204. Since #161
  merged, the plugin runs `dk6as6::LiveStage` per channel instead, which adds live bias and mode, still with libm.
  #161's own timing of that engine in the same window, before a switch, agrees with these figures: 52 % of the
  callback at Standard and 104–108 % at HQ (block 64, CPU-time median, `map_switch_cpu`). The
  `LiveStage` was not run through this harness.

**Method.**
- Harness: `python3 -m cpp.bench --core 6as6 --flags=-O3 --seconds 2 --reps 11`, the #20 harness unchanged. One
  warm-up and 11 timed round-robin passes of 2 s at 48 kHz, with the determinism check.
- Build: Apple clang 17, `-O3`, from this PR's commit b79b204 (`build.dirty` false).
- Machine: Apple M1 MacBook Air (MacBookAir10,1), macOS 15.6.1, AC power, Low Power Mode off, no thermal warning.
- Two full runs: r1 14:04–14:17 UTC and r2 14:44–14:56 UTC, with the #163 run and the #161 switch run in between.
- Records: `quiet_20261201/bench_6as6_r{1,2}.json`. `python -m cpp.m1_spread cpp/m1_timing/quiet_20261201/bench_6as6_r*.json`
  prints every row.
- The 12AX7 core was not re-run in this window (see "12AX7").

**6AS6, the shipping kernels (libm), default setting P1 0.45 mA, 48 kHz, block 64.** The 64-sample callback period
is 1.333 ms. `pct_core` is the median pass in % of one core at real time. Block p50 / p99 are one block's time in %
of that period, over all blocks of all passes. Ranges are the two runs, at 0.5 / 2 / 8 V peak:

| quality | channels | pct_core r1 / r2 | block p50 | block p99 |
|---|---|---|---|---|
| Standard 8× | stereo (x2) | 55.7 / 55.4, 60.2 / 60.9, 67.5 / 68.3 | 52.8–68.4 % | 75.1–91.3 % |
| HQ 16× | stereo (x2) | 108.8 / 108.7, 111.0 / 111.2, 119.2 / 118.7 | 105.6–114.5 % | 136.8–164.6 % |
| Standard 8× | mono (x1, the plugin's mono) | 27.9 / 28.2, 30.2 / 29.9, 33.7 / 33.3 | | |
| HQ 16× | mono (x1) | 54.2 / 54.9, 55.6 / 55.5, 59.4 / 60.0 | | |

- **Standard stereo, block 64: inside the callback at the block p50 and p99** (55–68 % of a core, p50 53–68 %,
  p99 75–91 %). It is not inside on every block: the slowest block of every Standard stereo row exceeds the period
  (193–1658 %).
  - The harness runs at user priority, not on a realtime audio thread, so it cannot tell how much of those worst
    blocks is preemption.
  - At block 512, p99 reaches 99.3 % (r2, 8 V).
- **HQ stereo overruns the callback at the median** (p50 106–115 %) and at p99 (137–165 %). So on this M1, at
  48 kHz, the stage alone does not keep up with real time in stereo, under the measured conditions.
- **Mono HQ** takes 54–60 % of a core.
- Block 512 `pct_core` reads within −2 / +1 % of block 64.
- **Not timed:** Live itself, and 44.1 kHz. At 44.1 kHz it would be about 0.92× these figures (an inference).
- **The 27 Nov estimate held.** The cycle-based estimate from the loaded runs ("est. quiet" below) read 3–4 % above
  these measurements: 58–70 % for Standard stereo against 55.5–67.9 %, and 113–123 % for HQ stereo against
  108.7–118.9 %. It erred high, as stated.

**12AX7.** It was not re-run in this window. Its clean M1 figure is the idle 13 Nov record
(`cpp/bench_apple_m1_simd_math.json`): load 1.7, 116 of 126 rows clean, 3.15–3.17 GHz. The plugin's `StereoStage`
(libm) there costs 19.5–23.7 % of a core at Standard and 37.9–41.7 % at HQ, at 0.5–8 V, block 64.
- Today's 12AX7 core executes 0.995–1.007× that record's instructions per sample (27 Nov runs below), so the record
  still describes it, to within that.
- The plugin's 12AX7 mono runs the same `StereoStage`, with one signal on both lanes.

**Context from other PRs, same window, not this PR's code.**
- **#163 / #135 (commit e3d1b93, `quiet_20261201/bench_6as6_pr163_e3d1b93.json`, one run).** This is the same
  harness with the opt-in kernels. At 8 V, stereo, block 64, today's libm x2 in that run reads 66.4 % at Standard
  and 118.9 % at HQ.
  - **v2**, the two-lane kernel with vector fast maths, recommended in #163 (libm stays the default there), costs
    0.51× / 0.50× of that: **33.9 % at Standard** (p50 34.0 %, p99 48.6 %) and **59.6 % at HQ** (p50 58.1 %,
    p99 84.6 %).
  - At 0.5–8 V, HQ v2 reads 54.1–59.6 % (p99 75.0–93.8 %), so **it no longer overruns at p50 or p99.**
  - Its second half overlapped PR #161's review work, with load up to 3.9 / 4.7.
- **#161's one-voice switch (head 1331c05, `quiet_20261201/switch_cpu_pr161_1331c05.txt`, `map_switch_cpu`).**
  48 kHz, stereo, block 64, 30 ms per switch.
  - At **Standard**, the switching median is **51–64 % of the 1.333 ms period**, with 0–3 of 630 blocks over on
    CPU time. Before the switch it reads 52 %. The old dual-voice crossfade read 165–208 %.
  - At **HQ** the switch still overruns (102–130 %, 381–605 of 630 blocks over), because the HQ stereo stage alone is
    already over the period with libm x2.
- Neither is part of this PR. #163 has since merged as part of #135, which stays open. Its kernels are opt-in, and
  the core's default maths is still libm. #161 has also merged, and the plugin now runs its `LiveStage`.

## Earlier loaded runs, 27 Nov 2026 (kept as measured)

**Not a clean timing.** (Superseded for #143 by the quiet-window run above.) This Mac was shared with other work for the whole measurement. Another agent job was running
at the same time, for #115 according to the dispatcher. The load average was 5–19 on 8 cores (4 P + 4 E), and at the
start one interactive app alone used about 1.5 cores. The P-cores ran at 2.0–2.4 GHz, against
3.15–3.17 GHz in the quiet 13 Nov record. The thread was on a CPU for 86–98 % of the wall time, and 2–25 % of its
cycles (median pass) ran on E-cores. By the test in `cpp/m1_spread.py` ("clean"), **0 of the 84 configurations is
clean**, and the three run medians of a configuration spread by 1.07–1.41×. The wall-time figures below therefore
overstate what the stages cost on a quiet M1, and are reported as measured. They are not presented as clean.

### Method
- **Harness:** the #20 benchmark unchanged (`cpp/BENCHMARK.md`): `python -m cpp.bench`, `-O3`, Apple clang 17,
  48 kHz, the 2 s Karplus–Strong guitar phrase, one warm-up and 11 timed round-robin passes per run, the determinism
  check, `QOS_CLASS_USER_INTERACTIVE`, AC power, Low Power Mode off, no thermal warning recorded.
- **Machine:** Apple M1 MacBook Air (MacBookAir10,1), macOS 15.6.1. Source at `main` 1124111, clean tree.
- **What is timed:** each stage alone, one instance per configuration, not the plugin and not Live.
  - 12AX7: `--only libm`, the plugin's maths (`dkcore::StereoStage` with `TriodeMath::libm`).
    Rows: s2, the `StereoStage` the plugin runs, with two different signals on its lanes; x1, one scalar `Stage`,
    a reference that the plugin never runs; x2, two scalar stages.
    - **The plugin's 12AX7 mono is not timed here.** On a mono track, `Engine::process_chunk` feeds the one input
      to both lanes of the same `StereoStage` (`plugin/src/map_engine.cpp`). That is the s2 kernel with one signal
      on both lanes: the s2 work, with per-sample Newton iterations max(itL, itR) = itL instead of the max over two
      signals. So the s2 row is expected to be its upper bound, but that is an inference, not a measurement.
  - 6AS6: the default setting (P1, 0.45 mA, grid current, filter off, k140), x1 and x2. x2 is the plugin's
    stereo, two `dk6as6::Stage` on one thread. x1 is the plugin's mono, which runs the left stage only. Also
    T 0.5 mA, the top of T's envelope, x1.
  - Both block sizes, 64 and 512, at 0.5 / 2 / 8 V peak.
- **Repeats:** three runs per core, one after another and interleaved (12AX7 r1, 6AS6 r1, 12AX7 r2, ...), from
  08:13 to 09:13 UTC. The records are `bench_12ax7_r{1,2,3}.json` and `bench_6as6_r{1,2,3}.json`, the full tables
  come from `python -m cpp.m1_spread cpp/m1_timing/bench_<core>_r*.json`, and `cpp/tests/test_m1_spread.py` tests
  the summary and the records.
- **Three figures per configuration**, all as % of one core at 48 kHz real time:
  - **measured:** the median over the three runs of each run's median pass (`pct_core`), with the range of the
    three run medians. Load inflates it.
  - **best pass:** the fastest single pass of any run (`ns_min`). It is still an upper bound.
  - **est. quiet:** an estimate, not a measurement. It is the median counted cycles per sample at the 3.16 GHz the
    quiet record held, `cycles × 48 000 / 3.16 GHz`. Cycles count only while the thread runs, so preemption does
    not inflate them.
    - On the quiet record it reproduces the measured median to −1.5 / +0.3 % (`test_m1_spread.py`).
    - Under today's load it errs high. The 12AX7 rows' cycles read 1.00–1.13× the quiet record's for the same
      configurations: median 1.04, 1.03–1.11 for HQ stereo. Their instructions read 0.995–1.007×, so the core did
      the same work, and the excess is the E-core share and the loaded machine.
    - That bias is bounded on the 12AX7 only. Nothing here bounds it for the 6AS6, whose loaded cycles have no
      quiet record to compare with.
    - Read it as the closest figure to a quiet M1 that these runs give, likely a few % high. It is not a
      substitute for a clean timing.

### Results (block 64; block 512 is within −2 / +2.4 % on est. quiet)
| stage | quality | channels (plugin path) | peak | measured % core, median of 3 run medians (range) | best pass % | est. quiet % |
|---|---|---|---|---|---|---|
| 12AX7 | eco 4× | scalar reference (1 `Stage`) | 0.5 V | 10 (10–11) | 8 | 7 |
| 12AX7 | eco 4× | scalar reference (1 `Stage`) | 2 V | 11 (11–11) | 9 | 8 |
| 12AX7 | eco 4× | scalar reference (1 `Stage`) | 8 V | 12 (11–14) | 9 | 8 |
| 12AX7 | eco 4× | `StereoStage` (the plugin's stereo) | 0.5 V | 16 (15–18) | 14 | 11 |
| 12AX7 | eco 4× | `StereoStage` (the plugin's stereo) | 2 V | 18 (17–21) | 16 | 13 |
| 12AX7 | eco 4× | `StereoStage` (the plugin's stereo) | 8 V | 20 (18–21) | 14 | 13 |
| 12AX7 | standard 8× | scalar reference (1 `Stage`) | 0.5 V | 19 (18–22) | 13 | 13 |
| 12AX7 | standard 8× | scalar reference (1 `Stage`) | 2 V | 20 (18–24) | 13 | 13 |
| 12AX7 | standard 8× | scalar reference (1 `Stage`) | 8 V | 20 (20–26) | 15 | 15 |
| 12AX7 | standard 8× | `StereoStage` (the plugin's stereo) | 0.5 V | 30 (30–34) | 23 | 20 |
| 12AX7 | standard 8× | `StereoStage` (the plugin's stereo) | 2 V | 32 (29–41) | 24 | 22 |
| 12AX7 | standard 8× | `StereoStage` (the plugin's stereo) | 8 V | 37 (34–41) | 28 | 25 |
| 12AX7 | hq 16× | scalar reference (1 `Stage`) | 0.5 V | 36 (34–41) | 26 | 25 |
| 12AX7 | hq 16× | scalar reference (1 `Stage`) | 2 V | 35 (35–45) | 28 | 25 |
| 12AX7 | hq 16× | scalar reference (1 `Stage`) | 8 V | 38 (37–44) | 28 | 27 |
| 12AX7 | hq 16× | `StereoStage` (the plugin's stereo) | 0.5 V | 56 (56–69) | 41 | 39 |
| 12AX7 | hq 16× | `StereoStage` (the plugin's stereo) | 2 V | 59 (55–69) | 42 | 40 |
| 12AX7 | hq 16× | `StereoStage` (the plugin's stereo) | 8 V | 66 (60–74) | 55 | 44 |
| 6AS6 P1 0.45 mA | standard 8× | mono (1 Stage, the plugin's mono) | 0.5 V | 46 (39–47) | 37 | 29 |
| 6AS6 P1 0.45 mA | standard 8× | mono (1 Stage, the plugin's mono) | 2 V | 53 (43–53) | 39 | 32 |
| 6AS6 P1 0.45 mA | standard 8× | mono (1 Stage, the plugin's mono) | 8 V | 57 (46–57) | 38 | 35 |
| 6AS6 P1 0.45 mA | standard 8× | stereo (2 Stages, the plugin's stereo) | 0.5 V | 94 (76–94) | 75 | 58 |
| 6AS6 P1 0.45 mA | standard 8× | stereo (2 Stages, the plugin's stereo) | 2 V | 100 (82–108) | 80 | 62 |
| 6AS6 P1 0.45 mA | standard 8× | stereo (2 Stages, the plugin's stereo) | 8 V | 111 (91–116) | 88 | 70 |
| 6AS6 P1 0.45 mA | hq 16× | mono (1 Stage, the plugin's mono) | 0.5 V | 88 (76–93) | 71 | 56 |
| 6AS6 P1 0.45 mA | hq 16× | mono (1 Stage, the plugin's mono) | 2 V | 90 (75–92) | 59 | 58 |
| 6AS6 P1 0.45 mA | hq 16× | mono (1 Stage, the plugin's mono) | 8 V | 100 (83–101) | 63 | 62 |
| 6AS6 P1 0.45 mA | hq 16× | stereo (2 Stages, the plugin's stereo) | 0.5 V | 185 (149–189) | 131 | 113 |
| 6AS6 P1 0.45 mA | hq 16× | stereo (2 Stages, the plugin's stereo) | 2 V | 182 (150–186) | 115 | 116 |
| 6AS6 P1 0.45 mA | hq 16× | stereo (2 Stages, the plugin's stereo) | 8 V | 192 (162–209) | 144 | 123 |
| 6AS6 T 0.5 mA | standard 8× | mono (1 Stage, the plugin's mono) | 0.5 V | 44 (37–45) | 30 | 28 |
| 6AS6 T 0.5 mA | standard 8× | mono (1 Stage, the plugin's mono) | 2 V | 50 (40–52) | 30 | 30 |
| 6AS6 T 0.5 mA | standard 8× | mono (1 Stage, the plugin's mono) | 8 V | 56 (44–62) | 37 | 35 |
| 6AS6 T 0.5 mA | hq 16× | mono (1 Stage, the plugin's mono) | 0.5 V | 85 (70–96) | 62 | 53 |
| 6AS6 T 0.5 mA | hq 16× | mono (1 Stage, the plugin's mono) | 2 V | 91 (72–95) | 59 | 56 |
| 6AS6 T 0.5 mA | hq 16× | mono (1 Stage, the plugin's mono) | 8 V | 95 (80–100) | 65 | 60 |

What these loaded runs support, and what they do not:
- **12AX7:** every quality's `StereoStage` stays under one core even as measured on this loaded Mac. HQ is 56–66 %
  measured and 39–44 % est. quiet. The quiet 13 Nov record read 38–42 % (`bench_apple_m1_simd_math.json`).
- **6AS6 Standard costs about half as much as HQ.** In cycles it is 0.50–0.58× HQ, in every run and configuration.
  - Stereo, est. quiet: 58–70 %. That suggests it fits one core on a quiet M1 with headroom, but no quiet run
    confirms it.
  - Stereo, as measured on this loaded Mac: 94–111 % (run medians 76–116 %). On a Mac this busy it did not keep up
    at 2 and 8 V.
- **6AS6 HQ stereo is likely over one core at 48 kHz.** It reads 113–123 % est. quiet, 182–192 % measured and
  115–144 % on the best pass of any run.
  - If the estimate's largest 12AX7 bias (13 %) applied to the 6AS6 too, the lowest point would be 100.2 %. That
    is at the limit, not clearly over it, and that bias is not bounded for the 6AS6.
  - The other records of this stage are also loaded or virtual and point the same way: the 21 Nov M1 record
    (best pass 107–119 %, `cpp/bench_6as6_apple_m1_loaded.json`) and the CI EPYC 7763 VM (122–137 %,
    `cpp/README-6as6.md`).
  - A clean M1 run is what would settle it.
- **6AS6 HQ mono** reads 56–62 % est. quiet and 88–100 % measured.
- **Not timed:** Live itself. No dropout was observed or tested. Whether HQ stereo drops out in Live on a quiet M1
  is inferred from the figures above, not measured.
- **Not measured: 44.1 kHz.** The per-second cost scales with the host rate at a fixed factor, so it would be about
  0.92× these figures (an inference).
- T 0.5 mA reads 1–6 % below P1 0.45 mA (mono, est. quiet).
- Every figure is one instance with nothing else on its thread. A Live set adds its own tracks and the host's
  overhead, so "under one core" here is a necessary condition for real time, not a sufficient one.

## Default Quality: 6AS6 at Standard (Michael's decision, 27 Nov 2026)

**Decision.** The v0.1 shipping default is the **6AS6 path at Standard (8×)**: P1, 0.45 mA, filter off. Michael
chose it knowing that it trades the #113 inaudibility criterion for CPU. In `plugin/src/map_params.h` this is
`kValveDefault = k6AS6` and `kQualityDefault = kStandard`, and `plugin/tests/engine_test.cpp` ("defaults (#143)")
checks it. The rest of this section records what the decision trades. Quality is shared by both paths, so the 12AX7
path also opens at its own Standard 8× (#45).

**What it gives up: the #113 criterion at 8 V.** The criterion (`dk6as6/inaudible.py`) is that every alias product
sits below −100 dBFS and ≥ 10 dB under the threshold of hearing, at 2 and 8 V, 44.1 and 48 kHz. The margins at the
default setting come from PR #146's C++ sweep on the shipping core (k140, grid current, filter off). They cover
#146's in-scope grid: 29 input tones below 20 kHz at each rate. They were not re-run here; negative fails:

| default setting, P1 0.45 mA | 48 kHz, 8 V | 44.1 kHz, 8 V | 48 kHz, 2 V | 44.1 kHz, 2 V |
|---|---|---|---|---|
| **Standard 8× (the default)** | **−18.7 dB** | **−12.7 dB** | +59.1 dB | +52.0 dB |
| HQ 16× | +41.7 dB | +40.8 dB | +59.1 dB | +52.0 dB |

- At 8 V drive the default's worst alias products sit 18.7 dB (48 kHz) and 12.7 dB (44.1 kHz) over the limit.
- At 2 V it passes with ≥ 52 dB to spare.
- On main, #136's record (`dk6as6/RESULTS.md`, "State-space antiderivative antialiasing") reads 8× the same way at
  P1 0.6 mA: −21.26 / −21.10 dB.
- HQ meets the criterion at the default setting **for inputs below 20 kHz**, and is still offered.
- **Above 20 kHz, HQ fails 22 of the 26 measured points, and Standard is unmeasured.** These come from the same
  record, at the default setting, between 20 kHz and Nyquist.
  - At least one tone fails at each rate and drive. The worst margins are −72.4 / −76.7 dB at 48 kHz (2 / 8 V,
    23,299 Hz input) and −70.7 / −73.8 dB at 44.1 kHz (21,799 Hz).
  - The four passes are all the 20,299 Hz tone: +57.3 / +43.0 dB at 48 kHz and +11.6 / +2.5 dB at 44.1 kHz.
  - #146 did not run Standard 8× above 20 kHz. That mechanism is #147, out of #143's scope.

**What it buys: about half the CPU of HQ.** These are the quiet-window figures
(1 Dec 2026, above): % of one M1 core at 48 kHz, one instance, block 64, at 0.5–8 V, over two runs that agree to
within 1.00–1.04×. Load was 2.6–3.9 on 8 cores, with Grok Bot, an Ableton window and system daemons left running, and
the P-cores at 3.06–3.09 GHz. Block p50 / p99 are in % of the 1.333 ms callback period.

| 6AS6, P1 0.45 mA | stereo pct_core | stereo block p50 / p99 | mono pct_core |
|---|---|---|---|
| **Standard 8× (the default)** | 55–68 % | 53–68 % / 75–91 % | 28–34 % |
| HQ 16× | 109–119 % | 106–115 % / 137–165 % | 54–60 % |

- **Standard stereo stays inside the callback at the block p50 and p99** (block 64). The slowest block of every
  Standard stereo row still exceeds the period, which this user-priority harness cannot separate from preemption.
- **HQ stereo overruns it at the median**: on this M1 at 48 kHz, under the measured conditions, the stage alone
  does not keep up in stereo. Live itself was not timed.
- The 27 Nov loaded runs read higher (Standard stereo 94–111 % measured, 58–70 % estimated). Their cycle estimate
  erred 3–4 % high, as it said it would.
- #135's opt-in v2 kernel, merged in #163 but not used by the plugin (libm stays the default), measured HQ stereo at
  54–60 % (p99 ≤ 94 %) and Standard at 28–34 % in the same window (above).

**Revisit when** #135's kernel (or other CPU work) lands and HQ stereo sits clearly under one core. Or revisit when
an eco or ADAA setting meets the criterion at Standard's cost (#113 / #136). Changing the default is one line,
`kQualityDefault`, plus the engine test's expectation.

## Not covered
- **A fully idle M1.** The 1 Dec quiet window is near-quiet: owner-essential apps and system daemons stayed up, and
  the clock was ~3 % under idle (above). The 27 Nov probe (11:50 UTC, 2.39 GHz) is not committed.
- **The 12AX7 in the quiet window.** Its clean figure is the idle 13 Nov record, on a core that has changed by under
  1 % in instructions since.
- The plugin's 12AX7 mono workload (`StereoStage`, one signal on both lanes): the s2 row is its expected upper bound.
- The plugin inside Live, 44.1 kHz, and other block sizes (Live's are 128–2048). Blocks 64 and 512 agree to within −2 / +2.4 %.
- Machines other than this M1.

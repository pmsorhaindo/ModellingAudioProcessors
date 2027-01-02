# cpp/ — header-only realtime C++ core of the 12AX7 DK stage (#19)

`dk_core.h` is a C++17, header-only, framework-free port of the validated Python stage in `../dk/`
(`stage.py`, `solver.py`, `circuit.py`, `triode.py`, and the default `"fir"` path of `resample.py`). The Python stage
stays the reference. Everything here is checked against it.

**The 6AS6 pentode stage** (Gyre's v1 distortion stage, #104) is `dk6as6_core.h`, a port of `../dk6as6/` that reuses
this core's resampler and realtime plumbing: [README-6as6.md](README-6as6.md). The resampler's FIR design is a
parameter since #104 (`FirDesign`: `SHIPPED_FIR`, the default and the only design the 12AX7 stage uses, and #113's
`K140_FIR`); the 12AX7 stage's results are unchanged.

| file | what |
|---|---|
| `dk_core.h` | the core: `dkcore::Stage`, `StereoStage` (#21), `build_coeffs`, `solve` / `solve2`, `Triode` / `Triode2`, `PerLane` / `VecFastMath` (#67), `Resampler`, `simd`, `ScopedFlushDenormals`, `TripleBuffer` |
| `test_core.cpp` | test harness: vector tests, allocation counting, FTZ, threaded swap, #7 fallback, stereo parity; plus `cli` / `solve` / `triode` / `swap` / `stereo` / `rates` modes |
| `export_vectors.py` | writes `vectors.txt` from the Python stage (`python -m cpp.export_vectors`, ~3 s) |
| `vectors.txt` | the reference vectors (generated, exact shortest-repr floats, 365 kB) |
| `validate_cpp.py` | runs `dk.validate.run` on the C++ core and compares it to `dk/results.json`; writes `results.json` |
| `matrix_rounding.py` | the measurement behind the "built" tolerance below |
| `tests/test_cpp_core.py` | the pytest that CI runs (part of `python -m pytest -q` in `prototypes/fullstage`) |
| `results_sample_rates.json`, `results_internal_rate_proposal.json` | #74 host-rate measurements, including failed aliasing checks |
| `results.json` | committed run of `validate_cpp` (6–7 Nov 2026, this lab VM) |
| `bench.cpp`, `bench.py`, `BENCHMARK.md` | the #20 per-instance CPU benchmark: harness, runner, method and results |
| `build.py` | the compile helper shared by `validate_cpp.py`, `bench.py` and the tests |
| `alloc_hooks.h`, `bench_common.h` | the tests' allocation counting and the benchmark method, shared with the 6AS6 core's harnesses (#104) |
| `dk6as6_core.h` and the `*_6as6*` files | the 6AS6 core (#104): [README-6as6.md](README-6as6.md) |
| `test_live_6as6.cpp`, `live_ref_6as6.h`, [`RESULTS-smoothing-6as6.md`](RESULTS-smoothing-6as6.md) | #115: the 6AS6 stage's live bias and mode switching, measured as #73 |
| `bias_options.cpp`, [`RESULTS-smoothing.md`](RESULTS-smoothing.md) | #73: the bias-update options measured against a continuous reference, and the results (bias smoothing, Drive / Output ramps, drive vs aliasing) |

## What the core is

* **Fixed-size state, as in `Stage`.** It holds the 6 capacitor history states `x`, the 2 Newton unknowns (Vgk, Vak)
  and the previous solution for the #15 predictor. `x` is the deviation from the operating point's history x0
  (#70; see "Why built needs 1e-5 V" below), so silence is exactly the rest point. The matrices are fixed-size, as in `Stage.m`: A 6×6, B 6×2, C 6×2,
  D 5×6, E 5×2, F 5×2, G 2×6, H 2×2, K 2×2. They live in one trivially copyable `Coeffs` pack, together with the DC
  operating point, x0, the triode parameters, the Newton settings and the math switch. No `std::vector`, no `new`,
  no exceptions in the core. `sizeof(Stage)` is 32 kB, most of it the FIR state (27 kB before the #73 bias line);
  `sizeof(Coeffs)` is 1.3 kB.
* **Quality settings.** `HQ` 16×, `STANDARD` 8× (default) and `ECO` 4× with the 17.3 kHz small-cap pre-warp are
  `stage.QUALITY` (tested). The core owns the oversampling: the same streaming half-band FIR cascade (127 / 23 taps,
  first stage 215 taps at 44.1 kHz only, Kaiser β 9, polyphase), pad delay and decimator priming. At 8× the delay is
  116 base samples at 44.1 kHz and 72 elsewhere. See the #96 report below.
  `filt="iir"` is **not ported**: the Python stage stays the reference for the IIR resampler.
* **Same arithmetic as Python.** The triode, the solver (pnjlim, line search, best iterate) and the resampler's
  transposed direct form II (scipy `lfilter` order) do the same operations in the same order. In a build without
  FMA contraction, `solve()` and the triode currents are bit-identical to the Python functions (tested against live
  Python, below).
* **Math path.** The default is `TriodeMath::libm`, as in Python. `TriodeMath::fast` uses `../dk/fastmath.h` (#18).
  It is chosen per pack and dispatched once per block, so the libm path has no per-sample switch. The DC solve
  always uses libm. **The default stays libm**: in the full `process()` here, libm time / fast time is
  0.94–1.21× (standard 0.96–1.06×, the informal #19 run below). That is no measured justification to switch.
* **Do not build with `-ffast-math`.** The header `#error`s, because the fallback compares NaN / inf.

### Realtime protocol

| call | thread | notes |
|---|---|---|
| `prepare(fs, quality, bias, math, newton)` | non-RT, never concurrently with `process()` (a host's prepare call) | builds the pack, designs the FIR, resets |
| `request_bias(b)` / `publish(coeffs)` | any non-RT thread | builds a new pack (matrices + DC operating point) off the audio thread, then publishes it lock-free |
| `process(in, out, n)` (double or float), `process_internal`, `reset()` | the audio thread | noexcept, no allocation, no locks, wait-free |
| `set_drive(g)` / `set_output(g)` / `nonconverged_total()` | any thread | relaxed atomics, read once per block |
| `set_bias(b)` / `set_bias_ramp(seconds)` | any thread | relaxed atomics, read once per block; the audio thread ramps the bias along the bias line (below, #73) |
| `set_bias_range(lo, hi)` | non-RT, before `prepare()` | the range `set_bias()` moves in (default 0.5–2.0); `prepare()` builds the line's two end packs |

**Coefficient swap.** `TripleBuffer<Coeffs>` is a single-producer / single-consumer triple buffer with three slots
inside the `Stage` object:
1. The producer fills its back slot and publishes it with one `exchange` (acq_rel) on an atomic index that has a
   "fresh" bit.
2. At the start of each block, `process()` checks the bit. If it is set, `process()` takes the new pack with one
   `exchange` and counts it (`Stats::swaps`).
3. No slot is written while the audio thread can read it. Nothing is allocated or freed on either side. If the
   producer publishes twice before the next block, the audio thread gets the newer pack.

A `std::mutex` serialises producers only; the audio thread never touches it. A pack whose build fails is never
published (`BuildStatus::dc_nonconvergence`, `bad_argument`, `singular_matrix`), and a pack for another internal rate
is refused. On a swap, the state x and v is **kept, not reset**. Bias changes only Rk, so the companion
conductances, and with them the meaning of x, are unchanged: the stage moves from its present state to the new
operating point, as a real pot would: the absolute history x0 + x is kept, and x is re-expressed against the new
pack's x0. `reset()` goes to the active pack's operating point. This is the same as the Python reference for a swap
(`Stage.swap_bias`, used by `export_vectors._run_case`: new matrices and operating point, keep x0 + x and `v`). Drive and
output are not smoothed in the core (the plugin wrapper ramps them, #91). A `request_bias()` swap jumps the matrices at a
block boundary and clicks; `set_bias()` does not (next paragraph).

**Bias smoothing (#73).** Bias changes only Rk, so by Sherman–Morrison every matrix of a pack is affine in one scalar of
Rk: the packs of all biases lie on a line, and the two packs `prepare()` builds at the range ends give the exact
matrices at any bias in between (`detail::BiasLine`, 7.9e-13 relative to `build_coeffs`). The operating point is not
needed: the deviation form is exact for any reference currents i0 once x0 is re-solved for them (`detail::rereference`,
a 6×6 LU). So `set_bias(b)` moves the stage there on the audio thread, one exact pack per base sample over
`set_bias_ramp()` seconds (default 20 ms), keeping the absolute history as a swap does, with one warm-started DC solve at
the end of the ramp to come to rest at x = 0. No `build_coeffs`, no lock and no allocation on the audio thread; nothing
at rest. A full-range move steps by at most 0.119 mV in silence and 9.30 mV with an 8 V sine against a continuous
reference, against 61 mV–7.35 V for a `request_bias()` swap; the outputs are the same for host blocks of 16, 64 and
512. Method, options compared and limits: [RESULTS-smoothing.md](RESULTS-smoothing.md).

**Denormals.** `process()` and `process_internal()` hold a `ScopedFlushDenormals`. On x86 it sets MXCSR FTZ (bit 15)
and DAZ (bit 6); on AArch64, FPCR.FZ (bit 24). On scope exit it restores the caller's mode (RESEARCH-numerics.md c).
Elsewhere it is a no-op, and `active()` is false.

**Non-convergence (#7).** `solve()` carries `dk/solver.py`'s contract and comments. At the iteration cap it returns
the best finite iterate, i.e. the one with the smallest finite ‖F‖∞ (the warm start counts), flagged. A NaN / inf
iterate never wins. The stage keeps that iterate as the sample's state and counts it in `Stats::nonconverged`,
`Stats::nonconv_block` (last call) and `nonconverged_total()` (atomic, for the UI thread). Python warns on each
call; the C++ core only counts, and the host polls the counters. The DC solve has no state to fall back on, so it
fails the build instead.

**NaN / inf audio and out-of-range gains (#137, the 6AS6 core's rule from #104).** Python has no such guard; the
core adds one. NaN / inf input samples, checked after the drive gain (a finite sample times a finite gain can
overflow), are replaced by 0 and counted (`nonfinite_inputs`). `set_drive()` / `set_output()` ignore a non-finite
gain, so the last finite one stays. If the state still goes non-finite (a finite input far outside any signal, such as
the largest double), that sample outputs 0 and the state goes back to the active pack's operating point with the
resampler cleared (`recoveries`). This is realtime-safe and needs no `reset()`. An output sample whose gained value
does not fit the destination type (double or float) is written as 0 and counted (`nonfinite_outputs`); the state is
not touched. `process_internal()` applies the same input and state rule. A `set_bias_ramp()` length that is NaN,
inf, negative or over the cap is clamped before `lround`. None of this changes a sample whose input, state and output
are finite: the old and new headers give byte-identical outputs, Vgk, states and stats on the validated paths.
`test_nonfinite_recovery` (mono, libm and fast, every quality) and `test_stereo_nonfinite` check it.

## Stereo (#21)

`dkcore::StereoStage` processes left and right as the two lanes of one 2 × double SIMD kernel. Both channels use
one shared coefficient pack, since the matrices are the same for both. Drive and output gain are per channel
(`set_drive(l, r)`, `set_output(l, r)`; the one-argument forms set both). The API, threads and realtime rules are
`Stage`'s:
- `prepare` / `request_bias` / `publish` / `latest` act on both channels. That plumbing now lives in
  `detail::StageBase`, shared by both classes.
- `process(inL, inR, outL, outR, n)`, double or float. No allocation, locks or syscalls.
- The same `ScopedFlushDenormals`.
- NaN / inf inputs are replaced and counted per channel, non-finite gains are ignored per channel, and a non-finite
  state recovers per channel: `ResamplerT::reset_lanes()` clears and re-primes only that lane, so the other channel
  carries on untouched and each channel still equals a mono `Stage` (`test_stereo_nonfinite`).
- `stats(ch)` gives the per-channel `Stats`. `nonconverged_total()` counts both channels.
- `sizeof(StereoStage)` is 45 kB; two `Stage`s take 55 kB.

**The wrapper (`dkcore::simd`).** `V2` holds the values and `M2` the per-lane masks. There are three versions:
- **AArch64:** NEON `float64x2_t`.
- **x86 (GCC / clang):** SSE2 `__m128d`. No AVX: two lanes are all the problem has, and AVX's 4 lanes would need
  two stereo pairs.
- **Elsewhere, or with `-DDKCORE_SIMD_SCALAR`:** a struct of two doubles, which any C++17 compiler builds.

The native types keep `+ - * /` as built-in operators. Only the masks, select, abs and compares are wrapper
functions over intrinsics.

**Each lane does exactly the mono operations, in the mono order.** `Triode2`, `solve2` and `StereoStage::tick` are
`Triode`, `solve` and `Stage::tick` written with `V2` for `double`: the same expression trees, with branches turned
into per-lane selects. The FIR resampler is the same template (`ResamplerT<double>` is the mono `Resampler`,
`ResamplerT<V2>` the stereo one).
- With `TriodeMath::libm`, exp / log1p / pow and pnjlim run per lane, as scalar calls to the very same functions
  (`PerLane<LibmMath>`). There is no vector libm, so libm keeps those bits.
- With `TriodeMath::fast`, the default is the vector path (`LaneMath::vector`, `VecFastMath`): `dk/fastmath.h` on
  both lanes at once ("Vector maths (#67)" below). `set_lane_math(LaneMath::per_lane)` selects the #21 scalar-per-lane
  fast path, which is the bit-exact reference against two mono fast `Stage`s.
- The SIMD work is therefore everything else: the matrices, the Jacobian and Newton step, the residuals, the line
  search arithmetic and the resampler.

**Per-lane Newton.** The lanes may need different iteration counts, and each must stop where mono stops. Both lanes
iterate in lock step under an "active" mask:
- When a lane converges, its iteration count is recorded and the lane is **frozen**: every later update to it is
  `select(active, new, old)`.
- The line search is masked the same way: a lane leaves the halving loop when its own trial is accepted.
- The loop ends when both lanes have converged, or at the cap. A lane still active at the cap returns its best
  iterate, flagged (#7), as mono does.

So each lane's result, iteration count and flag are mono's, and the per-channel `Stats` are identical. The price
is that a sample costs max(itL, itR) iterations of both lanes. Freezing was chosen over running each lane to its own
count in scalar code because it keeps one code path and no per-lane branches. On the M1 (BENCHMARK.md, "Stereo SIMD
results") one StereoStage costs 1.25–1.35 × one mono Stage with fast math and 1.57–1.67 × with libm, i.e.
0.63–0.83 × two mono Stages. That run cannot separate the max(itL, itR) share; the per-lane scalar libm calls are
the larger visible cost.

**Exactness.** Stereo equals two mono `Stage`s bit for bit wherever the build contracts (FMA) the scalar and the
vector code at the same places:
- **No contraction at all:** `-ffp-contract=off`, or a build without FMA instructions. `test_core` and `bench`
  report `fma` from `__FMA__` / AArch64, and the tests decide from that report, not from the flags. CI's ubuntu
  GCC contracts at plain `-O2`, below.
- **clang's per-expression contraction on the native types.** It fuses `a*b + c` in a vector expression exactly
  where it fuses it in the same scalar expression. Checked on Apple clang 17: scalar `fmul`+`fmadd`, vector
  `fmul.2d`+`fmla.2d`.

It is not guaranteed in two cases:
- **The struct fallback with contraction on.** Its operators are functions, so nothing is fused, while mono is.
- **GCC's default `-ffp-contract=fast` with FMA available** (e.g. `-march=x86-64-v3`). GCC fuses after
  optimisation, and the scalar and vector code can come out differently.

Then the arithmetic is the same and only the rounding differs. That is the situation `TOL_PINNED_ABS` already
bounds between builds (same pack, same per-sample code: 1e-9 V, measured 2.7e-11 V), so it is the stereo
tolerance too, with `TOL_ITER_FRAC` for the Newton statistics.

| build (measured 12 Nov 2026) | SIMD | stereo vs 2 × mono |
|---|---|---|
| Apple clang 17, M1: `-O2`, `-O3`, `-O2 -ffp-contract=off` | neon | bit-exact |
| Apple clang 17, M1: `-O2 -ffp-contract=off -DDKCORE_SIMD_SCALAR` | scalar | bit-exact |
| Apple clang 17, M1: `-O2 -DDKCORE_SIMD_SCALAR` (contraction on) | scalar | 3.6e-12 V worst; solver lanes 69 % bit-equal, 8.9e-16 worst, iteration counts all equal |
| Apple clang 17, `-arch x86_64` under Rosetta 2: `-O2`, `-O2 -DDKCORE_SIMD_SCALAR`, `-O2 -march=x86-64-v3` | sse2 / scalar / sse2 | bit-exact |
| GCC on ubuntu x86-64 (CI): `-O2 -ffp-contract=off`, SIMD and scalar | sse2 / scalar | bit-exact (asserted) |
| GCC on ubuntu x86-64 (CI): `-O2`, `-O3`, scalar `-O2` | sse2 / scalar | within tolerance: 1.3e-13–4.8e-13 V, iteration counts identical (first CI run; that toolchain contracts at plain `-O2`) |
| GCC on ubuntu x86-64 (CI): `-O2 -march=x86-64-v3` | sse2 | within tolerance |

Mono output is unchanged by #21. A bit hash of mono `process()` output, internal Vgk, float I/O, state and stats
over 60 configurations, plus the resampler alone, is identical to main at `-O0`, `-O2`, `-O3` and
`-O2 -ffp-contract=off` (scratch check, not committed).

**Parity tests** (`test_core stereo`, also part of the full `test_core` run). Each check compares one `StereoStage`
with two independent mono `Stage`s: output, per-channel `Stats` (iterations, histogram, non-converged, swaps,
non-finite inputs) and final state.
- Every vectors case (all three settings, libm and fast, bias 1.5, the live bias swap, forced non-convergence, drive
  and output) runs three ways:
  - L = R;
  - L ≠ R: R is the left input reversed, plus a tone that gets loud halfway, with NaN / inf samples;
  - L ≠ R with R's drive × 2.5 and output × 0.4, in ragged blocks of 37.

  That is 42 runs. In 29 of them the two lanes' iteration histograms differ, so the masking is exercised.
- A capped Newton (3 iterations): the loud lane falls back (#7) while the quiet one converges.
- `solve2` against `solve`, lane by lane: the 146 vector problems (pnjlim, line search, caps) plus 4000 random hard
  problems, paired, 8292 lanes in total. libm and fast math.
- Float I/O, in place, an unprepared stage, DC non-convergence, MXCSR restore (x86), and 0 allocations.

The output prints `stereo_exact`. `test_stereo_parity` (pytest) runs it in six builds:
- SIMD and forced scalar, with and without `-ffp-contract=off`;
- `-O3`, the bench flags;
- `-march=x86-64-v3` on x86.

It asserts the SIMD path in use (neon / sse2 / scalar), and `stereo_exact == 1` wherever exactness is guaranteed
(above). Mutation check (by hand, 12 Nov 2026):
- Caught: halving lanes that never leave the line search, and converged lanes that stay active. Both fail the
  tolerance.
- Caught by `stereo_exact` only: no freeze of a converged lane's v. The lane moves by less than tol_v.
- Not caught, and removed: an `act &` mask on the best-iterate update. Dead logic: best is only read for lanes that
  are still active at the cap.

## Vector maths (#67)

With `TriodeMath::fast`, `StereoStage` defaults to `LaneMath::vector`: the stereo kernel evaluates the fast triode
maths on both lanes at once (`VecFastMath`). `set_lane_math(LaneMath::per_lane)` (any thread, read once per block
like the gains) selects the #21 path above, which is also the bit-exact reference against two mono fast `Stage`s.
With `TriodeMath::libm` the setting changes nothing: there is no vector libm, so libm keeps the per-lane calls.
Mono `Stage` is not touched (its output hashes are identical to main at `-O0`, `-O2`, `-O3`,
`-O2 -ffp-contract=off` and x86-64 `-O2`, 13 Nov 2026, scratch check, not committed; the same hash covers the
per-lane stereo path).

**What it is.** `dk/fastmath.h` (#18) vectorised lane-wise: the same algorithm, tables, constants and expressions
as `fm_exp`, `fm_log1p` and `fm_pow`, with `V2` for `double` and a 2 × 64-bit integer vector for the bit tricks
(GNU vector extensions on both NEON and SSE2). The table lookups are two scalar loads per table (neither NEON nor
SSE2 has a gather). Nothing new was fitted and nothing third-party is used. This was chosen over new vector
polynomials because the fastmath kernels already have tested bounds against libm (#18, #60 / #61) and a Python
twin, and because each lane then performs `FastMath`'s operations in `FastMath`'s order: the vector path gives the
scalar fast path's bits wherever the build contracts the two alike (the rule of "Stereo" above), so the stereo
output can equal two mono fast `Stage`s exactly.
- **Outside the fast domain** (any lane: NaN, ±inf, ≤ 0, subnormal, exp's x outside [EXP_LO, EXP_HI] =
  [−708.39, 709], log1p's e outside (0, 1], pow's s not a positive normal) the call goes to the scalar `fm_*` on each
  lane, which is libm there, exactly as mono. That fallback is out of line and marked cold, so the fast path is small
  enough to be inlined. The stage never reaches it (`dk/fastmath_domain.json`).
- **The step limiter (pnjlim)** is compares and selects on both lanes. Its log is needed only for a limited step;
  then `std::log` runs per lane on the lanes that use it, mono's call and mono's bits.
- **The scalar fallback** (`-DDKCORE_SIMD_SCALAR`, or no NEON / SSE2) has no vector unit, so there `VecFastMath`
  is `fm_*` per lane; pnjlim is still the select form.
- Realtime: no allocation, locks or syscalls (counted in the parity runs: 0), the same `ScopedFlushDenormals`. Inside
  the fast domain every result is a normal double, as in the scalar fast path.

**Measured error against libm** (`test_core vecmath`, part of `test_core` and `test_core stereo`; Apple clang 17,
macOS 15.6.1 libm, M1, 13 Nov 2026). Grids of 400 000 points (half regular, half pseudo-random; geometric for
log1p / pow), both lanes carrying different points. They cover the arguments the stage actually passed in every
`dk.validate` run of every setting and drive (`dk/fastmath_domain.json` "ranges", rounded outwards; pytest checks
the cover), and exp also over its whole fast domain. ulp = the distance in representable doubles to libm's result
(libm is not exactly rounded either, so this is against libm, not against the true value).

| function | grid | stage's recorded range (`fastmath_domain.json`) | max relative error | max ulp | asserted |
|---|---|---|---|---|---|
| exp(x) | x ∈ [−200, 1] | −183.49 … 0.0417 | 3.87e-13 | 3474 | ≤ 1e-12 rel, ≤ 8000 ulp |
| exp(x), full fast domain | x ∈ [−708.39, 709] | — | 3.87e-13 | 3474 | same |
| log1p(e) | e ∈ [1e-70, 1] | 2.24e-60 … 0.99999598 | 9.23e-14 | 800 | ≤ 3e-13 rel, ≤ 8000 ulp |
| pow(s, 1.26) | s ∈ [1e-20, 2] | 1.45e-17 … 1.0336 | 3.97e-13 | 3531 | ≤ 1e-12 rel, ≤ 8000 ulp |
| pow(s, 1.314) | s ∈ [1e-70, 1] | 2.26e-61 … 0.216 | 4.18e-13 | 3588 | ≤ 1e-12 rel, ≤ 8000 ulp |

These are the scalar kernels' figures (dk/fastmath.py `BOUND`: measured 3.87e-13, 9.21e-14, 3.97e-13, 4.21e-13
against glibc). The relative bounds asserted are that `BOUND`; the ulp bound is the measured worst with about
2.2 × margin. Each lane was also bit-equal to the scalar `fm_*` on every grid point in the exact builds below. CI
asserts the same bounds against glibc's libm on x86-64 (it does not print the values). They are measured bounds,
not proofs.

**Edges** (`test_core vecmath`): 33 special and boundary values (NaN, −NaN, ±inf, ±0, ±subnormal, ±DBL_MIN and its
neighbour, ±DBL_MAX, 1 and its neighbours, EXP_LO / EXP_HI and their neighbours, 709.8, 710, −745, −746, −1e4, ...),
every pair of them in the two lanes, all four functions (pow with both exponents), with and without FTZ / DAZ:
17 424 lane results. A lane whose call left the fast path must give the scalar `fm_*`'s bits (NaN for NaN), and
outside the fast domain that equals libm's (checked without FTZ). An in-domain pair is bit-equal in the exact builds
and within 2 × the bound otherwise. pnjlim: 22 898 lane pairs on a grid of steps (10 374 of them limited, both
branches, NaN / inf), bit-equal to the scalar `detail::pnjlim` in the exact builds, within 1e-14 relative otherwise.

**Parity** (`test_core stereo`): the 14 vectors cases (eco / standard / hq; 0.05, 2 and 8 V sines, the 4 V burst,
noise, drive / output gains, bias 1.5, the live bias swap, forced non-convergence), each run with fast math as
L = R, L ≠ R, and L ≠ R with other gains in ragged blocks, plus the capped-Newton case: 43 `StereoStage`
(`LaneMath::vector`) runs against two mono fast `Stage`s, comparing output, per-channel `Stats` and final state
(in 29 of them the lanes' iteration histograms differ). Also `solve2<VecFastMath>` against `solve<FastMath>` lane by
lane on 8292 lanes (the hard vector problems and 4000 random ones). Tolerance where not bit-exact: `TOL_STEREO_ABS`
(1e-9 V) and `TOL_ITER_FRAC`, as for the reference, for the same reason (the same arithmetic, other rounding).
`vector_exact` reports whether every comparison of the vector path (maths grids, edges, pnjlim, solver, stage) was
bit-equal; `test_stereo_parity` asserts it on the same builds as `stereo_exact`.

| build (measured 13 Nov 2026) | SIMD | vector path vs 2 × mono fast |
|---|---|---|
| Apple clang 17, M1: `-O2`, `-O3`, `-O2 -ffp-contract=off` | neon | bit-exact |
| Apple clang 17, M1: `-O2 -ffp-contract=off -DDKCORE_SIMD_SCALAR` | scalar | bit-exact |
| Apple clang 17, M1: `-O2 -DDKCORE_SIMD_SCALAR` (contraction on) | scalar | 8.2e-12 V worst; solver lanes 67.7 % bit-equal; iteration counts equal |
| Apple clang 17, `-arch x86_64` under Rosetta 2: `-O2`, `-O2 -DDKCORE_SIMD_SCALAR`, `-O2` and `-O3 -march=x86-64-v3` | sse2 / scalar / sse2 | bit-exact |
| GCC on ubuntu x86-64 (CI) | sse2 / scalar | see the PR's CI run (asserted: exact with `-ffp-contract=off`, else within tolerance) |

**Kernel iterations.** `StereoStage::kernel_iterations()` counts what the 2-lane kernel actually ran: per internal
sample max(itL, itR), summed since `reset()`. The parity runs check it lies between max(iterations L, R) and their
sum, and equals them when both lanes get the same signal. The bench reports it as `newton_mean_max`, next to both
channels' means (BENCHMARK.md).

**The #21 "libm spill" hypothesis** (static disassembly, Apple clang 17 `-O3`, M1; not a counter measurement). In
`solve2<PerLane<LibmMath>>` everything is inlined into one 909-instruction function with 48 libm call sites (16 exp,
16 log1p, 16 pow) plus 4 log. It stores 76 and reloads 149 128-bit q registers to the stack: AAPCS64 preserves only
the low 64 bits of v8–v15 across a call, so live 2-lane values are spilled around the calls. Mono
`solve<LibmMath>` (469 instructions, 20 exp / log1p / pow call sites plus 2 log) spills 35 / reloads 46 64-bit d registers and no q
registers. So the static code agrees with the hypothesis; how many of those spills execute per sample, and what they
cost, was not measured. `solve2<VecFastMath>` has no libm call on its fast path (only the cold fallback and pnjlim's
rare log); it still stores 45 / reloads 83 q registers, around its out-of-line calls to `Triode2::currents`, which
clang does not inline (as it does not inline `Triode<FastMath>::currents` into mono `solve`). Forcing that inline was
tried: −0.6 % cycles for the vector path in an informal run, so it was not kept.

**Cost** (official M1 run, BENCHMARK.md "Vector-maths stereo results (#67)"): with `LaneMath::vector` one
StereoStage costs 1.13–1.21 × one mono fast Stage (0.57–0.61 × two), against 1.27–1.35 × for the per-lane path in the
same run. The kernel ran 1.00–1.07 × the left channel's Newton iterations. The ~1.1 × goal of #67 is not met.

## Tests and tolerances

`python -m pytest -q cpp/tests` (from `prototypes/fullstage`, ~40 s, 18 tests) compiles `test_core.cpp` with `$CXX`,
else `g++` / `c++` / `clang++`. Without a compiler it skips, except under CI (`CI` set), where it fails. GitHub's
ubuntu runners have g++, so the existing `test (fullstage)` job runs these tests with **no `ci.yml` change**.

| test | what it proves |
|---|---|
| `test_core_vectors` (`-O2`) | every check in `test_core.cpp` against `vectors.txt` (below), plus allocation, FTZ, swap, fallback, block-size invariance, float I/O, bias smoothing (#73: line exactness, 18 full-range moves against the continuous reference with stated limits, block sizes 16 / 64 / 512, stereo) |
| `test_core_vectors_fma` | the same with `-O2 -march=x86-64-v3` (FMA contraction; x86-64 only) |
| `test_swap_tsan` | the threaded swap test under `-fsanitize=thread`: no race reported (skips only if TSan cannot start) |
| `test_bit_exact_solver` / `_triode` | `solve()` on the vector rows + 2000 random hard problems, and the currents (libm, currents_only, fast) on 3000 random points, equal **bit for bit** to the live Python functions on the same machine (`-O2 -ffp-contract=off`) |
| `test_vectors_are_fresh` | the committed `vectors.txt` still matches what the Python stage produces now |
| `test_validate_reproduced[hq/standard/eco]` | `dk.validate.run` on the C++ core reproduces `dk/results.json` within `validate_cpp.LIMITS`, and every `pass_vs_dz` criterion holds |
| `test_stereo_parity[...]` | `StereoStage` = two mono `Stage`s (section "Stereo"), six builds; bit-exact where guaranteed. The same for the vector maths (#67), plus its error bounds against libm on grids covering `dk/fastmath_domain.json` |
| `test_bias_options_smoke` | `bias_options.cpp` (#73) builds and runs one move; the bias line beats every other option (no timing) |
| `test_bench_smoke` / `test_bench_records` | `bench.cpp` (#20, #21, #67) builds and runs all 126 configurations once on 512 samples, with bit-identical output across passes and s2 = v2 = x2 on exact builds (no timing checked); every committed `bench_*.json` is complete (the #20 72-row, #21 108-row or #67 126-row schema) |

**Vectors** (`export_vectors.py`; tolerances in `test_core.cpp`). The tolerances were set from the worst error measured
over four x86-64 builds: gcc 14 `-O0`, `-O2`, `-O2 -march=x86-64-v3` and `-O3 -march=native`. A fifth run nudged
every libm result by ±1 ulp, to stand in for another libm, and did not change the stage numbers.

| vectors | metric | measured worst | tolerance |
|---|---|---|---|
| FIR taps (127, 23) | abs | 1.1e-16 (1 ulp) | 1e-14 |
| matrices A..K, op point, nodes, x0 (4 packs) | max \|ΔM\| / max \|M\| | 9.4e-13 | 1e-11 |
| triode currents, 60 points | per column / its max | 0 (bit-equal) | 1e-13 |
| `solve()`, 146 problems incl. pnjlim / 5-halving edge cases | V; currents relative | 0 (bit-equal; FMA build 3.2e-15) | 1e-12 |
| resampler up / down, os 4 / 8 / 16 | / max \|out\| | 1.1e-15 | 1e-13 |
| stage on the **Python pack** ("pinned"), 14 cases + internal | abs V | 2.7e-11 | 1e-9 |
| stage on the **C++-built pack** ("built"), the same | abs V | 7.7e-7 | 1e-5 |
| Newton iteration sums / histograms | fraction | 0 (identical) | 1e-3 |

The 14 cases cover:
- all three settings;
- sines at 0.05 / 2 / 4 / 8 V, a 4 V burst, uniform noise, and drive 2.5 with output 0.4;
- bias 1.5, and a live bias swap 1 → 1.5 at sample 240;
- fast math;
- forced non-convergence (1 iteration, zero tolerance) for 240 samples, then the defaults.

Each case is 10–20 ms.

*Why "built" needs 1e-5 V.* The C++ 10×10 inverse (Gauss–Jordan) and numpy's LAPACK round the matrices differently,
by ~1e-13 relative. The "out" rows of D and F hold entries of ~7.5×10⁴ that cancel to volts, and the slow
coupling-cap modes integrate any difference. `python -m cpp.matrix_rounding` measures this at standard over the
10 ms vectors:
- **Python vs Python with the exact matrices**: 2.5×10⁻⁷ V. This is Python's own rounding floor. The exact matrices
  are built with `fractions.Fraction` from the same double inputs.
- **C++ vs Python**: 3.2×10⁻⁷ V.
- **C++ vs Python with the exact matrices**: 6.9×10⁻⁸ V.

The C++ matrices are as close to exact as numpy's, or closer (A: 6.5e-14 vs numpy 2.3e-13). With Python's matrices
loaded ("pinned"), the per-sample code agrees to 2.7×10⁻¹¹ V. So the pinned tolerance (1e-9 V) is the one that
catches a change in the per-sample code. The built tolerance (1e-5 V, i.e. −140 dB re 100 V) checks the whole core
end to end.

The numbers above are from before #70, when the state was the absolute capacitor history. Most of that error was
not in the signal. The constant HT = 300 V and the bias currents went through the discretised map's slow modes
((I − A)⁻¹ ~ fs·τ), so the matrix rounding left a residual DC gain from HT to "out" (−8.0×10⁻⁹ at hq with numpy on
Accelerate). Silence then settled 1.6 µV off the operating point at hq, with the sign and size set by the BLAS/LAPACK
rounding. The state now runs as the deviation from the DC operating point (`Stage._rest`; `p_dc`, `y_dc` and x0 in
`Coeffs`), so only the signal sees the matrix rounding. On the Apple M1 (numpy 2.5.4 on Accelerate, Apple clang 17
`-O2`), `python -m cpp.matrix_rounding` gives:
- **Python vs Python with the exact matrices**: 7.6×10⁻¹¹–2.3×10⁻⁹ V (main before #70, same machine: 2.5×10⁻⁷ V).
- **`test_core`**: built 5.2×10⁻⁹ V and pinned 1.3×10⁻¹¹ V worst, and silence 1.2×10⁻¹³ V at hq (`test_silence`).

The tolerances stay as they are.

**`dk/results.json` reproduced** (`validate_cpp.py`, `results.json`). Every time-domain number comes from the C++
`process()`: H1–H5, THD, burst, Newton iterations. The small-signal numbers come from the C++ matrices and operating
point; the analysis code (`dk/linear.py`, the resampler's analytical response) stays Python. Worst |C++ − Python|
over hq / standard / eco:

| quantity | measured | limit | CRIT it belongs to |
|---|---|---|---|
| operating point (relative) | 0 | 1e-9 | 1e-3 |
| AC deviations (all reported numbers) | 8.8e-9 dB | 1e-6 dB | 0.1 dB |
| H2–H5 above −90 dBc | 5.5e-8 dB | 1e-5 dB | 0.1 dB |
| H1 amplitude / THD (relative) | 7.1e-10 / 3.0e-9 | 1e-7 / 1e-6 | — |
| burst Vgk rest / min / trajectory | 5.1e-9 V | 1e-6 V | 0.5 % / 1 % / 0.5 % |
| burst t_min, recovery τ | 0 / ≤ 7.0e-9 (tail τ, #124; the padded crossing read 0) | 1e-9 s / 1e-6 | — |
| Newton histograms (every run) | identical | 1e-4 | — |

Every `pass_vs_dz` criterion holds for the C++ core in all three settings. Harmonics below the −90 dBc test floor
agree to 7.2e-5 dB (reported, not asserted).

**Allocation.** `test_core.cpp` replaces global `operator new` / `delete` in every form. On glibc it also interposes
`malloc` / `calloc` / `realloc` / `free` / `memalign` / `aligned_alloc` / `posix_memalign`, forwarding to glibc's
`__libc_*` entry points. Both count while a flag is set, and every `process()` / `process_internal()` call in the
tests runs with the flag set: 0 allocations over all cases, the NaN-input block, the non-finite recovery tests and
float I/O. `request_bias()`
(the producer side) also allocates nothing.

**Mutation check** (by hand, 6 Nov 2026; each a one-line change to `dk_core.h`). Caught:
- Newton tol_v 1e-6 → 1e-5 (iteration counts);
- no predictor;
- Kaiser β 9 → 8.9;
- Rgs 68 → 68.1 kΩ;
- the eco pre-warp constant 17300 → 17000 Hz;
- returning the last iterate instead of the best (NaN test);
- LS_MAX 10 → 5 (solver vectors);
- pnjlim threshold 2 VT → 3 VT (`test_bit_exact_solver` only: it changes the Newton path, not the root).

Not caught, and harmless: the DC start Vak 200 → 150 V, which converges to the same operating point.

**Portability.** It runs and is tested only on x86-64 Linux (glibc). With clang + libc++ (zig 0.17.1), `-Wall -Wextra
-pedantic` compiles clean for x86_64-linux, aarch64-linux, aarch64-macos and x86_64-windows. The AArch64 objects
contain the FPCR read, set and restore. None of those targets were run.

## Speed: the informal #19 run (not the #20 benchmark)

The per-instance benchmark of #20 is [`BENCHMARK.md`](BENCHMARK.md) (`bench.cpp`, `bench.py`). The numbers below
are the earlier informal run, kept for history: the `test_core bench` mode, which #20 removed together with its
`bench.json` (both in git at 70ceacc). They are not comparable with `BENCHMARK.md`, whose signal, flags and method
differ.

`test_core bench`: `process()` on 1 s of a 1 kHz sine at 48 kHz, blocks of 64, median of 7 runs.
gcc 14.4 `-O2`, one core of the lab VM (Intel Xeon, shared; load average 0.3–0.8). The range is over three runs on
6–7 Nov 2026; the committed JSON is the last run.

| setting | libm, ns / base sample | realtime × (one channel) | libm time / fast time |
|---|---|---|---|
| hq 16× | 5610–7060 | 3.0–3.7 | 0.94–1.21× |
| standard 8× | 2980–3640 | 5.7–7.0 | 0.96–1.06× |
| eco 4× | 1550–2080 | 10–13.5 | 1.00–1.09× |

At standard, the stage alone (Newton + matrices) is ~3.0 µs of ~3.3 µs per base sample, ~375 ns per internal sample
at 2.29 iterations. The resampler is ~0.24 µs, ~7 %: it still multiplies the half-band's ~1e-17 "zero" taps, so the
arithmetic stays the Python order. The Python stage takes 6.4 s per second of audio at standard (dk/RESULTS.md);
the C++ core takes 0.14–0.18 s (about 40× less).

## Host sample rates (#74, 18 Nov 2026)

Historical #95 measurements with the original 127-tap first FIR. The #96 change below supersedes the 44.1 kHz
DSP, aliasing policy and latency; these committed JSONs retain the original evidence.

`python -m dk.sample_rates --backend cpp` uses the existing `validate_cpp.CppStage` adapter at the requested
base rate: actual C++ `process()` for harmonics, burst and aliasing, C++ coefficients for analytical small signal.
Full reference checks and offset sweeps are mono, FIR / libm, double precision. Fixed **HQ 16× / standard 8× /
eco 4× + 17.3 kHz pre-warp** at every rate; no core behavior changed.
`results_sample_rates.json` contains the full per-setting data and 19-tone offset sweeps at 2 / 8 V.
The existing DZ ngspice reference, `validate.CRIT`, #70 1e-9 V rest tolerance and 48 kHz `LIMIT_DBC` stay unchanged.

Worst over the three settings at each rate: AC and tested H2–H5 in dB (both limits 0.1); burst shift / τ /
trajectory error in % (limits 0.5 / 1 / 0.5); rest is the first 100 ms maximum in volts. Burst values are the
committed records rescored: the shift at 29.0 ms (#167) and the tail τ (#124); the 44.1 / 88.2 / 176.4 kHz rows are
#171's reruns with the exact one-period cycle mean (before #171 they read 0.0698 / 0.0129 / 0.0168,
0.0078 / 0.0044 / 0.0057 and 0.0061 / 0.0007 / 0.0032 %). Before #167 the shift column read
0.0977 / 0.0308 / 0.0355 / 0.0075 / 0.0272 / 0.0018 %, the 30.0 ms straddle, and before #124 the τ column read
0.0622 / 0.0408 / 0.0178 / 0.0204 / 0.0067 / 0.0051 %, the padded crossing.

| host kHz | AC chain dB | H2–H5 dB | burst % | rest V | failed aliasing checks |
|---|---|---|---|---|---|
| 44.1 | 0.06359 | 0.019561 | 0.0295 / 0.0129 / 0.0092 | 0 | hq 2V, standard 2V, standard 8V, eco 2V |
| 48 | 0.05380 | 0.016495 | 0.0251 / 0.0107 / 0.0078 | 1.22e-13 | none |
| 88.2 | 0.01547 | 0.004900 | 0.0077 / 0.0028 / 0.0026 | 0 | none |
| 96 | 0.01320 | 0.004171 | 0.0065 / 0.0023 / 0.0022 | 1.37e-13 | none |
| 176.4 | 0.00425 | 0.001357 | 0.0020 / 0.0007 / 0.0008 | 2.29e-13 | none |
| 192 | 0.00360 | 0.001180 | 0.0017 / 0.0006 / 0.0009 | 0 | none |

All operating-point, stage/chain small-signal, harmonic, burst and rest criteria pass. The 44.1 kHz aliasing
failures are recorded, not waived; the multi-rate validator deliberately returns 1. The 48 kHz sweep reproduces
the baseline. All 18 C++/Python reference-result comparisons pass the existing `validate_cpp.LIMITS`: worst AC
difference 1.26e-7 dB, tested-harmonic difference 9.12e-8 dB, burst voltage difference 5.00e-9 V; Newton
histograms and burst/recovery times match exactly. The largest total-dBc difference over 684 sweep points is
6.48e-6 dB, with identical acceptance verdicts. New native `test_core rates` prepares and processes every listed
rate with every quality,
mono/stereo, libm/fast, silence and 8 V driven blocks; it checks finite output, convergence, latency,
allocation-free processing and mono/stereo agreement with existing tolerances.

The [DK host-rate report](../dk/RESULTS.md#host-sample-rates-74-18-nov-2026) gives Python/C++ tables,
pre-warp optimisation, aliasing attribution and limitations. `results_internal_rate_proposal.json` measures
an **unimplemented** alternative: 8 / 4 / 2 at 88.2 / 96 kHz, 4 / 2 / 2 at 176.4 / 192 kHz, eco still pre-warped
at 17.3 kHz. That proposal passes reference/rest checks, but fails standard / 8 V and eco / 2 V at 88.2 kHz,
and standard / 8 V at 176.4 kHz. Keep the fixed policy; selective reductions at 96 / 192 kHz need further
Python validation and a decision about eco's minimum factor 2 (same internal cost as standard at those highest
rates). There are no CPU measurements or new high-rate 64× references here. Full new-rate IIR/fast-math sweeps,
other platforms, demo renders and live host rate transitions remain unverified.

**Latency:** HQ / standard / eco report **73 / 72 / 69 base samples** at every tested rate. Those counts correspond
to different milliseconds at each rate (table in the DK report); the host must query `latency_samples()` after
prepare. A later factor mapping would also change the count (factor 2: 63 samples). Fixed factors make internal
sample counts scale with host rate (2× at 96 kHz, 4× at 192 kHz relative to 48 kHz); those are arithmetic counts,
not benchmark results.

Local verification: `python -m pytest -q dk/tests cpp/tests -k 'not bench_smoke'` → **227 passed, 2 skipped**
(x86-only builds on arm64), **1 deselected** (the timed benchmark smoke test). This runs the new native rate tests
inside the normal vector harness. The existing 48 kHz FIR/IIR aliasing guard and baseline ratchet also pass.
No benchmark was run. The multi-rate validator's nonzero exit is the recorded 44.1 kHz aliasing failure,
with no C++/Python reproduction failures. Ruff 0.17.3 passes with the unchanged configuration.

## 44.1 kHz FIR and aliasing policy (#96)

At **44,100 Hz** the shared `first_fir_taps(fs)` rule selects **215 taps** instead of 127 (since #214 also at every
rate from 44.1 up to 48 kHz; below).
Later stages stay 23 taps, Kaiser β stays 9, and the Python design selects the same geometry. A full
27-length / 19-tone HQ+standard 2 V sweep selects the shortest length retaining the original 3 dB margin;
159 taps passes the absolute limits but its worst tone moves to 8,037 Hz and leaves 1.91 dB. See
[the #96 report](../dk/RESULTS.md#441-khz-aliasing-96) and `../dk/results_issue96_taps.json`.

`ResamplerT::prepare(os, fs_base)` requires an explicit rate. `fir_geometry(os, fs_base)` is the single pure
geometry calculation for the resampler and plugin latency reporting; no runtime filter design occurs in a
latency query. HQ / standard / eco report **117 / 116 / 113 base samples** at 44.1 kHz, **+44 samples
(0.99773 ms)** versus 127 taps. Since #214 the same 117 / 116 / 113 apply at every rate below 48 kHz (each runs the
215-tap stage; below); at 48 kHz and above the original 73 / 72 / 69 remain. The factors and eco pre-warp
stay 16 / 8 / 4 and 17.3 kHz.

**Rates without their own design (#214).** Before #214 the match was exact, so every rate but 44,100 Hz ran the
127-tap 48 kHz stage, whose band edges do not fit a rate below 48 kHz. Since #214, `first_fir_rate(fs, design)`
(`dk/resample.py` `first_stage_rate`, the same rule) picks the highest design rate at or below the host rate: a
half-band designed at rate r has its passband edge at 20 kHz × fs / r and its stopband edge at (r − 20 kHz) × fs / r,
so it fits fs's own edges (20 kHz, fs − 20 kHz) exactly when fs ≥ r. So 44,100–47,999 Hz run the 44.1 kHz stage
(215 taps; k140 219), 48 kHz and up the 48 kHz stage (unchanged), and below 44.1 kHz, where no design fits, the 44.1 kHz
stage with its edges scaled to the rate (flat to 20 kHz × fs / 44.1 kHz), without an aliasing claim. The rule is the
same for the 12AX7's `SHIPPED_FIR` and the 6AS6's `K140_FIR`; `test_fir_rate_rule_and_geometry_match_python` checks
C++ against Python for both at 21 rates × 5 factors. Measurements: `../dk6as6/RESULTS.md`, "Host rates without their
own design (#214)".

The engine fills an atomic target-latency cache in its constructor and non-RT `prepare()`, and the active
stage retains its existing latency query. VST3 pre-activation latency/tail queries derive geometry from
`processSetup.sampleRate`, since the engine has not yet prepared that rate. Its dry ring already has room.
The first half-band owns the long capacity; later branches and tap arrays have only their 23-tap capacity.
Processing remains allocation-free and uses the same arithmetic/order as before the refactor.

`../dk/results_issue96_shipped.json` measures actual Python/C++ full reference and offset sweeps.
`results_issue96_refactor.json` records bit-identical output before/after the storage refactor and object sizes.
`results_issue96_review_cost.json` repeats a short M1 CPU comparison for 127 / previous 231 / shipped 215.
Both validators use `dk.aliasing.limits_for_rate(fs)`; test limits are not embedded in the realtime core.
The original 48 kHz DSP, limits and CI tones remain unchanged. Both rates use the shared per-tone ratchet
and freshly measured format-version-2 baselines; see the report above.

## Limitations

- FIR resampler only; `filt="iir"` stays Python-only.
- os ∈ {2, 4, 8, 16} (fixed buffers). The committed resampler vectors cover 48 and 44.1 kHz; the CLI accepts optional `fs=HZ`.
  `prepare()` / `process()` are tested at 44.1 / 48 / 88.2 / 96 / 176.4 / 192 kHz with the fixed quality factors.
  All pass the reference criteria; 44.1 kHz uses the #96 FIR and separate aliasing budget described above.
  Other positive rates are accepted by `prepare()` but unvalidated.
- One triode parameter set, one circuit (`Values` = `circuit.VALUES`). pnjlim's VT is `1/par.Cg`. Python uses the
  module constant, which is the same for that set.
- Double precision inside. The float overloads convert per sample. Stereo is `StereoStage` (#21, #67): 2 lanes.
  With fast math the default is vector maths (`LaneMath::vector`). On the M1 the per-lane path costs 1.25–1.35 ×
  mono (fast) and 1.57–1.67 × (libm); the vector path costs 1.13–1.21 × (fast). On the x86-64 Linux VM the per-lane
  path costs 1.37–1.55 × (fast) and 1.38–1.53 × (libm); the vector path costs 1.27–1.43 × (fast)
  (BENCHMARK.md, "Stereo SIMD results" and "Vector-maths stereo results"). No plugin wrapper (#22).
- The NEON path was run only with Apple clang, and SSE2 only with Apple clang under Rosetta 2 here, plus GCC on CI.
  GCC on AArch64 and MSVC (which gets the struct fallback) were not built.
- No smoothing of drive / output in the core (the plugin ramps them). Bias: `set_bias()` ramps it (#73); a
  `request_bias()` swap still jumps the matrices at a block boundary. Python has neither.
- Allocation hooks are glibc-specific; elsewhere only `operator new` / `delete` are counted.
- TSan, FMA and every run were on x86-64 Linux only. AArch64 / macOS / Windows were compile-checked, not run.
  Since then (11 Nov 2026, #20) `pytest cpp/tests` runs on an Apple M1, macOS 15.6.1, Apple clang 17, by hand (CI
  has no macOS job, #72). Every test passes there, including the bit-exact and TSan ones. One check failed until
  #64: "ScopedFlushDenormals flushes in scope and restores". The guard was right and the test was not: Apple clang
  moved the test's multiply to after the guard's FPCR restore, which it may do, as it does not know the guard
  changes the FP mode. The test now stores its results in volatiles, and also checks that `process()` restores
  FPCR on AArch64 (as it did for MXCSR on x86).

## Build and run

```bash
cd prototypes/fullstage
python -m pytest -q cpp/tests                     # everything above (~20 s); CXX=... to pick the compiler
python -m cpp.export_vectors                      # regenerate cpp/vectors.txt after a change to the Python stage
python -m cpp.validate_cpp                        # dk.validate on the core -> cpp/results.json (~7 s)
python -m dk.sample_rates --workers 8              # full Python host-rate validation -> dk/results_sample_rates.json
python -m dk.sample_rates --backend cpp            # run serially after Python -> cpp/results_sample_rates.json
python -m dk.sample_rates --backend cpp --near-internal --rates 88200 96000 176400 192000
                                                  # unimplemented factor proposal, separate JSON; serial too
python -m cpp.matrix_rounding                     # the matrix-rounding measurement (~6 s)
g++ -std=c++17 -O2 -Wall -Wextra -pedantic -pthread -o test_core cpp/test_core.cpp
./test_core cpp/vectors.txt                       # one JSON line of measured errors; exit 1 on any failure
python3 -m cpp.bench --help                       # the #20 CPU benchmark (BENCHMARK.md; official runs only as described there)
```
Using the core: `#include "dk_core.h"` (it includes `../dk/fastmath.h`), then:
```cpp
dkcore::Stage s;
s.prepare(48000.0);           // standard 8x, bias 1, libm
s.process(in, out, n);        // audio thread
s.request_bias(1.5);          // any non-RT thread

dkcore::StereoStage st;       // #21: L and R in one SIMD kernel
st.prepare(48000.0, dkcore::STANDARD, 1.0, dkcore::TriodeMath::fast);
// with fast math, LaneMath::vector is the default (#67); per_lane is the bit-exact reference
// st.set_lane_math(dkcore::LaneMath::per_lane);
st.set_drive(1.0, 1.0);       // per channel (or set_drive(g) for both)
st.process(inL, inR, outL, outR, n);
```

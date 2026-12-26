/* test_live_6as6.cpp -- live Bias, Mode and Filter on the 6AS6 stage (#115): dk6as6::BiasLine, StageT's line hooks
 * and LiveStageT (cpp/dk6as6_core.h), measured as #73 measured the 12AX7 bias (cpp/RESULTS-smoothing.md). Method and
 * numbers: cpp/RESULTS-smoothing-6as6.md.
 *
 *   test_live_6as6            every check, standard 8x at 48 kHz; one JSON line of metrics; exit 1 on any failure
 *   test_live_6as6 --hq       the same moves and switches at hq 16x too (slower; for the results file)
 *   test_live_6as6 --stereo   live stereo bit parity at 8x and 16x (compile with -ffp-contract=off, as #135)
 *   test_live_6as6 --options  also the option sweep of the switch timing (fade-out, bridge and fade-in), printed
 *   test_live_6as6 --options-only   only that sweep (standard)
 *   test_live_6as6 --bridge-sweep   the bridge's quiet-input case (4b) over 10 Hz-1 kHz, 1e-4-0.1 V and every mode
 *                                   pair (standard): every case that breaks the limits is printed
 *
 * The checks:
 *   1. the line: its matrices against build_pack_at_rk, the table's Rk and exact()'s against Brent (cathode_resistor),
 *      the recentred operating point against build_pack's;
 *   2. at rest after a move: the stage against a stage prepared at the target;
 *   3. fast full-range bias moves (P1 0.1 <-> 0.6, T 0.1 <-> 0.35, P2 0.1 <-> 0.6 mA, 20 ms) in silence and under a
 *      1 V and an 8 V 220 Hz sine: worst step against a continuous reference (an exact pack at every internal sample),
 *      against the unsmoothed swap (one exact pack adopted at the block boundary);
 *   4. mode switches (all six ordered pairs), one voice: worst step against the ideal crossfade of the two modes each
 *      run continuously from the start ("always running"; asserted in silence with #73's limit and at 1 V with the
 *      switch's own loosened limit, reported at 8 V where the new mode's own settling dominates), beside the hard
 *      switch and the engine's pre-#115 5 ms fade-out / fade-in;
 *   4b. the bridge under a quiet input and a Bias thump, then a signal fade-in during the switch (review rounds 2 and
 *      3, 220 Hz and 20 Hz): the switched output stays within the held modes' peak and step;
 *   5. filter switches: worst step against the ideal crossfade at the internal rate, beside the hard switch;
 *   6. block-size invariance (16 / 64 / 512, bit for bit) with bias, mode and filter all moving;
 *   7. NaN / inf audio and out-of-range targets during a switch and a ramp; the largest double as an input sample
 *      during an accepted bridge and while idle (review round 4);
 *   8. no allocation in process(), throughout; informal timings.
 * Worst step = max_n |r[n] - r[n-1]|, r = y - y_ref, at the base rate, in volts at the stage output.
 * Build: c++ -std=c++17 -O2 -Wall -Wextra -pedantic -pthread -o test_live_6as6 cpp/test_live_6as6.cpp */
#include "dk6as6_stereo.h"

#include <algorithm>
#include <cfloat>
#include <chrono>
#include <cstdio>
#include <functional>
#include <memory>
#include <sstream>
#include <string>
#include <vector>

#include "alloc_hooks.h"   // allocation counting: g_count, CountAllocs, ALLOC_HOOKS
#include "live_ref_6as6.h"  // the continuous references (shared with plugin/tests/smoothing_test.cpp)

using namespace dk6as6;
using liveref::Vec;
using liveref::settings_of;

/* Limits: the #73 limits of cpp/test_core.cpp (LIMIT_STEP_SILENCE, LIMIT_STEP_SINE, MIN_STEP_REDUCTION), unchanged,
 * as issue #115 asks ("start from the 12AX7 figures"). At the plugin's 1/64 FS per volt: -107 dBFS and -70 dBFS. */
static const double LIMIT_STEP_SILENCE = 3e-4;   // V
static const double LIMIT_STEP_SINE = 2e-2;      // V
static const double MIN_STEP_REDUCTION = 200.0;
/* The mode switch's own limits (Michael, PR #161, 1 Dec 2026, decision map-161-one-voice-switch-loosen-73: "loosen the
 * constraint for switching and switch with one voice"); RESULTS-smoothing-6as6.md, "Mode".
 *   LIMIT_SWITCH_STEP_SINE  0.5 V. The one-voice switch was reported at 0.023-0.23 V worst step at 1 V against "always
 *                           running": 0.5 V covers that with a 2.2x margin (this branch's defaults measure 0.024-0.132 V
 *                           over every pair, both biases, standard and hq: 3.8x).
 *   MIN_SWITCH_REDUCTION_HARD  2x: every switch with a sine still beats the hard switch (measured minimum 3.17x, P2 -> P1
 *                           at 0.45 mA; margin 1.6x). #73's 200x is for a continuous move, not a discrete one.
 * Silence keeps #73's LIMIT_STEP_SILENCE and 200x. Bias moves and filter changes keep every #73 limit unchanged. */
static const double LIMIT_SWITCH_STEP_SINE = 0.5;   // V
static const double MIN_SWITCH_REDUCTION_HARD = 2.0;
// the 6AS6 core's own tolerances (cpp/test_core_6as6.cpp): matrices / op point, and a stage on a C++-built pack
static const double TOL_COEF = 1e-10;
static const double TOL_BUILT_ABS = 1e-5;        // V
// exact()'s Rk against Brent's, relative: both stop on the same DC solver's tolerances (TOL_V = TOL_F = 1e-6)
static const double TOL_RK_EXACT = 1e-9;
static const double TOL_OP_V = 1e-6;             // V: the recentred operating point vs build_pack's (the Newton tol_v)

static const double FS = 48000.0;
static const std::size_t N0 = 4800;              // the move / switch: 0.1 s in, at a 64-sample block start
static const std::size_t NS = 14400;             // 0.3 s

static int g_fail = 0;
static std::ostringstream g_json;
static void check(bool ok, const std::string& what) {
    std::printf("%s  %s\n", ok ? "ok  " : "FAIL", what.c_str());
    if (!ok) ++g_fail;
}
static void metric(const std::string& k, double v) {
    if (g_json.tellp() > 0) g_json << ", ";
    char b[64];
    std::snprintf(b, sizeof b, "%.6g", v);
    g_json << "\"" << k << "\": " << (std::isfinite(v) ? b : "null");
}
static std::string fmt(const char* f, double a = 0, double b = 0, double c = 0, double d = 0, double e = 0) {
    char buf[512];
    std::snprintf(buf, sizeof buf, f, a, b, c, d, e);
    return buf;
}
static double worst_step(const Vec& y, const Vec& r, std::size_t from = 1) {
    double w = 0.0;
    for (std::size_t i = std::max<std::size_t>(from, 1); i < y.size(); ++i)
        w = std::max(w, std::fabs((y[i] - r[i]) - (y[i - 1] - r[i - 1])));
    return w;
}
static double maxdiff(const Vec& a, const Vec& b, std::size_t from = 0) {
    double w = 0.0;
    for (std::size_t i = from; i < a.size(); ++i) w = std::max(w, std::fabs(a[i] - b[i]));
    return w;
}
static Vec sine(double amp, double f = 220.0, std::size_t n = NS) {
    Vec x(n);
    for (std::size_t i = 0; i < n; ++i) x[i] = amp * std::sin(2 * PI * f * double(i) / FS);
    return x;
}

// the plugin's ranges (map_params.h kBias6Range, kTBiasCapMa; P2 experimental)
static const LineRange RANGES[3] = {{0.1, 0.6, false}, {0.1, 0.35, false}, {0.1, 0.6, true}};   // T: 0.35 (#113)
static double hi_of(Mode m) { return RANGES[int(m)].hi_ma; }

struct Bench {
    Quality q;
    std::unique_ptr<Lines> lines{new Lines};
    explicit Bench(Quality qq) : q(qq) {
        const Status st = build_lines(*lines, FS * q.os, Settings{}, RANGES);
        check(st == Status::ok, std::string("build_lines at ") + (q.os == 8 ? "standard" : "hq") + ": " + to_string(st));
    }
};

struct SwitchTimes { double out = LIVE_OUT_S, bridge = LIVE_BRIDGE_S, in = LIVE_IN_S; };
static std::unique_ptr<LiveStage> make_live(const Bench& b, Mode m, double bias, Lpf lpf = Lpf::off,
                                            const SwitchTimes& t = SwitchTimes{}) {
    // the pack at the bias the mode allows (T: at most 0.35 mA), the target the bias asked for (as the plugin does)
    std::unique_ptr<LiveStage> s(new LiveStage);
    Pack p;
    Status st = build_pack(p, FS * b.q.os, settings_of(m, std::min(bias, hi_of(m)), lpf));
    if (st == Status::ok) st = s->prepare(FS, b.q.os, *b.lines, p, lpf, DEFAULT_FIR, LIVE_RAMP_S, t.out, t.bridge, t.in);
    if (st != Status::ok) check(false, std::string("LiveStage prepare: ") + to_string(st));
    s->set_bias(bias);
    return s;
}
static std::unique_ptr<Stage> make_stage(const Bench& b, Mode m, double bias, Lpf lpf = Lpf::off) {
    std::unique_ptr<Stage> s(new Stage);
    const Status st = s->prepare(FS, b.q, settings_of(m, std::min(bias, hi_of(m)), lpf));
    if (st != Status::ok) check(false, std::string("Stage prepare: ") + to_string(st));
    return s;
}
// run s over x in blocks of `block`; host(i) is called before the block that starts at sample i
static long g_process_allocs = 0;
template <class S> static Vec run(S& s, const Vec& x, std::size_t block, const std::function<void(std::size_t)>& host = {}) {
    Vec y(x.size());
    for (std::size_t i = 0; i < x.size(); i += block) {
        if (host) host(i);
        const std::size_t n = std::min(block, x.size() - i);
        CountAllocs c;
        s.process(x.data() + i, y.data() + i, n);
        g_process_allocs += c.n();
    }
    return y;
}

// ---- 1. the line ----------------------------------------------------------------------------------------------
static double rel(const double* a, const double* r, int n) {
    double d = 0.0, mx = 0.0;
    for (int i = 0; i < n; ++i) { d = std::max(d, std::fabs(a[i] - r[i])); mx = std::max(mx, std::fabs(r[i])); }
    return mx > 0.0 ? d / mx : d;
}
static double mats_rel(const Pack& c, const Pack& ref) {
    return std::max({rel(&c.A[0][0], &ref.A[0][0], NX * NX), rel(&c.B[0][0], &ref.B[0][0], NX * NU_MAX),
                     rel(&c.C[0][0], &ref.C[0][0], NX * NI_MAX), rel(&c.D[0][0], &ref.D[0][0], NOUT * NX),
                     rel(&c.E[0][0], &ref.E[0][0], NOUT * NU_MAX), rel(&c.F[0][0], &ref.F[0][0], NOUT * NI_MAX),
                     rel(&c.G[0][0], &ref.G[0][0], NV * NX), rel(&c.H[0][0], &ref.H[0][0], NV * NU_MAX),
                     rel(&c.K[0][0], &ref.K[0][0], NV * NI_MAX)});
}
// the rest constants and operating point of c against ref (V; currents in mA; x relative to max(1, |x|))
static double rest_abs(const Pack& c, const Pack& ref, bool op) {
    double w = 0.0;
    for (int i = 0; i < NX; ++i) w = std::max(w, std::fabs(c.x_dc[i] - ref.x_dc[i]) / std::max(1.0, std::fabs(ref.x_dc[i])));
    for (int q = 0; q < NV; ++q) w = std::max(w, std::fabs(c.p_dc[q] - ref.p_dc[q]));
    for (int q = 0; q < NOUT; ++q) w = std::max(w, std::fabs(c.y_dc[q] - ref.y_dc[q]));
    for (int k = 0; k < NI_MAX; ++k) w = std::max(w, 1e3 * std::fabs(c.i_dc[k] - ref.i_dc[k]));
    if (op) {
        for (int q = 0; q < NV; ++q) w = std::max(w, std::fabs(c.op.v[q] - ref.op.v[q]));
        for (int nd : {OUT, GRID, CATH, ANODE, GL}) w = std::max(w, std::fabs(c.op.nodes[nd] - ref.op.nodes[nd]));
        w = std::max(w, 1e3 * std::fabs(c.op.ik - ref.op.ik));
    }
    return w;
}
static void test_line(const Bench& b) {
    double wm = 0.0, wr = 0.0, wt = 0.0, we = 0.0, wop = 0.0;
    int steps_max = 0;
    for (int m = 0; m < 3; ++m) {
        const BiasLine& l = b.lines->line[m];
        const Mode mode = Mode(m);
        for (double ma : {0.1, 0.137, 0.2, 0.3, 0.35, 0.41, 0.45, 0.5, 0.55, 0.6}) {
            if (ma > hi_of(mode) + 1e-12) continue;
            Pack ref;
            if (build_pack(ref, FS * b.q.os, settings_of(mode, ma)) != Status::ok) { check(false, "build_pack ref"); continue; }
            // the line at Brent's Rk: matrices, and the rest constants for the reference's own operating currents
            Pack c = l.base;
            double wac, wdc;
            l.weights(ref.rk, wac, wdc);
            l.matrices(c, ref.rk, wac);
            l.rest(c, wdc, ref.i_dc);
            wm = std::max(wm, mats_rel(c, ref));
            wr = std::max(wr, rest_abs(c, ref, false));
            wt = std::max(wt, std::fabs(std::exp(l.log_rk(ma)) / ref.rk - 1.0));
            // exact(): Rk and the recentred operating point, from the table's start
            Pack e = l.base;
            double i0[NI_MAX];
            l.log_rk(ma, nullptr, &i0);
            bool conv = false;
            int steps = 0;
            if (!l.exact(e, ma, i0, conv, steps) || !conv) { check(false, fmt("exact() at %.3g mA, mode %.0f", ma, m)); continue; }
            steps_max = std::max(steps_max, steps);
            we = std::max(we, std::fabs(e.rk / ref.rk - 1.0));
            wop = std::max(wop, rest_abs(e, ref, true));
        }
    }
    const std::string qn = b.q.os == 8 ? "standard" : "hq";
    metric("line_matrix_rel_" + qn, wm);
    metric("line_rest_abs_" + qn, wr);
    metric("line_table_rk_rel_" + qn, wt);
    metric("line_exact_rk_rel_" + qn, we);
    metric("line_exact_op_abs_" + qn, wop);
    metric("line_exact_steps_max_" + qn, steps_max);
    check(wm <= TOL_COEF && wr <= TOL_OP_V,
          qn + fmt(": the line at Brent's Rk vs build_pack: matrices %.3g relative (tol %.0e), rest constants %.3g V / mA "
                   "(tol %.0e)", wm, TOL_COEF, wr, TOL_OP_V));
    check(we <= TOL_RK_EXACT && wop <= TOL_OP_V,
          qn + fmt(": exact() vs build_pack: Rk %.3g relative (tol %.0e), operating point and rest %.3g V / mA (tol %.0e), "
                   "<= %.0f Newton steps", we, TOL_RK_EXACT, wop, TOL_OP_V, steps_max) +
              fmt("; the table alone: Rk %.3g relative", wt));
}

// ---- 2. at rest after a move ----------------------------------------------------------------------------------
static void test_rest(const Bench& b) {
    double w = 0.0;
    struct C { Mode m; double from, to; };
    for (const C& c : {C{Mode::P1, 0.6, 0.37}, C{Mode::T, 0.1, 0.43}, C{Mode::P2, 0.2, 0.55}, C{Mode::P1, 0.45, 0.1}}) {
        auto live = make_live(b, c.m, c.from);
        const Vec x = sine(2.0, 220.0, 9600);
        live->set_bias(c.to);
        run(*live, x, 64);
        live->reset();
        auto ref = make_stage(b, c.m, c.to);
        const Vec y = run(*live, x, 64), r = run(*ref, x, 64);
        w = std::max(w, maxdiff(y, r));
    }
    metric(std::string("rest_vs_prepared_abs_") + (b.q.os == 8 ? "standard" : "hq"), w);
    check(w <= TOL_BUILT_ABS, fmt("at rest after a move (then reset) vs a stage prepared at the target, 2 V sine: %.3g V "
                                  "(tol %.0e)", w, TOL_BUILT_ABS));
}

// ---- 3. fast full-range bias moves ----------------------------------------------------------------------------
static double g_ref_err = 0.0;
static Vec bias_reference(const Bench& b, Mode m, const Vec& x, double b0, double b1, bool step) {
    return liveref::bias_reference(FS, b.q, m, x, b0, b1, N0, int(std::nearbyint(LIVE_RAMP_S * FS)), step, &g_ref_err);
}
static void test_bias_moves(const Bench& b, bool full) {
    const char* qn = b.q.os == 8 ? "standard" : "hq";
    double ws_sil = 0.0, ws_sine = 0.0, red = 1e300, md = 0.0, thump = 0.0;
    for (int m = 0; m < 3; ++m) {
        const Mode mode = Mode(m);
        const double lo = 0.1, hi = hi_of(mode);
        for (int dir = 0; dir < 2; ++dir) {
            const double b0 = dir ? hi : lo, b1 = dir ? lo : hi;
            for (double amp : {0.0, 1.0, 8.0}) {
                if (!full && amp == 1.0 && mode == Mode::P2) continue;
                const Vec x = sine(amp);
                auto live = make_live(b, mode, b0);
                const Vec y = run(*live, x, 64, [&](std::size_t i) { if (i == N0) live->set_bias(b1); });
                const Vec ref = bias_reference(b, mode, x, b0, b1, false);
                const Vec unsm = bias_reference(b, mode, x, b0, b1, true);
                auto stat = make_stage(b, mode, b0);
                const Vec still = run(*stat, x, 64);
                const double w = worst_step(y, ref), wu = worst_step(unsm, ref), d = maxdiff(y, ref);
                const double th = maxdiff(ref, still);
                (amp == 0.0 ? ws_sil : ws_sine) = std::max(amp == 0.0 ? ws_sil : ws_sine, w);
                red = std::min(red, wu / std::max(w, 1e-300));
                md = std::max(md, d);
                thump = std::max(thump, th);
                const double lim = amp == 0.0 ? LIMIT_STEP_SILENCE : LIMIT_STEP_SINE;
                check(w <= lim && wu / std::max(w, 1e-300) >= MIN_STEP_REDUCTION,
                      std::string(qn) + " " + to_string(mode) +
                          fmt(" bias %.2f -> %.2f mA, %.0f V sine: worst step %.3g V (limit %.0e)", b0, b1, amp, w, lim) +
                          fmt(", max|y-ref| %.3g V; unsmoothed %.3g V (%.0fx); the move itself %.3g V", d, wu,
                              wu / std::max(w, 1e-300), th));
            }
        }
    }
    metric(std::string("bias_step_silence_") + qn, ws_sil);
    metric(std::string("bias_step_sine_") + qn, ws_sine);
    metric(std::string("bias_step_reduction_min_") + qn, red);
    metric(std::string("bias_maxdiff_vs_continuous_") + qn, md);
    metric(std::string("bias_move_vs_constant_") + qn, thump);
    metric("bias_reference_log_ik_err", g_ref_err);
    check(g_ref_err <= 1e-12, fmt("continuous reference: every pack draws its bias to %.3g in log Ik", g_ref_err));
}

// ---- 4. mode switches and 5. filter switches ------------------------------------------------------------------
/* The one-voice switch A -> B at N0 (LiveStage: fade-out into the bridge, bridge, fade-in from it; one voice).
 * Reference, "always running": (1 - w) A + w B, A and B each run continuously from the start, w rising linearly over
 * the switch's whole span (N0 to the end of the fade-in): the ideal a switch could reach. Against it the residual
 * holds the bridge (a linear stand-in for 15 ms, so the distortion of both modes is missing there) and, at 8 V, the
 * new mode's own settling (the circuit's ~0.1 s states start from rest; reported, Michael's decision of 27 Nov 2026).
 * Beside it: the hard switch (the new mode from rest at N0) and the engine's pre-#115 5 ms fade-out / fade-in. */
static Vec cold(const Bench& b, Mode m, double bias, Lpf lpf, const Vec& x, std::size_t from) {
    auto s = make_stage(b, m, bias, lpf);
    Vec y(x.size(), 0.0), part(x.begin() + std::ptrdiff_t(from), x.end());
    const Vec o = run(*s, part, 64);
    std::copy(o.begin(), o.end(), y.begin() + std::ptrdiff_t(from));
    return y;
}
struct SwitchResult {
    double w, wu, wf, d;          // against "always running": worst step (live, hard, 5 ms fade), max |y - ref| (live)
    double g;                     // the bridge's gain
};
static SwitchResult mode_switch(const Bench& b, Mode ma, Mode mb, double bias, double amp,
                                const SwitchTimes& t = SwitchTimes{}) {
    const Vec x = sine(amp);
    auto live = make_live(b, ma, bias, Lpf::off, t);
    const Vec y = run(*live, x, 64, [&](std::size_t i) { if (i == N0) live->set_mode(mb); });
    auto sa = make_stage(b, ma, bias);
    auto sb = make_stage(b, mb, bias);
    const Vec ya = run(*sa, x, 64), yb = run(*sb, x, 64);
    const int span = live->fade_out_samples() + live->bridge_samples() + live->fade_in_samples();
    const Vec ref = liveref::crossfade(ya, yb, N0, span);
    Vec hard(NS), fadeio(NS);
    const std::size_t f5 = std::size_t(std::nearbyint(0.005 * FS));
    const Vec yc = cold(b, mb, bias, Lpf::off, x, N0), yc5 = cold(b, mb, bias, Lpf::off, x, N0 + f5);
    for (std::size_t i = 0; i < NS; ++i) {
        hard[i] = i < N0 ? ya[i] : yc[i];
        if (i < N0) fadeio[i] = ya[i];
        else if (i < N0 + f5) fadeio[i] = ya[i] * (1.0 - double(i - N0 + 1) / double(f5));
        else fadeio[i] = yc5[i] * std::min(1.0, double(i - N0 - f5 + 1) / double(f5));
    }
    const std::size_t from = N0 - 64;
    return {worst_step(y, ref, from), worst_step(hard, ref, from), worst_step(fadeio, ref, from), maxdiff(y, ref, N0),
            live->bridge_gain()};
}
static void test_mode_switches(const Bench& b, bool full) {
    const std::string qn = b.q.os == 8 ? "standard" : "hq";
    double ws_sil = 0.0, ws_1 = 0.0, ws_8 = 0.0, red = 1e300, red_f = 1e300, md = 0.0;
    const Mode modes[3] = {Mode::P1, Mode::T, Mode::P2};
    for (Mode ma : modes)
        for (Mode mb : modes) {
            if (ma == mb) continue;
            for (double bias : {0.45, 0.6}) {
                if (!full && bias == 0.6 && ma != Mode::T && mb != Mode::T) continue;   // 0.6: where T's cap differs
                for (double amp : {0.0, 1.0, 8.0}) {
                    const SwitchResult r = mode_switch(b, ma, mb, bias, amp);
                    const std::string name = qn + " mode " + to_string(ma) + " -> " + to_string(mb) +
                                             fmt(" at %.2f mA, %.0f V sine", bias, amp);
                    if (amp == 8.0) {
                        // reported, not asserted (the new mode's settling at 8 V; Michael, 27 Nov 2026)
                        ws_8 = std::max(ws_8, r.w);
                        std::printf("info  %s: vs always running: worst step %.3g V, max|y-ref| %.3g V (hard switch %.3g V, "
                                    "5 ms fade %.3g V); bridge gain %.3g\n", name.c_str(), r.w, r.d, r.wu, r.wf, r.g);
                        continue;
                    }
                    const double lim = amp == 0.0 ? LIMIT_STEP_SILENCE : LIMIT_SWITCH_STEP_SINE;
                    const double min_red = amp == 0.0 ? MIN_STEP_REDUCTION : MIN_SWITCH_REDUCTION_HARD;
                    (amp == 0.0 ? ws_sil : ws_1) = std::max(amp == 0.0 ? ws_sil : ws_1, r.w);
                    if (r.wu > lim || amp > 0.0) red = std::min(red, r.wu / std::max(r.w, 1e-300));
                    if (r.wf > lim || amp > 0.0) red_f = std::min(red_f, r.wf / std::max(r.w, 1e-300));
                    md = std::max(md, r.d);
                    // in silence the reduction is required only where the hard switch itself steps over the limit
                    const bool reduced = amp == 0.0 && r.wu <= lim ? true : r.wu / std::max(r.w, 1e-300) >= min_red;
                    check(r.w <= lim && reduced,
                          name + fmt(": vs always running: worst step %.3g V (limit %.3g)", r.w, lim) +
                              fmt(", max|y-ref| %.3g V; ", r.d) +
                              fmt("hard switch %.3g V (%.1fx, need %.0fx), 5 ms fade out/in %.3g V (%.1fx)", r.wu,
                                  r.wu / std::max(r.w, 1e-300), min_red, r.wf, r.wf / std::max(r.w, 1e-300)) +
                              fmt("; bridge gain %.3g", r.g));
                }
            }
        }
    metric("mode_step_silence_" + qn, ws_sil);
    metric("mode_step_1V_" + qn, ws_1);
    metric("mode_step_8V_vs_always_running_" + qn, ws_8);
    metric("mode_step_reduction_min_" + qn, red);
    metric("mode_step_reduction_vs_fadeio_min_" + qn, red_f);
    metric("mode_maxdiff_1V_vs_always_running_" + qn, md);
}
static void test_filter_switches(const Bench& b) {
    const char* qn = b.q.os == 8 ? "standard" : "hq";
    double ws = 0.0, red = 1e300;
    struct C { Lpf from, to; };
    const char* names[3] = {"Off", "4k", "7k"};
    for (const C& c : {C{Lpf::off, Lpf::k7}, C{Lpf::k7, Lpf::k4}, C{Lpf::k4, Lpf::off}, C{Lpf::off, Lpf::k4}})
        for (double amp : {0.0, 1.0, 8.0}) {
            const Vec x = sine(amp, 3150.0);             // a tone the filters treat differently
            auto live = make_live(b, Mode::P1, 0.45, c.from);
            const Vec y = run(*live, x, 64, [&](std::size_t i) { if (i == N0) live->set_lpf(c.to); });
            // The reference: the ideal crossfade of the two positions at the internal rate, where PostFilter mixes
            // (before the decimator): two stages at the internal rate (process_internal), one per position, mixed with
            // weight min(1, (t + 1) / n) from the internal sample of N0, then one decimator. Hard switch: the same
            // with the weight a step at N0.
            const int os = b.q.os, n = int(std::nearbyint(LPF_XFADE_S * FS * os));
            auto sa = make_stage(b, Mode::P1, 0.45, c.from);
            auto sb = make_stage(b, Mode::P1, 0.45, c.to);
            Stage::Resampler up, dr, dh;
            up.prepare(os, FS, DEFAULT_FIR); dr.prepare(os, FS, DEFAULT_FIR); dh.prepare(os, FS, DEFAULT_FIR);
            Vec ref(NS), hard(NS);
            double u[dkcore::MAX_OS], va[dkcore::MAX_OS], vb[dkcore::MAX_OS], vr[dkcore::MAX_OS], vh[dkcore::MAX_OS];
            for (std::size_t i = 0; i < NS; ++i) {
                up.up(x[i], u);
                sa->process_internal(u, va, std::size_t(os));
                sb->process_internal(u, vb, std::size_t(os));
                for (int j = 0; j < os; ++j) {
                    const long t = long(i) * os + j - long(N0) * os;
                    const double w = t < 0 ? 0.0 : std::fmin(double(t + 1) / double(n), 1.0);
                    vr[j] = (1.0 - w) * va[j] + w * vb[j];
                    vh[j] = t < 0 ? va[j] : vb[j];
                }
                ref[i] = dr.down(vr);
                hard[i] = dh.down(vh);
            }
            const double w = worst_step(y, ref), wu = worst_step(hard, ref);
            ws = std::max(ws, amp == 0.0 ? 0.0 : w);
            const double lim = amp == 0.0 ? LIMIT_STEP_SILENCE : LIMIT_STEP_SINE;
            if (wu > lim) red = std::min(red, wu / std::max(w, 1e-300));
            const bool reduced = wu <= lim ? true : wu / std::max(w, 1e-300) >= MIN_STEP_REDUCTION;
            check(w <= lim && reduced, std::string(qn) + " filter " + names[int(c.from)] + " -> " + names[int(c.to)] +
                                           fmt(" (internal fade %.0f samples), %.0f V 3150 Hz: worst step %.3g V (limit %.0e)",
                                               n, amp, w, lim) +
                                           fmt(", hard switch %.3g V (%.3gx)", wu, wu / std::max(w, 1e-300)));
        }
    metric(std::string("filter_step_sine_") + qn, ws);
    metric(std::string("filter_step_reduction_min_") + qn, red);
}

// ---- 4b. the bridge under a quiet input and a Bias thump (PR #161 review, rounds 2 and 3) ----------------------
/* The reviewer's cases: a sine at a quiet level a0 from the start (zero phase), Bias 0.45 -> 0.6 mA at sample 1024
 * (a thump of tens of volts the quiet input does not explain), then a mode switch at 2048 while the sine fades in
 * linearly to 0.9 V over 128 samples. Round 2, 220 Hz: the fit took the thump for gain (thousands) and applied it to
 * the returning signal, 17.8 FS at a0 = 0.001. Round 3, 20 Hz at 0.003: the slow input correlated with the thump
 * (R^2 0.68), the fit passed the RMS and R^2 guards with a gain of 3 170, 24.7 FS. The switched output must stay
 * within what the stage does without a switch: its peak within 1.1x the larger of the two held modes' (the same Bias
 * move and input), and its worst adjacent-sample step within theirs plus the switch's own step limit. */
struct QuietCase { double f, a0; Mode from, to; };
static bool bridge_quiet_case(const Bench& b, const QuietCase& c, double& peak_ratio, double& step_excess, bool print) {
    const std::size_t n = 9600, nb = 1024, ns = 2048, nf = 128;
    Vec x(n);
    for (std::size_t i = 0; i < n; ++i) {
        const double a = i < ns ? c.a0 : i < ns + nf ? c.a0 + (0.9 - c.a0) * double(i - ns + 1) / double(nf) : 0.9;
        x[i] = a * std::sin(2 * PI * c.f * double(i) / FS);
    }
    double g = 0.0, fg = 0.0, r2 = 0.0, rms = 0.0;
    auto drive = [&](Mode m, bool sw) {
        auto live = make_live(b, m, 0.45);
        const Vec y = run(*live, x, 64, [&](std::size_t i) {
            if (i == nb) live->set_bias(0.6);
            if (sw && i == ns) live->set_mode(c.to);
        });
        if (sw) { g = live->bridge_gain(); fg = live->bridge_fit_gain(); r2 = live->bridge_r2(); rms = live->bridge_rms(); }
        return y;
    };
    const Vec ys = drive(c.from, true), ya = drive(c.from, false), yb = drive(c.to, false);
    auto peak_from = [&](const Vec& v) { double m = 0.0; for (std::size_t i = nb; i < n; ++i) m = std::max(m, std::fabs(v[i])); return m; };
    auto step_from = [&](const Vec& v) { double m = 0.0; for (std::size_t i = nb + 1; i < n; ++i) m = std::max(m, std::fabs(v[i] - v[i - 1])); return m; };
    const double ph = std::max(peak_from(ya), peak_from(yb)), sh = std::max(step_from(ya), step_from(yb));
    const double p = peak_from(ys), st = step_from(ys);
    peak_ratio = p / ph;
    step_excess = st - sh;
    const bool ok = p <= 1.1 * ph && st <= sh + LIMIT_SWITCH_STEP_SINE;
    if (print || !ok)
        check(ok, fmt("bridge, quiet %.0f Hz sine at %.0e V, Bias 0.45 -> 0.6 mA, then ", c.f, c.a0) + to_string(c.from) + " -> " +
                      to_string(c.to) + fmt(" during a fade-in to 0.9 V: peak %.3g V (held modes %.3g V, limit 1.1x), ", p, ph) +
                      fmt("worst step %.3g V (held %.3g V + %.2g V); ", st, sh, LIMIT_SWITCH_STEP_SINE) +
                      fmt("bridge gain %.3g (fitted %.3g, R^2 %.3g, input RMS %.3g V)", g, fg, r2, rms));
    return ok;
}
static void test_bridge_quiet_fade_in(const Bench& b) {
    double worst_peak_ratio = 0.0, worst_step_excess = -1e300;
    std::vector<QuietCase> cases;
    for (double a0 : {1e-4, 1e-3, 1e-2, 1e-1}) cases.push_back({220.0, a0, Mode::P1, Mode::T});
    for (double a0 : {1e-3, 3e-3, 1e-2}) cases.push_back({20.0, a0, Mode::P1, Mode::T});
    cases.push_back({20.0, 3e-3, Mode::T, Mode::P1});
    for (const QuietCase& c : cases) {
        double pr, se;
        bridge_quiet_case(b, c, pr, se, true);
        worst_peak_ratio = std::max(worst_peak_ratio, pr);
        worst_step_excess = std::max(worst_step_excess, se);
    }
    metric("bridge_quiet_peak_ratio_max", worst_peak_ratio);
    metric("bridge_quiet_step_excess_max", worst_step_excess);
}
// --bridge-sweep: the same case over frequencies, levels and every mode pair (an adversarial search; not in CI)
static void bridge_sweep(const Bench& b) {
    int n = 0, bad = 0;
    double worst = 0.0;
    for (double f : {10.0, 15.0, 20.0, 30.0, 50.0, 80.0, 120.0, 220.0, 500.0, 1000.0})
        for (double a0 : {1e-4, 3e-4, 1e-3, 3e-3, 1e-2, 3e-2, 1e-1})
            for (Mode from : {Mode::P1, Mode::T, Mode::P2})
                for (Mode to : {Mode::P1, Mode::T, Mode::P2}) {
                    if (from == to) continue;
                    double pr, se;
                    ++n;
                    if (!bridge_quiet_case(b, {f, a0, from, to}, pr, se, false)) ++bad;
                    worst = std::max(worst, pr);
                }
    std::printf("bridge sweep: %d cases, %d over the limits, worst peak ratio %.3g\n", n, bad, worst);
}

// ---- option sweep: the switch timing --------------------------------------------------------------------------
static void option_sweep(const Bench& b) {
    std::printf("option sweep (%s): one-voice mode switches P1 <-> T, P1 <-> P2, T <-> P2 at 0.45 mA, against always "
                "running; V\n", b.q.os == 8 ? "standard" : "hq");
    for (double out : {0.0025, 0.005, 0.010})
        for (double bridge : {0.0, 0.005, 0.010})
            for (double in : {0.005, 0.010, 0.020}) {
                double w1 = 0.0, w8 = 0.0, r1 = 1e300;
                for (auto pr : {std::make_pair(Mode::P1, Mode::T), std::make_pair(Mode::T, Mode::P1),
                                std::make_pair(Mode::P1, Mode::P2), std::make_pair(Mode::P2, Mode::P1),
                                std::make_pair(Mode::T, Mode::P2), std::make_pair(Mode::P2, Mode::T)}) {
                    SwitchTimes t;
                    t.out = out; t.bridge = bridge; t.in = in;
                    const SwitchResult a1 = mode_switch(b, pr.first, pr.second, 0.45, 1.0, t);
                    const SwitchResult a8 = mode_switch(b, pr.first, pr.second, 0.45, 8.0, t);
                    w1 = std::max(w1, a1.w); w8 = std::max(w8, a8.w); r1 = std::min(r1, a1.wu / std::max(a1.w, 1e-300));
                }
                std::printf("  out %4.1f ms, bridge %4.1f ms, in %4.1f ms: worst step 1 V %.3g (min %.1fx below hard), 8 V %.3g\n",
                            1e3 * out, 1e3 * bridge, 1e3 * in, w1, r1, w8);
                std::fflush(stdout);
            }
}

// ---- 6. block sizes -------------------------------------------------------------------------------------------
static void test_block_sizes(const Bench& b) {
    const Vec x = sine(3.0, 220.0, 24000);
    Vec out[3];
    const std::size_t blocks[3] = {16, 64, 512};
    for (int k = 0; k < 3; ++k) {
        auto live = make_live(b, Mode::P1, 0.3);
        out[k] = run(*live, x, blocks[k], [&](std::size_t i) {
            if (i == 5120) { live->set_bias(0.55); live->set_mode(Mode::T); }        // T caps at 0.35
            if (i == 5632) live->set_lpf(Lpf::k7);                                  // during the switch
            if (i == 6144) live->set_bias(0.2);                                     // re-plan mid-ramp
            if (i == 10240) { live->set_mode(Mode::P2); live->set_bias(0.6); }
            if (i == 10752) live->set_mode(Mode::P1);                               // during the switch: waits
        });
    }
    check(out[0] == out[2] && out[1] == out[2],
          "blocks 16 / 64 / 512: bias, mode and filter changes at samples common to the three give the same output, bit for bit");
}

// ---- 7. NaN / inf audio and out-of-range targets ---------------------------------------------------------------
static void test_nonfinite(const Bench& b) {
    Vec x = sine(4.0, 220.0, 9600);
    for (std::size_t i = 4800; i < 6400; i += 37) x[i] = (i / 37) % 2 ? NAN : INFINITY;
    x[4900] = -INFINITY;
    x[5000] = 1e300;                                  // finite, far outside any signal
    auto live = make_live(b, Mode::P1, 0.45);
    const Vec y = run(*live, x, 64, [&](std::size_t i) {
        if (i == 4800) { live->set_mode(Mode::T); live->set_bias(0.2); }
        if (i == 4864) { live->set_bias(NAN); live->set_bias(INFINITY); live->set_mode(Mode(7)); }   // ignored
    });
    bool fin = true;
    for (double v : y) fin = fin && std::isfinite(v);
    check(fin && live->mode() == Mode::T && live->bias() == 0.2 && live->switch_failures() == 0,
          fmt("NaN / inf audio and NaN / inf / out-of-range targets during a switch and a ramp: output finite, the "
              "valid targets reached (mode %.0f, bias %.3g mA)", double(int(live->mode())), live->bias()));
}

/* A finite input far outside any signal (the largest double) while a bridge with an accepted gain runs (PR #161
 * review, round 4: the bridge multiplied it to inf at sample 2327; the held mode stays finite), and while idle, where it
 * overflows the fit's leaky sums. The output must stay finite, the bridge's gain be a real one (so the case exercises
 * it), and after the idle hit the fit must recover for the next switch. */
static void test_extreme_finite_input(const Bench& b) {
    struct C { std::size_t at; const char* where; };
    for (const C& c : {C{2248, "during the bridge"}, C{500, "while idle (the fit's sums)"}}) {
        Vec x = sine(1.0, 220.0, 9600);
        x[c.at] = DBL_MAX;
        auto live = make_live(b, Mode::P1, 0.45);
        const Vec y = run(*live, x, 64, [&](std::size_t i) { if (i == 2048) live->set_mode(Mode::T); });
        auto held = make_live(b, Mode::P1, 0.45);
        const Vec yh = run(*held, x, 64);
        bool fin = true, fin_h = true;
        for (double v : y) fin = fin && std::isfinite(v);
        for (double v : yh) fin_h = fin_h && std::isfinite(v);
        const double g = live->bridge_gain();
        check(fin && fin_h && std::fabs(g) > 1.0 && live->mode() == Mode::T,
              std::string("the largest double as one input sample ") + c.where +
                  fmt(", P1 -> T at 2048: output finite (held P1 finite too); bridge gain %.3g; %.0f bridge samples ", g,
                      double(live->bridge_nonfinite_outputs())) + "written as 0");
    }
}

// #164: exercise the plugin's live driver against two independent mono voices. Different signals force different
// bridge fits and Newton masks. Retarget bias in flight, cross T's cap, and switch maths during a mode change.
static void test_live_stereo(const Bench& b) {
    constexpr std::size_t n = 8192, block = 113;
    Vec x[2] = {sine(4.0, 220.0, n), sine(0.7, 330.0, n)};
    x[1][3350] = NAN;
    x[0][5400] = INFINITY;
    for (LawMath math : {LawMath::libm, LawMath::fast}) {
        Settings set;
        set.math = math;
        auto lines = std::make_unique<Lines>();
        Pack p;
        auto pair = std::make_unique<LiveStereoStage>();
        auto mono = std::make_unique<LiveStage[]>(2);
        bool ok = build_lines(*lines, FS * b.q.os, set, RANGES) == Status::ok &&
                  build_pack(p, FS * b.q.os, set) == Status::ok &&
                  pair->prepare(FS, b.q.os, *lines, p) == Status::ok;
        for (int c = 0; c < 2; ++c) ok = ok && mono[c].prepare(FS, b.q.os, *lines, p) == Status::ok;
        if (!ok) { check(false, "live stereo prepare"); return; }
        auto toggled = std::make_unique<LiveStereoStage>();
        if (toggled->prepare(FS, b.q.os, *lines, p) != Status::ok) { check(false, "automation prepare"); return; }
        Vec ref[2] = {Vec(n), Vec(n)}, y[2] = {x[0], x[1]}, switched[2] = {Vec(n), Vec(n)};
        for (std::size_t i = 0; i < n; i += block) {
            const std::size_t len = std::min(n - i, block);
            const Mode m = i < 1800 ? Mode::P1 : i < 3700 ? Mode::T : i < 5700 ? Mode::P2 : Mode::P1;
            const double bias = i < 1500 ? BIAS_MA : i < 2050 ? 0.1 : i < 4600 ? 0.6 : 0.3;
            const Lpf filter = i < 2300 ? Lpf::off : i < 5000 ? Lpf::k4 : Lpf::k7;
            for (int c = 0; c < 2; ++c) {
                mono[c].set_mode(m);
                mono[c].set_bias(bias);
                mono[c].set_lpf(filter);
                mono[c].process(&x[c][i], &ref[c][i], len);
            }
            CountAllocs count;
            pair->set_targets(m, bias, filter, math);
            pair->process(&y[0][i], &y[1][i], &y[0][i], &y[1][i], len);
            toggled->set_targets(m, bias, filter, (i / block) % 2 ? LawMath::fast : LawMath::libm);
            toggled->process(&x[0][i], &x[1][i], &switched[0][i], &switched[1][i], len);
            g_process_allocs += count.n();
            ok = ok && pair->paired() && toggled->paired();
        }
        double err = 0.0, delta = 0.0;
        bool finite = true;
        for (int c = 0; c < 2; ++c) {
            for (double v : y[c]) ok = ok && std::isfinite(v);
            for (double v : switched[c]) finite = finite && std::isfinite(v);
            err = std::max(err, maxdiff(y[c], ref[c]));
            delta = std::max(delta, maxdiff(switched[c], ref[c]));
            ok = ok && pair->channel(c).switches() == 3 && pair->channel(c).nonconverged() == mono[c].nonconverged();
        }
        check(ok && err == 0.0, std::string("live stereo ") + to_string(math) +
              fmt(" vs two mono live voices, %.0fx, in-place, worst error %.3g V", b.q.os, err));
        // Requiring a nonzero difference against each held path catches a selector stuck on either law.
        check(finite && delta > 0.0 && delta <= TOL_BUILT_ABS,
              fmt("live maths automation across ramps and bridges, worst error %.3g V", delta));
    }
}

/* #194: re-pairing after a mono stretch (Gyre's mono -> stereo fallback, #183). Stereo, then mono (the right channel
 * paused), then a change while mono (a: P1 -> T and a bias ramp 0.45 -> 0.3 mA; b: the ramp alone), then stereo again
 * with reset_right() while the left is still in its switch and ramp. While the channels run apart, the output must be
 * bit for bit two mono LiveStages (the right one paused and reset at the same targets), and the two-lane kernel must not
 * run; once the left's switch and ramp have settled, paired() must be true again within one block and the kernel must
 * run (a try_pair() that silently stopped succeeding would cost the scalar voices' 1.6-2x CPU with no audio test
 * failing). From the block in which they pair again (the switch-over included) the right voice runs the left's pack
 * (mirror_line_from), so it is compared to the line's rounding only (TOL_BUILT_ABS). Every output sample must be finite. */
static void test_live_stereo_repair(const Bench& b) {
    constexpr std::size_t n = 4200, block = 113;
    // block starts; the ramp alone starts later, so that it is still running for several blocks after stereo_at
    constexpr std::size_t mono_at = 904, stereo_at = 2034;
    const Vec x[2] = {sine(4.0, 220.0, n), sine(0.7, 330.0, n)};
    for (bool mode_change : {true, false})
        for (LawMath math : {LawMath::libm, LawMath::fast}) {
            const std::string what = std::string("live stereo re-pairing after mono, ") +
                                     (mode_change ? "P1 -> T and a bias ramp" : "a bias ramp") + ", " + to_string(math);
            Settings set;
            set.math = math;
            auto lines = std::make_unique<Lines>();
            Pack p;
            auto pair = std::make_unique<LiveStereoStage>();
            auto mono = std::make_unique<LiveStage[]>(2);
            bool ok = build_lines(*lines, FS * b.q.os, set, RANGES) == Status::ok &&
                      build_pack(p, FS * b.q.os, set) == Status::ok && pair->prepare(FS, b.q.os, *lines, p) == Status::ok;
            for (int c = 0; c < 2; ++c) ok = ok && mono[c].prepare(FS, b.q.os, *lines, p) == Status::ok;
            if (!ok) { check(false, what + ": prepare"); return; }
            Vec y[2] = {Vec(n), Vec(n)}, ref[2] = {Vec(n), Vec(n)};
            const Mode m1 = mode_change ? Mode::T : Mode::P1;
            const std::size_t change_at = mode_change ? 1130 : 1921;
            const double b1 = 0.3;
            bool apart = true, resumed_mid = false;      // unpaired from the mono stretch until the left settles
            std::size_t paired_at = n, settled_at = n;   // the first block start after which paired() / the left settled
            std::uint64_t k_apart = 0;                   // kernel iterations when the channels went apart
            for (std::size_t i = 0; i < n; i += block) {
                const std::size_t len = std::min(n - i, block);
                const bool stereo = i < mono_at || i >= stereo_at;
                const Mode m = i < change_at ? Mode::P1 : m1;
                const double bias = i < change_at ? BIAS_MA : b1;
                for (int c = 0; c < 2; ++c) { mono[c].set_mode(m); mono[c].set_bias(bias); }
                pair->set_targets(m, bias, Lpf::off, math);
                if (i == stereo_at) {
                    const LiveStage& l = pair->channel(0);
                    resumed_mid = l.bias_moving() && (!mode_change || l.switching());
                    pair->reset_right();
                    mono[1].reset();                         // the reference: paused, then reset at the same targets
                }
                CountAllocs count;
                if (stereo) pair->process(&x[0][i], &x[1][i], &y[0][i], &y[1][i], len);
                else pair->process(&x[0][i], nullptr, &y[0][i], nullptr, len);
                g_process_allocs += count.n();
                mono[0].process(&x[0][i], &ref[0][i], len);
                if (stereo) mono[1].process(&x[1][i], &ref[1][i], len);
                if (i < mono_at) ok = ok && pair->paired();
                if (i + len == mono_at) k_apart = pair->kernel_iterations();
                if (i >= mono_at && apart) {
                    if (pair->paired()) { apart = false; paired_at = i; }
                    else ok = ok && pair->kernel_iterations() == k_apart;
                }
                const LiveStage& l = pair->channel(0);
                if (i >= stereo_at && settled_at == n && !l.switching() && !l.bias_moving()) settled_at = i;
            }
            // Bit for bit while apart: every sample before the block in which the channels paired again. From that
            // block on (the switch-over itself included) to the line's rounding. Every sample of both channels and both
            // references finite (a NaN would pass the comparisons: std::max drops it), the right one only where run.
            bool finite = true;
            double err = 0.0, after = 0.0;
            for (std::size_t i = 0; i < n; ++i)
                for (int c = 0; c < 2; ++c) {
                    if (c == 1 && i >= mono_at && i < stereo_at) continue;     // the right channel paused
                    finite = finite && std::isfinite(y[c][i]) && std::isfinite(ref[c][i]);
                    double& e = i < paired_at ? err : after;
                    e = std::max(e, std::fabs(y[c][i] - ref[c][i]));
                }
            const bool repaired = paired_at < n && paired_at >= settled_at && paired_at <= settled_at + block &&
                                  pair->paired() && pair->kernel_iterations() > k_apart;
            const std::string mid = std::string(resumed_mid ? "" : "NOT ") + (mode_change ? "mid-switch and mid-ramp" : "mid-ramp");
            check(ok && finite && resumed_mid && repaired && err == 0.0 && after <= TOL_BUILT_ABS,
                  what + fmt(", %.0fx: apart from sample %.0f, reset_right() at %.0f ", b.q.os, double(mono_at),
                             double(stereo_at)) + mid +
                  fmt(", paired again in the block at %.0f (left settled in the block at %.0f); worst error apart "
                      "%.3g V, from that block on %.3g V", double(paired_at), double(settled_at), err, after) +
                  (finite ? "" : "; NON-FINITE output"));
        }
}

// ---- 8. timings (informal) ------------------------------------------------------------------------------------
static void timings(const Bench& b) {
    using clk = std::chrono::steady_clock;
    const BiasLine& l = b.lines->line[0];
    Pack c = l.base;
    double i0[NI_MAX] = {c.i_dc[0], c.i_dc[1], c.i_dc[2]};
    const int N = 2000;
    auto t0 = clk::now();
    for (int k = 0; k < N; ++k) {
        const double rk = std::exp(l.log_rk(0.1 + 0.5 * k / N));
        double wac, wdc;
        l.weights(rk, wac, wdc);
        l.matrices(c, rk, wac);
        l.rest(c, wdc, i0);
    }
    auto t1 = clk::now();
    for (int k = 0; k < N / 10; ++k) {
        Pack e = l.base;
        double j0[NI_MAX];
        bool cv; int st;
        l.exact(e, 0.1 + 0.5 * k / (N / 10), j0, cv, st);
    }
    auto t2 = clk::now();
    auto s = make_stage(b, Mode::P1, 0.45);
    const Vec x = sine(1.0, 220.0, 4800);
    auto t3 = clk::now();
    run(*s, x, 64);
    auto t4 = clk::now();
    const double up = std::chrono::duration<double, std::micro>(t1 - t0).count() / N;
    const double ex = std::chrono::duration<double, std::micro>(t2 - t1).count() / (N / 10);
    const double bs = std::chrono::duration<double, std::micro>(t4 - t3).count() / 4800;
    const char* qn = b.q.os == 8 ? "standard" : "hq";
    if (!std::isfinite(c.x_dc[0])) std::printf("(timing pack non-finite)\n");
    metric(std::string("t_line_update_us_") + qn, up);
    metric(std::string("t_exact_us_") + qn, ex);
    metric(std::string("t_base_sample_us_") + qn, bs);
    std::printf("timing (%s, informal): line update %.3g us, exact() %.3g us, one base sample of the stage %.3g us (1 V)\n",
                qn, up, ex, bs);
}

int main(int argc, char** argv) {
    bool hq = false, options = false, stereo = false;
    for (int i = 1; i < argc; ++i) {
        const std::string a = argv[i];
        if (a == "--hq") hq = true;
        if (a == "--stereo") stereo = true;
        if (a == "--options") options = true;
        if (a == "--options-only") { Bench b(OS8); option_sweep(b); return 0; }
        if (a == "--bridge-sweep") { Bench b(OS8); bridge_sweep(b); return g_fail ? 1 : 0; }

    }
    auto t0 = std::chrono::steady_clock::now();
    std::vector<Quality> qs{OS8};
    if (hq || stereo) qs.push_back(OS16);
    for (const Quality& q : qs) {
        Bench b(q);
        if (stereo) { test_live_stereo(b); test_live_stereo_repair(b); continue; }
        test_line(b);
        test_rest(b);
        test_bias_moves(b, hq);
        test_mode_switches(b, hq);
        test_bridge_quiet_fade_in(b);
        test_filter_switches(b);
        if (q.os == 8) { test_block_sizes(b); test_nonfinite(b); test_extreme_finite_input(b); }
        if (options) option_sweep(b);
        timings(b);
    }
    check(!ALLOC_HOOKS || g_process_allocs == 0,
          fmt("no allocation in process(), throughout (%.0f)", double(g_process_allocs)));
    metric("alloc_hooks", ALLOC_HOOKS ? 1 : 0);
    metric("process_allocations", double(g_process_allocs));
    metric("seconds", std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count());
    std::printf("{%s, \"failures\": %d}\n", g_json.str().c_str(), g_fail);
    return g_fail ? 1 : 0;
}

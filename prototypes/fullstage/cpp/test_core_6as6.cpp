/* Tests for cpp/dk6as6_core.h (#104) against the Python 6AS6 DK stage's vectors (cpp/vectors_6as6.txt), plus the
 * realtime properties: no allocation in process(), FTZ/DAZ scoping, block-size invariance, the #7 / #112 fallbacks.
 *
 *   test_core_6as6 [vectors_6as6.txt]   run every test; one JSON line of measured errors; exit 1 on any failure
 *   test_core_6as6 stereo [vectors_6as6.txt]   the two-lane kernel (#135, cpp/dk6as6_stereo.h) against two mono
 *                    Stages on every case, per lane maths, and its solvers on fuzzed pairs; one JSON line
 *   test_core_6as6 cli FS OS MODE BIAS HARDNESS LPF DRIVE OUTPUT FIR [rec] [math=fast] [stereo] [lanes=per_lane]
 *                    [pair] [probe]     (FIR: default / shipped / k140)
 *                    stdin: float64 base-rate input; stdout: float64 output (then, with "rec", the internal-rate
 *                    Vg1k and Vg2k); stderr: one JSON line (pack, operating point, latency, stats). MODE P1 / T / P2,
 *                    LPF off / 4k / 7k, FIR default (the stage's DEFAULT_FIR) / shipped / k140. Experimental
 *                    settings are allowed (as validate.py runs
 *                    them). Used by cpp/validate_cpp_6as6.py and cpp/aliasing_6as6.py. #135: math=fast runs the
 *                    fast valve law (LawMath::fast); stereo runs the input as the left lane of a StereoStage (the right
 *                    lane gets 0.6 x the input reversed, so the lanes diverge) and outputs the left lane (lanes=: its
 *                    lane maths; with rec, the left lane's internal signals); pair is stereo with both lanes given and
 *                    returned: stdin is the left input then the right one (equal lengths), stdout the left output then
 *                    the right one, and the JSON line has the right lane's "stats_right"; probe adds the research probes' record (FastLaw's argument ranges, the converging
 *                    trials whose Jacobian was skipped) to the JSON line.
 *   test_core_6as6 law | solve2 | solve3 | restarts
 *                    stdin rows -> stdout: the valve law / the solvers, for the bit-exact comparison with the live
 *                    Python functions (cpp/tests/test_cpp_core_6as6.py)
 *   test_core_6as6 fastlaw | fm
 *                    stdin rows -> stdout: the law in libm and fast maths (fastlaw: v (4) -> 2 x (grid law i (3), J (12),
 *                    raised, two-port law i (2), J (8))); dk/fastmath.h's kernels against libm (fm: fn (0 exp, 1 log1p,
 *                    2 pow), x, y -> libm, fast), for the #135 error bounds (cpp/tests/test_cpp_core_6as6.py)
 * Build: c++ -std=c++17 -O2 -Wall -Wextra -pedantic -pthread -o test_core_6as6 cpp/test_core_6as6.cpp */
#define DK6AS6_PROBES 1        // the #135 research probes (defined below); not in the plugin or the bench
#include "dk6as6_stereo.h"     // includes dk6as6_core.h

#include <algorithm>
#include <cfloat>
#include <climits>
#include <cinttypes>
#include <cstdio>
#include <fstream>
#include <map>
#include <sstream>
#include <string>
#include <vector>

#include "alloc_hooks.h"   // allocation counting: g_count, CountAllocs, ALLOC_HOOKS

using namespace dk6as6;

// ---- the #135 research probes (dk6as6_core.h, DK6AS6_PROBES): fixed storage, no allocation on the audio thread ----
namespace dk6as6 {
namespace probe {
struct Range { const char* fn; double y, lo, hi; std::uint64_t n; };
static Range g_range[32];
static int g_nrange = 0;
static bool g_on = false;
static std::uint64_t g_skipped = 0, g_skipped_nonfinite = 0;
static void update(const char* fn, double y, double x) {
    int k = 0;
    while (k < g_nrange && !(std::strcmp(g_range[k].fn, fn) == 0 && g_range[k].y == y)) ++k;
    if (k == g_nrange) {
        if (g_nrange == 32) return;
        g_range[g_nrange++] = Range{fn, y, x, x, 0};
    }
    Range& r = g_range[k];
    r.lo = std::min(r.lo, x); r.hi = std::max(r.hi, x); ++r.n;
}
void fastlaw_arg(const char* fn, double x, double y) {
    if (!g_on) return;
    update(fn, y, x);
    if (std::strcmp(fn, "pow") == 0 && x > 0.0) update("pow_ylog", y, y * std::log(x));   // fm_pow's exp argument
}
void skipped_jacobian(bool finite) {
    if (!g_on) return;
    ++g_skipped;
    if (!finite) ++g_skipped_nonfinite;
}
}  // namespace probe
}  // namespace dk6as6

// ---- tolerances (cpp/README-6as6.md, "Tolerances") ----------------------------------------------------------------
// Set from the worst error measured (Apple clang 17 -O2 on arm64, with and without FP contraction) with the margin in
// brackets; CI runs them with g++ on x86-64 Linux and Apple clang on macOS (README-6as6.md, "Tests and tolerances"). All are many orders below
// dk/validate.CRIT (op 1e-3 relative, 0.1 dB) and below what the stage's own Newton tolerance (1e-6 V) moves.
static const double TOL_LAW = 1e-13;        // per output column / its max |value|; measured 4.3e-16      [230x]
static const double TOL_SOLVE = 1e-11;      // solvers alone: V abs, currents / 1 mA; measured 6.0e-13     [17x]
static const double TOL_COEF = 1e-10;       // max |dM| / max |M| per matrix, op point, rest; meas. 9.8e-12 [10x]
static const double TOL_RK = 1e-11;         // Rk relative (Brent, matrices rounding differently); 1.1e-13 [90x]
static const double TOL_RS = 1e-13;         // resampler / post-filter alone, / max |output|
static const double TOL_PINNED_ABS = 1e-9;  // V, stage on the Python pack (per-sample arithmetic); 6.8e-13
static const double TOL_BUILT_ABS = 1e-5;   // V, stage on the C++-built pack (matrix rounding); 4.2e-8
static const double TOL_ITER_FRAC = 1e-3;   // Newton iteration sums (borderline samples); measured: identical

// ---- small helpers -------------------------------------------------------------------------------------------
static int g_fail = 0;
static std::ostringstream g_json;
static void check(bool ok, const std::string& what) {
    if (!ok) { ++g_fail; std::fprintf(stderr, "FAIL: %s\n", what.c_str()); }
}
static void metric(const std::string& k, double v) {
    g_json << (g_json.tellp() > 0 ? ", " : "") << "\"" << k << "\": " << v;
}
using Vec = std::vector<double>;
using Vectors = std::map<std::string, Vec>;
static Vectors load(const std::string& path) {
    Vectors m;
    std::ifstream f(path);
    if (!f) { std::fprintf(stderr, "cannot open %s\n", path.c_str()); std::exit(2); }
    std::string line;
    while (std::getline(f, line)) {
        if (line.empty() || line[0] == '#') continue;
        std::istringstream is(line);
        std::string name; size_t n;
        is >> name >> n;
        Vec v(n);
        for (size_t i = 0; i < n; ++i) {
            std::string t; is >> t;
            v[i] = std::strtod(t.c_str(), nullptr);       // "nan" reads as NaN
        }
        m[name] = std::move(v);
    }
    return m;
}
static const Vec& need(const Vectors& m, const std::string& k) {
    auto it = m.find(k);
    if (it == m.end()) { std::fprintf(stderr, "missing vector %s\n", k.c_str()); std::exit(2); }
    return it->second;
}
static double maxabs(const double* a, size_t n) { double m = 0; for (size_t i = 0; i < n; ++i) m = std::max(m, std::fabs(a[i])); return m; }
static double maxdiff(const double* a, const double* b, size_t n) {
    double m = 0;
    for (size_t i = 0; i < n; ++i) {
        if (std::isnan(a[i]) && std::isnan(b[i])) continue;
        const double d = std::fabs(a[i] - b[i]);
        m = std::isnan(d) ? INFINITY : std::max(m, d);
    }
    return m;
}
static bool same_bits(double a, double b) { return std::memcmp(&a, &b, 8) == 0 || (std::isnan(a) && std::isnan(b)); }
static std::string fmt(double v) { char b[32]; std::snprintf(b, sizeof b, "%g", v); return b; }
static const char* MODE_NAMES[3] = {"P1", "T", "P2"};
static std::string pack_name(const std::string& mode, double h, double bias, int os, double fs) {
    return "pack." + mode + "." + (h != 0.0 ? "g" : "n") + "." + fmt(bias) + "." + std::to_string(os) + "." +
           std::to_string(long(fs));
}
static const FirDesign& fir_of(double k) { return k == 1.0 ? dkcore::K140_FIR : dkcore::SHIPPED_FIR; }

// ---- params, law, solvers ----------------------------------------------------------------------------------------
static void test_params(const Vectors& V) {
    const Vec& p = need(V, "par.dual_control");
    const double mine[13] = {DUAL_CONTROL.MU, DUAL_CONTROL.EX, DUAL_CONTROL.KG1, DUAL_CONTROL.KP, DUAL_CONTROL.FMAX,
                             DUAL_CONTROL.MU3, DUAL_CONTROL.V3C, DUAL_CONTROL.S3, DUAL_CONTROL.P3, DUAL_CONTROL.RI,
                             DUAL_CONTROL.KVB, DUAL_CONTROL.KR, DUAL_CONTROL.XA};
    bool eq = p.size() == 13;
    for (int k = 0; eq && k < 13; ++k) eq = same_bits(mine[k], p[k]);
    check(eq, "DUAL_CONTROL equals fit_results.json bit for bit");
    const Vec& g = need(V, "par.grid");
    const GridParams gp = grid();
    check(same_bits(gp.GG, g[0]) && same_bits(gp.XI, g[1]) && same_bits(gp.CG, g[2]) && same_bits(gp.hardness, g[3]),
          "grid() equals pentode.GRID bit for bit");
}

static void test_law(const Vectors& V) {
    const Vec& in = need(V, "law.in");
    const Vec& rn = need(V, "law.nogrid");
    const Vec& rg = need(V, "law.grid");
    const size_t n = in.size() / 4;
    Vec gn(n * 10), gg(n * 15);
    const GridParams g = grid();
    for (size_t k = 0; k < n; ++k) {
        const double v[4] = {in[4 * k], in[4 * k + 1], in[4 * k + 2], in[4 * k + 3]};
        Law a, b, c;
        currents<true>(v, DUAL_CONTROL, a);
        currents<false>(v, DUAL_CONTROL, c);
        gn[10 * k] = a.i[0]; gn[10 * k + 1] = a.i[1];
        for (int j = 0; j < 4; ++j) { gn[10 * k + 2 + j] = a.J[0][j]; gn[10 * k + 6 + j] = a.J[1][j]; }
        check(same_bits(a.i[0], c.i[0]) && same_bits(a.i[1], c.i[1]), "currents_only == currents' values");
        currents_grid<true>(v, DUAL_CONTROL, g, b);
        for (int q = 0; q < 3; ++q) gg[15 * k + q] = b.i[q];
        for (int q = 0; q < 3; ++q) for (int j = 0; j < 4; ++j) gg[15 * k + 3 + 4 * q + j] = b.J[q][j];
    }
    auto colerr = [&](const Vec& got, const Vec& ref, int w) {
        double worst = 0.0;
        long eq = 0;
        for (int c = 0; c < w; ++c) {
            double m = 0.0, d = 0.0;
            for (size_t k = 0; k < n; ++k) m = std::max(m, std::fabs(ref[w * k + c]));
            for (size_t k = 0; k < n; ++k) {
                d = std::max(d, std::fabs(got[w * k + c] - ref[w * k + c]));
                eq += same_bits(got[w * k + c], ref[w * k + c]);
            }
            worst = std::max(worst, m > 0 ? d / m : d);
        }
        return std::make_pair(worst, double(eq) / double(n * w));
    };
    const auto en = colerr(gn, rn, 10), eg = colerr(gg, rg, 15);
    metric("law_nogrid_err", en.first); metric("law_nogrid_bit_equal_frac", en.second);
    metric("law_grid_err", eg.first); metric("law_grid_bit_equal_frac", eg.second);
    check(en.first <= TOL_LAW && eg.first <= TOL_LAW, "valve law vs pentode.currents / currents_grid");
}

static void K_from(const Vec& k, int ni, double (&K)[4][3]) {
    for (int r = 0; r < 4; ++r) for (int c = 0; c < 3; ++c) K[r][c] = c < ni ? k[ni * r + c] : 0.0;
}

static void test_solvers(const Vectors& V) {
    double worst = 0.0;
    long it_mismatch = 0, rows = 0, bit_eq = 0;
    for (int which = 2; which <= 3; ++which) {
        const std::string tag = which == 2 ? "solve2" : "solve3";
        double K[4][3];
        K_from(need(V, tag + ".K"), which, K);
        const Vec& in = need(V, tag + ".in");
        const Vec& out = need(V, tag + ".out");
        const size_t n = in.size() / 10;
        for (size_t k = 0; k < n; ++k) {
            const double* r = &in[10 * k];
            const double p[4] = {r[0], r[1], r[2], r[3]}, i0[3] = {r[4], r[5], r[6]};
            const Newton nw{int(r[7]), r[8], r[9]};
            const Solution s = which == 2 ? solve(p, K, i0[0], i0[1], DUAL_CONTROL, nw)
                                          : solve_grid(p, K, i0, DUAL_CONTROL, grid(), nw);
            const double* o = &out[10 * k];
            double e = 0.0;
            bool eq = true;
            for (int q = 0; q < 4; ++q) { e = std::max(e, std::fabs(s.v[q] - o[q])); eq = eq && same_bits(s.v[q], o[q]); }
            for (int q = 0; q < 3; ++q) { e = std::max(e, std::fabs(s.i[q] - o[4 + q]) / 1e-3); eq = eq && same_bits(s.i[q], o[4 + q]); }
            if (std::isnan(e)) e = INFINITY;
            worst = std::max(worst, e);
            it_mismatch += (s.it != int(o[7])) || (s.ok != (o[8] != 0.0));
            bit_eq += eq;
            ++rows;
        }
    }
    {   // the restart contract
        const Vec& in = need(V, "restarts.in");
        const Vec& out = need(V, "restarts.out");
        double K[4][3];
        K_from(need(V, "solve3.K"), 3, K);
        const size_t n = in.size() / 16;
        long recovered = 0;
        for (size_t k = 0; k < n; ++k) {
            const double* r = &in[16 * k];
            const double p[4] = {r[0], r[1], r[2], r[3]};
            const double st[3][3] = {{r[4], r[5], r[6]}, {r[7], r[8], r[9]}, {r[10], r[11], r[12]}};
            const Newton nw{int(r[13]), r[14], r[15]};
            const Solution s = solve_grid_restarts(p, K, st, DUAL_CONTROL, grid(), nw);
            const double* o = &out[11 * k];
            double e = 0.0;
            bool eq = true;
            for (int q = 0; q < 4; ++q) { e = std::max(e, std::fabs(s.v[q] - o[q])); eq = eq && same_bits(s.v[q], o[q]); }
            for (int q = 0; q < 3; ++q) { e = std::max(e, std::fabs(s.i[q] - o[4 + q]) / 1e-3); eq = eq && same_bits(s.i[q], o[4 + q]); }
            if (std::isnan(e)) e = INFINITY;
            worst = std::max(worst, e);
            it_mismatch += (s.it != int(o[7])) || (s.ok != (o[8] != 0.0)) || (s.attempts != int(o[10]));
            recovered += s.ok && s.attempts > 1;
            check(s.it <= 3 * nw.max_it, "restarts: iterations bounded by 3 x max_it");
            bit_eq += eq;
            ++rows;
        }
        metric("restart_rows_recovered", double(recovered));
    check(recovered >= 4, "restarts: some rows converge only on a later start");
    }
    metric("solve_rows", double(rows));
    metric("solve_err", worst);
    metric("solve_bit_equal_frac", double(bit_eq) / double(rows));
    metric("solve_it_mismatch", double(it_mismatch));
    check(worst <= TOL_SOLVE && it_mismatch == 0, "solvers vs solver.solve / solve_grid / solve_grid_restarts");
}

static void test_knob(const Vectors& V) {
    const Vec& k = need(V, "knob.in"); const Vec& b = need(V, "knob.bias");
    double e = 0.0;
    for (size_t i = 0; i < k.size(); ++i) e = std::max(e, std::fabs(knob_bias(k[i]) / b[i] - 1.0));
    const Vec& bi = need(V, "knob.bias_in"); const Vec& kn = need(V, "knob.knob");
    for (size_t i = 0; i < bi.size(); ++i) e = std::max(e, std::fabs(bias_knob(bi[i]) - kn[i]) / 11.0);
    metric("knob_err", e);
    check(e <= 1e-14, "knob_bias / bias_knob");
    check(std::isnan(knob_bias(0.5)) && std::isnan(bias_knob(0.7)), "knob law outside its range");
}

// ---- packs ---------------------------------------------------------------------------------------------------
static Pack pinned_pack(const Vectors& V, const std::string& name) {
    const Vec& cfg = need(V, name + ".cfg");
    Pack p{};
    p.fs = cfg[0] * cfg[1];
    p.mode = Mode(int(cfg[2]));
    p.grid = cfg[3] != 0.0;
    p.g = grid(cfg[3]);
    p.bias_ma = cfg[4];
    p.nu = int(cfg[5]); p.ni = int(cfg[6]);
    p.supported = cfg[7] != 0.0;
    p.rk = need(V, name + ".rk")[0];
    auto fill = [&](const char* k, double* dst, int R, int C, int rc, int cc) {
        const Vec& v = need(V, name + "." + k);
        for (int r = 0; r < R; ++r) for (int c = 0; c < C; ++c) dst[r * C + c] = (r < rc && c < cc) ? v[r * cc + c] : 0.0;
    };
    fill("A", &p.A[0][0], NX, NX, NX, NX);
    fill("B", &p.B[0][0], NX, NU_MAX, NX, p.nu);
    fill("C", &p.C[0][0], NX, NI_MAX, NX, p.ni);
    fill("D", &p.D[0][0], NOUT, NX, NOUT, NX);
    fill("E", &p.E[0][0], NOUT, NU_MAX, NOUT, p.nu);
    fill("F", &p.F[0][0], NOUT, NI_MAX, NOUT, p.ni);
    fill("G", &p.G[0][0], NV, NX, NV, NX);
    fill("H", &p.H[0][0], NV, NU_MAX, NV, p.nu);
    fill("K", &p.K[0][0], NV, NI_MAX, NV, p.ni);
    const Vec& op = need(V, name + ".op");
    for (int q = 0; q < 4; ++q) p.op.v[q] = op[q];
    for (int q = 0; q < 3; ++q) p.op.i[q] = op[4 + q];
    p.op.ik = op[7];
    const Vec& nd = need(V, name + ".nodes");
    for (int q = 0; q < NNODES; ++q) p.op.nodes[q] = nd[q];
    const Vec& rest = need(V, name + ".rest");
    size_t j = 0;
    for (int q = 0; q < NX; ++q) p.x_dc[q] = rest[j++];
    for (int q = 0; q < NI_MAX; ++q) p.i_dc[q] = q < p.ni ? rest[j++] : 0.0;
    for (int q = 0; q < NV; ++q) p.p_dc[q] = rest[j++];
    for (int q = 0; q < NOUT; ++q) p.y_dc[q] = rest[j++];
    return p;
}
static Settings settings_of(Mode m, double hardness, double bias, Lpf lpf = Lpf::off, const FirDesign& fir = DEFAULT_FIR) {
    Settings s;
    s.mode = m; s.grid_hardness = hardness; s.bias_ma = bias; s.lpf = lpf; s.experimental = true; s.fir = fir;
    return s;
}

static double rel_block(const double* a, const double* b, size_t n) {
    const double m = maxabs(b, n);
    return m > 0 ? maxdiff(a, b, n) / m : maxdiff(a, b, n);
}

static void test_packs(const Vectors& V) {
    double worst = 0.0, worst_rk = 0.0, worst_op = 0.0;
    long n = 0;
    for (const auto& kv : V) {
        const std::string& k = kv.first;
        if (k.rfind("pack.", 0) != 0 || k.size() < 4 || k.compare(k.size() - 4, 4, ".cfg") != 0) continue;
        const std::string name = k.substr(0, k.size() - 4);
        const Vec& cfg = kv.second;
        const Pack ref = pinned_pack(V, name);
        Pack got;
        const Status st = build_pack(got, cfg[0] * cfg[1], settings_of(Mode(int(cfg[2])), cfg[3], cfg[4]));
        check(st == Status::ok, name + " builds (" + to_string(st) + ")");
        if (st != Status::ok) continue;
        ++n;
        worst_rk = std::max(worst_rk, std::fabs(got.rk / ref.rk - 1.0));
        const double* gm[] = {&got.A[0][0], &got.B[0][0], &got.C[0][0], &got.D[0][0], &got.E[0][0], &got.F[0][0],
                              &got.G[0][0], &got.H[0][0], &got.K[0][0]};
        const double* rm[] = {&ref.A[0][0], &ref.B[0][0], &ref.C[0][0], &ref.D[0][0], &ref.E[0][0], &ref.F[0][0],
                              &ref.G[0][0], &ref.H[0][0], &ref.K[0][0]};
        const size_t sz[] = {NX * NX, NX * NU_MAX, NX * NI_MAX, NOUT * NX, NOUT * NU_MAX, NOUT * NI_MAX, NV * NX,
                             NV * NU_MAX, NV * NI_MAX};
        for (int m = 0; m < 9; ++m) worst = std::max(worst, rel_block(gm[m], rm[m], sz[m]));
        // the operating point: voltages / node voltages relative to their max, currents relative to Ik
        double e = std::max(rel_block(got.op.v, ref.op.v, 4), rel_block(got.op.nodes, ref.op.nodes, NNODES));
        for (int q = 0; q < 3; ++q) e = std::max(e, std::fabs(got.op.i[q] - ref.op.i[q]) / ref.op.ik);
        e = std::max(e, std::fabs(got.op.ik / ref.op.ik - 1.0));
        e = std::max(e, rel_block(got.x_dc, ref.x_dc, NX));
        e = std::max(e, std::max(rel_block(got.p_dc, ref.p_dc, NV), std::fabs(got.y_dc[0] - ref.y_dc[0]) / 200.0));
        worst_op = std::max(worst_op, e);
        check(got.supported == ref.supported, name + " supported flag");
        check(got.nu == ref.nu && got.ni == ref.ni, name + " dimensions");
        check(std::fabs(got.op.ik / (cfg[4] * 1e-3) - 1.0) < 1e-10, name + " draws its target current");
    }
    metric("packs", double(n));
    metric("coef_err", worst); metric("rk_err", worst_rk); metric("op_err", worst_op);
    check(n >= 24 && worst <= TOL_COEF && worst_rk <= TOL_RK && worst_op <= TOL_COEF, "packs vs circuit.build / stage");
}

static void test_lpf_and_k140(const Vectors& V) {
    {
        const Vec& x = need(V, "lpf.in"); const Vec& y = need(V, "lpf.out");
        PostFilter pf;
        check(pf.prepare(8 * 48000.0, Lpf::off), "PostFilter prepares");
        Vec g(x.size());
        for (size_t i = 0; i < x.size(); ++i) {
            if (i == 100) pf.set_position(Lpf::k4);
            if (i == 3000) pf.set_position(Lpf::k7);
            g[i] = pf.tick(x[i]);
        }
        const double e = rel_block(g.data(), y.data(), y.size());
        metric("lpf_err", e);
        check(e <= TOL_RS, "PostFilter vs lpf.PostFilter (fade, mid-fade change)");
        check(pf.fade_samples() == 5760, "XFADE_S at 8 x 48 kHz is 5760 samples");
    }
    double et = 0.0, er = 0.0;
    for (double fs : {48000.0, 44100.0}) {
        dk6as6::Stage::Resampler r;
        check(r.prepare(8, fs, dkcore::K140_FIR), "k140 prepares");
        const std::string n0 = "taps.k140_" + std::to_string(dkcore::first_fir_taps(fs, dkcore::K140_FIR));
        et = std::max(et, maxdiff(r.taps(0), need(V, n0).data(), need(V, n0).size()));
        et = std::max(et, maxdiff(r.taps(1), need(V, "taps.k140_47").data(), 47));
        for (int os : {8, 16}) {
            const std::string p = "rsk140_" + std::to_string(long(fs)) + "_" + std::to_string(os);
            dk6as6::Stage::Resampler u, d;
            u.prepare(os, fs, dkcore::K140_FIR); d.prepare(os, fs, dkcore::K140_FIR);
            const Vec& ui = need(V, p + ".up.in"); const Vec& uo = need(V, p + ".up.out");
            Vec go(uo.size());
            for (size_t i = 0; i < ui.size(); ++i) u.up(ui[i], &go[i * os]);
            er = std::max(er, rel_block(go.data(), uo.data(), uo.size()));
            const Vec& di = need(V, p + ".down.in"); const Vec& dout = need(V, p + ".down.out");
            Vec gd(dout.size());
            for (size_t i = 0; i < dout.size(); ++i) gd[i] = d.down(&di[i * os]);
            er = std::max(er, rel_block(gd.data(), dout.data(), dout.size()));
        }
    }
    metric("k140_taps_err", et); metric("k140_rs_err", er);
    check(et <= 1e-14 && er <= TOL_RS, "k140 taps and resampler vs dk.resample (fir=)");
    // the shipped design through the 6AS6 stage's (larger) resampler instantiation equals dk_core.h's Resampler
    dkcore::Resampler a; dk6as6::Stage::Resampler b;
    a.prepare(8, 44100.0); b.prepare(8, 44100.0, dkcore::SHIPPED_FIR);
    bool same = a.latency_samples() == b.latency_samples();
    double ua[8], ub[8];
    for (int i = 0; i < 300 && same; ++i) {
        const double x = std::sin(0.01 * i) + (i == 7 ? 1.0 : 0.0);
        a.up(x, ua); b.up(x, ub);
        for (int j = 0; j < 8; ++j) same = same && same_bits(ua[j], ub[j]);
        same = same && same_bits(a.down(ua), b.down(ub));
    }
    check(same, "shipped design in the 6AS6 instantiation == dkcore::Resampler bit for bit");
    check(!dkcore::Resampler().prepare(8, 48000.0, dkcore::K140_FIR), "k140 refused by the 12AX7 resampler's capacity");
}

// ---- the stage -----------------------------------------------------------------------------------------------
struct CaseCfg {
    double fs; int os; Mode mode; double h, bias, drive, output; Lpf lpf; long switch_at; Lpf to; Newton nw;
    double fir; bool supported;
};
static CaseCfg parse_cfg(const Vec& c) {
    return CaseCfg{c[0], int(c[1]), Mode(int(c[2])), c[3], c[4], c[5], c[6], Lpf(int(c[7])), long(c[8]), Lpf(int(c[9])),
                   Newton{int(c[10]), c[11], c[12]}, c[13], c[14] != 0.0};
}
static Status setup(dk6as6::Stage& s, const Vectors& V, const CaseCfg& k, bool pinned) {
    Status st;
    if (pinned) {
        Pack p = pinned_pack(V, pack_name(MODE_NAMES[int(k.mode)], k.h, k.bias, k.os, k.fs));
        p.newton = k.nw;
        st = s.prepare_pack(k.fs, k.os, p, k.lpf, fir_of(k.fir));
    } else {
        Settings set = settings_of(k.mode, k.h, k.bias, k.lpf, fir_of(k.fir));
        st = s.prepare(k.fs, Quality{k.os, 0.0}, set);
        if (st == Status::ok && !(k.nw.max_it == 50 && k.nw.tol_v == 1e-6 && k.nw.tol_f == 1e-6)) {   // runtime only
            Pack p = s.pack();
            p.newton = k.nw;
            st = s.prepare_pack(k.fs, k.os, p, k.lpf, fir_of(k.fir));
        }
    }
    s.set_drive(k.drive);
    s.set_output(k.output);
    s.set_lpf(k.lpf);
    s.reset();
    return st;
}
// process x in blocks of `block` (0: one call), switching the post-filter at k.switch_at; returns allocations
static long run_blocks(dk6as6::Stage& s, const CaseCfg& k, const Vec& x, Vec& y, size_t block) {
    y.assign(x.size(), 0.0);
    long allocs = 0;
    size_t i = 0;
    while (i < x.size()) {
        size_t n = block ? std::min(block, x.size() - i) : x.size() - i;
        if (k.switch_at >= 0 && i < size_t(k.switch_at)) n = std::min(n, size_t(k.switch_at) - i);
        if (k.switch_at >= 0 && i == size_t(k.switch_at)) s.set_lpf(k.to);
        CountAllocs c;
        s.process(&x[i], &y[i], n);
        allocs += c.n();
        i += n;
    }
    return allocs;
}

static void test_cases(const Vectors& V) {
    double worst_p = 0.0, worst_b = 0.0, worst_it = 0.0;
    long cases = 0, allocs = 0, block_diff = 0;
    std::string worst_b_name, worst_p_name;
    for (const auto& kv : V) {
        const std::string& key = kv.first;
        if (key.rfind("case.", 0) != 0 || key.compare(key.size() - 4, 4, ".cfg") != 0) continue;
        const std::string name = key.substr(0, key.size() - 4);
        const CaseCfg k = parse_cfg(kv.second);
        const Vec& x = need(V, name + ".in");
        const Vec& ref = need(V, name + ".out");
        const Vec& rs = need(V, name + ".stats");
        ++cases;
        for (int pinned = 1; pinned >= 0; --pinned) {
            dk6as6::Stage s;
            const Status st = setup(s, V, k, pinned);
            check(st == Status::ok, name + " prepares (" + to_string(st) + ")");
            if (st != Status::ok) continue;
            Vec y, y2, y3;
            allocs += run_blocks(s, k, x, y, 0);
            const Stats a = s.stats();
            const double e = maxdiff(y.data(), ref.data(), ref.size());
            if (pinned) { if (e > worst_p) { worst_p = e; worst_p_name = name; } }
            else if (e > worst_b) { worst_b = e; worst_b_name = name; }
            check(e <= (pinned ? TOL_PINNED_ABS : TOL_BUILT_ABS), name + (pinned ? " pinned" : " built") + " output, err " + fmt(e));
            check(a.samples == std::uint64_t(rs[0]), name + " sample count");
            const double fi = std::fabs(double(a.iterations) - rs[1]) / rs[1];
            worst_it = std::max(worst_it, fi);
            check(fi <= TOL_ITER_FRAC, name + " iteration sum");
            check(std::fabs(double(a.nonconverged) - rs[2]) <= TOL_ITER_FRAC * rs[0], name + " nonconverged");
            check(std::fabs(double(a.restarted) - rs[4]) <= TOL_ITER_FRAC * rs[0], name + " restarted");
            check(std::fabs(double(a.out_of_law) - rs[5]) <= TOL_ITER_FRAC * rs[0], name + " out of law");
            check(a.max_iterations <= 3 * k.nw.max_it, name + " iterations bounded by 3 x max_it");
            if (pinned) {
                const Vec& hist = need(V, name + ".hist");
                double l1 = 0.0;
                for (int b = 0; b < Stats::HIST; ++b)
                    l1 += std::fabs(double(a.histogram[b]) - (size_t(b) < hist.size() ? hist[b] : 0.0));
                check(l1 / rs[0] <= TOL_ITER_FRAC, name + " iteration histogram");
            }
            // block-size invariance: bit for bit
            setup(s, V, k, pinned); allocs += run_blocks(s, k, x, y2, 1);
            setup(s, V, k, pinned); allocs += run_blocks(s, k, x, y3, 37);
            for (size_t i = 0; i < y.size(); ++i) block_diff += !same_bits(y[i], y2[i]) || !same_bits(y[i], y3[i]);
        }
    }
    metric("cases", double(cases));
    metric("pinned_err", worst_p); metric("built_err", worst_b); metric("iter_frac_err", worst_it);
    metric("process_allocations", double(allocs));
    metric("block_size_diff_samples", double(block_diff));
    std::fprintf(stderr, "worst pinned %s %.3g, worst built %s %.3g\n", worst_p_name.c_str(), worst_p,
                 worst_b_name.c_str(), worst_b);
    check(cases >= 40, "case count");
    check(!ALLOC_HOOKS || allocs == 0, "no allocation in process()");
    check(block_diff == 0, "block-size invariance (1 / 37 / whole), bit for bit");
}

static void test_internal(const Vectors& V) {
    dk6as6::Stage s;
    Pack p = pinned_pack(V, "pack.T.g.0.45.8.48000");
    check(s.prepare_pack(48000.0, 8, p, Lpf::k7) == Status::ok, "internal: prepare_pack");
    const Vec& in = need(V, "internal.in");
    const size_t n = in.size();
    Vec out(n), vgk(n), vg2k(n), vak(n), ig1(n), ipk(n);
    std::vector<std::uint16_t> it(n);
    Record r; r.vgk = vgk.data(); r.vg2k = vg2k.data(); r.vak = vak.data(); r.ig1 = ig1.data(); r.ipk = ipk.data();
    r.it = it.data();
    long allocs;
    { CountAllocs c; s.process_internal(in.data(), out.data(), n, &r); allocs = c.n(); }
    double e = maxdiff(out.data(), need(V, "internal.out").data(), n);
    e = std::max(e, maxdiff(vgk.data(), need(V, "internal.vgk").data(), n));
    e = std::max(e, maxdiff(vg2k.data(), need(V, "internal.vg2k").data(), n));
    e = std::max(e, maxdiff(vak.data(), need(V, "internal.vak").data(), n));
    const double ei = std::max(maxdiff(ig1.data(), need(V, "internal.ig1").data(), n),
                               maxdiff(ipk.data(), need(V, "internal.ipk").data(), n));
    long itd = 0;
    const Vec& ri = need(V, "internal.iters");
    for (size_t i = 0; i < n; ++i) itd += it[i] != std::uint16_t(ri[i]);
    metric("internal_err", e); metric("internal_current_err", ei); metric("internal_iter_mismatch", double(itd));
    check(e <= TOL_PINNED_ABS && ei <= 1e-12 && itd == 0 && (!ALLOC_HOOKS || allocs == 0), "process_internal vs Python");
}

// #7 / #112: forced failures keep a finite best iterate, are counted, and the bound holds; NaN input
static void test_fallbacks() {
    dk6as6::Stage s;
    Settings set = settings_of(Mode::T, 1.0, 0.6);
    check(s.prepare(48000.0, OS8, set) == Status::ok, "fallback: prepare");
    Pack p = s.pack();
    p.newton = Newton{1, 0.0, 0.0};
    s.prepare_pack(48000.0, 8, p);
    Vec x(256), y(256);
    for (size_t i = 0; i < x.size(); ++i) x[i] = 8.0 * std::sin(2 * PI * 1000.0 * double(i) / 48000.0);
    x[10] = NAN; x[11] = INFINITY;
    long allocs;
    { CountAllocs c; s.process(x.data(), y.data(), x.size()); allocs = c.n(); }
    bool finite = true;
    for (double v : y) finite = finite && std::isfinite(v);
    const Stats& a = s.stats();
    check(finite, "fallback: finite output with every sample failing");
    check(a.nonconverged == a.samples && a.restarted == a.samples && a.nonfinite_inputs == 2, "fallback: counted");
    check(a.max_iterations <= 3, "fallback: 3 x max_it");
    check(!ALLOC_HOOKS || allocs == 0, "fallback: no allocation");
    metric("fallback_nonconverged", double(a.nonconverged));
    // the warm start never restarted at the defaults on a validated signal (PR #128: worst 15 iterations)
    set = settings_of(Mode::P1, 1.0, 0.45);
    s.prepare(48000.0, OS8, set);
    s.process(x.data(), y.data(), x.size());
    check(s.stats().nonconverged == 0 && s.stats().max_iterations <= 15, "defaults converge on 8 V");
}

static void test_settings() {
    Pack p;
    Settings s;
    check(build_pack(p, 384000.0, s) == Status::ok && p.supported, "default setting builds, supported");
    s.mode = Mode::P2;
    check(build_pack(p, 384000.0, s) == Status::unsupported_setting, "P2 refused without experimental");
    s.experimental = true;
    check(build_pack(p, 384000.0, s) == Status::ok && !p.supported, "P2 runs experimental, flagged");
    s = Settings{}; s.mode = Mode::T; s.bias_ma = 0.55;
    check(build_pack(p, 384000.0, s) == Status::unsupported_setting, "T 0.55 mA with grid current refused");
    // #113: T with grid current is supported to 0.35 mA (it was 0.5); above, experimental only
    s.bias_ma = 0.35;
    check(build_pack(p, 384000.0, s) == Status::ok && p.supported, "T 0.35 mA with grid current supported (#113)");
    s.bias_ma = 0.36;
    check(build_pack(p, 384000.0, s) == Status::unsupported_setting, "T 0.36 mA with grid current refused (#113)");
    s.bias_ma = 0.5; s.experimental = true;
    check(build_pack(p, 384000.0, s) == Status::ok && !p.supported, "T 0.5 mA runs experimental, flagged (#113)");
    s.experimental = false;
    s.grid_hardness = 0.0; s.bias_ma = 0.35;
    check(build_pack(p, 384000.0, s) == Status::unsupported_setting, "T 0.35 mA without grid current refused");
    s = Settings{}; s.bias_ma = 50.0; s.experimental = true;
    check(build_pack(p, 384000.0, s) == Status::bias_out_of_range, "50 mA is outside what Rk can set");
    s = Settings{}; s.bias_ma = -1.0;
    check(build_pack(p, 384000.0, s) == Status::bad_argument, "negative bias");
    dk6as6::Stage st;
    check(st.prepare(48000.0, dkcore::ECO) == Status::bad_argument, "no eco (a pre-warped quality is refused)");
    check(st.prepare(0.0) == Status::bad_argument, "fs 0 refused");
    // the bias meter: Vk = Rk Ik at the operating point
    check(st.prepare(48000.0) == Status::ok, "default prepare");
    const Pack& q = st.pack();
    check(std::fabs(q.op.nodes[CATH] / (q.rk * q.op.ik) - 1.0) < 1e-9, "Vk = Rk Ik");
    metric("default_rk", q.rk); metric("default_vk", q.op.nodes[CATH]); metric("default_va", q.op.nodes[ANODE]);
}

// #113: the offered tiers are target internal rates (Eco 384, Standard 768, HQ 1536 kHz at 48 kHz); the factor
// halves as the host rate doubles. The table is stage.TIER_OS / tier_os's (dk6as6/tests/test_dk6as6_stage.py).
static void test_tiers() {
    struct Row { double fs; int eco, standard, hq; };
    const Row rows[] = {{44100.0, 8, 16, 32}, {48000.0, 8, 16, 32}, {88200.0, 4, 8, 16}, {96000.0, 4, 8, 16},
                        {176400.0, 2, 4, 8}, {192000.0, 2, 4, 8}, {384000.0, 2, 2, 4}, {32000.0, 16, 32, 32},
                        {22050.0, 16, 32, 32}};
    bool ok = true;
    for (const Row& r : rows)
        ok = ok && tier_os(Tier::eco, r.fs) == r.eco && tier_os(Tier::standard, r.fs) == r.standard &&
             tier_os(Tier::hq, r.fs) == r.hq;
    check(ok, "tier_os: 8x / 16x / 32x at 44.1 / 48 kHz, scaled by the host rate, clamped to [2, MAX_OS]");
    check(tier_os(Tier::standard, 0.0) == 0 && tier_os(Tier::standard, -48000.0) == 0 &&
          tier_os(Tier::standard, NAN) == 0 && tier_os(Tier::standard, INFINITY) == 0 && tier_os(Tier(7), 48e3) == 0,
          "tier_os: no factor for a bad rate or tier");
    static_assert(tier_os(Tier::hq, 48000.0) == 32, "HQ is 32x at 48 kHz");
    // every tier prepares at every common host rate, with the factor tier_os gives (32x included)
    long bad = 0;
    for (double fs : {44100.0, 48000.0, 88200.0, 96000.0, 176400.0, 192000.0})
        for (Tier t : {Tier::eco, Tier::standard, Tier::hq}) {
            dk6as6::Stage st;
            bad += st.prepare(fs, tier_quality(t, fs)) != Status::ok || st.oversampling() != tier_os(t, fs);
        }
    check(bad == 0, "every tier prepares at every host rate at its own factor");
}

static void test_rates_and_silence() {
    long bad = 0;
    double silence = 0.0;
    for (double fs : {44100.0, 48000.0, 88200.0, 96000.0, 176400.0, 192000.0})
        for (Quality q : {OS8, OS16}) {
            dk6as6::Stage s;
            if (s.prepare(fs, q) != Status::ok) { ++bad; continue; }
            Vec x(512), y(512);
            for (size_t i = 0; i < x.size(); ++i) x[i] = 4.0 * std::sin(2 * PI * 997.0 * double(i) / fs);
            s.process(x.data(), y.data(), x.size());
            for (double v : y) bad += !std::isfinite(v);
            bad += s.stats().nonconverged != 0;
            s.reset();
            Vec z(2048, 0.0), w(2048);
            s.process(z.data(), w.data(), z.size());
            for (double v : w) silence = std::max(silence, std::fabs(v - s.pack().y_dc[0]));
        }
    metric("rates_bad", double(bad)); metric("silence_max_v", silence);
    check(bad == 0, "every host rate x quality prepares and runs");
    check(silence < 1e-12, "silence stays at the operating point's out node (deviation form)");
}

static void test_denormals_and_float() {
#if defined(__aarch64__) || defined(DKCORE_X86_SSE)
    dk6as6::Stage s;
    s.prepare(48000.0);
    double x[64] = {}, y[64];
#if defined(__aarch64__)
    std::uint64_t before, after;
    __asm__ __volatile__("mrs %0, fpcr" : "=r"(before));
    s.process(x, y, 64);
    __asm__ __volatile__("mrs %0, fpcr" : "=r"(after));
#else
    const unsigned before = _mm_getcsr();
    s.process(x, y, 64);
    const unsigned after = _mm_getcsr();
#endif
    check(before == after, "process() restores the caller's FP mode");
#endif
    dk6as6::Stage a, b;
    a.prepare(48000.0); b.prepare(48000.0);
    Vec xd(480), yd(480);
    std::vector<float> xf(480), yf(480);
    for (size_t i = 0; i < 480; ++i) { xf[i] = float(2.0 * std::sin(0.13 * double(i))); xd[i] = xf[i]; }
    a.process(xd.data(), yd.data(), 480);
    b.process(xf.data(), yf.data(), 480);
    double e = 0.0;
    for (size_t i = 0; i < 480; ++i) e = std::max(e, std::fabs(double(yf[i]) - double(float(yd[i]))));
    check(e == 0.0, "float I/O = the double path rounded to float");
}

// #104 review: a finite but absurd sample, a gain that overflows the input, or a non-finite gain must not leave the
// stage emitting non-finite output: later blocks are finite and back on the operating point without reset()
static void test_nonfinite_recovery() {
    long allocs = 0;
    double worst_after = 0.0;
    bool finite = true;
    for (Quality q : {OS8, OS16})
        for (Mode m : {Mode::P1, Mode::T}) {
            dk6as6::Stage s;
            Settings set; set.mode = m; set.bias_ma = m == Mode::T ? 0.35 : 0.45;   // T: the top of its envelope (#113)
            check(s.prepare(48000.0, q, set) == Status::ok, "recovery: prepare");
            const double yrest = s.pack().y_dc[0];
            Vec x(512, 0.0), y(512), z(512, 0.0), w(512);
            // otherwise silent, so after the recovery the stage must sit on its operating point
            x[10] = DBL_MAX; x[20] = -DBL_MAX; x[30] = NAN; x[40] = INFINITY;
            {
                CountAllocs c;
                s.process(x.data(), y.data(), x.size());                // the bad samples
                s.set_drive(NAN);                                        // ignored: the drive stays 1
                s.set_output(INFINITY);                                  // ignored
                s.process(z.data(), w.data(), z.size());
                s.set_drive(1e308);                                      // finite, but 0.5 V x 1e308 x ... overflows
                std::fill(x.begin(), x.end(), 4.0);
                s.process(x.data(), y.data(), 8);
                s.set_drive(1.0);
                for (int b = 0; b < 6; ++b) s.process(z.data(), w.data(), z.size());   // silence, no reset()
                allocs += c.n();
            }
            for (double v : y) finite = finite && std::isfinite(v);
            for (double v : w) { finite = finite && std::isfinite(v); worst_after = std::max(worst_after, std::fabs(v - yrest)); }
            const Stats& st = s.stats();
// the first recovery clears the resampler, which also flushes the second extreme sample still in its delay line
            check(st.recoveries >= 1 && st.nonfinite_inputs == 2 + 8, "recovery: counted (+-DBL_MAX recovered; NaN, "
                  "inf and the 8 overflowing driven samples replaced)");
        }
    // set_drive(NaN) left the drive at 1: a small sine through the core equals a fresh stage's
    dk6as6::Stage a, b;
    a.prepare(48000.0); b.prepare(48000.0);
    a.set_drive(NAN); a.set_output(NAN);
    Vec x(256), ya(256), yb(256);
    for (size_t i = 0; i < x.size(); ++i) x[i] = 0.3 * std::sin(0.05 * double(i));
    a.process(x.data(), ya.data(), x.size()); b.process(x.data(), yb.data(), x.size());
    bool same = true;
    for (size_t i = 0; i < x.size(); ++i) same = same && same_bits(ya[i], yb[i]);
    metric("recovery_after_max_dev_v", worst_after);
    check(finite, "recovery: every output finite");
    check(worst_after < 1e-6, "recovery: silence settles back on the operating point without reset()");
    check(same, "recovery: a non-finite gain is ignored");
    check(!ALLOC_HOOKS || allocs == 0, "recovery: no allocation");
}

// #104 review round 2: a finite output gain that overflows the destination type must not write inf (double path) or
// an out-of-range value (float path: undefined in C++); the sample is 0 and counted, the state untouched
static void test_output_overflow() {
    bool ok = true;
    const size_t n = 4800;
    Vec x(n);
    for (size_t i = 0; i < n; ++i) x[i] = 0.5 * std::sin(2 * PI * 997.0 * double(i) / 48000.0);
    for (int pass = 0; pass < 2; ++pass) {          // 0: double I/O, 1: float I/O
        dk6as6::Stage s, ref;                       // ref sees the same input at unity output gain throughout
        s.prepare(48000.0); ref.prepare(48000.0);
        s.set_output(pass == 0 ? DBL_MAX : 1e38);   // 1e38: finite as a double, over FLT_MAX times the stage's volts
        Vec y1(n), y2(n), r1(n), r2(n);
        long allocs;
        auto run = [&](dk6as6::Stage& st, Vec& y) {
            if (pass == 0) { st.process(x.data(), y.data(), n); return; }
            std::vector<float> xf(x.begin(), x.end()), yf(n);
            st.process(xf.data(), yf.data(), n);
            for (size_t i = 0; i < n; ++i) y[i] = yf[i];
        };
        { CountAllocs c; if (pass == 0) s.process(x.data(), y1.data(), n); allocs = c.n(); }
        if (pass == 1) run(s, y1);
        size_t bad = 0;
        for (double v : y1) bad += !std::isfinite(v);
        const Stats& st = s.stats();
        ok = ok && bad == 0 && st.nonfinite_outputs > 0 && st.recoveries == 0 && st.nonconverged == 0;
        ok = ok && (!ALLOC_HOOKS || allocs == 0);
        // the state is untouched: back at unity gain, the next block equals that of a stage that never saw the gain
        s.set_output(1.0);
        run(s, y2);
        run(ref, r1); run(ref, r2);
        for (size_t i = 0; i < n; ++i) ok = ok && same_bits(y2[i], r2[i]);
        metric(pass == 0 ? "output_overflow_double_zeroed" : "output_overflow_float_zeroed", double(st.nonfinite_outputs));
    }
    check(ok, "an overflowing output gain writes 0, counted; the state is untouched (double and float I/O)");
}

// #104 review: an invalid or absurdly long FIR design is rejected by prepare(), without overflowing the geometry
static void test_fir_design_rejected() {
    const dkcore::FirDesign huge{INT_MAX, 9.0, 23, 9.0, nullptr, 0};
    const dkcore::FirDesign huge_later{127, 9.0, INT_MAX, 9.0, nullptr, 0};
    const dkcore::FirDesign even{128, 9.0, 23, 9.0, nullptr, 0};
    const dkcore::FirDesign neg{-5, 9.0, 23, 9.0, nullptr, 0};
    bool ok = true;
    for (const auto* d : {&huge, &huge_later, &even, &neg}) {
        ok = ok && dkcore::fir_geometry(8, 48000.0, *d).stages == 0;
        dk6as6::Stage::Resampler r;
        ok = ok && !r.prepare(8, 48000.0, *d);
        dk6as6::Stage s;
        Settings set; set.fir = *d;
        ok = ok && s.prepare(48000.0, OS8, set) == Status::bad_argument;
    }
    const dkcore::FirDesign too_long{4095, 9.0, 23, 9.0, nullptr, 0};    // valid 4m + 3, but over the capacity
    dk6as6::Stage::Resampler r;
    ok = ok && dkcore::fir_geometry(8, 48000.0, too_long).stages == 3 && !r.prepare(8, 48000.0, too_long);
    check(ok, "invalid / oversized FIR designs rejected");
}

// ---- CLI modes ---------------------------------------------------------------------------------------------------
static Vec read_stdin() {
    Vec v;
    double buf[4096];
    size_t n;
    while ((n = std::fread(buf, sizeof(double), 4096, stdin)) > 0) v.insert(v.end(), buf, buf + n);
    return v;
}
static void write_stdout(const double* p, size_t n) { std::fwrite(p, sizeof(double), n, stdout); }
static Mode parse_mode(const std::string& m) { return m == "T" ? Mode::T : m == "P2" ? Mode::P2 : Mode::P1; }
static Lpf parse_lpf(const std::string& l) { return l == "4k" ? Lpf::k4 : l == "7k" ? Lpf::k7 : Lpf::off; }
// "default": the stage's own DEFAULT_FIR (what the aliasing guard runs); "shipped" / "k140" explicitly
static const FirDesign& parse_fir(const std::string& f) {
    return f == "k140" ? dkcore::K140_FIR : f == "shipped" ? dkcore::SHIPPED_FIR : DEFAULT_FIR;
}

static void json_mat(std::ostringstream& o, const char* k, const double* a, int C, int rc, int cc) {
    o << ", \"" << k << "\": [";
    bool first = true;
    for (int r = 0; r < rc; ++r) for (int c = 0; c < cc; ++c) { o << (first ? "" : ", ") << a[r * C + c]; first = false; }
    o << "]";
}

static void json_stats(std::ostringstream& o, const char* name, const Stats& a) {
    o << ", \"" << name << "\": {\"samples\": " << a.samples << ", \"iterations\": " << a.iterations
      << ", \"nonconverged\": " << a.nonconverged << ", \"restarted\": " << a.restarted << ", \"out_of_law\": "
      << a.out_of_law << ", \"nonfinite_inputs\": " << a.nonfinite_inputs << ", \"max\": " << a.max_iterations
      << ", \"histogram\": {";
    bool first = true;
    for (int b = 0; b < Stats::HIST; ++b)
        if (a.histogram[b]) { o << (first ? "" : ", ") << "\"" << b << "\": " << a.histogram[b]; first = false; }
    o << "}}";
}

static int cli(int argc, char** argv) {
    if (argc < 11) { std::fprintf(stderr, "usage: cli FS OS MODE BIAS HARDNESS LPF DRIVE OUTPUT FIR [rec]\n"); return 2; }
    const double fs = std::strtod(argv[2], nullptr);
    const int os = std::atoi(argv[3]);
    Settings set = settings_of(parse_mode(argv[4]), std::strtod(argv[6], nullptr), std::strtod(argv[5], nullptr),
                               parse_lpf(argv[7]), parse_fir(argv[10]));
    bool rec = false, stereo = false, pair = false, probe_on = false;
    LaneMath lanes = LaneMath::vector;
    for (int k = 11; k < argc; ++k) {
        const std::string o = argv[k];
        if (o == "rec") rec = true;
        else if (o == "math=fast") set.math = LawMath::fast;
        else if (o == "math=libm") set.math = LawMath::libm;
        else if (o == "stereo") stereo = true;
        else if (o == "pair") stereo = pair = true;
        else if (o == "lanes=per_lane") lanes = LaneMath::per_lane;
        else if (o == "lanes=vector") lanes = LaneMath::vector;
        else if (o == "probe") probe_on = true;
        else { std::fprintf(stderr, "{\"status\": \"bad option %s\"}\n", o.c_str()); return 2; }
    }
    dk6as6::Stage s;
    const Status st = s.prepare(fs, Quality{os, 0.0}, set);
    if (st != Status::ok) { std::fprintf(stderr, "{\"status\": \"%s\"}\n", to_string(st)); return 1; }
    s.set_drive(std::strtod(argv[8], nullptr));
    s.set_output(std::strtod(argv[9], nullptr));
    s.reset();
    StereoStage ss;
    if (stereo) {
        if (ss.prepare_pack(fs, os, s.pack(), set.lpf, set.fir) != Status::ok) return 1;
        ss.set_drive(std::strtod(argv[8], nullptr));
        ss.set_output(std::strtod(argv[9], nullptr));
        ss.set_lane_math(lanes);
        ss.reset();
    }
    Vec x = read_stdin(), given;
    if (pair) {
        if (x.size() % 2) { std::fprintf(stderr, "{\"status\": \"pair needs two inputs of equal length\"}\n"); return 2; }
        given.assign(x.begin() + x.size() / 2, x.end());
        x.resize(x.size() / 2);
    }
    Vec y(x.size()), vgk(rec ? x.size() * os : 0), vg2k(rec ? x.size() * os : 0), xr(stereo ? x.size() : 0), yr(xr.size());
    for (size_t i = 0; i < xr.size(); ++i) xr[i] = pair ? given[i] : 0.6 * x[x.size() - 1 - i];
    Record r; r.vgk = rec ? vgk.data() : nullptr; r.vg2k = rec ? vg2k.data() : nullptr;
    probe::g_on = probe_on;
    // in chunks of 256, as the plugin engine runs
    for (size_t i = 0; i < x.size(); i += 256) {
        const size_t n = std::min<size_t>(256, x.size() - i);
        Record ri = r;
        if (rec) { ri.vgk = &vgk[i * os]; ri.vg2k = &vg2k[i * os]; }
        if (stereo) ss.process(&x[i], &xr[i], &y[i], &yr[i], n, rec ? &ri : nullptr);   // rec: the left lane's
        else s.process(&x[i], &y[i], n, rec ? &ri : nullptr);
    }
    probe::g_on = false;
    write_stdout(y.data(), y.size());
    if (pair) write_stdout(yr.data(), yr.size());
    if (rec) { write_stdout(vgk.data(), vgk.size()); write_stdout(vg2k.data(), vg2k.size()); }
    const Pack& p = s.pack();
    std::ostringstream o;
    o.precision(17);
    o << "{\"status\": \"ok\", \"math\": \"" << to_string(p.math) << "\", \"stereo\": " << (stereo ? "true" : "false")
      << ", \"fs\": " << p.fs << ", \"rk\": " << p.rk << ", \"nu\": " << p.nu << ", \"ni\": " << p.ni
      << ", \"supported\": " << (p.supported ? "true" : "false") << ", \"fir\": \"" << fir_name(parse_fir(argv[10]))
      << "\", \"default_fir\": \"" << fir_name(DEFAULT_FIR) << "\""
      << ", \"latency_samples\": " << s.latency_samples() << ", \"up_delay_internal\": " << s.up_delay_internal()
      << ", \"macs\": " << s.resampler().macs();
    json_mat(o, "A", &p.A[0][0], NX, NX, NX); json_mat(o, "B", &p.B[0][0], NU_MAX, NX, p.nu);
    json_mat(o, "C", &p.C[0][0], NI_MAX, NX, p.ni); json_mat(o, "D", &p.D[0][0], NX, NOUT, NX);
    json_mat(o, "E", &p.E[0][0], NU_MAX, NOUT, p.nu); json_mat(o, "F", &p.F[0][0], NI_MAX, NOUT, p.ni);
    json_mat(o, "G", &p.G[0][0], NX, NV, NX); json_mat(o, "H", &p.H[0][0], NU_MAX, NV, p.nu);
    json_mat(o, "K", &p.K[0][0], NI_MAX, NV, p.ni);
    json_mat(o, "op_v", p.op.v, 4, 1, 4); json_mat(o, "op_i", p.op.i, 3, 1, 3);
    json_mat(o, "nodes", p.op.nodes, NNODES, 1, NNODES);
    o << ", \"ik\": " << p.op.ik;
    json_stats(o, "stats", stereo ? ss.stats(0) : s.stats());
    if (pair) json_stats(o, "stats_right", ss.stats(1));
    if (probe_on) {
        o << ", \"probe\": {\"skipped_jacobians\": " << probe::g_skipped << ", \"skipped_nonfinite\": "
          << probe::g_skipped_nonfinite << ", \"ranges\": [";
        for (int k = 0; k < probe::g_nrange; ++k) {
            const probe::Range& q = probe::g_range[k];
            o << (k ? ", " : "") << "{\"fn\": \"" << q.fn << "\", \"y\": " << q.y << ", \"min\": " << q.lo
              << ", \"max\": " << q.hi << ", \"calls\": " << q.n << "}";
        }
        o << "]}";
    }
    o << "}";
    std::fprintf(stderr, "%s\n", o.str().c_str());
    return 0;
}

// rows -> results, for the live bit-exact comparison (cpp/tests/test_cpp_core_6as6.py)
static int pipe_mode(const std::string& mode) {
    const Vec in = read_stdin();
    Vec out;
    const GridParams g = grid();
    if (mode == "law") {                    // rows: v (4) -> currents (2 + 8), currents_only (2), grid (3 + 12)
        for (size_t k = 0; k + 4 <= in.size(); k += 4) {
            const double v[4] = {in[k], in[k + 1], in[k + 2], in[k + 3]};
            Law a, c, b;
            currents<true>(v, DUAL_CONTROL, a); currents<false>(v, DUAL_CONTROL, c);
            currents_grid<true>(v, DUAL_CONTROL, g, b);
            out.insert(out.end(), {a.i[0], a.i[1]});
            for (int q = 0; q < 2; ++q) for (int j = 0; j < 4; ++j) out.push_back(a.J[q][j]);
            out.insert(out.end(), {c.i[0], c.i[1], b.i[0], b.i[1], b.i[2]});
            for (int q = 0; q < 3; ++q) for (int j = 0; j < 4; ++j) out.push_back(b.J[q][j]);
            out.push_back(b.raised ? 1.0 : 0.0);
        }
    } else if (mode == "solve2" || mode == "solve3") {   // rows: p (4), K (12), start (3), max_it, tol_v, tol_f
        for (size_t k = 0; k + 22 <= in.size(); k += 22) {
            const double* r = &in[k];
            const double p[4] = {r[0], r[1], r[2], r[3]};
            double K[4][3];
            for (int a = 0; a < 4; ++a) for (int b = 0; b < 3; ++b) K[a][b] = r[4 + 3 * a + b];
            const double i0[3] = {r[16], r[17], r[18]};
            const Newton nw{int(r[19]), r[20], r[21]};
            const Solution s = mode == "solve2" ? solve(p, K, i0[0], i0[1], DUAL_CONTROL, nw)
                                                : solve_grid(p, K, i0, DUAL_CONTROL, g, nw);
            out.insert(out.end(), {s.v[0], s.v[1], s.v[2], s.v[3], s.i[0], s.i[1], s.i[2], double(s.it),
                                   s.ok ? 1.0 : 0.0, s.fv});
        }
    } else if (mode == "restarts") {        // rows: p (4), K (12), starts (9), max_it, tol_v, tol_f
        for (size_t k = 0; k + 28 <= in.size(); k += 28) {
            const double* r = &in[k];
            const double p[4] = {r[0], r[1], r[2], r[3]};
            double K[4][3], st[3][3];
            for (int a = 0; a < 4; ++a) for (int b = 0; b < 3; ++b) K[a][b] = r[4 + 3 * a + b];
            for (int a = 0; a < 3; ++a) for (int b = 0; b < 3; ++b) st[a][b] = r[16 + 3 * a + b];
            const Newton nw{int(r[25]), r[26], r[27]};
            const Solution s = solve_grid_restarts(p, K, st, DUAL_CONTROL, g, nw);
            out.insert(out.end(), {s.v[0], s.v[1], s.v[2], s.v[3], s.i[0], s.i[1], s.i[2], double(s.it),
                                   s.ok ? 1.0 : 0.0, s.fv, double(s.attempts)});
        }
    } else if (mode == "fastlaw") {         // rows: v (4) -> per maths (libm, fast): grid law i (3), J (12), raised,
        for (size_t k = 0; k + 4 <= in.size(); k += 4) {   // two-port law i (2), J (8)
            const double v[4] = {in[k], in[k + 1], in[k + 2], in[k + 3]};
            Law a[2], b[2];
            currents_grid<true, LibmLaw>(v, DUAL_CONTROL, g, a[0]); currents_grid<true, FastLaw>(v, DUAL_CONTROL, g, a[1]);
            currents<true, LibmLaw>(v, DUAL_CONTROL, b[0]); currents<true, FastLaw>(v, DUAL_CONTROL, b[1]);
            for (int m = 0; m < 2; ++m) {
                out.insert(out.end(), {a[m].i[0], a[m].i[1], a[m].i[2]});
                for (int q = 0; q < 3; ++q) for (int j = 0; j < 4; ++j) out.push_back(a[m].J[q][j]);
                out.push_back(a[m].raised ? 1.0 : 0.0);
                out.insert(out.end(), {b[m].i[0], b[m].i[1]});
                for (int q = 0; q < 2; ++q) for (int j = 0; j < 4; ++j) out.push_back(b[m].J[q][j]);
            }
        }
    } else if (mode == "fm") {              // rows: fn (0 exp, 1 log1p, 2 pow), x, y -> libm, fast
        for (size_t k = 0; k + 3 <= in.size(); k += 3) {
            const int fn = int(in[k]);
            const double x = in[k + 1], y = in[k + 2];
            if (fn == 0) out.insert(out.end(), {std::exp(x), fm_exp(x)});
            else if (fn == 1) out.insert(out.end(), {std::log1p(x), fm_log1p(x)});
            else out.insert(out.end(), {std::pow(x, y), fm_pow(x, y)});
        }
    } else {
        return 2;
    }
    write_stdout(out.data(), out.size());
    return 0;
}

// ---- #135: the fast valve law on every case (mono), and the two-lane kernel against two mono Stages ---------------

/* The fast maths on every case (built pack, LawMath::fast): the realtime properties of the libm path (no allocation,
 * block-size invariance bit for bit, a finite output, every sample converged where libm converges) and its distance
 * from the libm stage on the same case: max |y_fast - y_libm| over the case, reported as V and relative to the
 * case's output peak; Newton iteration sums within TOL_ITER_FRAC. The CRIT and aliasing evidence is the Python side
 * (cpp/validate_cpp_6as6.py --math fast, cpp/aliasing_6as6.py --math fast). */
static void test_fast_mono(const Vectors& V) {
    double worst_v = 0.0, worst_rel = 0.0, worst_it = 0.0;
    long cases = 0, allocs = 0, block_diff = 0, nonconv_more = 0;
    std::string worst_name;
    for (const auto& kv : V) {
        const std::string& key = kv.first;
        if (key.rfind("case.", 0) != 0 || key.compare(key.size() - 4, 4, ".cfg") != 0) continue;
        const std::string name = key.substr(0, key.size() - 4);
        const CaseCfg k = parse_cfg(kv.second);
        const Vec& x = need(V, name + ".in");
        dk6as6::Stage lib, fast;
        if (setup(lib, V, k, false) != Status::ok) continue;
        Pack p = lib.pack();
        p.math = LawMath::fast;
        check(fast.prepare_pack(k.fs, k.os, p, k.lpf, fir_of(k.fir)) == Status::ok, name + " fast prepares");
        fast.set_drive(k.drive); fast.set_output(k.output); fast.set_lpf(k.lpf); fast.reset();
        ++cases;
        Vec yl, yf, y1, y37;
        run_blocks(lib, k, x, yl, 0);
        const Stats sl = lib.stats();
        allocs += run_blocks(fast, k, x, yf, 0);
        const Stats sf = fast.stats();
        double e = 0.0, peak = 0.0;
        bool fin = true;
        for (size_t i = 0; i < x.size(); ++i) {
            fin = fin && std::isfinite(yf[i]);
            e = std::max(e, std::fabs(yf[i] - yl[i]));
            peak = std::max(peak, std::fabs(yl[i] - lib.pack().y_dc[0] * k.output));
        }
        check(fin, name + " fast: finite output");
        if (e > worst_v) { worst_v = e; worst_name = name; }
        if (peak > 0.0) worst_rel = std::max(worst_rel, e / peak);
        const double fi = std::fabs(double(sf.iterations) - double(sl.iterations)) / double(sl.iterations);
        worst_it = std::max(worst_it, fi);
        nonconv_more += sf.nonconverged > sl.nonconverged + std::uint64_t(TOL_ITER_FRAC * double(sl.samples));
        fast.set_lpf(k.lpf); fast.reset(); allocs += run_blocks(fast, k, x, y1, 1);
        fast.set_lpf(k.lpf); fast.reset(); allocs += run_blocks(fast, k, x, y37, 37);
        for (size_t i = 0; i < x.size(); ++i) block_diff += !same_bits(yf[i], y1[i]) || !same_bits(yf[i], y37[i]);
    }
    metric("fast_cases", double(cases));
    metric("fast_vs_libm_max_v", worst_v);
    metric("fast_vs_libm_max_rel_peak", worst_rel);
    metric("fast_iter_frac", worst_it);
    std::fprintf(stderr, "fast vs libm: worst %s %.3g V (%.3g of its output peak)\n", worst_name.c_str(), worst_v, worst_rel);
    check(cases >= 40, "fast: case count");
    check(!ALLOC_HOOKS || allocs == 0, "fast: no allocation in process()");
    check(block_diff == 0, "fast: block-size invariance, bit for bit");
    check(worst_it <= TOL_ITER_FRAC && nonconv_more == 0, "fast: Newton iterations and convergence as libm");
}

/* stereo vs mono: outputs and state per lane bit-equal (g_stereo_exact; asserted by cpp/tests where the build
 * guarantees it, as cpp/README.md "Stereo"), else within TOL_PINNED_ABS; per-channel Stats equal (iterations, flags,
 * restarts, histogram: exact builds) or within TOL_ITER_FRAC */
static bool g_stereo_exact = true, g_vec_exact = true;
static long g_stereo_runs = 0, g_vec_runs = 0, g_lanes_differ = 0, g_restart_lanes_differ = 0, g_stereo_allocs = 0;
static double g_stereo_err = 0.0;
// rel: the error relative to max(1 V, |mono|) (the misc test's absurd-but-finite outputs around a +-DBL_MAX input)
static void stereo_compare(const std::string& what, bool vec, const Vec& a, const Vec& b, const Stats& ma, const Stats& sa,
                           bool rel = false) {
    bool exact = ma.iterations == sa.iterations && ma.nonconverged == sa.nonconverged && ma.restarted == sa.restarted &&
                 ma.out_of_law == sa.out_of_law && ma.max_iterations == sa.max_iterations && ma.recoveries == sa.recoveries &&
                 ma.nonfinite_inputs == sa.nonfinite_inputs && ma.samples == sa.samples;
    for (int k = 0; k < Stats::HIST; ++k) exact = exact && ma.histogram[k] == sa.histogram[k];
    double e = 0.0;
    for (size_t i = 0; i < a.size(); ++i) {
        exact = exact && same_bits(a[i], b[i]);
        e = std::max(e, std::fabs(a[i] - b[i]) / (rel ? std::max(1.0, std::fabs(a[i])) : 1.0));
    }
    (vec ? g_vec_exact : g_stereo_exact) &= exact;
    g_stereo_err = std::max(g_stereo_err, e);
    const double fi = std::fabs(double(ma.iterations) - double(sa.iterations)) / std::max(1.0, double(ma.iterations));
    check(e <= TOL_PINNED_ABS, what + " output abs " + fmt(e));
    check(fi <= TOL_ITER_FRAC && ma.samples == sa.samples, what + " stats");
    if (!exact) std::fprintf(stderr, "stereo not bit-equal: %s (%.3g V)\n", what.c_str(), e);
}
// internal-rate signals of one lane (Record's six), sized for n base samples at os
struct RecBuf {
    Vec vgk, vg2k, vak, ig1, ipk;
    std::vector<std::uint16_t> it;
    explicit RecBuf(size_t m) : vgk(m), vg2k(m), vak(m), ig1(m), ipk(m), it(m) {}
    Record at(size_t o) { Record r; r.vgk = &vgk[o]; r.vg2k = &vg2k[o]; r.vak = &vak[o]; r.ig1 = &ig1[o]; r.ipk = &ipk[o]; r.it = &it[o]; return r; }
    bool same(const RecBuf& b) const {
        bool e = it == b.it;
        for (size_t i = 0; i < vgk.size(); ++i)
            e = e && same_bits(vgk[i], b.vgk[i]) && same_bits(vg2k[i], b.vg2k[i]) && same_bits(vak[i], b.vak[i]) &&
                same_bits(ig1[i], b.ig1[i]) && same_bits(ipk[i], b.ipk[i]);
        return e;
    }
    double maxdiff(const RecBuf& b) const {
        double e = 0.0;
        for (size_t i = 0; i < vgk.size(); ++i)
            e = std::max({e, std::fabs(vgk[i] - b.vgk[i]), std::fabs(vg2k[i] - b.vg2k[i]), std::fabs(vak[i] - b.vak[i])});
        return e;
    }
};
static long g_rec_runs = 0;
static double g_rec_err = 0.0;
static void test_stereo_cases(const Vectors& V) {
    const struct { LawMath m; LaneMath l; const char* name; } paths[3] = {
        {LawMath::libm, LaneMath::per_lane, "libm"}, {LawMath::fast, LaneMath::per_lane, "fast_per_lane"},
        {LawMath::fast, LaneMath::vector, "fast_vector"}};
    for (const auto& kv : V) {
        const std::string& key = kv.first;
        if (key.rfind("case.", 0) != 0 || key.compare(key.size() - 4, 4, ".cfg") != 0) continue;
        const std::string name = key.substr(0, key.size() - 4);
        const CaseCfg k = parse_cfg(kv.second);
        const Vec& x = need(V, name + ".in");
        Vec xr(x.size());
        for (size_t i = 0; i < x.size(); ++i) xr[i] = 0.6 * x[x.size() - 1 - i];   // the right lane: another signal
        for (const auto& path : paths) {
            dk6as6::Stage L, R;
            if (setup(L, V, k, false) != Status::ok) continue;
            Pack p = L.pack();
            p.math = path.m;
            L.prepare_pack(k.fs, k.os, p, k.lpf, fir_of(k.fir)); R.prepare_pack(k.fs, k.os, p, k.lpf, fir_of(k.fir));
            for (dk6as6::Stage* s : {&L, &R}) { s->set_drive(k.drive); s->set_output(k.output); s->set_lpf(k.lpf); s->reset(); }
            StereoStage S;
            check(S.prepare_pack(k.fs, k.os, p, k.lpf, fir_of(k.fir)) == Status::ok, name + " stereo prepares");
            S.set_drive(k.drive); S.set_output(k.output); S.set_lpf(k.lpf); S.set_lane_math(path.l); S.reset();
            Vec yl(x.size()), yr(x.size()), sl(x.size()), sr(x.size());
            const size_t os = size_t(k.os), m = x.size() * os;
            RecBuf ml(m), mr(m), rl(m), rr(m);       // each lane's internal signals, mono and stereo
            // one call, split at the filter switch (run_blocks(.., 0)'s blocks), with the internal records
            size_t i = 0;
            while (i < x.size()) {
                size_t n = x.size() - i;
                if (k.switch_at >= 0 && i < size_t(k.switch_at)) n = std::min(n, size_t(k.switch_at) - i);
                if (k.switch_at >= 0 && i == size_t(k.switch_at)) { L.set_lpf(k.to); R.set_lpf(k.to); S.set_lpf(k.to); }
                const Record a = ml.at(i * os), b = mr.at(i * os), c = rl.at(i * os), d = rr.at(i * os);
                L.process(&x[i], &yl[i], n, &a);
                R.process(&xr[i], &yr[i], n, &b);
                CountAllocs ca;
                S.process(&x[i], &xr[i], &sl[i], &sr[i], n, &c, &d);
                g_stereo_allocs += ca.n();
                i += n;
            }
            const bool vec = path.m == LawMath::fast && path.l == LaneMath::vector;
            stereo_compare(name + " " + path.name + " L", vec, yl, sl, L.stats(), S.stats(0));
            stereo_compare(name + " " + path.name + " R", vec, yr, sr, R.stats(), S.stats(1));
            // the stereo lanes' internal signals (Vg1k, Vg2k, Vak, Ig1, Ip + Ig2, iterations) are their mono Stages'
            const bool rex = ml.same(rl) && mr.same(rr);
            (vec ? g_vec_exact : g_stereo_exact) &= rex;
            const double re = std::max(ml.maxdiff(rl), mr.maxdiff(rr));
            g_rec_err = std::max(g_rec_err, re);
            check(re <= TOL_PINNED_ABS, name + " " + path.name + " internal record within TOL_PINNED_ABS: " + fmt(re));
            if (!rex) std::fprintf(stderr, "stereo record not bit-equal: %s %s (%.3g V)\n", name.c_str(), path.name, re);
            ++g_rec_runs;
            ++(vec ? g_vec_runs : g_stereo_runs);
            g_lanes_differ += L.stats().iterations != R.stats().iterations;
            g_restart_lanes_differ += L.stats().restarted != R.stats().restarted;
        }
    }
}

/* the solvers alone on fuzzed pairs: lane 0 and lane 1 two different problems (the stage's p_dc + dp, warm starts
 * near the operating point and wild ones, non-finite ones), Newton settings from the defaults to max_it 1 with zero
 * tolerances (every lane fails, restarts, or breaks at a different iteration); each lane against the mono solver,
 * bit for bit (or TOL_SOLVE) */
static long g_solve_lanes = 0, g_solve_exact = 0, g_solve_flag_mismatch = 0, g_solve_reported = 0, g_solve_lanes_differ = 0,
            g_solve_restart_differ = 0;
static double g_solve_err = 0.0;
static long g_kernel_mismatch = 0, g_kernel_longest_changes = 0;
template <class M, class L> static void stereo_solve_pairs(const Pack& c, std::uint32_t seed, bool vec) {
    std::uint32_t r = seed;
    auto uni = [&](double lo, double hi) { r = r * 1664525u + 1013904223u; return lo + (hi - lo) * double(r >> 8) / 16777216.0; };
    const Newton nws[4] = {Newton{}, Newton{1, 0.0, 0.0}, Newton{3, 0.0, 0.0}, Newton{6, 1e-6, 1e-6}};
    using dkcore::simd::make;
    using dkcore::simd::lane;
    for (int t = 0; t < 600; ++t) {
        const Newton nw = nws[t % 4];
        double p[2][4], st[2][3][3];
        for (int l = 0; l < 2; ++l) {
            for (int q = 0; q < 4; ++q) p[l][q] = c.p_dc[q] + (q == 2 ? 0.0 : uni(q == 3 ? -250.0 : -8.0, q == 3 ? 200.0 : 8.0));
            for (int a = 0; a < 3; ++a)
                for (int k = 0; k < 3; ++k)
                    st[l][a][k] = (t / 4) % 4 == 0 ? uni(-0.05, 0.05) : c.i_dc[k] + uni(-1e-3, 1e-3) * (k == 2 ? 0.1 : 1.0);
            if (t % 37 == 5) st[l][0][0] = l ? NAN : INFINITY;            // a non-finite first start
        }
        if (t % 37 == 11) { st[0][0][0] = NAN; st[1][1][0] = NAN; }      // the longer lane swaps between starts
        dkcore::simd::V2 P[4], S[3][3];
        for (int q = 0; q < 4; ++q) P[q] = make(p[0][q], p[1][q]);
        for (int a = 0; a < 3; ++a) for (int k = 0; k < 3; ++k) S[a][k] = make(st[0][a][k], st[1][a][k]);
        Solution m[2][3];
        for (int l = 0; l < 2; ++l) {
            m[l][0] = solve<M>(p[l], c.K, st[l][0][0], st[l][0][1], c.par, nw);
            m[l][1] = solve_grid<M>(p[l], c.K, st[l][0], c.par, c.g, nw);
            m[l][2] = solve_grid_restarts<M>(p[l], c.K, st[l], c.par, c.g, nw);
        }
        const Solution2 s2[3] = {solve2<L>(P, c.K, S[0][0], S[0][1], c.par, nw),
                                 solve_grid2<L>(P, c.K, S[0], c.par, c.g, nw, dkcore::simd::all()),
                                 solve_grid_restarts2<L>(P, c.K, S, c.par, c.g, nw)};
        // Solution2::kernel, counted independently from mono: per start, the larger count of the lanes running it
        {
            int per[2][3] = {{0, 0, 0}, {0, 0, 0}};
            bool done[2] = {false, false};
            for (int a = 0; a < 3; ++a)
                for (int l = 0; l < 2; ++l) {
                    if (done[l]) continue;
                    const Solution q = solve_grid<M>(p[l], c.K, st[l][a], c.par, c.g, nw);
                    per[l][a] = q.it;
                    done[l] = q.ok;
                }
            int want = 0, longest_prev = -1;
            bool changes = false;
            for (int a = 0; a < 3; ++a) {
                want += std::max(per[0][a], per[1][a]);
                if (per[0][a] != per[1][a]) {
                    const int longest = per[0][a] > per[1][a] ? 0 : 1;
                    changes = changes || (longest_prev >= 0 && longest != longest_prev);
                    longest_prev = longest;
                }
            }
            g_kernel_mismatch += s2[2].kernel != want;
            g_kernel_mismatch += s2[0].kernel != std::max(m[0][0].it, m[1][0].it);
            g_kernel_mismatch += s2[1].kernel != std::max(m[0][1].it, m[1][1].it);
            g_kernel_longest_changes += changes;
        }
        for (int w = 0; w < 3; ++w) {
            for (int l = 0; l < 2; ++l) {
                const Solution& a = m[l][w];
                const Solution2& b = s2[w];
                bool bits = true;
                double e = 0.0;
                for (int q = 0; q < 4; ++q) { bits = bits && same_bits(a.v[q], lane(b.v[q], l)); e = std::max(e, std::fabs(a.v[q] - lane(b.v[q], l))); }
                for (int k = 0; k < 3; ++k) { bits = bits && same_bits(a.i[k], lane(b.i[k], l)); e = std::max(e, 1e3 * std::fabs(a.i[k] - lane(b.i[k], l))); }
                bits = bits && same_bits(a.fv, lane(b.fv, l));
                const bool flags = a.it == b.it[l] && a.ok == b.ok[l] && a.attempts == b.attempts[l];
                g_solve_exact += bits && flags;
                g_solve_flag_mismatch += !flags;
                if (flags && a.ok) g_solve_err = std::max(g_solve_err, e);     // converged lanes: TOL_SOLVE
                if (!(bits && flags) && g_solve_reported++ < 5)
                    std::fprintf(stderr, "stereo solve %d pair %d lane %d: it %d / %d, ok %d / %d, attempts %d / %d, err %.3g\n",
                                 w, t, l, a.it, b.it[l], a.ok, b.ok[l], a.attempts, b.attempts[l], e);
                ++g_solve_lanes;
            }
            g_solve_lanes_differ += m[0][w].it != m[1][w].it;
            if (w == 2) g_solve_restart_differ += m[0][w].attempts != m[1][w].attempts;
        }
    }
    (vec ? g_vec_exact : g_stereo_exact) &= g_solve_exact == g_solve_lanes;
}
static void test_stereo_solve() {
    for (Mode md : {Mode::P1, Mode::T, Mode::P2}) {
        Settings set = settings_of(md, 1.0, 0.45);
        set.experimental = true;
        Pack c;
        check(build_pack(c, 384000.0, set) == Status::ok, "stereo solve: pack");
        stereo_solve_pairs<LibmLaw, PerLaneLaw<LibmLaw>>(c, 11u + std::uint32_t(md), false);
        stereo_solve_pairs<FastLaw, PerLaneLaw<FastLaw>>(c, 23u + std::uint32_t(md), false);
        stereo_solve_pairs<FastLaw, VecFastLaw>(c, 37u + std::uint32_t(md), true);
    }
    // where the build does not guarantee bits (cpp/README.md, "Stereo"), the lanes that converge with mono's
    // iteration count are within TOL_SOLVE; a wild start's failing solve may round to another iterate
    check(g_solve_err <= TOL_SOLVE, "stereo solvers: converged lanes within TOL_SOLVE of mono (" + fmt(g_solve_err) + ")");
    check(double(g_solve_flag_mismatch) <= 0.01 * double(g_solve_lanes), "stereo solvers: iteration / flag mismatches <= 1 %");
    // the kernel's iteration count: per start the longer lane's, summed, also where the longer lane changes
    check(g_kernel_mismatch == 0 || g_solve_flag_mismatch > 0, "stereo solvers: Solution2::kernel as counted from mono");
    check(g_kernel_longest_changes > 0, "stereo solvers: some pairs swap the longer lane between starts");
}

// per-lane recovery, gains and float I/O: the left lane gets +-DBL_MAX, NaN / inf and an overflowing drive, the right
// lane a clean signal; each lane equals its mono Stage, and the right lane never notices the left one's recoveries
static void test_stereo_misc() {
    for (LawMath m : {LawMath::libm, LawMath::fast}) {
        Settings set; set.math = m;
        dk6as6::Stage L, R;
        StereoStage S;
        L.prepare(48000.0, OS8, set); R.prepare(48000.0, OS8, set); S.prepare(48000.0, OS8, set);
        Vec xl(1024), xr(1024), yl(1024), yr(1024), sl(1024), sr(1024);
        for (size_t i = 0; i < xl.size(); ++i) { xl[i] = 2.0 * std::sin(0.031 * double(i)); xr[i] = 4.0 * std::sin(0.017 * double(i)); }
        xl[100] = DBL_MAX; xl[200] = -DBL_MAX; xl[300] = NAN; xl[400] = INFINITY;
        long allocs = 0;
        {
            CountAllocs c;
            for (size_t o = 0; o < xl.size(); o += 128) {
                if (o == 512) { L.set_drive(1e308); S.set_drive(1e308, 1.0); }
                if (o == 640) { L.set_drive(NAN); L.set_drive(1.0); S.set_drive(NAN, NAN); S.set_drive(1.0, 1.0); }
                L.process(&xl[o], &yl[o], 128); R.process(&xr[o], &yr[o], 128);
                S.process(&xl[o], &xr[o], &sl[o], &sr[o], 128);
            }
            allocs = c.n();
        }
        g_stereo_allocs += allocs;
        stereo_compare(std::string("misc ") + to_string(m) + " L", m == LawMath::fast, yl, sl, L.stats(), S.stats(0), true);
        stereo_compare(std::string("misc ") + to_string(m) + " R", m == LawMath::fast, yr, sr, R.stats(), S.stats(1), true);
        check(S.stats(0).recoveries >= 1 && S.stats(1).recoveries == 0 && S.stats(1).nonfinite_inputs == 0,
              "stereo: per-lane recovery");
        // float I/O = the double path rounded to float
        StereoStage a, b;
        a.prepare(48000.0, OS8, set); b.prepare(48000.0, OS8, set);
        std::vector<float> fl(480), fr(480), gl(480), gr(480);
        Vec dl(480), dr(480), el(480), er(480);
        for (size_t i = 0; i < 480; ++i) { fl[i] = float(2.0 * std::sin(0.13 * double(i))); fr[i] = float(0.5 * std::sin(0.07 * double(i))); dl[i] = fl[i]; dr[i] = fr[i]; }
        a.process(dl.data(), dr.data(), el.data(), er.data(), 480);
        b.process(fl.data(), fr.data(), gl.data(), gr.data(), 480);
        double e = 0.0;
        for (size_t i = 0; i < 480; ++i) e = std::max({e, std::fabs(double(gl[i]) - double(float(el[i]))), std::fabs(double(gr[i]) - double(float(er[i])))});
        check(e == 0.0, "stereo: float I/O = the double path rounded to float");
    }
#if defined(__aarch64__) || defined(DKCORE_X86_SSE)
    StereoStage s;
    s.prepare(48000.0);
    double x[64] = {}, y[64], z[64];
#if defined(__aarch64__)
    std::uint64_t before, after;
    __asm__ __volatile__("mrs %0, fpcr" : "=r"(before));
    s.process(x, x, y, z, 64);
    __asm__ __volatile__("mrs %0, fpcr" : "=r"(after));
#else
    const unsigned before = _mm_getcsr();
    s.process(x, x, y, z, 64);
    const unsigned after = _mm_getcsr();
#endif
    check(before == after, "stereo: process() restores the caller's FP mode");
#endif
}

static const char* compiler() {
#if defined(__clang__)
    return __VERSION__;
#elif defined(__GNUC__)
    return "gcc " __VERSION__;
#else
    return "unknown";
#endif
}

int main(int argc, char** argv) {
    const std::string a1 = argc > 1 ? argv[1] : "";
    if (a1 == "cli") return cli(argc, argv);
    if (a1 == "law" || a1 == "solve2" || a1 == "solve3" || a1 == "restarts" || a1 == "fastlaw" || a1 == "fm")
        return pipe_mode(a1);
    if (a1 == "stereo") {
        const Vectors V = load(argc > 2 ? argv[2] : "vectors_6as6.txt");
        test_stereo_cases(V);
        test_stereo_solve();
        test_stereo_misc();
        metric("stereo_runs", double(g_stereo_runs)); metric("vector_runs", double(g_vec_runs));
        metric("stereo_lanes_differ_runs", double(g_lanes_differ));
        metric("stereo_restart_lanes_differ_runs", double(g_restart_lanes_differ));
        metric("stereo_solve_lanes", double(g_solve_lanes));
        metric("stereo_solve_bit_equal_frac", double(g_solve_exact) / double(g_solve_lanes));
        metric("stereo_solve_flag_mismatch", double(g_solve_flag_mismatch)); metric("stereo_solve_err", g_solve_err); metric("stereo_solve_lanes_differ", double(g_solve_lanes_differ));
        metric("stereo_solve_restart_differ", double(g_solve_restart_differ));
        metric("stereo_max_err", g_stereo_err);     // the stage cases and misc, V
        metric("stereo_record_runs", double(g_rec_runs)); metric("stereo_record_err", g_rec_err);
        metric("stereo_kernel_mismatch", double(g_kernel_mismatch));
        metric("stereo_kernel_longest_changes", double(g_kernel_longest_changes));
        metric("stereo_exact", g_stereo_exact ? 1 : 0); metric("vector_exact", g_vec_exact ? 1 : 0);
        metric("stereo_process_allocations", double(g_stereo_allocs));
        metric("alloc_hooks", ALLOC_HOOKS ? 1 : 0);
        metric("fma", dkcore::simd::FMA ? 1 : 0);
        std::printf("{%s, \"simd\": \"%s\", \"compiler\": \"%s\", \"failures\": %d}\n", g_json.str().c_str(),
                    dkcore::simd::NAME, compiler(), g_fail);
        return g_fail ? 1 : 0;
    }
    const Vectors V = load(argc > 1 ? argv[1] : "vectors_6as6.txt");
    test_params(V);
    test_law(V);
    test_solvers(V);
    test_knob(V);
    test_packs(V);
    test_lpf_and_k140(V);
    test_internal(V);
    test_cases(V);
    test_fast_mono(V);
    test_fallbacks();
    test_nonfinite_recovery();
    test_output_overflow();
    test_fir_design_rejected();
    test_settings();
    test_rates_and_silence();
    test_tiers();
    test_denormals_and_float();
    metric("alloc_hooks", ALLOC_HOOKS ? 1 : 0);
    metric("fma", dkcore::simd::FMA ? 1 : 0);
    std::printf("{%s, \"compiler\": \"%s\", \"failures\": %d}\n", g_json.str().c_str(), compiler(), g_fail);
    return g_fail ? 1 : 0;
}

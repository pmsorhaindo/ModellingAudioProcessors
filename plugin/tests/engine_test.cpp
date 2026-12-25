/* engine_test.cpp -- tests of mapvs::Engine, the realtime part both wrappers share (#22, #114).
 *
 *   0b. the shipping defaults (#143): every parameter's plain and normalized default, and a fresh engine with no
 *      parameter set nulls against the 6AS6 core at Standard, P1 0.45 mA, filter off, Drive / Output 1
 *   1. null against the direct core, each path (exact, the existing convention, after the engine's integer pad from the
 *      stage's latency to the reported one):
 *      12AX7  3 qualities x 44.1 / 48 / 96 kHz, stereo and mono, varying blocks
 *      6AS6   3 qualities (Eco runs Standard) x 44.1 / 48 / 96 kHz, stereo and mono; and at 48 kHz T at 0.6 mA (built
 *             at the 0.5 mA cap), T with the 4k filter, P2 (experimental) with the 7k filter, P1 0.6 mA with 7k
 *   2. bypass, each path: fully bypassed output == input delayed by the reported latency (exact); crossfade finite
 *   3. live switches through the worker, realtime-paced: 12AX7 quality / bias, valve 12AX7 -> 6AS6, 6AS6 mode / bias /
 *      quality / filter, 6AS6 -> 12AX7. Each is adopted, the reported latency stays the rate's constant (the stage's
 *      own changes), the output stays finite, and process()
 *      neither allocates (operator new counted) nor locks, waits or makes a listed syscall (rt_hooks.cpp)
 *   4. after a live path switch, each path nulls against its own core again (after request_reset); a filter-only
 *      change on the running 6AS6 stage nulls against the core switched at the same block; 4d (#183) a 6AS6 mono ->
 *      stereo change without re-activation: the right output nulls against the core reset at the first stereo block
 *   5. NaN / inf input, each path: output finite
 *   6. NaN / inf and out-of-range parameter values: sanitized, output finite; a host rate the 6AS6 core refuses runs
 *      the 12AX7 path
 *   7. the 12AX7 Bias range ends (0.5, 2.0) build a pack and solve the DC point; the T cap is the core's envelope
 *   8. saved state: VST 3 state decoding (no extension -> the 12AX7 path, the #114 extension, refused values),
 *      normalized -> index conversions (NaN, between entries) and sanitize_plain (the AU's)
 *   9. the shared bias lines (map_lines.h): bit-identical to build_lines() / build_pack() at every host rate's internal
 *      rates, in any order, and after evictions; the cache stays bounded, and evicted lines in use stay valid; asked for
 *      at once, one build that all share; the cache goes with the last engine; an engine's output is the same whether it
 *      built the lines or found them (or their DC part) there
 *  10. the shared worker: one thread for any number of engines, which serves each of them, also after others have left
 *      it; none after the last release; engines created, switched and released on several threads at once
 * Prints one line per check; exit status 0 if all pass.
 */
#include "../tests/null_common.h"

#include <cfloat>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstring>
#include <mutex>
#include <new>
#include <thread>

#include <mach/mach.h>

// ---- rt_hooks.cpp (linked dylib): locks, waits, allocations, syscalls on the armed thread -------------------------
extern "C" {
void map_rt_arm(bool on);
long map_rt_count();
void map_rt_clear();
const char* map_rt_last();
}

// ---- allocation counter (this thread only, while armed) ----------------------------------------------------------
static thread_local bool g_armed = false;
static std::atomic<long> g_allocs{0};
void* operator new(std::size_t n) {
    if (g_armed) g_allocs.fetch_add(1, std::memory_order_relaxed);
    if (void* p = std::malloc(n ? n : 1)) return p;
    throw std::bad_alloc();
}
void* operator new[](std::size_t n) { return operator new(n); }
void operator delete(void* p) noexcept { std::free(p); }
void operator delete[](void* p) noexcept { std::free(p); }
void operator delete(void* p, std::size_t) noexcept { std::free(p); }
void operator delete[](void* p, std::size_t) noexcept { std::free(p); }

using namespace nulltest;

static int g_fail = 0;
static void check(bool ok, const char* what, const std::string& detail = "") {
    std::printf("%s  %s%s%s\n", ok ? "ok  " : "FAIL", what, detail.empty() ? "" : ": ", detail.c_str());
    if (!ok) ++g_fail;
}
static void check(bool ok, const std::string& what, const std::string& detail = "") { check(ok, what.c_str(), detail); }
static std::string fmt(const char* f, double a, double b = 0.0, double c = 0.0) {
    char buf[256];
    std::snprintf(buf, sizeof buf, f, a, b, c);
    return buf;
}

// process() with both counters armed on this thread
static void process_armed(mapvs::Engine& e, const float* const* in, float* const* out, int nch, int n) {
    g_armed = true;
    map_rt_arm(true);
    e.process(in, out, nch, n);
    map_rt_arm(false);
    g_armed = false;
}

static void run_engine(mapvs::Engine& e, const std::vector<float>& L, const std::vector<float>& R,
                       std::vector<float>& oL, std::vector<float>& oR, int nch, bool pace = false) {
    oL.assign(L.size(), 0.0f);
    oR.assign(R.size(), 0.0f);
    std::size_t pos = 0, k = 0;
    while (pos < L.size()) {
        std::size_t n = std::size_t(block_pattern()[k++ % block_pattern().size()]);
        if (pos + n > L.size()) n = L.size() - pos;
        const float* in[2] = {L.data() + pos, R.data() + pos};
        float* out[2] = {oL.data() + pos, oR.data() + pos};
        process_armed(e, in, out, nch, int(n));
        pos += n;
        if (pace) std::this_thread::sleep_for(std::chrono::microseconds(300));
    }
}

static void set_all(mapvs::Engine& e, const Settings& s) {
    e.set_valve(s.valve);
    e.set_drive(s.drive);
    e.set_bias(s.bias);
    e.set_output(s.output);
    e.set_quality(s.quality);
    e.set_bias6(s.bias6);
    e.set_mode6(s.mode6);
    e.set_filter6(s.filter6);
}

static bool all_finite(const std::vector<float>& a, const std::vector<float>& b) {
    for (std::size_t i = 0; i < a.size(); ++i)
        if (!std::isfinite(a[i]) || !std::isfinite(b[i])) return false;
    return true;
}

// stereo and mono null of the engine (prepared with s) against the path's core
static void null_case(mapvs::Engine& e, const Settings& s, const std::string& label) {
    std::vector<float> L, R, pL, pR, rL, rR;
    make_signal(s, L, R);
    int lat = 0;
    if (!reference(s, L, R, rL, rR, lat)) { check(false, "reference prepare " + label); return; }
    set_all(e, s);
    e.set_bypass(false);
    e.prepare(s.fs);
    run_engine(e, L, R, pL, pR, 2);
    const int reported = mapvs::Engine::reported_latency_for(s.fs), pad = reported - lat;
    const Diff dl = compare(pL, delayed(rL, pad)), dr = compare(pR, delayed(rR, pad));
    check(dl.max_abs == 0.0 && dr.max_abs == 0.0 && dl.nonfinite == 0 && dr.nonfinite == 0 &&
              e.latency_samples() == reported && e.active_latency_samples() == lat && e.active_valve() == s.valve &&
              e.build_status() == 0,
          "null stereo " + label,
          fmt("max abs diff L %.3g R %.3g, reported latency %.0f", dl.max_abs, dr.max_abs, double(e.latency_samples())) +
              fmt(" = core %.0f + pad %.0f", double(lat), double(pad)));
    // mono: the left channel through the mono path equals the reference's left channel fed L on both lanes
    std::vector<float> rLm, rRm;
    reference(s, L, L, rLm, rRm, lat);
    e.prepare(s.fs);
    run_engine(e, L, L, pL, pR, 1);
    const Diff dm = compare(pL, delayed(rLm, pad));
    check(dm.max_abs == 0.0 && dm.nonfinite == 0, "null mono   " + label, fmt("max abs diff %.3g", dm.max_abs));
}

// realtime-paced until adopted(e) or ~40 passes; returns whether adopted; out: the last pass's output
template <class Pred>
static bool run_until(mapvs::Engine& e, const std::vector<float>& L, const std::vector<float>& R, std::vector<float>& pL,
                      std::vector<float>& pR, bool& finite, Pred adopted) {
    finite = true;
    for (int tries = 0; tries < 40; ++tries) {
        run_engine(e, L, R, pL, pR, 2, true);
        finite = finite && all_finite(pL, pR);
        if (adopted()) {
            run_engine(e, L, R, pL, pR, 2, true);       // and one more pass on the adopted slot (fade-in done)
            finite = finite && all_finite(pL, pR);
            return true;
        }
    }
    return false;
}

// ---- 9: bias lines and packs compared by value, bit for bit (their padding bytes are not compared) ------------------
template <class T> static bool same_bits(const T& a, const T& b) { return std::memcmp(&a, &b, sizeof(T)) == 0; }

static bool same_pack(const dk6as6::Pack& a, const dk6as6::Pack& b) {
    return a.fs == b.fs && a.bias_ma == b.bias_ma && a.rk == b.rk && a.mode == b.mode && a.grid == b.grid &&
           a.math == b.math && a.nu == b.nu && a.ni == b.ni && same_bits(a.par, b.par) && same_bits(a.g, b.g) &&
           a.newton.max_it == b.newton.max_it && a.newton.tol_v == b.newton.tol_v && a.newton.tol_f == b.newton.tol_f &&
           same_bits(a.A, b.A) && same_bits(a.B, b.B) && same_bits(a.C, b.C) && same_bits(a.D, b.D) &&
           same_bits(a.E, b.E) && same_bits(a.F, b.F) && same_bits(a.G, b.G) && same_bits(a.H, b.H) &&
           same_bits(a.K, b.K) && same_bits(a.op, b.op) && same_bits(a.supplies, b.supplies) &&
           same_bits(a.x_dc, b.x_dc) && same_bits(a.i_dc, b.i_dc) && same_bits(a.p_dc, b.p_dc) &&
           same_bits(a.y_dc, b.y_dc) && a.supported == b.supported && a.dc_step == b.dc_step &&
           a.dc_iterations == b.dc_iterations;
}

static bool same_lines(const dk6as6::Lines& a, const dk6as6::Lines& b) {
    bool same = a.ok && b.ok && a.lo_ma == b.lo_ma && a.hi_ma == b.hi_ma;
    for (int m = 0; m < 3; ++m) {
        const dk6as6::BiasLine &p = a.line[m], &q = b.line[m];
        same = same && p.ok && q.ok && p.lo_ma == q.lo_ma && p.hi_ma == q.hi_ma && p.g0 == q.g0 && p.d0 == q.d0 &&
               p.beta1 == q.beta1 && p.d0dc == q.d0dc && p.beta1dc == q.beta1dc && p.rk_hi == q.rk_hi &&
               same_bits(p.m0, q.m0) && same_bits(p.dm, q.dm) && same_bits(p.r0, q.r0) && same_bits(p.dr, q.dr) &&
               same_bits(p.t, q.t) && same_bits(p.y, q.y) && same_bits(p.d, q.d) && same_bits(p.cur, q.cur) &&
               same_pack(p.base, q.base);
    }
    return same;
}

// ---- 10: this process's threads, and engines run without a host ------------------------------------------------------
static int thread_count() {
    thread_act_array_t t = nullptr;
    mach_msg_type_number_t n = 0;
    if (task_threads(mach_task_self(), &t, &n) != KERN_SUCCESS) return -1;
    for (mach_msg_type_number_t i = 0; i < n; ++i) mach_port_deallocate(mach_task_self(), t[i]);
    vm_deallocate(mach_task_self(), vm_address_t(t), n * sizeof *t);
    return int(n);
}
// a joined thread can stay in the kernel's list for a moment: wait up to 2 s for the count
static bool threads_settle_at(int n) {
    for (int w = 0; w < 400 && thread_count() != n; ++w) std::this_thread::sleep_for(std::chrono::milliseconds(5));
    return thread_count() == n;
}
// process 64-sample blocks until the engine runs quality q (at most 10 s); false if it never does or a sample is not finite
static bool runs_quality(mapvs::Engine& e, int q) {
    float L[64], R[64];
    const float* in[2] = {L, R};
    float* out[2] = {L, R};
    const auto t0 = std::chrono::steady_clock::now();
    while (e.active_quality() != q) {
        if (std::chrono::steady_clock::now() - t0 > std::chrono::seconds(10)) return false;
        for (int i = 0; i < 64; ++i) L[i] = R[i] = 0.25f * float(i % 16) / 16.0f;
        e.process(in, out, 2, 64);
        for (int i = 0; i < 64; ++i)
            if (!std::isfinite(L[i]) || !std::isfinite(R[i])) return false;
        std::this_thread::sleep_for(std::chrono::microseconds(500));
    }
    return true;
}

int main() {
    auto engine = std::make_unique<mapvs::Engine>();
    mapvs::Engine& e = *engine;
    using mapvs::Engine;

    // 0. the tripwire sees what it should (else a zero count below would prove nothing)
    {
        std::mutex m;
        map_rt_clear();
        map_rt_arm(true);
        m.lock();
        m.unlock();
        void* volatile p = std::malloc(16);
        std::free(p);
        map_rt_arm(false);
        const long n = map_rt_count();
        check(n >= 3, "rt hooks count a std::mutex lock, malloc and free on the armed thread", fmt("%.0f calls", double(n)));
        map_rt_clear();
    }

    // 0b. the shipping defaults (#143, Michael's decision of 27 Nov 2026): a new instance runs the 6AS6 path at
    // Standard (8x), P1, 0.45 mA, filter off, Drive and Output 1, not bypassed (cpp/m1_timing/README.md has why).
    // The host-facing defaults, AU plain and VST 3 normalized, must say the same for every parameter.
    {
        using namespace mapvs;
        check(default_plain(kValve) == k6AS6 && default_plain(kQuality) == kStandard && default_plain(kMode6) == kP1 &&
                  default_plain(kBias6) == 0.45 && default_plain(kFilter6) == kFilterOff &&
                  default_plain(kDrive) == 1.0 && default_plain(kOutput) == 1.0 && default_plain(kBypass) == 0.0 &&
                  default_plain(kBias) == 1.0,
              "defaults (#143), plain: 6AS6, Standard, P1, 0.45 mA, filter off, Drive / Output 1, bypass off, 12AX7 Bias 1");
        check(default_norm(kValve) == index_to_norm(k6AS6, kNumValves) &&
                  default_norm(kQuality) == quality_to_norm(kStandard) &&
                  default_norm(kMode6) == index_to_norm(kP1, kNumModes6) &&
                  default_norm(kBias6) == to_norm(kBias6Range, 0.45) &&
                  default_norm(kFilter6) == index_to_norm(kFilterOff, kNumFilters6) &&
                  default_norm(kDrive) == to_norm(kDriveRange, 1.0) && default_norm(kOutput) == to_norm(kOutputRange, 1.0) &&
                  default_norm(kBypass) == 0.0 && default_norm(kBias) == to_norm(kBiasRange, 1.0),
              "defaults (#143), normalized: the same values");
        // a fresh engine with no parameter set nulls against the 6AS6 core built from those values written out
        // independently (null_common.h: P1, 0.45 mA, filter off, Standard), so quality, mode, bias, filter and gains
        // are all the defaults; the prepared filter is checked through its output, as in the filter nulls below
        Settings d;
        d.valve = k6AS6;
        d.quality = kStandard;
        d.bias6 = 0.45;
        d.mode6 = kP1;
        d.filter6 = kFilterOff;
        d.drive = d.output = 1.0;
        d.seconds = 0.25;
        std::vector<float> L, R, pL, pR, rL, rR;
        make_signal(d, L, R);
        int lat = 0;
        const bool ref_ok = reference(d, L, R, rL, rR, lat);
        auto fresh = std::make_unique<Engine>();
        const bool ok = fresh->prepare(d.fs);
        run_engine(*fresh, L, R, pL, pR, 2);
        const int pad = Engine::reported_latency_for(d.fs) - lat;
        const Diff dl = compare(pL, delayed(rL, pad)), dr = compare(pR, delayed(rR, pad));
        check(ref_ok && ok && dl.max_abs == 0.0 && dr.max_abs == 0.0 && dl.nonfinite == 0 && dr.nonfinite == 0 &&
                  fresh->active_valve() == k6AS6 && fresh->active_quality() == kStandard &&
                  fresh->active_mode6() == kP1 && fresh->active_bias6() == 0.45 &&
                  fresh->active_latency_samples() == Engine::latency_for(k6AS6, kStandard, d.fs),
              "a fresh engine, no parameter set, nulls against 6AS6 Standard (8x) P1 0.45 mA filter off",
              fmt("max abs diff L %.3g R %.3g, quality %.0f", dl.max_abs, dr.max_abs, double(fresh->active_quality())));
        fresh->release();
    }

    // 1. null, 12AX7
    for (double fs : {44100.0, 48000.0, 96000.0}) {
        for (int q = 0; q < mapvs::kNumQualities; ++q) {
            Settings s;
            s.valve = mapvs::k12AX7;
            s.fs = fs;
            s.quality = q;
            s.seconds = 0.5;
            s.drive = 3.0;
            s.bias = 1.5;
            s.output = 0.75;
            null_case(e, s, describe(s));
        }
    }
    // 1. null, 6AS6
    for (double fs : {44100.0, 48000.0, 96000.0}) {
        for (int q = 0; q < mapvs::kNumQualities; ++q) {
            Settings s;
            s.valve = mapvs::k6AS6;
            s.fs = fs;
            s.quality = q;
            s.seconds = 0.25;
            s.drive = 3.0;
            s.output = 0.75;
            s.bias6 = 0.3;
            null_case(e, s, describe(s));
            check(e.active_quality() == (q == mapvs::kHQ ? mapvs::kHQ : mapvs::kStandard) && !e.active_experimental(),
                  "  6AS6 runs " + std::string(quality_name(e.active_quality())) + " for " + quality_name(q) + ", supported");
        }
    }
    {
        struct Case { int mode; double bias; int filter; double want_bias; bool experimental; };
        const Case cases[] = {
            {mapvs::kT, 0.6, mapvs::kFilterOff, 0.5, false},   // the T cap: 0.6 mA requested, 0.5 mA built
            {mapvs::kT, 0.25, mapvs::kFilter4k, 0.25, false},
            {mapvs::kP2, 0.45, mapvs::kFilter7k, 0.45, true},  // P2: experimental only
            {mapvs::kP1, 0.6, mapvs::kFilter7k, 0.6, false},
        };
        for (const Case& c : cases) {
            Settings s;
            s.valve = mapvs::k6AS6;
            s.seconds = 0.25;
            s.drive = 4.0;
            s.mode6 = c.mode;
            s.bias6 = c.bias;
            s.filter6 = c.filter;
            null_case(e, s, describe(s));
            check(e.active_bias6() == c.want_bias && e.active_mode6() == c.mode && e.active_experimental() == c.experimental,
                  "  built at " + fmt("%.2f mA", c.want_bias) + (c.experimental ? ", experimental" : ", supported"),
                  fmt("active bias %.3g mA, mode %.0f, experimental %.0f", e.active_bias6(), double(e.active_mode6()),
                      double(e.active_experimental())));
        }
    }

    // 2. bypass, each path
    for (int valve : {mapvs::k12AX7, mapvs::k6AS6}) {
        Settings s;
        s.valve = valve;
        s.seconds = 0.2;
        std::vector<float> L, R, pL, pR;
        make_signal(s, L, R);
        set_all(e, s);
        e.set_bypass(true);
        e.prepare(s.fs);
        g_allocs = 0;
        map_rt_clear();
        run_engine(e, L, R, pL, pR, 2);
        const int lat = e.latency_samples();
        double worst = 0.0;
        for (std::size_t i = 0; i < L.size(); ++i) {
            const double want = i >= std::size_t(lat) ? double(L[i - std::size_t(lat)]) : 0.0;
            worst = std::fmax(worst, std::fabs(double(pL[i]) - want));
        }
        check(worst == 0.0, std::string(valve_name(valve)) + ": bypassed output == input delayed by the latency",
              fmt("max abs diff %.3g, latency %.0f", worst, double(lat)));
        e.set_bypass(false);
        run_engine(e, L, R, pL, pR, 2);
        check(all_finite(pL, pR), std::string(valve_name(valve)) + ": bypass crossfade output finite");
        check(g_allocs.load() == 0 && map_rt_count() == 0, std::string(valve_name(valve)) + ": bypass: no allocation, lock or syscall",
              fmt("%.0f allocations, %.0f hooked calls ", double(g_allocs.load()), double(map_rt_count())) + map_rt_last());
    }

    // 3. live switches, 4. null after a switch
    for (double fs : {44100.0, 48000.0}) {
        Settings s;
        s.fs = fs;
        s.seconds = 0.3;
        s.valve = mapvs::k12AX7;
        std::vector<float> L, R, pL, pR;
        make_signal(s, L, R);
        set_all(e, s);
        e.set_bypass(false);
        e.prepare(s.fs);
        g_allocs = 0;
        map_rt_clear();
        const std::string at = fmt(" (%.0f Hz)", fs);
        bool finite = true;

        e.set_quality(mapvs::kHQ);
        e.set_bias(2.0);
        bool ok = run_until(e, L, R, pL, pR, finite, [&] { return e.active_quality() == mapvs::kHQ && e.applied_bias() == 2.0; });
        check(ok && finite && e.active_latency_samples() == Engine::latency_for(mapvs::k12AX7, mapvs::kHQ, fs) &&
                  e.latency_samples() == Engine::reported_latency_for(fs) && e.build_status() == 0,
              "live 12AX7: quality -> HQ, bias -> 2.0 adopted, stage latency follows, reported constant, finite" + at);

        e.set_valve(mapvs::k6AS6);
        e.set_mode6(mapvs::kP1);
        e.set_bias6(0.45);
        e.set_quality(mapvs::kStandard);
        ok = run_until(e, L, R, pL, pR, finite, [&] { return e.active_valve() == mapvs::k6AS6; });
        check(ok && finite && e.active_quality() == mapvs::kStandard &&
                  e.active_latency_samples() == Engine::latency_for(mapvs::k6AS6, mapvs::kStandard, fs) &&
                  e.latency_samples() == Engine::reported_latency_for(fs) && e.build_status() == 0,
              "live valve 12AX7 -> 6AS6 adopted, stage latency follows, reported constant, finite" + at,
              fmt("latency %.0f -> %.0f", double(Engine::latency_for(mapvs::k12AX7, mapvs::kHQ, fs)),
                  double(e.active_latency_samples())));

        e.set_mode6(mapvs::kT);
        e.set_bias6(0.6);
        ok = run_until(e, L, R, pL, pR, finite, [&] { return e.active_mode6() == mapvs::kT; });
        check(ok && finite && e.active_bias6() == mapvs::kTBiasCapMa && !e.active_experimental(),
              "live 6AS6 mode -> T, bias -> 0.6 mA: built at the 0.5 mA cap, supported, finite" + at,
              fmt("active bias %.3g mA", e.active_bias6()));

        e.set_mode6(mapvs::kP2);
        e.set_quality(mapvs::kHQ);
        e.set_filter6(mapvs::kFilter4k);
        ok = run_until(e, L, R, pL, pR, finite, [&] { return e.active_mode6() == mapvs::kP2 && e.active_quality() == mapvs::kHQ; });
        check(ok && finite && e.active_experimental() && e.active_bias6() == 0.6 &&
                  e.active_latency_samples() == Engine::latency_for(mapvs::k6AS6, mapvs::kHQ, fs),
              "live 6AS6 mode -> P2 (experimental, 0.6 mA: the cap is T's), quality -> HQ, filter -> 4k, finite" + at);

        // Eco on the 6AS6 path is Standard: a change between them builds nothing (same config)
        e.set_quality(mapvs::kEco);
        ok = run_until(e, L, R, pL, pR, finite, [&] { return e.active_quality() == mapvs::kStandard; });
        check(ok && finite && e.active_latency_samples() == Engine::latency_for(mapvs::k6AS6, mapvs::kStandard, fs) &&
                  e.latency_samples() == Engine::reported_latency_for(fs),
              "live 6AS6 quality -> Eco runs Standard" + at);

        e.set_valve(mapvs::k12AX7);
        e.set_bias(0.5);
        ok = run_until(e, L, R, pL, pR, finite,
                       [&] { return e.active_valve() == mapvs::k12AX7 && e.active_quality() == mapvs::kEco && e.applied_bias() == 0.5; });
        check(ok && finite && e.active_latency_samples() == Engine::latency_for(mapvs::k12AX7, mapvs::kEco, fs) &&
                  e.latency_samples() == Engine::reported_latency_for(fs),
              "live valve 6AS6 -> 12AX7 (Eco, bias 0.5) adopted, stage latency follows, reported constant, finite" + at);

        check(g_allocs.load() == 0, "no allocation in process() through every switch" + at,
              fmt("%.0f allocations", double(g_allocs.load())));
        check(map_rt_count() == 0, "no lock, wait or listed syscall in process() through every switch" + at,
              fmt("%.0f hooked calls ", double(map_rt_count())) + map_rt_last());

        // 4. each path nulls against its own core after a live switch: reset the adopted slot, then compare
        for (int valve : {mapvs::k6AS6, mapvs::k12AX7}) {
            Settings t = s;
            t.valve = valve;
            t.quality = mapvs::kStandard;
            t.bias = 1.25;
            t.mode6 = mapvs::kT;
            t.bias6 = 0.35;
            t.filter6 = mapvs::kFilter7k;
            Settings first = t;                         // every other value first, then the valve: the worker builds
            first.valve = e.valve_target();             // the new path with them (12AX7: prepared at bias 1.25)
            set_all(e, first);
            e.set_valve(valve);
            ok = run_until(e, L, R, pL, pR, finite, [&] {
                return e.active_valve() == valve && e.active_quality() == mapvs::kStandard &&
                       (valve == mapvs::k12AX7 ? e.applied_bias() == 1.25 : e.active_bias6() == 0.35);
            });
            e.request_reset();
            std::vector<float> rL, rR;
            int lat = 0;
            reference(t, L, R, rL, rR, lat);
            run_engine(e, L, R, pL, pR, 2);
            const int pad = e.latency_samples() - lat;
            const Diff dl = compare(pL, delayed(rL, pad)), dr = compare(pR, delayed(rR, pad));
            check(ok && dl.max_abs == 0.0 && dr.max_abs == 0.0 && e.active_latency_samples() == lat &&
                      e.latency_samples() == Engine::reported_latency_for(fs),
                  "null after a live switch to " + describe(t), fmt("max abs diff L %.3g R %.3g", dl.max_abs, dr.max_abs));
        }
    }

    // 4b. a filter-only change on the running 6AS6 stage (no rebuild): fixed 256-sample blocks so the engine's chunks
    // and the reference's blocks coincide; the reference core gets set_lpf before the same block
    for (int to : {mapvs::kFilter7k, mapvs::kFilter4k}) {
        Settings s;
        s.valve = mapvs::k6AS6;
        s.seconds = 0.25;
        s.drive = 4.0;
        s.filter6 = mapvs::kFilterOff;
        std::vector<float> L, R;
        make_signal(s, L, R);
        set_all(e, s);
        e.set_bypass(false);
        e.prepare(s.fs);
        auto ref = std::make_unique<dk6as6::Stage[]>(2);
        const dk6as6::Settings set = settings_6as6(s);
        for (int c = 0; c < 2; ++c) {
            ref[c].prepare(s.fs, quality_6as6(s.quality), set);
            ref[c].set_drive(s.drive * mapvs::kVoltsPerFullScale);
            ref[c].set_output(s.output * mapvs::kFullScalePerVolt);
        }
        const std::size_t blk = std::size_t(Engine::kChunk), at = 40 * blk;   // change at 0.21 s, > 15 ms before the end
        std::vector<float> pL(L.size()), pR(R.size()), rL(L.size()), rR(R.size()), uL(L.size()), uR(R.size());
        Settings off = s;
        int lat = 0;
        reference(off, L, R, uL, uR, lat);                // unchanged filter, for "the change took effect"
        g_allocs = 0;
        map_rt_clear();
        for (std::size_t pos = 0; pos < L.size(); pos += blk) {
            const std::size_t n = std::min(blk, L.size() - pos);
            if (pos == at) {
                e.set_filter6(to);
                for (int c = 0; c < 2; ++c) ref[c].set_lpf(to == mapvs::kFilter7k ? dk6as6::Lpf::k7 : dk6as6::Lpf::k4);
            }
            const float* in[2] = {L.data() + pos, R.data() + pos};
            float* out[2] = {pL.data() + pos, pR.data() + pos};
            process_armed(e, in, out, 2, int(n));
            ref[0].process(L.data() + pos, rL.data() + pos, n);
            ref[1].process(R.data() + pos, rR.data() + pos, n);
        }
        const int pad = e.latency_samples() - lat;
        const Diff dl = compare(pL, delayed(rL, pad)), dr = compare(pR, delayed(rR, pad));
        const std::vector<float> uLd = delayed(uL, pad);
        double moved = 0.0;
        for (std::size_t i = at + std::size_t(0.015 * s.fs) + std::size_t(e.latency_samples()); i < L.size(); ++i)
            moved = std::fmax(moved, std::fabs(double(pL[i]) - double(uLd[i])));
        check(dl.max_abs == 0.0 && dr.max_abs == 0.0 && moved > 1e-3 && e.active_valve() == mapvs::k6AS6 &&
                  g_allocs.load() == 0 && map_rt_count() == 0,
              std::string("live 6AS6 filter-only change Off -> ") + mapvs::kFilter6Names[to] +
                  " on the running stage: exact null vs the core switched at the same block, no allocation / lock",
              fmt("max abs diff L %.3g R %.3g; differs from the unfiltered output by up to %.3g after the 15 ms fade",
                  dl.max_abs, dr.max_abs, moved));
    }

    // 4c. #115: a 6AS6 mode and bias change on the running stage (no rebuild): the audio thread switches the mode (the
    // 27.5 ms one-voice switch) and ramps the bias (20 ms), so both have landed after 40 ms of audio, whatever the
    // worker does; no allocation, lock or syscall; reset there, the stage nulls (to the line's rounding) against a core
    // stage prepared at the target. Tolerance 1e-6 FS: the core's TOL_BUILT_ABS (1e-5 V) at 1/64 FS per volt, plus
    // float output rounding.
    {
        Settings s;
        s.valve = mapvs::k6AS6;
        s.seconds = 0.25;
        s.drive = 4.0;
        s.mode6 = mapvs::kP1;
        s.bias6 = 0.45;
        std::vector<float> L, R, pL, pR, rL, rR;
        make_signal(s, L, R);
        set_all(e, s);
        e.set_bypass(false);
        e.prepare(s.fs);
        const int st0 = e.build_status();
        const std::uint64_t builds0 = e.build_count();
        e.set_mode6(mapvs::kT);
        e.set_bias6(0.35);
        g_allocs = 0;
        map_rt_clear();
        const std::size_t n40 = std::size_t(0.04 * s.fs);
        std::vector<float> a(n40, 0.0f), b(n40, 0.0f), oa(n40), ob(n40);
        for (std::size_t i = 0; i < n40; ++i) { a[i] = L[i]; b[i] = R[i]; }
        for (std::size_t pos = 0; pos < n40; pos += 64) {
            const int n = int(std::min<std::size_t>(64, n40 - pos));
            const float* in[2] = {a.data() + pos, b.data() + pos};
            float* out[2] = {oa.data() + pos, ob.data() + pos};
            process_armed(e, in, out, 2, n);
        }
        const bool landed = e.active_mode6() == mapvs::kT && e.active_bias6() == 0.35 && e.active_valve() == mapvs::k6AS6 &&
                            e.build_status() == st0 && !e.active_experimental();
        const bool rt_clean = g_allocs.load() == 0 && map_rt_count() == 0;
        // No build: give the worker time to see the new targets (paced blocks, many 5 ms polls), then count the builds.
        // A redundant build that succeeds would leave build_status() as it was; the counter does not.
        {
            std::vector<float> wl, wr;
            run_engine(e, L, R, wl, wr, 2, true);
        }
        const bool no_build = e.build_count() == builds0;
        e.request_reset();
        Settings t = s;
        t.mode6 = mapvs::kT;
        t.bias6 = 0.35;
        int lat = 0;
        reference(t, L, R, rL, rR, lat);
        run_engine(e, L, R, pL, pR, 2);
        const int pad = e.latency_samples() - lat;
        const Diff dl = compare(pL, delayed(rL, pad)), dr = compare(pR, delayed(rR, pad));
        check(landed && rt_clean && no_build && dl.max_abs <= 1e-6 && dr.max_abs <= 1e-6 && dl.nonfinite == 0 &&
                  dr.nonfinite == 0,
              "live 6AS6 mode P1 -> T and bias 0.45 -> 0.35 mA on the running stage: landed within 40 ms, no build "
              "(counted, after the worker has polled), no allocation / lock / syscall; after reset nulls vs the core "
              "prepared there",
              fmt("mode %.0f, bias %.3g mA; max abs diff L %.3g", double(e.active_mode6()), e.active_bias6(), dl.max_abs) +
                  fmt(" R %.3g (tol 1e-6); builds %.0f -> ", dr.max_abs, double(builds0)) +
                  fmt("%.0f; %.0f allocations, ", double(e.build_count()), double(g_allocs.load())) +
                  fmt("%.0f hooked calls ", double(map_rt_count())) + map_rt_last());
        // the counter's positive control: a quality change does build
        const std::uint64_t before_q = e.build_count();
        e.set_quality(mapvs::kHQ);
        bool fin = true;
        std::vector<float> ql, qr;
        const bool adopted = run_until(e, L, R, ql, qr, fin, [&] { return e.active_quality() == mapvs::kHQ; });
        check(adopted && fin && e.build_count() == before_q + 1,
              "the build counter sees a build: quality Standard -> HQ on the 6AS6 path adds exactly one",
              fmt("builds %.0f -> %.0f", double(before_q), double(e.build_count())));
    }

    // 4d. #183: a host that changes from mono to stereo without re-activating. On the 6AS6 path a mono block runs the
    // left stage only, so the right one does not run then. From the first stereo block on, the right output must be
    // what a right stage reset there gives: the core prepared at the targets of that block, fed the right input from
    // that block, after the engine's pad (zeros first). Fixed 64-sample blocks: the change falls on a block boundary.
    //   a. stereo, then mono, then stereo, no parameter change: exact (the stage is reset at its prepared pack); before
    //      the fix the right stage resumed from where it stopped 0.15 s earlier.
    //   b. mono from the start, Mode P1 -> T, Bias 0.45 -> 0.35 mA and Filter Off -> 7k during the mono part, then
    //      stereo: to the line's rounding (1e-6 FS, as 4c: the reset installs T at 0.35 mA through the bias line);
    //      before the fix the right stage started a P1 -> T switch and a bias ramp at the first stereo block.
    //   c. as b, the change on the first stereo block.
    //   d. as c, and a reset requested before that block (a VST 3 setProcessing(true) restart; PR #189 review): the reset
    //      must settle the stages at the block's targets, not at the last ones they had and then switch.
    //   e. as b, the change 4 blocks before the first stereo block, after the worker has built a quality switch to HQ at
    //      the old targets, so the audio thread adopts the HQ slot on the first stereo block (its 5 ms fade-out runs on
    //      the 4 mono blocks; PR #189 review round 2): the incoming right stage must also settle at the block's
    //      targets. Compared after the 5 ms fade-in, which scales both channels.
    // In each, the left output must be the same as an engine kept in stereo throughout with the same calls (the change
    // of channel count must not touch the left lane), and process() must not allocate, lock or make a listed syscall.
    {
        struct Case { bool stereo_first, change, change_at_stereo, reset_at_stereo, quality_switch; const char* what; };
        const Case cases[] = {
            {true, false, false, false, false, "after stereo, no parameter change"},
            {false, true, false, false, false, "mono from the start, Mode P1 -> T, Bias 0.45 -> 0.35 mA, Filter -> 7k while mono"},
            {false, true, true, false, false, "mono from the start, the same change on the first stereo block"},
            {false, true, true, true, false, "mono from the start, the same change and a requested reset on the first stereo block"},
            {false, true, false, false, true,
             "mono from the start, a Standard -> HQ slot built at P1 and adopted on the first stereo block, the same change "
             "after the build"},
        };
        for (const Case& c : cases) {
            Settings s;
            s.valve = mapvs::k6AS6;
            s.seconds = 0.45;
            s.drive = 4.0;
            s.mode6 = mapvs::kP1;
            s.bias6 = 0.45;
            s.filter6 = mapvs::kFilterOff;
            std::vector<float> L, R;
            make_signal(s, L, R);
            const std::size_t blk = 64, n = L.size();
            const std::size_t at1 = std::size_t(0.15 * s.fs) / blk * blk;   // stereo -> mono (a) / a change while mono
            const std::size_t at2 = std::size_t(0.30 * s.fs) / blk * blk;   // mono -> stereo
            const std::size_t at_q = at2 - 4 * blk;                         // e: the HQ slot is built before this block
            Settings t = s;
            if (c.quality_switch) t.quality = mapvs::kHQ;
            if (c.change) {
                t.mode6 = mapvs::kT;
                t.bias6 = 0.35;
                t.filter6 = mapvs::kFilter7k;
            }
            // run the engine (nch per block as above), or a stereo-throughout engine for the left channel's comparison
            auto run = [&](Engine& eng, bool always_stereo, std::vector<float>& oL, std::vector<float>& oR, bool armed) -> bool {
                set_all(eng, s);
                eng.set_bypass(false);
                eng.prepare(s.fs);
                oL.assign(n, 0.0f);
                oR.assign(n, 0.0f);
                bool built = !c.quality_switch;
                for (std::size_t pos = 0; pos < n; pos += blk) {
                    if (c.quality_switch && pos == at_q) {
                        eng.set_quality(mapvs::kHQ);       // the worker builds HQ at the current (old) targets
                        for (int w = 0; w < 400 && !eng.switch_pending(); ++w)
                            std::this_thread::sleep_for(std::chrono::milliseconds(5));
                        built = eng.switch_pending();
                    }
                    const std::size_t change_at = c.quality_switch ? at_q : (c.change_at_stereo ? at2 : at1);
                    if (c.change && pos == change_at) {
                        eng.set_mode6(t.mode6);
                        eng.set_bias6(t.bias6);
                        eng.set_filter6(t.filter6);
                    }
                    if (c.reset_at_stereo && pos == at2) eng.request_reset();
                    const int nch = always_stereo || pos >= at2 || (c.stereo_first && pos < at1) ? 2 : 1;
                    const int len = int(std::min(blk, n - pos));
                    const float* in[2] = {L.data() + pos, R.data() + pos};
                    float* out[2] = {oL.data() + pos, oR.data() + pos};
                    if (armed) process_armed(eng, in, out, nch, len);
                    else eng.process(in, out, nch, len);
                }
                return built;
            };
            std::vector<float> pL, pR, sL, sR;
            g_allocs = 0;
            map_rt_clear();
            const bool built = run(e, false, pL, pR, true);
            const long allocs = g_allocs.load(), hooked = map_rt_count();
            auto other = std::make_unique<Engine>();
            const bool built_other = run(*other, true, sL, sR, false);
            other->release();
            // e: the slot switch's fade-in (Engine kSwitchSeconds, 5 ms) scales the first samples of both channels
            const std::size_t skip = c.quality_switch ? std::size_t(std::lround(0.005 * s.fs)) : 0;
            // the right channel from the first stereo block on, against the core reset there
            const std::vector<float> Lt(L.begin() + long(at2), L.end()), Rt(R.begin() + long(at2), R.end());
            std::vector<float> rL, rR;
            int lat = 0;
            const bool ref_ok = reference(t, Lt, Rt, rL, rR, lat);
            const int pad = e.latency_samples() - lat;
            const std::vector<float> got(pR.begin() + long(at2 + skip), pR.end());
            const std::vector<float> want = delayed(rR, pad);
            const Diff dr = compare(got, std::vector<float>(want.begin() + long(skip), want.end()));
            const Diff dl = compare(pL, sL);
            const double tol = c.change ? 1e-6 : 0.0;
            check(ref_ok && built && built_other && dr.max_abs <= tol && dr.nonfinite == 0 && dr.peak_ref > 1e-2 &&
                      dl.max_abs == 0.0 && dl.nonfinite == 0 && allocs == 0 && hooked == 0 && e.active_mode6() == t.mode6 &&
                      e.active_quality() == (c.quality_switch ? mapvs::kHQ : mapvs::kStandard),
                  std::string("6AS6 mono -> stereo without re-activation (#183), ") + c.what +
                      ": right output == the core reset at the first stereo block, left unchanged, no allocation / lock",
                  fmt("right max abs diff %.3g at sample %.0f after the change (tol %.0g)", dr.max_abs, double(dr.at + skip), tol) +
                      fmt(", reference peak %.3g; left vs stereo throughout %.3g; ", dr.peak_ref, dl.max_abs) +
                      fmt("%.0f allocations, %.0f hooked calls ", double(allocs), double(hooked)) + map_rt_last());
        }
    }

    // 5. non-finite input, each path
    for (int valve : {mapvs::k12AX7, mapvs::k6AS6}) {
        Settings s;
        s.valve = valve;
        s.seconds = 0.1;
        std::vector<float> L, R, pL, pR;
        make_signal(s, L, R);
        for (std::size_t i = 0; i < L.size(); i += 97) { L[i] = NAN; R[i] = INFINITY; }
        set_all(e, s);
        e.set_bypass(false);
        e.prepare(s.fs);
        run_engine(e, L, R, pL, pR, 2);
        check(all_finite(pL, pR), std::string(valve_name(valve)) + ": NaN / inf input -> finite output");
    }

    // 5b. a finite input far outside any signal (FLT_MAX, the host type's largest) during a 6AS6 mode switch whose bridge
    // has an accepted gain (PR #161 review, round 4: the left output went non-finite at sample 2330; holding P1 stayed
    // finite). Both channels a 0.125 FS 220 Hz sine, Drive 8, Output 4, P1 -> T at sample 2048, L[2248] = FLT_MAX.
    for (bool sw : {true, false}) {
        const std::size_t n = 9600;
        std::vector<float> L(n), R(n), pL(n), pR(n);
        for (std::size_t i = 0; i < n; ++i) L[i] = R[i] = float(0.125 * std::sin(2.0 * dkcore::PI * 220.0 * double(i) / 48000.0));
        L[2248] = FLT_MAX;
        Settings s;
        s.valve = mapvs::k6AS6;
        s.drive = 8.0;
        s.output = 4.0;
        s.bias6 = 0.45;
        s.mode6 = mapvs::kP1;
        set_all(e, s);
        e.set_bypass(false);
        e.prepare(48000.0);
        for (std::size_t pos = 0; pos < n; pos += 64) {
            if (sw && pos == 2048) e.set_mode6(mapvs::kT);
            const float* in[2] = {L.data() + pos, R.data() + pos};
            float* out[2] = {pL.data() + pos, pR.data() + pos};
            process_armed(e, in, out, 2, 64);
        }
        check(all_finite(pL, pR) && (!sw || e.active_mode6() == mapvs::kT),
              std::string("6AS6: FLT_MAX as one input sample ") + (sw ? "during a P1 -> T switch's bridge" : "with P1 held") +
                  ", Drive 8, Output 4: output finite on both channels");
    }

    // 6. NaN / inf and out-of-range parameter values
    {
        Settings s;
        s.valve = mapvs::k6AS6;
        s.seconds = 0.1;
        std::vector<float> L, R, pL, pR;
        make_signal(s, L, R);
        set_all(e, s);
        e.set_bypass(false);
        e.prepare(s.fs);
        e.set_drive(NAN);                               // ignored: Drive stays 2
        e.set_output(INFINITY);                         // clamped to 4
        e.set_bias(-1e300);                             // clamped to 0.5
        e.set_bias6(NAN);                               // ignored: stays 0.3 mA
        e.set_valve(7);                                 // clamped to the last valve (12AX7)
        e.set_valve(-3);                                // clamped to the first (6AS6)
        e.set_mode6(99);                                // clamped to P2
        e.set_mode6(-1);                                // clamped to P1
        e.set_filter6(42);
        e.set_quality(-5);
        const Engine::Config c = e.target_config();
        check(c.valve == mapvs::k6AS6 && c.mode6 == mapvs::kP1 && c.bias6 == 0.3 && c.quality == mapvs::kStandard,
              "NaN / inf and out-of-range parameter values: the targets stay valid",
              fmt("valve %.0f, mode %.0f, bias %.3g mA", double(c.valve), double(c.mode6), c.bias6));
        bool finite = true;
        run_until(e, L, R, pL, pR, finite, [] { return true; });
        check(finite, "  output finite");
    }

    // 6b. a host rate the 6AS6 core refuses (the Steinberg validator's 1234.5678 Hz): the 12AX7 path runs instead
    {
        Settings s;
        s.valve = mapvs::k6AS6;
        s.fs = 1234.5678;
        s.seconds = 0.5;
        std::vector<float> L, R, pL, pR;
        make_signal(s, L, R);
        set_all(e, s);
        e.set_bypass(false);
        const bool ok = e.prepare(s.fs);
        bool finite = true;
        run_until(e, L, R, pL, pR, finite, [] { return true; });
        check(ok && e.active_valve() == mapvs::k12AX7 && e.build_status() != 0 && e.build_status_valve() == mapvs::k6AS6 &&
                  finite && e.active_latency_samples() == Engine::latency_for(mapvs::k12AX7, s.quality, s.fs),
              "6AS6 at 1234.5678 Hz (the core refuses the rate): prepare succeeds on the 12AX7 path, finite",
              fmt("6AS6 status %.0f", double(e.build_status())));
    }

    // 6c. the reported latency: one constant per rate, the largest stage latency there (6AS6 HQ), so every stage fits
    {
        bool fits = true;
        for (double fs : {44100.0, 48000.0, 96000.0, 1234.5678})
            for (int v = 0; v < mapvs::kNumValves; ++v)
                for (int q = 0; q < mapvs::kNumQualities; ++q)
                    fits = fits && Engine::latency_for(v, q, fs) <= Engine::reported_latency_for(fs);
        check(fits && Engine::reported_latency_for(48000.0) == 82 && Engine::reported_latency_for(44100.0) == 130 &&
                  Engine::reported_latency_for(48000.0) == Engine::latency_for(mapvs::k6AS6, mapvs::kHQ, 48000.0),
              "reported latency per rate: 82 at 48 kHz, 130 at 44.1 kHz (6AS6 HQ), every stage <= it",
              fmt("12AX7 Eco pad at 48 kHz: %.0f samples", double(Engine::reported_latency_for(48000.0) -
                                                                   Engine::latency_for(mapvs::k12AX7, mapvs::kEco, 48000.0))));
    }

    // 7. the 12AX7 Bias range ends; the T cap is the core's supported envelope
    for (double b : {mapvs::kBiasRange.min, mapvs::kBiasRange.max}) {
        dkcore::StereoStage st;
        const auto r = st.prepare(48000.0, dkcore::STANDARD, b);
        check(r == dkcore::BuildStatus::ok, fmt("12AX7 bias %.2f builds and solves the DC point", b));
    }
    {
        double lo = 0.0, hi = 0.0;
        const bool known = dk6as6::envelope(dk6as6::Mode::T, dk6as6::HARDNESS, lo, hi);
        dk6as6::Settings t;
        t.mode = dk6as6::Mode::T;
        t.bias_ma = 0.6;
        auto st = std::make_unique<dk6as6::Stage>();
        const auto r = st->prepare(48000.0, dk6as6::STANDARD, t);
        check(known && hi == mapvs::kTBiasCapMa && r == dk6as6::Status::unsupported_setting &&
                  mapvs::bias6_effective(mapvs::kT, 0.6) == 0.5 && mapvs::bias6_effective(mapvs::kP1, 0.6) == 0.6,
              "T cap 0.5 mA = the core's T envelope (the core refuses T 0.6 mA unless experimental)",
              fmt("envelope %.2f-%.2f mA", lo, hi));
        check(!dk6as6::supported(dk6as6::Mode::P2, 0.45) && dk6as6::supported(dk6as6::Mode::P1, 0.6),
              "P2 is outside the supported envelope (experimental only); P1 covers the whole Bias range");
    }

    // 8. saved state
    {
        using namespace mapvs;
        double norm[kNumParams];
        for (double& v : norm) v = -1.0;
        const double v1[kNumParamsV1] = {0.25, 0.75, 0.5, 0.0, 1.0};
        bool ok = decode_state(v1, nullptr, norm);
        bool same = true;
        for (int i = 0; i < kNumParamsV1; ++i) same = same && norm[i] == v1[i];
        check(ok && same && index_from_norm(norm[kValve], kNumValves) == k12AX7 &&
                  norm[kBias6] == default_norm(kBias6) && norm[kMode6] == default_norm(kMode6) &&
                  norm[kFilter6] == default_norm(kFilter6),
              "state without the #114 extension (pre-#114): its 5 values, the 12AX7 path, 6AS6 values at their defaults");

        double ext[kNumParamsExt];
        for (int i = 0; i < kNumParamsExt; ++i) ext[i] = double(i + 1) / 10.0;
        ext[kValve - kNumParamsV1] = index_to_norm(k6AS6, kNumValves);
        ok = decode_state(v1, ext, norm);
        same = true;
        for (int i = 0; i < kNumParamsV1; ++i) same = same && norm[i] == v1[i];
        for (int i = 0; i < kNumParamsExt; ++i) same = same && norm[kNumParamsV1 + i] == ext[i];
        check(ok && same, "state with the #114 extension: every value of both paths round-trips");

        double before[kNumParams];
        for (int i = 0; i < kNumParams; ++i) before[i] = norm[i];
        double bad_ext[kNumParamsExt];
        for (double& v : bad_ext) v = 0.5;
        bad_ext[kBias6 - kNumParamsV1] = NAN;
        const bool r_nan = decode_state(v1, bad_ext, norm);
        bad_ext[kBias6 - kNumParamsV1] = INFINITY;
        const bool r_inf = decode_state(v1, bad_ext, norm);
        double bad_base[kNumParamsV1] = {0.5, 0.5, NAN, 0.5, 0.0};
        const bool r_base = decode_state(bad_base, nullptr, norm);
        same = true;
        for (int i = 0; i < kNumParams; ++i) same = same && norm[i] == before[i];
        check(!r_nan && !r_inf && !r_base && same,
              "state refused, nothing changed: a NaN or inf value in the head or the extension (stream framing: null_vst3)");

        double wide[kNumParamsV1], wide_ext[kNumParamsExt];
        for (int i = 0; i < kNumParamsV1; ++i) wide[i] = i % 2 ? 7.0 : -7.0;
        for (int i = 0; i < kNumParamsExt; ++i) wide_ext[i] = (kNumParamsV1 + i) % 2 ? 7.0 : -7.0;
        ok = decode_state(wide, wide_ext, norm);
        same = true;
        for (int i = 0; i < kNumParams; ++i) same = same && norm[i] == (i % 2 ? 1.0 : 0.0);
        check(ok && same, "state values outside 0..1 are clamped");

        // conversions are defined for NaN (no NaN reaches an integer cast), and lists round to the nearest entry
        check(clamp01(NAN) == 0.0 && index_from_norm(NAN, kNumModes6) == 0 && to_plain(kBias6Range, NAN) == kBias6Range.min &&
                  index_from_norm(0.30, kNumModes6) == kT && index_from_norm(0.24, kNumModes6) == kP1 &&
                  index_from_norm(0.76, kNumFilters6) == kFilter7k && quality_from_norm(0.30) == kStandard,
              "normalized -> index: NaN -> the first entry; between entries, the nearest (0.30 of 3 -> entry 1)");

        // AU: any restored float lands on a valid plain value
        same = true;
        for (std::uint32_t id = 0; id < kNumParams; ++id) {
            same = same && sanitize_plain(id, NAN) == default_plain(id) && sanitize_plain(id, default_plain(id)) == default_plain(id);
            const double hi = sanitize_plain(id, 1e30), lo = sanitize_plain(id, -1e30);
            same = same && std::isfinite(hi) && std::isfinite(lo) && lo <= hi;
        }
        check(same && sanitize_plain(kValve, 0.6) == k12AX7 && sanitize_plain(kMode6, 1.4) == kT &&
                  sanitize_plain(kBias6, 0.05) == 0.1 && sanitize_plain(kBias6, INFINITY) == 0.6 &&
                  sanitize_plain(kDrive, 9.0) == 8.0 && sanitize_plain(kBypass, 0.7) == 1.0,
              "AU values: NaN -> the default, out of range -> clamped, list values rounded");
    }

    // 9. the shared bias lines (map_lines.h). Fresh references: the core's build_lines() / build_pack(), the plugin's ranges.
    {
        using mapvs::LineCache;
        const dk6as6::LineRange ranges[3] = {{0.1, 0.6, false}, {0.1, 0.5, false}, {0.1, 0.6, true}};
        const auto settings = [](int mode, double bias) {
            Engine::Config c;
            c.mode6 = mode;
            c.bias6 = bias;
            return Engine::settings_6as6(c, mapvs::kFilterOff);
        };
        const auto fresh = [&](double fs) {
            auto l = std::make_unique<dk6as6::Lines>();
            dk6as6::build_lines(*l, fs, dk6as6::Settings{}, ranges);
            return l;
        };
        std::vector<double> rates;                      // the internal rates of every host rate, HQ first
        for (double fs : {192000.0, 44100.0, 176400.0, 48000.0, 96000.0, 88200.0})
            for (int os : {16, 8})
                if (std::find(rates.begin(), rates.end(), fs * os) == rates.end()) rates.push_back(fs * os);

        auto cache = std::make_unique<LineCache>();
        std::vector<std::shared_ptr<const dk6as6::Lines>> held;
        bool same = true, shared = true;
        for (std::size_t k = 0; k < rates.size(); ++k) {   // the first solves the DC part, the others copy it
            held.emplace_back();
            const auto st = cache->lines(held[k], rates[k], settings(int(k % 3), 0.2));
            same = same && st == dk6as6::Status::ok && same_lines(*held[k], *fresh(rates[k]));
        }
        for (std::size_t k = 0; k < rates.size(); ++k) {
            std::shared_ptr<const dk6as6::Lines> again;
            cache->lines(again, rates[k], settings(0, 0.45));
            shared = shared && again == held[k];
        }
        check(same && int(rates.size()) == LineCache::kRates, "shared bias lines: bit-identical to a fresh build at every "
              "host rate's internal rates", fmt("%.0f rates", double(rates.size())));
        check(shared, "shared bias lines: the same object on the second request, every host rate at once");

        // bounded: rates no host asks for push the others out; what is still in use stays valid; built again, the same
        std::weak_ptr<const dk6as6::Lines> first;
        for (int k = 0; k < 3 * LineCache::kRates; ++k) {
            std::shared_ptr<const dk6as6::Lines> l;
            cache->lines(l, 300000.0 + 1000.0 * k, settings(0, 0.45));
            if (k == 0) first = l;
        }
        bool intact = held[0].use_count() == 1;         // evicted: only this test holds it
        intact = intact && same_lines(*held[0], *fresh(rates[0]));
        std::shared_ptr<const dk6as6::Lines> rebuilt;
        cache->lines(rebuilt, rates[0], settings(0, 0.45));
        check(first.expired() && intact && rebuilt != held[0] && same_lines(*rebuilt, *held[0]),
              "shared bias lines: bounded (old rates are freed), evicted lines in use stay valid, a rebuild is the same");

        // the packs: every (mode, bias) twice (the second time from the remembered Rk), more of them than are remembered,
        // so that neither another mode's Rk nor a near bias's can pass
        same = true;
        for (int pass = 0; pass < 2; ++pass)
            for (int k = 0; k < LineCache::kRks + 8; ++k) {
                const dk6as6::Settings set = settings(k % 3, 0.2 + 0.005 * (k / 3));   // each bias in all three modes
                const double fs = rates[std::size_t(k + pass) % rates.size()];
                for (int twice = 0; twice < 2; ++twice) {
                    dk6as6::Pack p, q;
                    same = same && cache->pack(p, fs, set) == dk6as6::Status::ok &&
                           dk6as6::build_pack(q, fs, set) == dk6as6::Status::ok && same_pack(p, q);
                }
            }
        check(same, "shared Rk: packs bit-identical to build_pack(), remembered or not, past the bound",
              fmt("%.0f settings", double(LineCache::kRks + 8)));

        // many threads at once on an empty cache: one build per rate, shared
        cache = std::make_unique<LineCache>();
        constexpr int kThreads = 8;
        std::shared_ptr<const dk6as6::Lines> got[kThreads];
        {
            std::atomic<int> ready{0};
            std::vector<std::thread> ts;
            for (int k = 0; k < kThreads; ++k)
                ts.emplace_back([&, k] {
                    ready.fetch_add(1);
                    while (ready.load() < kThreads) std::this_thread::yield();
                    cache->lines(got[k], rates[std::size_t(k % 2)], settings(0, 0.45));
                });
            for (auto& t : ts) t.join();
        }
        same = true;
        for (int k = 0; k < kThreads; ++k) same = same && got[k] && got[k] == got[k % 2];
        check(same && same_lines(*got[0], *fresh(rates[0])) && same_lines(*got[1], *fresh(rates[1])),
              "shared bias lines: 8 threads at once share one build per rate, bit-identical to a fresh one");
    }

    e.release();
    engine.reset();                                     // no engine left: 9 goes on with an empty process-wide cache
    {
        check(mapvs::LineCache::shared().use_count() == 1, "the shared cache goes with the last engine");
        Settings s;
        s.valve = mapvs::k6AS6;
        s.seconds = 0.2;
        s.drive = 4.0;
        s.mode6 = mapvs::kT;
        s.bias6 = 0.35;
        std::vector<float> L, R;
        make_signal(s, L, R);
        // a render with a live bias and mode move (they run on the lines), then a switch to HQ
        const auto render = [&](std::vector<float>& oL, std::vector<float>& oR) {
            Engine x;
            set_all(x, s);
            bool ok = x.prepare(s.fs);
            for (int pass = 0; pass < 3; ++pass) {
                std::vector<float> a, b;
                if (pass == 1) {
                    x.set_mode6(mapvs::kP1);
                    x.set_bias6(0.52);
                }
                if (pass == 2) {
                    x.set_quality(mapvs::kHQ);
                    for (int w = 0; w < 400 && !x.switch_pending(); ++w)
                        std::this_thread::sleep_for(std::chrono::milliseconds(5));
                    ok = ok && x.switch_pending();
                }
                run_engine(x, L, R, a, b, 2);
                oL.insert(oL.end(), a.begin(), a.end());
                oR.insert(oR.end(), b.begin(), b.end());
            }
            return ok && x.active_quality() == mapvs::kHQ;
        };
        std::vector<float> aL, aR, bL, bR;
        const bool ok_a = render(aL, aR);               // alone: it solves the lines itself, at 48 kHz Standard first
        Engine first;                                   // another engine, another rate, mode and bias, before it
        first.set_quality(mapvs::kHQ);
        first.set_bias6(0.2);
        const bool ok_f = first.prepare(192000.0);
        const bool ok_b = render(bL, bR);
        check(ok_a && ok_f && ok_b && aL == bL && aR == bR && !aL.empty(),
              "6AS6 output bit-identical whichever engine built the shared lines first (live mode and bias, then HQ)");
    }

    // 10. the shared worker, with no engine left from the checks above
    {
        int idle = thread_count();                      // the main thread, and any the system keeps; the smallest count
        for (int w = 0; w < 40; ++w) {                  // over 0.2 s, as the last worker may have just been joined
            std::this_thread::sleep_for(std::chrono::milliseconds(5));
            idle = std::min(idle, thread_count());
        }
        constexpr int kEngines = 12;
        std::vector<std::unique_ptr<Engine>> es;
        bool ok = true;
        for (int k = 0; k < kEngines; ++k) {
            es.push_back(std::make_unique<Engine>());
            es.back()->set_valve(k % 3 == 2 ? mapvs::k12AX7 : mapvs::k6AS6);
            ok = ok && es.back()->prepare(k % 2 ? 48000.0 : 44100.0);
        }
        const bool one = threads_settle_at(idle + 1);
        const int with_all = thread_count();
        for (auto& x : es) x->set_quality(mapvs::kHQ);
        for (auto& x : es) ok = ok && runs_quality(*x, mapvs::kHQ);
        check(ok && one, "shared worker: one thread for 12 engines, and it serves each of them",
              fmt("%.0f threads without engines, %.0f with", double(idle), double(with_all)));
        ok = es[0]->prepare(96000.0);                   // a re-activation while the others stay
        while (es.size() > 1) es.erase(es.begin() + (es.size() % 2 ? 0 : 1));     // the first and the later ones leave
        es[0]->set_quality(mapvs::kStandard);
        ok = ok && runs_quality(*es[0], mapvs::kStandard);
        check(ok && threads_settle_at(idle + 1), "shared worker: still one after the others have left, and it serves the last");
        es[0]->release();
        const bool none = threads_settle_at(idle);
        es[0]->release();                               // again: nothing to leave
        ok = es[0]->prepare(48000.0);
        es[0]->set_quality(mapvs::kHQ);
        ok = ok && runs_quality(*es[0], mapvs::kHQ);
        es.clear();
        check(none && ok && threads_settle_at(idle), "shared worker: no thread after the last release, and a new one starts",
              fmt("%.0f threads", double(thread_count())));

        // hosts do this on several threads: create, prepare, switch, re-prepare and release at once, down to no engine
        // at all and back, so the last one out keeps meeting the next one in
        std::atomic<int> served{0};
        constexpr int kThreads = 6, kRounds = 20;
        std::vector<std::thread> ts;
        for (int t = 0; t < kThreads; ++t)
            ts.emplace_back([&, t] {
                for (int k = 0; k < kRounds; ++k) {
                    Engine x;
                    x.set_valve((k + t) % 3 == 0 ? mapvs::k12AX7 : mapvs::k6AS6);
                    bool good = x.prepare(t % 2 ? 48000.0 : 44100.0);
                    if (k % 4 != 1) {                   // else: leave at once
                        x.set_quality(mapvs::kHQ);
                        good = good && runs_quality(x, mapvs::kHQ);
                    }
                    if (k % 5 == 0) {                   // re-prepared without a release, then switched again
                        good = good && x.prepare(96000.0);
                        x.set_quality(mapvs::kStandard);
                        good = good && runs_quality(x, mapvs::kStandard);
                    }
                    if (k % 2) x.release();             // else: the destructor
                    if (good) served.fetch_add(1);
                }
            });
        for (auto& t : ts) t.join();
        check(served.load() == kThreads * kRounds && threads_settle_at(idle) && mapvs::LineCache::shared().use_count() == 1,
              "shared worker: 120 engines created, switched and released on 6 threads: each served, no thread or cache left",
              fmt("%.0f served, %.0f threads", double(served.load()), double(thread_count())));
    }
    std::printf("%s (%d failed)\n", g_fail ? "FAIL" : "PASS", g_fail);
    return g_fail ? 1 : 0;
}

/* engine_test.cpp -- tests of mapvs::Engine, the realtime part both wrappers share (#22, #114).
 *
 *   0b. the shipping defaults (#143): every parameter's plain and normalized default, and a fresh engine with no
 *      parameter set nulls against the 6AS6 core at Standard, P1 0.45 mA, filter off, Drive / Output 1
 *   1. null against the direct core, each path (exact, the existing convention, after the engine's integer pad from the
 *      stage's latency to the reported one):
 *      12AX7  3 qualities x 44.1 / 48 / 96 kHz, stereo and mono, varying blocks
 *      6AS6   3 qualities (#113: 8x / 16x / 32x at 44.1 / 48 kHz, 4x / 8x / 16x at 96 kHz) x 44.1 / 48 / 96 kHz,
 *             stereo and mono; and at 48 kHz T at 0.6 mA (built at the 0.35 mA cap), T with the 4k filter, P2
 *             (experimental) with the 7k filter, P1 0.6 mA with 7k
 *   2. bypass, each path: fully bypassed output == input delayed by the reported latency (exact); crossfade finite
 *   3. live switches through the worker, realtime-paced: 12AX7 quality / bias, valve 12AX7 -> 6AS6, 6AS6 mode / bias /
 *      quality / filter, 6AS6 -> 12AX7. Each is adopted, the reported latency stays the rate's constant (the stage's
 *      own changes), the output stays finite, and process()
 *      neither allocates (operator new counted) nor locks, waits or makes a listed syscall (rt_hooks.cpp)
 *   4. after a live path switch, each path nulls against its own core again (after request_reset); a filter-only
 *      change on the running 6AS6 stage nulls against the core switched at the same block; 4d (#183) a 6AS6 mono ->
 *      stereo change without re-activation: the right output nulls against the core reset at the first stereo block
 *   4a. the reference level (#181): each path's default plays small signals at unity, and after a live valve switch
 *      the output is at the new path's level 10-20 ms after the adoption (the 5 ms fade-in is over), within 0.5 dB of
 *      its level 0.3 s later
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
 *  13. the shared worker: one thread for any number of engines, which serves each of them, also after others have left
 *      it; none after the last release; engines created, switched and released on several threads at once
 *  14. exit() while engines are prepared, switched and released on 16 other threads (PR #204 review): 100 processes
 *      exit cleanly (each a child: this test run again with --exit-race)
 * Prints one line per check; exit status 0 if all pass.
 */
#include "../tests/null_common.h"

#include <cfloat>
#include <dlfcn.h>
#include <malloc/malloc.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstring>
#include <mutex>
#include <new>
#include <thread>

#include <mach-o/dyld.h>
#include <mach/mach.h>
#include <spawn.h>
#include <sys/wait.h>

extern char** environ;

// ---- rt_hooks.cpp (linked dylib): locks, waits, allocations, syscalls on the armed thread -------------------------
extern "C" {
void map_rt_arm(bool on);
long map_rt_count();
void map_rt_clear();
const char* map_rt_last();
void map_rt_fail_threads(bool on);
}

// ---- allocation counters: this thread's, while armed; and the live ones, every thread (12: also a loaded module's) --
static thread_local bool g_armed = false;
static std::atomic<long> g_allocs{0}, g_live{0};
void* operator new(std::size_t n) {
    if (g_armed) g_allocs.fetch_add(1, std::memory_order_relaxed);
    if (void* p = std::malloc(n ? n : 1)) {
        g_live.fetch_add(1, std::memory_order_relaxed);
        return p;
    }
    throw std::bad_alloc();
}
void* operator new[](std::size_t n) { return operator new(n); }
static void counted_free(void* p) noexcept {
    if (p) g_live.fetch_sub(1, std::memory_order_relaxed);
    std::free(p);
}
void operator delete(void* p) noexcept { counted_free(p); }
void operator delete[](void* p) noexcept { counted_free(p); }
void operator delete(void* p, std::size_t) noexcept { counted_free(p); }
void operator delete[](void* p, std::size_t) noexcept { counted_free(p); }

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
    e.set_math6(s.math6);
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

// ---- 13: this process's threads, and engines run without a host ------------------------------------------------------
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

// ---- 14 (the child): engines prepared, switched and released on 4 threads, and prepared and released back to back on
// 12 more (12AX7 Eco, the quickest build: the most lifecycle calls near exit), while the main thread calls exit() after
// delay_us. The engines are never destroyed (the process exits under them), as a host that exits without releasing its
// plugins leaves them. Exit status 0; a crash or std::terminate() shows as a signal.
static int exit_race_child(int delay_us) {
    for (int t = 0; t < 4; ++t) {
        auto* es = new mapvs::Engine[2];
        es[0].set_valve(mapvs::k12AX7);
        es[1].set_valve(t % 2 ? mapvs::k6AS6 : mapvs::k12AX7);
        std::thread([es, t] {
            for (unsigned k = 0;; ++k) {
                mapvs::Engine& x = es[k % 2];
                x.set_quality(int(k % 3));
                x.prepare(t % 2 ? 48000.0 : 44100.0);
                if (k % 3 == 0) x.release();
            }
        }).detach();
    }
    for (int t = 0; t < 12; ++t) {
        auto* x = new mapvs::Engine;
        x->set_valve(mapvs::k12AX7);
        x->set_quality(mapvs::kEco);
        std::thread([x] {
            for (;;) {
                x->prepare(48000.0);
                x->release();
            }
        }).detach();
    }
    std::this_thread::sleep_for(std::chrono::microseconds(delay_us));
    std::exit(0);
}

int main(int argc, char** argv) {
    if (argc == 3 && std::strcmp(argv[1], "--exit-race") == 0) return exit_race_child(std::atoi(argv[2]));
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
    // Standard (16x since #113), P1, 0.45 mA, filter off, Drive and Output 1, not bypassed (cpp/m1_timing/README.md has why).
    // The host-facing defaults, AU plain and VST 3 normalized, must say the same for every parameter.
    {
        using namespace mapvs;
        check(default_plain(kValve) == k6AS6 && default_plain(kQuality) == kStandard && default_plain(kMode6) == kP1 &&
                  default_plain(kBias6) == 0.45 && default_plain(kFilter6) == kFilterOff && default_plain(kMath6) == kFast &&
                  default_plain(kDrive) == 1.0 && default_plain(kOutput) == 1.0 && default_plain(kBypass) == 0.0 &&
                  default_plain(kBias) == 1.0,
              "defaults (#143), plain: 6AS6, Standard, P1, 0.45 mA, filter off, Drive / Output 1, bypass off, 12AX7 Bias 1");
        check(default_norm(kValve) == index_to_norm(k6AS6, kNumValves) &&
                  default_norm(kQuality) == quality_to_norm(kStandard) &&
                  default_norm(kMode6) == index_to_norm(kP1, kNumModes6) &&
                  default_norm(kBias6) == to_norm(kBias6Range, 0.45) &&
                  default_norm(kFilter6) == index_to_norm(kFilterOff, kNumFilters6) && default_norm(kMath6) == 0.0 &&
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
              "a fresh engine, no parameter set, nulls against 6AS6 Standard (16x) P1 0.45 mA filter off",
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
            const int want_os = quality_6as6(q, fs).os;     // null_common.h's table, written out per rate
            check(e.active_quality() == q && !e.active_experimental() &&
                      Engine::core_quality_6as6(q, fs).os == want_os &&
                      e.active_latency_samples() == int(dkcore::fir_geometry(want_os, fs, dk6as6::DEFAULT_FIR).latency_samples),
                  "  6AS6 runs " + std::string(quality_name(q)) + fmt(" at %.0fx, supported", double(want_os)));
        }
    }
    {
        struct Case { int mode; double bias; int filter; double want_bias; bool experimental; };
        const Case cases[] = {
            {mapvs::kT, 0.6, mapvs::kFilterOff, 0.35, false},  // the T cap (#113): 0.6 mA requested, 0.35 mA built
            {mapvs::kT, 0.45, mapvs::kFilter4k, 0.35, false},  // 0.45 mA (supported before #113): 0.35 mA built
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
            s.math6 = mapvs::kExact;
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
              "live 6AS6 mode -> T, bias -> 0.6 mA: built at the 0.35 mA cap, supported, finite" + at,
              fmt("active bias %.3g mA", e.active_bias6()));

        e.set_mode6(mapvs::kP2);
        e.set_quality(mapvs::kHQ);
        e.set_filter6(mapvs::kFilter4k);
        ok = run_until(e, L, R, pL, pR, finite, [&] { return e.active_mode6() == mapvs::kP2 && e.active_quality() == mapvs::kHQ; });
        check(ok && finite && e.active_experimental() && e.active_bias6() == 0.6 &&
                  e.active_latency_samples() == Engine::latency_for(mapvs::k6AS6, mapvs::kHQ, fs),
              "live 6AS6 mode -> P2 (experimental, 0.6 mA: the cap is T's), quality -> HQ, filter -> 4k, finite" + at);

        // #113: Eco is a 6AS6 setting of its own (8x at 44.1 / 48 kHz), so the change builds and adopts it
        e.set_quality(mapvs::kEco);
        ok = run_until(e, L, R, pL, pR, finite, [&] { return e.active_quality() == mapvs::kEco; });
        check(ok && finite && e.active_latency_samples() == Engine::latency_for(mapvs::k6AS6, mapvs::kEco, fs) &&
                  e.latency_samples() == Engine::reported_latency_for(fs),
              "live 6AS6 quality -> Eco (its own factor) adopted, reported constant, finite" + at);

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

    // 4a. (#181) the output map follows the running path: a small 1 kHz sine (0.05 V at the stage) at Drive = Output
    // = 1 and each path's default setting plays at unity (the reference level, map_params.h) within 0.25 dB, and after a
    // live valve switch it is at the new path's level 10-20 ms after the adoption (the 5 ms fade-in is over) within
    // 0.5 dB of 0.3 s later: the Output gain lands on the new map at the switch's silent point. A gain ramped from the
    // old map over the 20 ms Output ramp instead measured -1.9 dB (to 6AS6) and +8.2 dB (to 12AX7) in that window.
    for (int to : {mapvs::k6AS6, mapvs::k12AX7}) {
        Settings s;
        s.valve = to == mapvs::k6AS6 ? mapvs::k12AX7 : mapvs::k6AS6;
        s.quality = mapvs::kStandard;
        s.drive = s.output = 1.0;
        s.bias = 1.0;
        s.bias6 = 0.45;
        s.mode6 = mapvs::kP1;
        s.filter6 = mapvs::kFilterOff;
        set_all(e, s);
        e.set_bypass(false);
        e.prepare(s.fs);
        const std::size_t n = std::size_t(3.0 * s.fs), blk = 64, win = 480;   // 480: 10 cycles of 1 kHz
        std::vector<float> x(n), yL(n, 0.0f), yR(n, 0.0f);
        for (std::size_t i = 0; i < n; ++i) x[i] = float(0.05 * std::sin(2.0 * dkcore::PI * 1000.0 * double(i) / s.fs));
        auto rms_db = [&](std::size_t a) {
            double ss = 0.0, si = 0.0;
            for (std::size_t i = a; i < a + win; ++i) {
                ss += double(yL[i]) * double(yL[i]);
                si += double(x[i]) * double(x[i]);
            }
            return 10.0 * std::log10(ss / si);              // output re input, dB (10 whole cycles: phase does not matter)
        };
        std::size_t pos = 0, adopted = 0;
        auto run = [&](std::size_t upto, bool pace) {
            for (; pos + blk <= upto; pos += blk) {
                const float* in[2] = {x.data() + pos, x.data() + pos};
                float* out[2] = {yL.data() + pos, yR.data() + pos};
                process_armed(e, in, out, 2, int(blk));
                if (!adopted && e.active_valve() == to) adopted = pos;   // adopt() runs at this block's start
                if (pace && !adopted) std::this_thread::sleep_for(std::chrono::microseconds(300));
            }
        };
        run(std::size_t(0.4 * s.fs), false);                // settle on the first path
        const double before = rms_db(pos - win);
        e.set_valve(to);
        run(n - std::size_t(0.4 * s.fs), true);
        const bool ok = adopted > 0 && adopted + std::size_t(0.35 * s.fs) < pos;
        const double early = ok ? rms_db(adopted + 480) : 0.0;
        const double late = ok ? rms_db(adopted + std::size_t(0.3 * s.fs)) : 0.0;
        check(std::fabs(before) <= 0.25, std::string(valve_name(s.valve)) + " default, small signal: unity gain (#181)",
              fmt("%+.3f dB", before));
        check(ok && std::fabs(late) <= 0.25 && std::fabs(early - late) <= 0.5,
              std::string("live valve -> ") + valve_name(to) + ": the new path's level from the end of the fade-in (#181)",
              fmt("10-20 ms after the switch %+.3f dB, 0.3 s after %+.3f dB", early, late));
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
            ref[c].prepare(s.fs, quality_6as6(s.quality, s.fs), set);
            ref[c].set_drive(s.drive * mapvs::kVoltsPerFullScale);
            ref[c].set_output(s.output * mapvs::kFullScalePerVolt6AS6);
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
    // float output rounding. Since #181 the 6AS6 map is 1/9.772 FS per volt, so 1e-5 V is 1.02e-6 FS; the limit stays
    // 1e-6 FS, slightly tighter than that (measured 1.19e-7 FS on an M1, float rounding at this output level).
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
            e.set_math6((pos / 64) % 2 ? mapvs::kExact : mapvs::kFast);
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
        t.math6 = mapvs::kExact;
        t.mode6 = mapvs::kT;
        t.bias6 = 0.35;
        int lat = 0;
        reference(t, L, R, rL, rR, lat);
        run_engine(e, L, R, pL, pR, 2);
        const int pad = e.latency_samples() - lat;
        const Diff dl = compare(pL, delayed(rL, pad)), dr = compare(pR, delayed(rR, pad));
        check(landed && rt_clean && no_build && dl.max_abs <= 1e-6 && dr.max_abs <= 1e-6 && dl.nonfinite == 0 &&
                  dr.nonfinite == 0,
              "live 6AS6 mode P1 -> T and bias 0.45 -> 0.35 mA while toggling Maths: landed within 40 ms, no build "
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
        for (int math : {mapvs::kFast, mapvs::kExact}) for (const Case& c : cases) {
            Settings s;
            s.math6 = math;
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
                  std::string("6AS6 mono -> stereo without re-activation (#183), ") + mapvs::kMath6Names[math] + ", " + c.what +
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
        e.set_quality(-5);                              // clamped to Eco (a 6AS6 setting of its own since #113)
        const Engine::Config c = e.target_config();
        check(c.valve == mapvs::k6AS6 && c.mode6 == mapvs::kP1 && c.bias6 == 0.3 && c.quality == mapvs::kEco,
              "NaN / inf and out-of-range parameter values: the targets stay valid",
              fmt("valve %.0f, mode %.0f, bias %.3g mA", double(c.valve), double(c.mode6), c.bias6));
        bool finite = true;
        run_until(e, L, R, pL, pR, finite, [] { return true; });
        check(finite, "  output finite");
    }

    // 6b. a host rate the 6AS6 core refuses: the 12AX7 path runs instead. The core needs an internal rate above twice
    // the post-filter's 15.7 kHz pre-warp; since #113 Standard runs up to 32x at low host rates, so the Steinberg
    // validator's 1234.5678 Hz (39.5 kHz internal) builds the 6AS6 path, and 900 Hz (28.8 kHz) is refused.
    for (double fs : {900.0, 1234.5678}) {
        Settings s;
        s.valve = mapvs::k6AS6;
        s.fs = fs;
        s.seconds = 0.5;
        std::vector<float> L, R, pL, pR;
        make_signal(s, L, R);
        set_all(e, s);
        e.set_bypass(false);
        const bool ok = e.prepare(s.fs);
        bool finite = true;
        run_until(e, L, R, pL, pR, finite, [] { return true; });
        if (fs == 900.0)
            check(ok && e.active_valve() == mapvs::k12AX7 && e.build_status() != 0 &&
                      e.build_status_valve() == mapvs::k6AS6 && finite &&
                      e.active_latency_samples() == Engine::latency_for(mapvs::k12AX7, s.quality, s.fs),
                  "6AS6 at 900 Hz (the core refuses the rate): prepare succeeds on the 12AX7 path, finite",
                  fmt("6AS6 status %.0f", double(e.build_status())));
        else
            check(ok && e.active_valve() == mapvs::k6AS6 && e.build_status() == 0 && finite &&
                      Engine::core_quality_6as6(s.quality, fs).os == 32,
                  "6AS6 at 1234.5678 Hz (Standard clamped to 32x, 39.5 kHz internal): the 6AS6 path builds, finite",
                  fmt("6AS6 status %.0f, active valve %.0f", double(e.build_status()), double(e.active_valve())));
    }

    // 6c. the reported latency: one constant per rate, the largest stage latency there (6AS6 HQ), so every stage fits
    {
        bool fits = true;
        for (double fs : {44100.0, 48000.0, 96000.0, 1234.5678, 900.0})
            for (int v = 0; v < mapvs::kNumValves; ++v)
                for (int q = 0; q < mapvs::kNumQualities; ++q)
                    fits = fits && Engine::latency_for(v, q, fs) <= Engine::reported_latency_for(fs);
        // #113: 6AS6 HQ is 32x at 44.1 / 48 kHz (one more half-band stage than 16x: +1 sample) and 16x at 96 kHz
        check(fits && Engine::reported_latency_for(48000.0) == 83 && Engine::reported_latency_for(44100.0) == 131 &&
                  Engine::reported_latency_for(96000.0) == 82 &&
                  Engine::reported_latency_for(48000.0) == Engine::latency_for(mapvs::k6AS6, mapvs::kHQ, 48000.0),
              "reported latency per rate: 83 at 48 kHz, 131 at 44.1 kHz, 82 at 96 kHz (6AS6 HQ), every stage <= it",
              fmt("12AX7 Eco pad at 48 kHz: %.0f samples", double(Engine::reported_latency_for(48000.0) -
                                                                   Engine::latency_for(mapvs::k12AX7, mapvs::kEco, 48000.0))));
        // #214: a rate between 44.1 and 48 kHz runs the 44.1 kHz first stage (whose band edges fit it), not 48 kHz's,
        // on both paths, so each stage's latency is 44.1 kHz's
        bool same = true;
        for (double fs : {44101.0, 46000.0, 47999.0})
            for (int v = 0; v < mapvs::kNumValves; ++v)
                for (int q = 0; q < mapvs::kNumQualities; ++q)
                    same = same && Engine::latency_for(v, q, fs) == Engine::latency_for(v, q, 44100.0);
        check(same && Engine::reported_latency_for(47999.0) == 131 && Engine::reported_latency_for(48001.0) == 83,
              "#214: at 44,101 / 46,000 / 47,999 Hz every stage's latency is 44.1 kHz's (131 reported); 48,001 Hz is "
              "48 kHz's (83)");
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
        const auto r = st->prepare(48000.0, dk6as6::OS8, t);
        t.bias_ma = 0.36;
        const auto r36 = st->prepare(48000.0, dk6as6::OS8, t);
        check(known && hi == mapvs::kTBiasCapMa && hi == 0.35 && r == dk6as6::Status::unsupported_setting &&
                  r36 == dk6as6::Status::unsupported_setting && mapvs::bias6_effective(mapvs::kT, 0.6) == 0.35 &&
                  mapvs::bias6_effective(mapvs::kT, 0.45) == 0.35 && mapvs::bias6_effective(mapvs::kP1, 0.6) == 0.6,
              "T cap 0.35 mA (#113) = the core's T envelope (the core refuses T 0.36 / 0.6 mA unless experimental)",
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

    // 9. meters (#105): process() with metering on still neither allocates nor locks, while another thread reads the
    // seqlock snapshot all along; the values match the signal; NaN / inf input keeps them finite
    for (int valve : {mapvs::k12AX7, mapvs::k6AS6}) {
        const std::string vn = valve_name(valve);
        Engine m;
        Settings s;
        s.valve = valve;
        set_all(m, s);
        m.set_bypass(true);                             // the output is the input, delayed: known peak and RMS
        Engine::Meters none;
        const bool before = m.read_meters(none);
        m.prepare(s.fs);
        const std::size_t n = std::size_t(0.5 * s.fs);
        std::vector<float> L(n), R(n), pL, pR;
        for (std::size_t i = 0; i < n; ++i) {
            const double t = double(i) / s.fs;
            L[i] = float(0.5 * std::sin(2.0 * dkcore::PI * 1000.0 * t));
            R[i] = float(0.25 * std::sin(2.0 * dkcore::PI * 1000.0 * t));
        }
        std::atomic<bool> stop{false};
        std::atomic<long> reads{0}, torn{0};
        std::thread reader([&] {
            std::uint64_t last = 0;
            while (!stop.load(std::memory_order_relaxed)) {
                Engine::Meters r;
                if (!m.read_meters(r)) continue;
                reads.fetch_add(1, std::memory_order_relaxed);
                bool ok = r.window >= last && r.fs == s.fs && r.valve == valve;
                for (int c = 0; c < 2; ++c)
                    ok = ok && std::isfinite(r.peak[c]) && std::isfinite(r.rms[c]) && r.rms[c] <= r.peak[c] * 1.0001f + 1e-9f;
                if (!ok) torn.fetch_add(1, std::memory_order_relaxed);
                last = r.window;
            }
        });
        g_allocs = 0;
        map_rt_clear();
        run_engine(m, L, R, pL, pR, 2, true);
        stop.store(true);
        reader.join();
        const bool rt_clean = g_allocs.load() == 0 && map_rt_count() == 0;
        Engine::Meters r;
        const bool got = m.read_meters(r);
        // a window closes at the first chunk boundary at or after 1/30 s: between n / (w + chunk) and n / w of them
        const std::uint64_t w30 = std::uint64_t(std::lround(s.fs / 30.0));
        const std::uint64_t wmin = std::uint64_t(n) / (w30 + Engine::kChunk), wmax = std::uint64_t(n) / w30;
        check(!before && got && rt_clean && torn.load() == 0 && reads.load() > 0,
              vn + ": meters: process() with metering on, a reader thread on the snapshot all along: no allocation, "
                   "lock or syscall; every read consistent",
              fmt("%.0f allocations, %.0f reads, %.0f inconsistent", double(g_allocs.load()), double(reads.load()),
                  double(torn.load())));
        check(got && r.window >= wmin && r.window <= wmax && std::fabs(r.peak[0] - 0.5f) < 2e-3f &&
                  std::fabs(r.peak[1] - 0.25f) < 1e-3f && std::fabs(r.rms[0] - 0.5f / std::sqrt(2.0f)) < 3e-3f &&
                  std::fabs(r.in_peak[0] - 0.5f) < 2e-3f && std::fabs(r.in_rms[1] - 0.25f / std::sqrt(2.0f)) < 2e-3f &&
                  r.latency == m.latency_samples() && r.channels == 2,
              vn + ": meters: window count, output peak / RMS and input peak / RMS of a 1 kHz sine through bypass",
              fmt("window %.0f, peak L %.5f, rms L %.5f", double(r.window), r.peak[0], r.rms[0]));
        check(got && r.samples > 0 && r.iterations >= r.samples && r.max_iterations > 0 && r.nonconverged == 0,
              vn + ": meters: the running stage's solver counters are published",
              fmt("%.0f samples, %.0f iterations, max %.0f", double(r.samples), double(r.iterations), r.max_iterations));
        for (std::size_t i = 0; i < n; i += 97) L[i] = (i % 2) ? NAN : INFINITY;
        m.set_bypass(false);
        run_engine(m, L, R, pL, pR, 2);
        Engine::Meters q;
        const bool got2 = m.read_meters(q);
        check(got2 && std::isfinite(q.peak[0]) && std::isfinite(q.rms[0]) && std::isfinite(q.in_peak[0]) &&
                  q.in_peak[0] <= 0.5f + 1e-6f && q.nonfinite_in > 0,
              vn + ": meters: NaN / inf input -> finite meters, counted by the solver (non-finite inputs)",
              fmt("in peak %.4f, nonfinite in %.0f", q.in_peak[0], double(q.nonfinite_in)));
        m.release();
    }

    // 9b. meter lifecycle (PR #149 review): release retires the last window; window numbers never repeat across
    // activations, also at another sample rate; a stale level is never published as running
    {
        Engine m;
        Settings s;
        set_all(m, s);
        m.set_bypass(true);
        auto sine = [](double fs, double a, std::vector<float>& L, std::vector<float>& R) {
            const std::size_t n = std::size_t(0.3 * fs);
            L.resize(n); R.resize(n);
            for (std::size_t i = 0; i < n; ++i) L[i] = R[i] = float(a * std::sin(2.0 * dkcore::PI * 1000.0 * double(i) / fs));
        };
        std::vector<float> L, R, pL, pR;
        m.prepare(48000.0);
        sine(48000.0, 0.5, L, R);
        run_engine(m, L, R, pL, pR, 2);
        Engine::Meters a1, st, st2, b1;
        const bool g1 = m.read_meters(a1);
        m.release();
        const bool gs = m.read_meters(st);
        m.prepare(44100.0);
        const bool gs2 = m.read_meters(st2);                // prepared, no audio yet: still the stopped snapshot
        sine(44100.0, 0.25, L, R);
        g_allocs = 0;
        map_rt_clear();
        run_engine(m, L, R, pL, pR, 2);
        const bool rt_clean = g_allocs.load() == 0 && map_rt_count() == 0;
        const bool g2 = m.read_meters(b1);
        check(g1 && a1.running == 1 && a1.fs == 48000.0 && a1.peak[0] > 0.49f,
              "meter lifecycle: a running window at 48 kHz", fmt("window %.0f, peak %.4f", double(a1.window), a1.peak[0]));
        check(gs && st.running == 0 && st.window == a1.window + 1 && st.peak[0] == 0.0f && st.rms[0] == 0.0f &&
                  st.in_peak[0] == 0.0f && st.samples == a1.samples,
              "meter lifecycle: release() publishes a stopped snapshot (next window number, levels 0, last solver counters)");
        check(gs2 && st2.window == st.window && st2.running == 0,
              "meter lifecycle: after prepare() and before any audio, readers still see 'stopped', not the old level");
        check(g2 && rt_clean && b1.running == 1 && b1.window > st.window && b1.fs == 44100.0 &&
                  std::fabs(b1.peak[0] - 0.25f) < 2e-3f,
              "meter lifecycle: reactivated at 44.1 kHz: new window numbers (never reused), the new rate and level; "
              "no allocation / lock / syscall",
              fmt("window %.0f (stopped was %.0f), peak %.4f", double(b1.window), double(st.window), b1.peak[0]));
        m.release();
    }

    // 10. the VST 3 meter encodings (map_meters.h): counts round-trip exactly, levels to 1e-9 relative, state codes
    {
        bool counts = true;
        for (std::uint64_t n : {std::uint64_t(0), std::uint64_t(1), std::uint64_t(2), std::uint64_t(150),
                                std::uint64_t(48000), std::uint64_t(123456789), std::uint64_t(1) << 40})
            counts = counts && mapvs::decode_count(mapvs::encode_count(n)) == n;
        for (std::uint64_t n = 1; n < (std::uint64_t(1) << 40); n = n * 3 + 7)
            counts = counts && mapvs::decode_count(mapvs::encode_count(n)) == n;
        bool levels = mapvs::encode_level(0.0) == 0.0 && mapvs::encode_level(NAN) == 0.0 &&
                      mapvs::encode_level(INFINITY) == 1.0 && mapvs::encode_level(1e-9) == 0.0;
        for (double x : {1e-5, 0.001, 0.5, 1.0, 3.9, 15.0})
            levels = levels && std::fabs(mapvs::decode_level(mapvs::encode_level(x)) / x - 1.0) < 1e-9;
        bool states = true;
        for (int v = 0; v < 2; ++v)
            for (int q = 0; q < 3; ++q)
                for (int md = 0; md < 3; ++md)
                    for (int x = 0; x < 2; ++x) {
                        mapvs::Meters a, b;
                        a.valve = v; a.quality = q; a.mode6 = md; a.experimental = x;
                        mapvs::decode_state(mapvs::encode_state(a), b);
                        states = states && b.valve == v && b.quality == q && b.mode6 == md && b.experimental == x;
                    }
        check(counts && levels && states, "VST 3 meter encodings: counts exact to 2^40, levels, state codes; NaN / inf "
                                          "levels map to 0 / full");
    }

    // 11. the shared bias lines (map_lines.h). Fresh references: the core's build_lines() / build_pack(), the plugin's
    // ranges and settings.
    {
        using mapvs::LineCache;
        const dk6as6::LineRange ranges[3] = {{mapvs::kBias6Range.min, mapvs::kBias6Range.max, false},
                                             {mapvs::kBias6Range.min, mapvs::kTBiasCapMa, false},
                                             {mapvs::kBias6Range.min, mapvs::kBias6Range.max, true}};
        const auto settings = [](int mode, double bias) {
            Engine::Config c;
            c.mode6 = mode;
            c.bias6 = bias;
            return Engine::settings_6as6(c, mapvs::kFilterOff);
        };
        const auto fresh = [&](double fs) {
            auto l = std::make_unique<dk6as6::Lines>();
            dk6as6::build_lines(*l, fs, settings(0, 0.45), ranges);
            return l;
        };
        std::vector<double> rates;                      // the internal rates of every host rate and tier, HQ first
        for (double fs : {192000.0, 44100.0, 176400.0, 48000.0, 96000.0, 88200.0})
            for (int q : {mapvs::kHQ, mapvs::kStandard, mapvs::kEco}) {
                const double r = fs * Engine::core_quality_6as6(q, fs).os;
                if (std::find(rates.begin(), rates.end(), r) == rates.end()) rates.push_back(r);
            }

        auto cache = std::make_unique<LineCache>();
        std::vector<std::shared_ptr<const dk6as6::Lines>> held;
        bool same = true, shared = true;
        for (std::size_t k = 0; k < rates.size(); ++k) {   // the first solves the DC part, the others copy it
            held.emplace_back();
            const auto st = cache->lines(held[k], rates[k], settings(int(k % 3), 0.2));
            same = same && st == dk6as6::Status::ok && same_lines(*held[k], *fresh(rates[k]));
        }
        const LineCache::Counts built = cache->counts();
        for (std::size_t k = 0; k < rates.size(); ++k) {
            std::shared_ptr<const dk6as6::Lines> again;
            cache->lines(again, rates[k], settings(0, 0.45));
            shared = shared && again == held[k];
        }
        check(same && int(rates.size()) <= LineCache::kRates && built.lines_solved == 1 &&
                  built.lines_copied == long(rates.size()) - 1,
              "shared bias lines: bit-identical to a fresh build at every host rate's and tier's internal rates, all "
              "held at once; solved once, the other rates' DC part copied",
              fmt("%.0f rates, %.0f solved, %.0f copied", double(rates.size()), double(built.lines_solved),
                  double(built.lines_copied)));
        const LineCache::Counts again_built = cache->counts();
        check(shared && again_built.lines_solved == built.lines_solved && again_built.lines_copied == built.lines_copied,
              "shared bias lines: the same object on the second request, every host rate at once, with no build");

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

        // the Rk is solved once per (mode, bias), whatever the rate; another mode or an ulp of bias is another solve; an
        // evicted (mode, bias) is solved again, one still remembered is not (PR #203 review: reuse and eviction seen)
        {
            LineCache c;
            const auto solves = [&c] { return c.counts().rk_solved; };
            const auto pack_ok = [&c](double fs, const dk6as6::Settings& set) {
                dk6as6::Pack p, q;
                return c.pack(p, fs, set) == dk6as6::Status::ok && dk6as6::build_pack(q, fs, set) == dk6as6::Status::ok &&
                       same_pack(p, q);
            };
            const dk6as6::Settings p1 = settings(mapvs::kP1, 0.3), t = settings(mapvs::kT, 0.3),
                                   p1_ulp = settings(mapvs::kP1, std::nextafter(0.3, 1.0));
            bool ok = pack_ok(rates[0], p1) && solves() == 1;
            ok = ok && pack_ok(rates[1], p1) && pack_ok(rates[2], p1) && solves() == 1;      // other rates: reused
            ok = ok && pack_ok(rates[1], t) && solves() == 2;                                 // another mode
            ok = ok && pack_ok(rates[1], p1_ulp) && solves() == 3;                            // an ulp of bias
            const bool reused = ok;
            for (int k = 0; k < LineCache::kRks - 3; ++k)                 // fills the FIFO: p1 is the oldest, then t
                ok = ok && pack_ok(rates[0], settings(mapvs::kP1, 0.4 + 0.001 * k));
            const long full = solves();
            ok = ok && full == LineCache::kRks && pack_ok(rates[3], p1) && solves() == full;   // full, p1 still in
            ok = ok && pack_ok(rates[0], settings(mapvs::kP2, 0.25)) && solves() == full + 1;        // evicts p1
            ok = ok && pack_ok(rates[3], p1) && solves() == full + 2;              // solved again (in place of t)
            ok = ok && pack_ok(rates[2], p1_ulp) && solves() == full + 2;                            // still in
            check(reused && ok, "shared Rk: one solve per (mode, bias) at every rate, another for another mode or an ulp "
                                "of bias; an evicted one is solved again, a remembered one is not, bit-identical throughout",
                  fmt("%.0f solves", double(solves())));
        }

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
    engine.reset();                                     // no engine left: 11 goes on with an empty process-wide cache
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

    // 12. the cache's registry goes with the plugin image (PR #203 review): a module with its own copy of the engine, as
    // each plugin bundle has, loaded, run on the 6AS6 path and unloaded again and again leaves no allocation behind.
    // The module's operator new / delete are this test's (dyld binds a module's to the main executable's), so g_live
    // counts its allocations exactly; before the fix each cycle left two (the registry and the cache's block). The heap
    // in use is printed for information only: the loader and the allocator move it by hundreds of bytes per cycle.
    {
        using Cycle = int (*)(double);
        using Arm = void (*)(int*);
        const auto cycle = [](bool& unloaded, int* late = nullptr) {    // late: arm the module's late static with it
            void* h = dlopen(MAP_TEST_UNLOAD_MODULE, RTLD_NOW | RTLD_LOCAL);
            if (!h) return false;
            const auto f = reinterpret_cast<Cycle>(dlsym(h, "map_unload_cycle"));
            const auto arm = reinterpret_cast<Arm>(dlsym(h, "map_unload_arm_late"));
            if (late && arm) arm(late);
            const bool ok = f && f(48000.0) == 1 && (!late || arm);
            dlclose(h);
            void* still = dlopen(MAP_TEST_UNLOAD_MODULE, RTLD_NOW | RTLD_NOLOAD);   // null once it is unloaded
            unloaded = !still;
            if (still) dlclose(still);
            return ok;
        };
        const auto heap = [] {
            malloc_statistics_t st{};
            malloc_zone_statistics(nullptr, &st);                   // every zone
            return double(st.size_in_use);
        };
        bool ok = true, unloaded = true, u = false;
        for (int k = 0; k < 5; ++k) {                               // warm-up: first-use memory of the loader and libc++
            ok = ok && cycle(u);
            unloaded = unloaded && u;
        }
        constexpr int kCycles = 100;
        const long live0 = g_live.load();
        const double heap0 = heap();
        for (int k = 0; k < kCycles; ++k) {
            ok = ok && cycle(u);
            unloaded = unloaded && u;
        }
        const long left = g_live.load() - live0;
        check(ok && unloaded && left == 0,
              "the shared cache's registry goes with the plugin image: a module with the engine loaded, run on the 6AS6 "
              "path and unloaded 100 times leaves no allocation",
              fmt("%.0f allocations left, unloaded every time %.0f; heap in use %+.0f B per cycle (information)",
                  double(left), double(unloaded), (heap() - heap0) / kCycles));

        // LineCache::shared() from a static's destructor after the registry is gone (PR #203 review, round 1): the
        // module's late static asks for the cache then; it gets one of its own, whose lines build, and nothing is left
        int late = 0;
        const long live1 = g_live.load();
        const bool late_ok = cycle(u, &late);
        const long late_left = g_live.load() - live1;
        check(late_ok && u && late == 1 && late_left == 0,
              "the shared cache after its registry is gone (a static's destructor at unload): a cache of its own, "
              "its lines built, an Engine constructed and destroyed; no allocation left",
              fmt("result %.0f (1 = as expected, 2 = the registry's cache, 3 = no lines), %.0f allocations left",
                  double(late), double(late_left)));

        // the worker thread cannot be started (PR #204 review, round 2): the module's only prepare() fails, and once
        // the engine is gone and the module unloaded nothing of the worker is left (its list's buffer included); here,
        // a prepare() refused so fails and the next one starts the thread
        const long live2 = g_live.load();
        bool refused = false;
        if (void* h = dlopen(MAP_TEST_UNLOAD_MODULE, RTLD_NOW | RTLD_LOCAL)) {
            if (const auto f = reinterpret_cast<Cycle>(dlsym(h, "map_unload_cycle"))) {
                map_rt_fail_threads(true);
                refused = f(48000.0) == 0;
                map_rt_fail_threads(false);
            }
            dlclose(h);
        }
        void* still = dlopen(MAP_TEST_UNLOAD_MODULE, RTLD_NOW | RTLD_NOLOAD);
        if (still) dlclose(still);
        const long fail_left = g_live.load() - live2;
        bool again = false;
        {
            Engine x;
            map_rt_fail_threads(true);
            const bool first = x.prepare(48000.0);
            map_rt_fail_threads(false);
            again = !first && x.prepare(48000.0);
            x.set_quality(mapvs::kHQ);                  // served by the thread just started
            again = again && runs_quality(x, mapvs::kHQ);
        }
        check(refused && !still && fail_left == 0 && again,
              "a worker thread that cannot be started: prepare() fails, the unloaded module leaves no allocation, and "
              "the next prepare() starts the thread, which serves a switch",
              fmt("refused %.0f, unloaded %.0f, %.0f allocations left", double(refused), double(!still),
                  double(fail_left)) + fmt(", then started %.0f", double(again)));
    }

    // 13. the shared worker, with no engine left from the checks above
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
    // 14. exit() while engines are prepared, switched and released on other threads (PR #204 review: the worker's
    // teardown raced with a release() there: 1 to 3 children in 100 aborted). 100 children, each exiting at another point.
    {
        char self[4096];
        std::uint32_t size = sizeof self;
        int runs = 0, bad = 0, last_status = 0;
        if (_NSGetExecutablePath(self, &size) == 0)
            for (; runs < 100; ++runs) {
                char delay[16];
                std::snprintf(delay, sizeof delay, "%d", 1000 + 100 * (runs % 50));
                char flag[] = "--exit-race";
                char* args[] = {self, flag, delay, nullptr};
                pid_t pid = 0;
                int st = 0;
                if (posix_spawn(&pid, self, nullptr, nullptr, args, environ) != 0 || waitpid(pid, &st, 0) != pid ||
                    !WIFEXITED(st) || WEXITSTATUS(st) != 0) {
                    ++bad;
                    last_status = st;
                }
            }
        check(runs == 100 && bad == 0,
              "exit() while engines are prepared, switched and released on 16 other threads: 100 processes exit cleanly",
              fmt("%.0f of %.0f did not (last wait status %.0f)", double(bad), double(runs), double(last_status)));
    }

    // 15. sleep on silence (map_engine.h). The reference is a second engine fed 1e-30 wherever the first gets 0: not
    // silent, so it never sleeps, and far below what the stage's arithmetic resolves. While asleep the outputs may
    // differ by about the rest band (what a settling stage still moves after the window: under twice the band); after a wake by what a state frozen that close to rest leaves (float rounding).
    {
        using namespace mapvs;
        struct Case { int valve, quality, mode; const char* name; };
        const Case cases[] = {{k6AS6, kStandard, kP1, "6AS6 Standard P1"}, {k6AS6, kStandard, kT, "6AS6 Standard T"},
                              {k6AS6, kHQ, kP2, "6AS6 HQ P2"}, {k12AX7, kStandard, kP1, "12AX7 Standard"}};
        const double fs = 48000.0, lsb = 2.4e-7;                    // two float steps at 1..2 FS
        for (const Case& c : cases) {
            auto a = std::make_unique<Engine>(), ref = std::make_unique<Engine>();
            for (Engine* x : {a.get(), ref.get()}) {
                x->set_valve(c.valve);
                x->set_quality(c.quality);
                x->set_mode6(c.mode);
                x->set_drive(4.0);
                x->prepare(fs);
            }
            const double rest = Engine::kSleepVolts * full_scale_per_volt(c.valve);   // Output 1
            Settings g;
            g.fs = fs;
            g.seconds = 0.2;
            std::vector<float> sl, sr;
            make_signal(g, sl, sr);
            double worst = 0.0;
            bool finite = true, ref_awake = true;
            // both engines over `seconds` of the signal or of silence; worst: the largest difference of this run
            auto run = [&](bool signal, double seconds, int nch) {
                const std::size_t n = std::size_t(seconds * fs);
                std::vector<float> L(n, 0.0f), R(n, 0.0f), aL, aR, rL, rR;
                for (std::size_t i = 0; signal && i < n; ++i) { L[i] = sl[i % sl.size()]; R[i] = sr[i % sr.size()]; }
                run_engine(*a, L, R, aL, aR, nch);
                for (std::size_t i = 0; i < n; ++i) { if (L[i] == 0.0f) L[i] = 1e-30f; if (R[i] == 0.0f) R[i] = 1e-30f; }
                run_engine(*ref, L, R, rL, rR, nch);
                worst = std::max(compare(aL, rL).max_abs, compare(aR, rR).max_abs);
                finite = finite && all_finite(aL, aR);
                ref_awake = ref_awake && !ref->asleep();
                float peak = 0.0f;
                for (std::size_t i = n - n / 8; i < n; ++i) peak = std::max({peak, std::fabs(aL[i]), std::fabs(aR[i])});
                return peak;                                        // the last eighth's peak
            };
            const std::string name = c.name;
            map_rt_clear();
            g_allocs = 0;
            run(true, 0.2, 2);
            const bool awake = !a->asleep();
            const double d_play = worst;
            const float tail = run(false, 4.0, 2);
            check(awake && d_play == 0.0 && a->asleep() && ref_awake && tail <= 1e-7f && worst <= 2.0 * rest,
                  "sleeps in silence: " + name, fmt("max diff to a running stage %.3g FS (limit %.3g)", worst, 2.0 * rest));
            run(true, 0.2, 2);
            check(!a->asleep() && worst <= lsb, "wakes on input: " + name, fmt("max diff %.3g FS (limit %.3g)", worst, lsb));

            // The solver's own count of the samples it solved (the meters, #105): it stops while asleep, and changes again
            // at a wake. The last window's snapshot; it counts from the stage's last reset or mode switch (a new voice),
            // so a wake is a changed count, not always a larger one.
            auto solved = [&] {
                Engine::Meters m;
                return a->read_meters(m) ? m.samples : ~std::uint64_t(0);
            };
            const double chunk = 64.0 / fs;
            // From confirmed sleep (with `from` channels; the solver count frozen over 0.2 s), one trigger alone, applied
            // to both engines, then silence with `to` channels: the stage runs in the very next 64-sample chunk, its
            // output stays that of a stage that never slept, the solver count changes, and it sleeps again.
            auto trigger = [&](const std::string& what, int from, int to, auto apply) {
                int nch = from;
                run(false, 4.0, nch);
                const bool slept = a->asleep();
                const std::uint64_t s0 = solved();
                run(false, 0.2, nch);
                const bool frozen = a->asleep() && solved() == s0;
                const double d_sleep = worst;
                for (Engine* x : {a.get(), ref.get()}) apply(*x);
                nch = to;
                run(false, chunk, nch);
                const bool woke = !a->asleep();
                double d_wake = worst;
                run(false, 0.05, nch);
                d_wake = std::max(d_wake, worst);
                const bool ran = solved() != s0;
                run(false, 4.0, nch);
                check(slept && frozen && woke && ran && a->asleep() && d_sleep <= 2.0 * rest && d_wake <= lsb &&
                          worst <= lsb,
                      what + " alone, from sleep, wakes it in the next chunk: " + name,
                      fmt("slept %.0f, solver frozen %.0f, woke %.0f", double(slept), double(frozen), double(woke)) +
                          fmt(", solver ran %.0f, asleep again %.0f; ", double(ran), double(a->asleep())) +
                          fmt("max diff asleep %.3g, waking %.3g, after %.3g FS", d_sleep, d_wake, worst));
            };
            if (c.valve == k12AX7) {
                trigger("a Bias change", 2, 2, [](Engine& x) { x.set_bias(1.5); });
                trigger("a Bias change back", 2, 2, [](Engine& x) { x.set_bias(1.0); });
            } else {
                trigger("a Bias change", 2, 2, [](Engine& x) { x.set_bias6(0.2); });
                trigger("a Mode change", 2, 2, [&](Engine& x) { x.set_mode6(c.mode == kP1 ? kT : kP1); });
                trigger("a Filter change", 2, 2, [](Engine& x) { x.set_filter6(kFilter7k); });
                trigger("a Maths change to Exact", 2, 2, [](Engine& x) { x.set_math6(kExact); });
                trigger("a Maths change to Fast", 2, 2, [](Engine& x) { x.set_math6(kFast); });
            }
            // the channel count alone: silence on both sides of the change
            trigger("stereo -> mono", 2, 1, [](Engine&) {});
            trigger("mono -> stereo", 1, 2, [](Engine&) {});
            trigger("a reset", 2, 2, [](Engine& x) { x.request_reset(); });

            // mono: sleeps too; the first stereo block after it starts the right 6AS6 stage from rest as before (#183)
            run(true, 0.2, 1);
            run(false, 4.0, 1);
            const bool mono_slept = a->asleep();
            run(true, 0.2, 2);
            check(mono_slept && !a->asleep() && worst <= lsb, "mono sleeps, then stereo input: " + name, fmt("max diff %.3g FS", worst));

            // gain moves do not wake it (the stage's input is still 0), a NaN does
            run(false, 4.0, 2);
            bool ok = a->asleep();
            std::uint64_t s0 = solved();
            for (Engine* x : {a.get(), ref.get()}) { x->set_drive(1.0); x->set_output(2.0); }
            run(false, 0.1, 2);
            ok = ok && a->asleep() && solved() == s0;               // wrapper gains only
            run(true, 0.2, 2);
            ok = ok && worst <= lsb;
            check(ok && finite, "Drive and Output moves while asleep keep it asleep: " + name, fmt("max diff %.3g FS", worst));
            run(false, 4.0, 2);
            ok = a->asleep();
            s0 = solved();
            float bad[4] = {NAN, 0.0f, 0.0f, 0.0f}, o0[4], o1[4];
            const float* bi[2] = {bad, bad};
            float* bo[2] = {o0, o1};
            process_armed(*a, bi, bo, 2, 4);
            ok = ok && !a->asleep() && std::isfinite(o0[0]) && std::isfinite(o1[3]);
            run(false, 0.05, 2);
            ok = ok && solved() > s0;
            check(ok && finite, "a NaN alone, from sleep, wakes it: " + name);

            // a quality switch from confirmed sleep: the stage runs through the switch, and the new stage sleeps as well
            const int q = c.quality == kHQ ? kStandard : kHQ;
            std::vector<float> z(std::size_t(0.5 * fs), 0.0f), oL, oR;
            run(false, 4.0, 2);
            const bool q_slept = a->asleep();
            bool fin = true, q_woke = false;
            a->set_quality(q);
            for (int k = 0; k < 4000 && a->active_quality() != q; ++k) {   // 64-sample chunks, paced for the worker
                run(false, chunk, 2);
                q_woke = q_woke || !a->asleep();
                if (k % 16 == 15) std::this_thread::sleep_for(std::chrono::milliseconds(1));
            }
            q_woke = q_woke || !a->asleep();
            const bool got = a->active_quality() == q;
            run_engine(*a, z, z, oL, oR, 2);
            fin = all_finite(oL, oR);
            check(q_slept && got && q_woke && fin && a->asleep(), "a quality switch alone, from sleep, wakes it and is adopted: " + name);
            check(g_allocs == 0 && map_rt_count() == 0, "no allocation, lock or syscall falling asleep, asleep or waking: " + name,
                  fmt("%.0f allocations, %.0f calls", double(g_allocs), double(map_rt_count())));
        }
        // the lowest rates: kSleepSeconds is no whole sample below 5 Hz, and the stage still runs whenever there is
        // input (PR #202 review: at 4 Hz a window of 0 samples slept through it). Null against the core, as in 1; the
        // 12AX7 path only, as the 6AS6 core is not built at 4 Hz.
        {
            const int valve = k12AX7;
            Engine e4;
            Settings s4;
            s4.valve = valve;
            s4.fs = 4.0;
            s4.seconds = 64.0;                                      // 256 samples
            null_case(e4, s4, std::string(valve_name(valve)) + " 4 Hz (sleep window under one sample)");
        }
        // ... and the stage does not sleep while an input sample is still in its FIR history, which spans about twice
        // the latency (PR #202 review round 2: at 24 Hz, with one-sample callbacks, the response to an impulse was cut
        // off, 1e-14 FS instead of 0.18 FS). An impulse, then silence, one sample per call, against the same engine fed
        // 1e-30 instead of 0 (never asleep); a small impulse too, whose early FIR taps lie inside the rest band.
        for (int valve : {k12AX7, k6AS6})
            for (double fs : {24.0, 100.0, 1000.0, 2000.0, 2600.0, 8000.0})
                for (float amp : {1.0f, 1e-6f, 1e-9f}) {
                    Engine x, r;
                    for (Engine* e : {&x, &r}) { e->set_valve(valve); e->set_drive(2.0); }
                    if (!x.prepare(fs) || !r.prepare(fs) || x.build_status() != 0) continue;   // no core at this rate
                    const std::size_t n = std::size_t(4 * Engine::reported_latency_for(fs) + 64 + std::lround(3.0 * fs));
                    double worst = 0.0, peak = 0.0;
                    bool slept = false;
                    for (std::size_t i = 0; i < n; ++i) {
                        const float in = i == 0 ? amp : 0.0f, in_r = i == 0 ? amp : 1e-30f;
                        float ol = 0.0f, or_ = 0.0f, rl = 0.0f, rr = 0.0f;
                        const float* xi[2] = {&in, &in};
                        const float* ri[2] = {&in_r, &in_r};
                        float* xo[2] = {&ol, &or_};
                        float* ro[2] = {&rl, &rr};
                        x.process(xi, xo, 2, 1);
                        r.process(ri, ro, 2, 1);
                        worst = std::max({worst, std::fabs(double(ol) - rl), std::fabs(double(or_) - rr)});
                        peak = std::max(peak, std::fabs(double(rl)));
                        slept = slept || x.asleep();
                    }
                    const double limit = 2.0 * Engine::kSleepVolts * full_scale_per_volt(valve) + 1e-6 * peak;
                    check(slept && worst <= limit,
                          std::string(valve_name(valve)) + fmt(" %.0f Hz, impulse %.0e FS, one-sample calls: the response is ", fs,
                                                                double(amp)) + "not cut off by sleep",
                          fmt("max diff %.3g FS (limit %.3g), peak %.3g FS", worst, limit, peak));
                }
    }

    std::printf("%s (%d failed)\n", g_fail ? "FAIL" : "PASS", g_fail);
    return g_fail ? 1 : 0;
}

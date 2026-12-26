/* switch_cpu.cpp -- callback CPU of the engine on the 6AS6 path around live Mode switches (#115, PR #161 review).
 * A measurement tool, not a pass / fail test: timings depend on the host and its load, so run_checks.sh does not run
 * it. Prints, per configuration, the thread CPU time and wall time of each process() call (median, p95, max) and how
 * many exceed the host period, before switching and during each switch (LIVE_OUT_S + LIVE_BRIDGE_S + LIVE_IN_S).
 *
 *   map_switch_cpu [--rt] [--exact] [--quality 1|2] [--block 64]
 *     --rt   run the calling thread under a Mach time-constraint policy for the period and pace process() calls to it
 *            (each call starts at its period boundary, as an audio I/O thread's callbacks do; macOS). Without pacing a
 *            time-constraint thread that runs back to back exceeds its constraint and is demoted, which measures the
 *            scheduler rather than the engine (the first version of this tool did that, PR #161 round 1).
 *
 * The signal and switches follow the review's measurement: 48 kHz, stereo (L 220 Hz 0.9 FS, R 330 Hz 0.63 FS), Drive
 * 1 and 8, 30 alternating P1 <-> T switches at 0.45 mA, each followed by 10 idle blocks; with and without a bias ramp
 * (0.45 <-> 0.3 mA) started with each switch.
 *
 * Counters (#194, macOS): the process's cycles, instructions and P-core cycles (proc_pid_rusage RUSAGE_INFO_V6, the
 * source cpp/bench uses; no root), read outside each timed call and summed over the timed calls: the mean cycles and
 * instructions per call, the clock (cycles / thread CPU time) and the P-core share of the cycles. The clock matters on
 * an idle M1: under --rt the performance controller can lower it until a call fills the policy's computation budget
 * (0.75 of the period), so the CPU times then measure the clock it chose, not the engine. */
#include "map_engine.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <memory>
#include <vector>
#if defined(__APPLE__)
#include <mach/mach.h>
#include <mach/mach_time.h>
#include <mach/thread_policy.h>
#include <libproc.h>
#include <pthread.h>
#include <sys/resource.h>
#include <unistd.h>
#endif

static double ms_cpu() { timespec t; clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t); return double(t.tv_sec) * 1e3 + double(t.tv_nsec) * 1e-6; }
static double ms_wall() { timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return double(t.tv_sec) * 1e3 + double(t.tv_nsec) * 1e-6; }

#if defined(__APPLE__)
static std::uint64_t abs_of_ms(double ms) {
    mach_timebase_info_data_t tb;
    mach_timebase_info(&tb);
    return std::uint64_t(ms * 1e6 * double(tb.denom) / double(tb.numer));
}
#endif
static void time_constraint(double period_ms) {
#if defined(__APPLE__)
    mach_timebase_info_data_t tb;
    mach_timebase_info(&tb);
    auto abs = [&](double ms) { return std::uint32_t(ms * 1e6 * double(tb.denom) / double(tb.numer)); };
    thread_time_constraint_policy_data_t p{abs(period_ms), abs(0.75 * period_ms), abs(period_ms), 1};
    thread_policy_set(pthread_mach_thread_np(pthread_self()), THREAD_TIME_CONSTRAINT_POLICY, thread_policy_t(&p),
                      THREAD_TIME_CONSTRAINT_POLICY_COUNT);
#else
    (void)period_ms;
#endif
}

// process-wide counters (see the header); all zero where unavailable
struct Cnt {
    double cycles = 0, instr = 0, pcycles = 0;
    Cnt& operator+=(const Cnt& o) { cycles += o.cycles; instr += o.instr; pcycles += o.pcycles; return *this; }
    Cnt operator-(const Cnt& o) const { Cnt d; d.cycles = cycles - o.cycles; d.instr = instr - o.instr; d.pcycles = pcycles - o.pcycles; return d; }
};
static Cnt counters() {
    Cnt c;
#if defined(__APPLE__)
    rusage_info_v6 u{};
    if (proc_pid_rusage(getpid(), RUSAGE_INFO_V6, reinterpret_cast<rusage_info_t*>(&u)) == 0) {
        c.cycles = double(u.ri_cycles);
        c.instr = double(u.ri_instructions);
        c.pcycles = double(u.ri_pcycles);
    }
#endif
    return c;
}

struct Stats { double median, p95, max; long over; std::size_t n; };
static Stats stats(std::vector<double> v, double period) {
    std::sort(v.begin(), v.end());
    const long over = long(std::count_if(v.begin(), v.end(), [&](double x) { return x > period; }));
    return {v[v.size() / 2], v[v.size() * 95 / 100], v.back(), over, v.size()};
}

int main(int argc, char** argv) {
    bool rt = false, exact = false;
    int quality = mapvs::kStandard, block = 64;
    for (int i = 1; i < argc; ++i) {
        if (!std::strcmp(argv[i], "--rt")) rt = true;
        else if (!std::strcmp(argv[i], "--exact")) exact = true;
        else if (!std::strcmp(argv[i], "--quality") && i + 1 < argc) quality = std::atoi(argv[++i]);
        else if (!std::strcmp(argv[i], "--block") && i + 1 < argc) block = std::max(1, std::atoi(argv[++i]));
    }
    const double fs = 48000.0, period = 1e3 * block / fs;
    if (rt) time_constraint(period);
    const int switch_blocks =
        int(std::ceil((dk6as6::LIVE_OUT_S + dk6as6::LIVE_BRIDGE_S + dk6as6::LIVE_IN_S) * fs / block));
    std::printf("map_switch_cpu: 48 kHz, block %d (period %.3f ms), quality %d, stereo %s, %s\n", block, period, quality,
                exact ? "Exact" : "Fast", rt ? "time-constraint thread" : "default thread");
    for (double drive : {1.0, 8.0})
        for (bool ramp : {false, true}) {
            auto e = std::make_unique<mapvs::Engine>();
            e->set_valve(mapvs::k6AS6);
            e->set_quality(quality);
            e->set_math6(exact ? mapvs::kExact : mapvs::kFast);
            e->set_drive(drive);
            e->set_mode6(mapvs::kP1);
            e->set_bias6(0.45);
            if (!e->prepare(fs) || e->active_valve() != mapvs::k6AS6 || e->active_quality() != quality) return 1;
            const std::size_t nb = std::size_t(block);
            std::vector<float> L(nb), R(nb), oL(nb), oR(nb);
            long n = 0;
            std::vector<double> bc, bw, sc, sw;
            Cnt kb, ks;                                 // counters summed over the timed calls: before, switching
            auto run = [&](std::vector<double>* c, std::vector<double>* w, Cnt* k = nullptr) {
                for (int i = 0; i < block; ++i, ++n) {
                    L[std::size_t(i)] = float(0.9 * std::sin(2 * M_PI * 220.0 * double(n) / fs));
                    R[std::size_t(i)] = float(0.63 * std::sin(2 * M_PI * 330.0 * double(n) / fs));
                }
                const float* in[2] = {L.data(), R.data()};
                float* out[2] = {oL.data(), oR.data()};
                const Cnt k0 = k ? counters() : Cnt{};
                const double c0 = ms_cpu(), w0 = ms_wall();
                e->process(in, out, 2, block);
                const double c1 = ms_cpu(), w1 = ms_wall();
                if (k) *k += counters() - k0;
                if (c) c->push_back(c1 - c0);
                if (w) w->push_back(w1 - w0);
            };
#if defined(__APPLE__)
            std::uint64_t next = mach_absolute_time();
            const std::uint64_t step = abs_of_ms(period);
            auto pace = [&] { if (rt) { next += step; mach_wait_until(next); } };
#else
            auto pace = [] {};
#endif
            auto run_paced = [&](std::vector<double>* c, std::vector<double>* w, Cnt* k = nullptr) { run(c, w, k); pace(); };
            for (int k = 0; k < 400; ++k) run_paced(nullptr, nullptr);
            for (int k = 0; k < 150; ++k) run_paced(&bc, &bw, &kb);
            for (int s = 0; s < 30; ++s) {
                e->set_mode6(s % 2 ? mapvs::kP1 : mapvs::kT);
                if (ramp) e->set_bias6(s % 2 ? 0.45 : 0.3);
                for (int k = 0; k < switch_blocks; ++k) run_paced(&sc, &sw, &ks);
                for (int k = 0; k < 10; ++k) run_paced(nullptr, nullptr);
            }
            const Stats a = stats(bc, period), b = stats(sc, period), aw = stats(bw, period), bw2 = stats(sw, period);
            std::printf("Drive %.0f, bias ramp %s: CPU ms median / p95 / max: before %.3f / %.3f / %.3f (%.0f %% of the "
                        "period; over %ld/%zu), switching %.3f / %.3f / %.3f (%.0f %%; over %ld/%zu); wall over: before "
                        "%ld/%zu, switching %ld/%zu\n",
                        drive, ramp ? "on" : "off", a.median, a.p95, a.max, 100.0 * a.median / period, a.over, a.n, b.median,
                        b.p95, b.max, 100.0 * b.median / period, b.over, b.n, aw.over, aw.n, bw2.over, bw2.n);
            if (kb.cycles > 0.0 && ks.cycles > 0.0) {
                double cb = 0.0, cs = 0.0;                  // thread CPU ms summed over the timed calls
                for (double v : bc) cb += v;
                for (double v : sc) cs += v;
                std::printf("  counters per call (mean): before %.3f Mcycles, %.3f Minstr, %.2f GHz, P-core %.3f; "
                            "switching %.3f Mcycles, %.3f Minstr, %.2f GHz, P-core %.3f\n",
                            kb.cycles / 1e6 / double(bc.size()), kb.instr / 1e6 / double(bc.size()), kb.cycles / (cb * 1e6),
                            kb.pcycles / kb.cycles, ks.cycles / 1e6 / double(sc.size()), ks.instr / 1e6 / double(sc.size()),
                            ks.cycles / (cs * 1e6), ks.pcycles / ks.cycles);
            }
            e->release();
        }
    return 0;
}

/* worker_bench.cpp -- the worker thread under load (PR #204 review): how long a Quality switch of every engine at once
 * takes to be built, and how long an unrelated engine's release() and prepare() take meanwhile. A measurement tool,
 * not a pass / fail test: timings depend on the machine and its load, so run_checks.sh does not run it. It uses only
 * the Engine's public interface, so the same file builds against an engine with one thread per engine.
 *
 * Each round: N engines on the 6AS6 path (Standard, P1 0.45 mA, 48 kHz) prepared one after the other from no cache,
 * and an unrelated engine U (12AX7 Eco) prepared; 50 ms to settle. Then every engine's Quality is set to HQ at once
 * (t0), and as soon as the first HQ slot is built, so while the others' builds run, another thread times U.release()
 * and then U.prepare(). Measured:
 *   first / all built   from t0 until the first / the last of the N engines has its HQ slot built and published
 *                       (switch_pending(): the audio thread adopts it at its next block; that part is not timed)
 *   release / prepare   U.release() and U.prepare(), each on its own
 * and prints the median [min, max] over the rounds.
 *
 *   map_worker_bench [--rounds 9] [--engines 50]
 */
#include "map_engine.h"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <thread>
#include <vector>

namespace {
using clk = std::chrono::steady_clock;

double ms_since(clk::time_point t0, clk::time_point t) { return std::chrono::duration<double, std::milli>(t - t0).count(); }

struct Stat {
    std::vector<double> v;
    void print(const char* name) {
        std::sort(v.begin(), v.end());
        std::printf("  %-12s %8.2f ms  [%.2f, %.2f]\n", name, v[v.size() / 2], v.front(), v.back());
    }
};
}  // namespace

int main(int argc, char** argv) {
    int rounds = 9, n = 50;
    for (int i = 1; i + 1 < argc; i += 2) {
        if (!std::strcmp(argv[i], "--rounds")) rounds = std::max(1, std::atoi(argv[i + 1]));
        else if (!std::strcmp(argv[i], "--engines")) n = std::max(1, std::atoi(argv[i + 1]));
    }
    Stat first, all, rel, prep;
    for (int r = 0; r < rounds; ++r) {
        std::vector<std::unique_ptr<mapvs::Engine>> es;
        for (int k = 0; k < n; ++k) {
            es.push_back(std::make_unique<mapvs::Engine>());
            es.back()->set_valve(mapvs::k6AS6);
            es.back()->set_quality(mapvs::kStandard);
            if (!es.back()->prepare(48000.0)) {
                std::fprintf(stderr, "prepare failed\n");
                return 1;
            }
        }
        mapvs::Engine u;
        u.set_valve(mapvs::k12AX7);
        u.set_quality(mapvs::kEco);
        if (!u.prepare(48000.0)) return 1;
        std::this_thread::sleep_for(std::chrono::milliseconds(50));

        std::atomic<bool> go{false};
        clk::time_point t0;
        double t_rel = 0, t_prep = 0;
        std::thread other([&] {
            while (!go.load(std::memory_order_acquire)) std::this_thread::sleep_for(std::chrono::microseconds(20));
            const auto a = clk::now();
            u.release();
            const auto b = clk::now();
            const bool ok = u.prepare(48000.0);
            const auto c = clk::now();
            t_rel = ms_since(a, b);
            t_prep = ok ? ms_since(b, c) : -1.0;
        });
        t0 = clk::now();
        for (auto& e : es) e->set_quality(mapvs::kHQ);
        std::vector<bool> built(es.size(), false);
        int left = int(es.size());
        double t_first = -1, t_all = -1;
        while (left > 0 && clk::now() - t0 < std::chrono::seconds(10)) {
            for (std::size_t k = 0; k < es.size(); ++k)
                if (!built[k] && es[k]->switch_pending()) {
                    built[k] = true;
                    --left;
                    if (t_first < 0) {
                        t_first = ms_since(t0, clk::now());
                        go.store(true, std::memory_order_release);
                    }
                }
            std::this_thread::sleep_for(std::chrono::microseconds(50));
        }
        t_all = ms_since(t0, clk::now());
        go.store(true, std::memory_order_release);
        other.join();
        if (left > 0) {
            std::fprintf(stderr, "%d engines not built within 10 s\n", left);
            return 1;
        }
        first.v.push_back(t_first);
        all.v.push_back(t_all);
        rel.v.push_back(t_rel);
        prep.v.push_back(t_prep);
    }
    std::printf("map_worker_bench: %d engines, 6AS6 Standard -> HQ at once, 48 kHz; median [min, max] of %d rounds\n", n,
                rounds);
    first.print("first built");
    all.print("all built");
    rel.print("release");
    prep.print("prepare");
    return 0;
}

/* lines_bench.cpp -- what the shared 6AS6 bias lines (map_lines.h) save when engines are prepared (PR #203). A
 * measurement tool, not a pass / fail test: timings depend on the machine and its load, so run_checks.sh does not run
 * it. Each round starts with no engine in the process, so with no cache (it goes with the last engine), and times
 * Engine::prepare() of the 6AS6 path, 48 kHz (what a host's activation costs; a worker's slot build is the same build
 * without starting the worker thread):
 *   cold          the first engine: solves the three modes' lines and the Rk (Standard, P1 0.45 mA)
 *   warm          a second engine, the same: lines and Rk from the cache
 *   new bias      the same rate at 0.30 mA: lines from the cache, the Rk solved
 *   new rate      HQ (another internal rate) at 0.45 mA: the lines' DC part copied from the Standard ones, the Rk reused
 *   N engines     N engines prepared one after the other (Standard, P1 0.45 mA), from no cache: their total
 * and prints the median [min, max] over the rounds.
 *
 *   map_lines_bench [--rounds 9] [--engines 50]
 */
#include "map_engine.h"

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <vector>

namespace {
using clk = std::chrono::steady_clock;

std::unique_ptr<mapvs::Engine> engine(int quality, double bias) {
    auto e = std::make_unique<mapvs::Engine>();
    e->set_valve(mapvs::k6AS6);
    e->set_quality(quality);
    e->set_mode6(mapvs::kP1);
    e->set_bias6(bias);
    return e;
}

// ms to prepare e at 48 kHz; negative if it did not run the 6AS6 path
double prepare_ms(mapvs::Engine& e) {
    const auto t0 = clk::now();
    const bool ok = e.prepare(48000.0);
    const double ms = std::chrono::duration<double, std::milli>(clk::now() - t0).count();
    return ok && e.active_valve() == mapvs::k6AS6 ? ms : -1.0;
}

void report(const char* name, std::vector<double> v) {
    std::sort(v.begin(), v.end());
    std::printf("%-12s %8.2f ms  [%.2f, %.2f]\n", name, v[v.size() / 2], v.front(), v.back());
}
}  // namespace

int main(int argc, char** argv) {
    int rounds = 9, engines = 50;
    for (int i = 1; i + 1 < argc; i += 2) {
        if (!std::strcmp(argv[i], "--rounds")) rounds = std::max(1, std::atoi(argv[i + 1]));
        else if (!std::strcmp(argv[i], "--engines")) engines = std::max(1, std::atoi(argv[i + 1]));
    }
    std::vector<double> cold, warm, bias, rate, many;
    for (int r = 0; r < rounds; ++r) {
        {
            std::vector<std::unique_ptr<mapvs::Engine>> es;   // all alive to the end of the round: the cache too
            es.push_back(engine(mapvs::kStandard, 0.45));
            cold.push_back(prepare_ms(*es.back()));
            es.push_back(engine(mapvs::kStandard, 0.45));
            warm.push_back(prepare_ms(*es.back()));
            es.push_back(engine(mapvs::kStandard, 0.30));
            bias.push_back(prepare_ms(*es.back()));
            es.push_back(engine(mapvs::kHQ, 0.45));
            rate.push_back(prepare_ms(*es.back()));
        }
        {
            std::vector<std::unique_ptr<mapvs::Engine>> es;
            double total = 0.0;
            for (int k = 0; k < engines && total >= 0.0; ++k) {
                es.push_back(engine(mapvs::kStandard, 0.45));
                const double ms = prepare_ms(*es.back());
                total = ms < 0.0 ? -1.0 : total + ms;
            }
            many.push_back(total);
        }
    }
    for (const auto* v : {&cold, &warm, &bias, &rate, &many})
        if (*std::min_element(v->begin(), v->end()) < 0.0) {
            std::printf("FAIL: an engine did not run the 6AS6 path\n");
            return 1;
        }
    std::printf("6AS6 Engine::prepare() at 48 kHz, %d rounds, each from no cache: median [min, max]\n", rounds);
    report("cold", cold);
    report("warm", warm);
    report("new bias", bias);
    report("new rate", rate);
    char name[32];
    std::snprintf(name, sizeof name, "%d engines", engines);
    report(name, many);
    return 0;
}

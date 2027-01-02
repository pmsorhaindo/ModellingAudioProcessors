/* bench_rates.cpp -- per-instance CPU of the two stereo stages Gyre runs, by host rate (#214: the resampler's first
 * stage for rates without their own design). A measurement tool, not a test: timings depend on the host and its load.
 *
 *   bench_rates [--seconds S] [--reps R]          one JSON line per configuration on stdout
 *
 * Per host rate (44,100 / 44,101 / 46,000 / 47,999 / 48,000 / 32,000 / 22,050 Hz) and tier: the 6AS6 StereoStage
 * (dk6as6_stereo.h; the fast law and vector lane maths, as Gyre; P1 0.45 mA, the default grid current, filter off, its
 * DEFAULT_FIR k140; the tier's factor at that rate, dk6as6::tier_quality) and the 12AX7 StereoStage (dk_core.h,
 * TriodeMath::fast, vector lanes; ECO / STANDARD / HQ; the shipped FIR). At a rate other than 44.1 / 48 kHz the 6AS6
 * also runs `before`: k140 with the exact-match rule's choice there (the 48 kHz first stage, 123 taps), the resampler
 * that rate ran before #214. The 12AX7 stage takes no design argument, so it has no `before` row; its first stage
 * changes the same way (127 -> 215 taps, `macs`).
 * Method (bench_common.h, as cpp/bench.cpp): bench_common's deterministic guitar phrase (generated for 48 kHz and fed
 * unchanged at every rate), 2 V peak left and 1.4 V right (different seeds), 64-sample blocks, one warm-up pass, then
 * R passes round-robin over every configuration; each pass resets the stage and runs S seconds of audio at the
 * configuration's rate. CPU per instance = the pass's thread CPU time / the audio's duration (one stereo instance, %
 * of one core); the median and p90 over the passes. */
#include "dk6as6_stereo.h"   // includes dk6as6_core.h and dk_core.h

#include <cstdlib>
#include <memory>

#include "bench_common.h"

namespace {

// the exact-match rule's choice at an unlisted rate (k140's 48 kHz first stage), as a design the new rule maps there
constexpr dkcore::FirRate BEFORE_ROWS[] = {{48000.0, 123}};
constexpr dkcore::FirDesign BEFORE_K140{123, dkcore::K140_BETA, 47, dkcore::K140_BETA, BEFORE_ROWS, 1};

struct Config {
    std::string path, tier, design;
    double fs;
    int os = 0, latency = 0, first_taps = 0, macs = 0;
    std::unique_ptr<dk6as6::StereoStage> s6;
    std::unique_ptr<dkcore::StereoStage> s12;
    std::vector<double> xl, xr, yl, yr, cpu;
};

}  // namespace

int main(int argc, char** argv) {
    (void)&counters_init; (void)&counters_read;                  // bench_common's counters: not used here
    double seconds = 2.0;
    int reps = 9;
    for (int i = 1; i < argc; ++i) {
        const std::string a = argv[i];
        if (a == "--seconds" && i + 1 < argc) seconds = std::atof(argv[++i]);
        else if (a == "--reps" && i + 1 < argc) reps = std::atoi(argv[++i]);
        else { std::fprintf(stderr, "usage: bench_rates [--seconds S] [--reps R]\n"); return 2; }
    }
    constexpr int BLOCK = 64;
    const char* tiers[] = {"eco", "standard", "hq"};
    std::vector<std::unique_ptr<Config>> cs;
    for (double fs : {44100.0, 44101.0, 46000.0, 47999.0, 48000.0, 32000.0, 22050.0}) {
        const bool listed = fs == 44100.0 || fs == 48000.0;
        for (int t = 0; t < 3; ++t) {
            for (int b = 0; b < (listed ? 1 : 2); ++b) {
                auto c = std::make_unique<Config>();
                c->path = "6as6"; c->tier = tiers[t]; c->design = b ? "before" : "this"; c->fs = fs;
                dk6as6::Settings s;
                s.math = dk6as6::LawMath::fast;
                s.fir = b ? BEFORE_K140 : dk6as6::DEFAULT_FIR;
                const dkcore::Quality q = dk6as6::tier_quality(dk6as6::Tier(t), fs);
                c->s6 = std::make_unique<dk6as6::StereoStage>();
                c->s6->set_lane_math(dkcore::LaneMath::vector);
                if (c->s6->prepare(fs, q, s) != dk6as6::Status::ok) { std::fprintf(stderr, "6as6 prepare\n"); return 3; }
                c->os = q.os; c->latency = c->s6->latency_samples();
                c->first_taps = dkcore::first_fir_taps(fs, s.fir);
                cs.push_back(std::move(c));
            }
            auto c = std::make_unique<Config>();
            c->path = "12ax7"; c->tier = tiers[t]; c->design = "this"; c->fs = fs;
            const dkcore::Quality q = t == 0 ? dkcore::ECO : t == 1 ? dkcore::STANDARD : dkcore::HQ;
            c->s12 = std::make_unique<dkcore::StereoStage>();
            c->s12->set_lane_math(dkcore::LaneMath::vector);
            if (c->s12->prepare(fs, q, 1.0, dkcore::TriodeMath::fast) != dkcore::BuildStatus::ok) {
                std::fprintf(stderr, "12ax7 prepare\n"); return 3;
            }
            c->os = q.os; c->latency = c->s12->latency_samples(); c->first_taps = dkcore::first_fir_taps(fs);
            cs.push_back(std::move(c));
        }
    }
    for (auto& c : cs) {
        const std::size_t n = std::size_t(seconds * c->fs) / BLOCK * BLOCK;
        c->xl = make_signal(n, 2.0, 1u); c->xr = make_signal(n, 1.4, 2u);
        c->yl.assign(n, 0.0); c->yr.assign(n, 0.0);
    }
    auto pass = [&](Config& c) {
        if (c.s6) c.s6->reset(); else c.s12->reset();
        const std::size_t n = c.xl.size();
        const double t0 = thread_cpu_ns();
        for (std::size_t o = 0; o < n; o += BLOCK) {
            if (c.s6) c.s6->process(c.xl.data() + o, c.xr.data() + o, c.yl.data() + o, c.yr.data() + o, BLOCK);
            else c.s12->process(c.xl.data() + o, c.xr.data() + o, c.yl.data() + o, c.yr.data() + o, BLOCK);
        }
        return (thread_cpu_ns() - t0) * 1e-9 / (double(n) / c.fs);
    };
    for (auto& c : cs) pass(*c);                                  // warm-up
    for (int r = 0; r < reps; ++r)
        for (auto& c : cs) c->cpu.push_back(pass(*c));
    for (auto& c : cs) {
        bool finite = true;
        for (std::size_t i = 0; i < c->yl.size(); ++i) finite = finite && std::isfinite(c->yl[i]) && std::isfinite(c->yr[i]);
        std::printf("{\"path\": \"%s\", \"tier\": \"%s\", \"design\": \"%s\", \"fs\": %.0f, \"os\": %d, \"first_taps\": %d, "
                    "\"latency_samples\": %d, \"latency_ms\": %.4f, ", c->path.c_str(), c->tier.c_str(), c->design.c_str(),
                    c->fs, c->os, c->first_taps, c->latency, 1e3 * c->latency / c->fs);
        jnum("cpu_pct_median", 100.0 * median(c->cpu), "%.3f"); std::printf(", ");
        jnum("cpu_pct_p90", 100.0 * pct(c->cpu, 90.0), "%.3f");
        std::printf(", \"finite\": %s, \"passes\": %d, \"seconds\": %g, \"block\": %d}\n", finite ? "true" : "false", reps,
                    seconds, BLOCK);
    }
    return 0;
}

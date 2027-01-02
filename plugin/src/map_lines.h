/* map_lines.h -- the 6AS6 bias lines shared by every engine in the process.
 *
 * A 6AS6 build needs the three modes' bias lines (dk6as6::build_lines) and a pack at the requested mode and bias
 * (build_pack). Most of both is DC solves that no instance needs to repeat: the lines depend only on the internal
 * rate, their DC part (the ends' Rk, the table) not even on that, and the Rk of a (mode, bias) not either. LineCache
 * keeps them. What it hands out is what a fresh build gives, bit for bit (engine_test 11).
 *
 * Threads: non-RT only (Engine::prepare() and the worker). One mutex, held while building, so engines that ask for
 * the same rate at once build it once and share it. The audio thread reads lines through its slot's pointer; it never
 * touches the cache or a reference count.
 * Lifetime: every Engine holds the cache, so it goes with the last one; the registry shared() keeps (a weak pointer)
 * goes with the plugin image, so a host that unloads and loads the plugin again is left with nothing of it (engine_test
 * 12). A slot holds its lines, so evicting them here does not free lines in use.
 * Size: bounded, whatever rates and biases a host asks for: kRates lines (29 kB each) and kRks solved Rk (24 B each).
 */
#ifndef MAP_LINES_H
#define MAP_LINES_H

#include "dk6as6_core.h"
#include "map_params.h"

#include <algorithm>
#include <memory>
#include <mutex>

namespace mapvs {

class LineCache {
public:
    // The three tiers at 44.1 to 192 kHz run at 6 internal rates (352.8 / 384 / 705.6 / 768 / 1411.2 / 1536 kHz, #113)
    static constexpr int kRates = 8;
    static constexpr int kRks = 64;         // a 6AS6 bias is continuous: the last 64 (mode, bias) built

    static std::shared_ptr<LineCache> shared();    // the process's one (this image's: an AU and a VST 3 have their own)

    // The lines at internal rate fs over the plugin's ranges (T to kTBiasCapMa; P2 experimental only). set: the
    // engine's settings, of which only mode, bias, filter and experimental may differ between calls (build_lines()
    // replaces or ignores those). May throw std::bad_alloc, with the cache unchanged.
    dk6as6::Status lines(std::shared_ptr<const dk6as6::Lines>& out, double fs, const dk6as6::Settings& set) {
        static constexpr dk6as6::LineRange ranges[kNumModes6] = {{kBias6Range.min, kBias6Range.max, false},
                                                                 {kBias6Range.min, kTBiasCapMa, false},
                                                                 {kBias6Range.min, kBias6Range.max, true}};
        std::lock_guard<std::mutex> lk(mu_);
        int k = 0;
        while (k < n_lines_ && lines_[k]->line[0].base.fs != fs) ++k;
        if (k == n_lines_) {
            auto l = std::make_shared<dk6as6::Lines>();
            const dk6as6::Status st = dk6as6::build_lines(*l, fs, set, ranges, n_lines_ ? lines_[0].get() : nullptr);
            ++(n_lines_ ? counts_.lines_copied : counts_.lines_solved);
            if (st != dk6as6::Status::ok) return st;
            if (n_lines_ < kRates) ++n_lines_;
            k = n_lines_ - 1;                       // full: in place of the least recently used
            lines_[k] = std::move(l);
        }
        std::rotate(lines_, lines_ + k, lines_ + k + 1);    // most recently used first
        out = lines_[0];
        return dk6as6::Status::ok;
    }

    // dk6as6::build_pack(out, fs, set), with the Rk remembered (set: as for lines(), and mode and bias are the key)
    dk6as6::Status pack(dk6as6::Pack& out, double fs, const dk6as6::Settings& set) {
        std::lock_guard<std::mutex> lk(mu_);
        for (const Rk& r : rks_)
            if (r.rk > 0.0 && r.mode == set.mode && r.bias_ma == set.bias_ma)
                return dk6as6::build_pack_at_rk(out, fs, set, r.rk);
        const dk6as6::Status st = dk6as6::build_pack(out, fs, set);
        ++counts_.rk_solved;
        if (st == dk6as6::Status::ok) {
            rks_[next_rk_] = {set.mode, set.bias_ma, out.rk};
            next_rk_ = (next_rk_ + 1) % kRks;       // full: in place of the oldest
        }
        return st;
    }

    // What the cache has built so far (engine_test 11: that it reuses what it should): lines solved in full, lines
    // whose DC part was copied from another rate's, and Rk solved (build_pack; a remembered Rk is not counted)
    struct Counts { long lines_solved = 0, lines_copied = 0, rk_solved = 0; };
    Counts counts() {
        std::lock_guard<std::mutex> lk(mu_);
        return counts_;
    }

private:
    struct Rk { dk6as6::Mode mode = dk6as6::Mode::P1; double bias_ma = 0.0, rk = 0.0; };    // rk 0: unused
    std::mutex mu_;
    std::shared_ptr<const dk6as6::Lines> lines_[kRates];
    int n_lines_ = 0, next_rk_ = 0;
    Rk rks_[kRks];
    Counts counts_;
};

}  // namespace mapvs
#endif

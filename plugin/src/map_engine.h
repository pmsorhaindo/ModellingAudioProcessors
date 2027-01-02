/* map_engine.h -- the realtime engine shared by the AU and VST 3 wrappers (#22, #114).
 *
 * Two valve paths (#114): the 6AS6 DK stage (dk6as6::LiveStereoStage; Gyre's v1 stage, #104) and the 12AX7 DK
 * stage (dkcore::StereoStage, #75 option A). The Valve parameter picks one. The wrappers only translate host calls;
 * everything with realtime rules lives here. Design: plugin/README.md, "Valve paths".
 *
 * Threads
 *   prepare(), release()          non-RT, never concurrently with process() (VST 3 setActive, AU Initialize/Cleanup).
 *   set_*(), request_reset()      any thread, including the audio thread (relaxed atomics; values are sanitized).
 *   latency_samples() etc.        any thread.
 *   process()                     the audio thread. No allocation, no locks, no syscalls. Holds ScopedFlushDenormals.
 *   worker thread (one for all    started by the first prepare(), joined by the last release(). It runs what may not run
 *   the process's engines)        on the audio thread: a stage's prepare() (matrix build, DC solve; the 6AS6 Rk solve).
 *                                 It polls every prepared engine in turn, builds included, then waits 5 ms: the audio
 *                                 thread cannot wake it (no syscalls), and one timer costs the same for 50 idle
 *                                 instances as for one. One per plugin image (an
 *                                 AU and a VST 3 have their own); once the last engine is released, nothing of it is
 *                                 left but its static storage. prepare() and release() wait for the poll of their own
 *                                 engine, if one runs, not for other engines' builds.
 *
 * Slots. prepare() of a stage must not run while that stage is processed, so the engine owns two slots. Each slot
 * holds both kinds of stage (a StereoStage and a dk6as6::LiveStereoStage), allocated once in the constructor, a pointer
 * to the three modes' bias lines the LiveStereoStage runs on (read-only, shared by every engine in the process:
 * map_lines.h), and the configuration it was last built for (valve and quality, on the
 * 6AS6 path also the mode and bias it was prepared at). The worker builds the idle slot whenever the requested valve
 * or quality differs from the running one, and publishes its index with a release store. The audio thread fades the
 * output out (5 ms), switches slots at a block boundary, acknowledges, and fades back in (5 ms). The worker only
 * touches a slot after the audio thread has acknowledged that it left it. Nothing on that path allocates, locks or
 * waits on the audio thread.
 *
 * Applied live by the audio thread, once per chunk, without the worker: Drive, Output, Bypass (both paths), the
 * 12AX7 Bias (StereoStage::set_bias, the core's 20 ms ramp, #73), and on the 6AS6 path (#115, dk6as6::LiveStereoStage) the
 * Bias (a 20 ms ramp along the mode's bias line, one exact pack per internal sample, no matrix build), the Mode (a
 * 27.5 ms one-voice switch: 2.5 ms fade-out into a linear stand-in, 5 ms with the voice re-installed at the new mode
 * behind it, 20 ms fade-in), the Filter (the core's 15 ms crossfade, #103) and Maths (same histories, next solve).
 * Method and measurements in prototypes/fullstage/cpp/RESULTS-smoothing-6as6.md.
 *
 * Drive and Output: linear ramps over 20 ms in the wrapper, applied per sample at the host rate. Drive is applied to
 * the input before the stage, so before its upsampler (the drive-aliasing check in tests/smoothing_test.cpp). The
 * cores' own drive and output stay 1.0, so the host-to-volts mapping (map_params.h) is folded into the ramp targets,
 * in one place: the input map is the same for both paths, the output map is the running path's (#181), and a valve
 * switch lands the Output gain on the new path's map at its silent point (adopt()).
 *
 * Latency: one constant per sample rate (reported_latency_for(): the largest of every valve and quality there), so no
 * switch changes what the host compensates and nothing has to tell the host anything. Each slot's output is delayed by
 * an exact integer pad (reported - the stage's own latency) in a wet delay line, cleared when a slot is adopted.
 *
 * Bypass (parameter or host bypass): a 10 ms crossfade to the dry input delayed by the reported latency, so the
 * bypassed signal lines up with the wet one. The stage keeps running while bypassed.
 *
 * Sleep on silence: a stage whose input is exactly zero settles to a constant output and then computes that constant at
 * full cost (several Newton solves per host sample). Once the driven input has been exactly 0 and each channel's stage
 * output has stayed within a band of kSleepVolts for kSleepSeconds, with no reset, switch or stage parameter change in
 * that time, process_chunk() stops running the stage and holds its last output. The state is kept, not reset. The first
 * chunk with a non-zero (or non-finite) input, a changed stage target, a slot switch, a reset or another channel count
 * runs the stage again, from that chunk's first sample. Drive, Output, the pad, the bypass crossfade and both delay
 * rings always run. Not bit-exact against a stage that never sleeps; the measured difference is in plugin/README.md,
 * "Sleep on silence" (engine_test 15).
 *
 * Meters (#105). The audio thread accumulates, per window of about 1/30 s of host samples (closed at the first chunk
 * boundary after it), the input and output peak
 * and the output mean square, and at the end of each window publishes one Meters snapshot (with the running stage's
 * solver counters and the active configuration) through a single-writer seqlock: plain relaxed atomic stores between
 * two sequence stores, no allocation, lock or syscall. Any thread reads it with read_meters() (lock-free; it retries a
 * few times while a write is in progress and gives up rather than wait). Window numbers rise for the engine's whole life
 * (never reset by prepare()), and release() publishes a last "stopped" snapshot (running = 0, levels 0), so a reader
 * never shows an old activation's levels as live. The AU's view reads it through a custom
 * property, the VST 3 processor turns each new window into read-only output parameters for its controller.
 */
#ifndef MAP_ENGINE_H
#define MAP_ENGINE_H

#include "dk6as6_stereo.h"
#include "map_lines.h"
#include "map_meters.h"
#include "map_params.h"

#include <atomic>
#include <cstdint>
#include <memory>

namespace mapvs {

class Engine {
public:
    static constexpr int kChunk = 256;          // internal block: the scratch buffers live in the object
    static constexpr int kRing = 512;           // dry / wet delay rings, >= kChunk + the reported latency (130 at 44.1 kHz)
    static constexpr int kMaxChannels = 2;
    // Sleep on silence (top of this file). Stage volts: at Output 1, 1e-8 V is 1.0e-9 FS (-180 dBFS) on the 6AS6 path
    // and 1.6e-10 FS (-196 dBFS) on the 12AX7 path (full_scale_per_volt()). A band, not a distance from 0: a settled
    // stage may keep a constant offset (up to 3.5e-6 V on the 12AX7 path after a Bias move) and dithers around it in
    // its last bits (1e-10 V). The time covers what a stage may still have in progress after its last target: two
    // queued 6AS6 mode switches (55 ms), a 20 ms bias ramp, the FIR history (< 3 ms at 44.1 kHz), and an output that
    // turns around slowly. At any rate the window also covers an input sample's stay in the FIR cascade (prepare()).
    static constexpr double kSleepVolts = 1e-8, kSleepSeconds = 0.1;

    // What a slot is built for. On the 12AX7 path mode6 and bias6 are not used (0); on the 6AS6 path bias6 is
    // bias6_effective(). Only valve and quality need a build (same_build()); the 6AS6
    // mode and bias are where a build starts, and move live afterwards (#115).
    struct Config {
        int valve = kValveDefault, quality = kQualityDefault, mode6 = kMode6Default;
        double bias6 = kBias6Range.def;
        bool operator==(const Config& o) const {
            return valve == o.valve && quality == o.quality && mode6 == o.mode6 && bias6 == o.bias6;
        }
        bool operator!=(const Config& o) const { return !(*this == o); }
        bool same_build(const Config& o) const { return valve == o.valve && quality == o.quality; }
    };

    Engine();
    ~Engine();
    Engine(const Engine&) = delete;
    Engine& operator=(const Engine&) = delete;

    // ---- non-RT, never concurrently with process() ----------------------------------------------------------
    // Prepare at the host's sample rate with the current parameter targets (no ramps: the gains start at target).
    // If the requested setting does not build, the path's default setting is tried, and if the 6AS6 path does not
    // build at this rate at all, the 12AX7 path's (active_valve() tells). Returns false if nothing builds (process()
    // then outputs silence), or if the worker thread cannot be started.
    bool prepare(double sample_rate);
    void release();                                     // leaves the worker; process() outputs silence afterwards

    // ---- any thread -------------------------------------------------------------------------------------------
    // Plain values. NaN is ignored (the last value stays); anything else is clamped to the parameter's range.
    void set_drive(double g) { store(drive_t_, kDriveRange, g); }
    void set_bias(double b) { store(bias_t_, kBiasRange, b); }                // 12AX7 path, x Rk
    void set_output(double g) { store(output_t_, kOutputRange, g); }
    void set_quality(int q) { quality_t_.store(clamp_quality(q), std::memory_order_relaxed); }
    void set_valve(int v) { valve_t_.store(clamp_index(v, kNumValves), std::memory_order_relaxed); }
    void set_bias6(double ma) { store(bias6_t_, kBias6Range, ma); }           // 6AS6 path, mA (T capped at build)
    void set_mode6(int m) { mode6_t_.store(clamp_index(m, kNumModes6), std::memory_order_relaxed); }
    void set_filter6(int f) { filter6_t_.store(clamp_index(f, kNumFilters6), std::memory_order_relaxed); }
    void set_math6(int m) { math6_t_.store(clamp_index(m, kNumMaths6), std::memory_order_relaxed); }
    void set_bypass(bool b) { bypass_t_.store(b, std::memory_order_relaxed); }
    void set_host_bypass(bool b) { host_bypass_t_.store(b, std::memory_order_relaxed); }
    void request_reset() { reset_req_.store(true, std::memory_order_relaxed); }

    int quality_target() const { return quality_t_.load(std::memory_order_relaxed); }
    int valve_target() const { return valve_t_.load(std::memory_order_relaxed); }
    Config target_config() const;                       // what the worker builds for the current targets
    // the latency the output has, whatever runs: reported_latency_for(the prepared rate; 48 kHz before prepare())
    int latency_samples() const { return reported_latency_.load(std::memory_order_relaxed); }
    // the running slot: its stage's own latency (before the pad), valve, quality, 6AS6 mode
    // and bias the stage runs (mA; during a mode switch the old mode until its fade ends, the bias as it ramps), and
    // whether that is outside the supported envelope (only P2 can be: experimental). 6AS6: updated once per chunk.
    int active_latency_samples() const { return active_latency_.load(std::memory_order_relaxed); }
    int active_valve() const { return active_valve_.load(std::memory_order_relaxed); }
    int active_quality() const { return active_quality_.load(std::memory_order_relaxed); }
    int active_mode6() const { return active_mode6_.load(std::memory_order_relaxed); }
    double active_bias6() const { return active_bias6_.load(std::memory_order_relaxed); }
    bool active_experimental() const { return active_experimental_.load(std::memory_order_relaxed); }
    double sample_rate() const { return fs_; }
    bool prepared() const { return prepared_.load(std::memory_order_relaxed); }
    std::uint64_t nonconverged_total() const;
    // status of the last stage build (0 = ok; else the core's dkcore::BuildStatus or dk6as6::Status as int, for the
    // valve of build_status_valve()), and the 12AX7 bias target the audio thread last passed to the running stage
    int build_status() const { return build_status_.load(std::memory_order_relaxed); }
    int build_status_valve() const { return build_status_valve_.load(std::memory_order_relaxed); }
    int bias_status() const { return build_status(); }  // the pre-#114 name
    double applied_bias() const { return applied_bias_.load(std::memory_order_relaxed); }
    // stage builds since construction (prepare() and the worker, successful or not): a 6AS6 mode or bias change must
    // not add one (#115; engine_test 4c)
    std::uint64_t build_count() const { return builds_.load(std::memory_order_relaxed); }
    // a slot the worker has built and published, which the audio thread has not adopted yet (engine_test 4d)
    bool switch_pending() const { return pending_.load(std::memory_order_acquire) >= 0; }
    // the stage is not being run, its last output is held: silent input, settled output (updated once per chunk)
    bool asleep() const { return asleep_.load(std::memory_order_relaxed); }
    static int latency_for(int valve, int quality, double sample_rate);      // a stage's own latency
    static int latency_for(int quality, double sample_rate) { return latency_for(k12AX7, quality, sample_rate); }
    static int reported_latency_for(double sample_rate);                     // max of latency_for over valves, qualities
    static dkcore::Quality core_quality(int quality);               // 12AX7
    // 6AS6 (#113): the tier's factor at this host rate (dk6as6::tier_quality: 8x / 16x / 32x at 44.1 / 48 kHz)
    static dkcore::Quality core_quality_6as6(int quality, double sample_rate);
    // the 6AS6 settings the engine builds for a config and filter position (also what the tests' reference uses)
    static dk6as6::Settings settings_6as6(const Config& c, int filter6);

    // ---- meters (#105) -----------------------------------------------------------------------------------------
    using Meters = mapvs::Meters;                    // map_meters.h
    // any thread; lock-free. False if no window was published yet, or a write kept overlapping the read.
    bool read_meters(Meters& out) const noexcept;

    // ---- audio thread -----------------------------------------------------------------------------------------
    // in[c], out[c] for c < nch (1 or 2; more are ignored). in and out may alias channel by channel. Any n.
    void process(const float* const* in, float* const* out, int nch, int n) noexcept;

private:
    struct Ramp {                                       // linear ramp that lands exactly on its target
        double cur = 0.0, target = 0.0, step = 0.0;
        int left = 0;
        void snap(double v) { cur = target = v; step = 0.0; left = 0; }
        void set(double t, int len) {
            if (t == target) return;
            target = t;
            if (len <= 0) { snap(t); return; }
            left = len;
            step = (t - cur) / double(len);
        }
        double next() {
            if (left > 0) {
                if (--left == 0) cur = target;
                else cur += step;
            }
            return cur;
        }
        bool moving() const { return left > 0; }
    };
    enum class Switch : std::uint8_t { idle, fade_out, fade_in };

    // Both stage kinds, preallocated; cfg / latency / experimental are written by the worker (or prepare()) before
    // the slot is published, and read by the audio thread after it adopts it.
    struct Slot {
        dkcore::StereoStage tri;                        // 12AX7, both channels
        std::shared_ptr<const dk6as6::Lines> lines6;    // 6AS6: the three modes' bias lines pen runs on (map_lines.h)
        dk6as6::LiveStereoStage pen;                    // 6AS6, one voice, two lanes
        Config cfg;
        int latency = 0;
        bool experimental = false;
    };

    static void store(std::atomic<double>& a, const Range& r, double v) {
        if (!std::isnan(v)) a.store(clamp_range(r, v), std::memory_order_relaxed);
    }
    // The targets the running stage moves to live (12AX7 Bias; 6AS6 Mode, Bias, Filter, Maths), as requested. The audio
    // thread reads them once per chunk (load_targets()) and uses that one copy both to deliver them to the stage and to
    // decide whether the stage may sleep, so a store racing with the chunk is either in both or in neither (PR #202
    // review).
    struct StageTargets {
        double bias12 = 0.0, bias6 = 0.0;
        int mode6 = 0, filter6 = 0, math6 = 0;
        bool operator==(const StageTargets& o) const {
            return bias12 == o.bias12 && bias6 == o.bias6 && mode6 == o.mode6 && filter6 == o.filter6 &&
                   math6 == o.math6;
        }
    };
    StageTargets load_targets() const noexcept;

    // non-RT: build slot s for c (the 12AX7 path at bias12); 0 on success, else the core's status
    int build(Slot& s, const Config& c, double bias12);
    void process_chunk(const float* const* in, float* const* out, int nch, int off, int n) noexcept;
    void begin_chunk() noexcept;
    void track_rest(int n) noexcept;
    void adopt(int slot) noexcept;
    void publish_6as6(const Slot& s) noexcept;
    void send_6as6_targets(Slot& s, const StageTargets& t) noexcept;   // the live 6AS6 targets, once for both lanes
    void reset_audio_state(const StageTargets& t) noexcept;
    void publish_meters(int nch) noexcept;
    void write_meters(const Meters& m) noexcept;
    struct Worker;                                      // the process's worker thread (map_engine.cpp)
    bool start_worker();                                // the worker polls this engine from now on; false: no thread
    void stop_worker();                                 // no build of this engine runs, or will, once it returns
    void worker_poll();

    std::shared_ptr<LineCache> line_cache_ = LineCache::shared();   // non-RT threads only
    std::unique_ptr<Slot> slot_[2];

    // targets (any thread)
    std::atomic<double> drive_t_{kDriveRange.def}, bias_t_{kBiasRange.def}, output_t_{kOutputRange.def},
        bias6_t_{kBias6Range.def};
    std::atomic<int> quality_t_{kQualityDefault}, valve_t_{kValveDefault}, mode6_t_{kMode6Default},
        filter6_t_{kFilter6Default}, math6_t_{kMath6Default};
    std::atomic<bool> bypass_t_{false}, host_bypass_t_{false}, reset_req_{false};

    // worker <-> audio thread handshake
    std::atomic<int> pending_{-1};                      // worker -> audio: slot prepared, switch to it
    std::atomic<int> audio_slot_{0};                    // audio -> worker: the slot the audio thread is using
    std::atomic<int> active_latency_{0}, active_valve_{kValveDefault}, active_quality_{kQualityDefault},
        active_mode6_{kMode6Default};
    std::atomic<double> active_bias6_{kBias6Range.def};
    std::atomic<bool> active_experimental_{false};
    std::atomic<int> reported_latency_{0};
    std::atomic<int> build_status_{0}, build_status_valve_{kValveDefault};
    std::atomic<double> applied_bias_{kBiasRange.def};
    std::atomic<std::uint64_t> builds_{0};
    std::atomic<bool> prepared_{false}, asleep_{false};

    // audio-thread state
    int active_ = 0;
    Switch sw_ = Switch::idle;
    // the last block was stereo (either path), or the stages were just reset: the running 6AS6 right stage is up to
    // date. False after a mono block; the next stereo block on the 6AS6 path resets the right stage first (#183)
    bool right6_current_ = true;
    // sleep on silence: the stage targets last seen, the channel count last run, and for how many samples the input was
    // zero and the stage's output in the band rest_lo_ .. rest_hi_ with nothing changed (saturates at sleep_len_, from
    // where on the stage is skipped)
    StageTargets seen_;
    int last_nch_ = 0, quiet_ = 0, sleep_len_ = 0;
    double rest_lo_[kMaxChannels] = {}, rest_hi_[kMaxChannels] = {}, held_[kMaxChannels] = {};   // stage volts
    Ramp drive_, output_, bypass_, sw_env_;
    int ramp_len_ = 0, bypass_len_ = 0, switch_len_ = 0;
    int dry_delay_ = 0, pad_ = 0;                       // dry delay = the reported latency; pad = reported - stage's
    std::uint32_t ring_pos_ = 0, wet_pos_ = 0;
    double ring_[kMaxChannels][kRing] = {};
    double wet_[kMaxChannels][kRing] = {};
    double bufL_[kChunk] = {}, bufR_[kChunk] = {};

    // meters (#105): audio-thread accumulators, and the seqlock the audio thread alone writes
    static constexpr int kMeterWords = int(sizeof(Meters) / sizeof(std::uint64_t));
    static_assert(sizeof(Meters) % sizeof(std::uint64_t) == 0, "Meters is copied as 64-bit words");
    double m_peak_[2] = {}, m_in_peak_[2] = {}, m_sumsq_[2] = {}, m_in_sumsq_[2] = {};
    int m_count_ = 0, m_window_ = 0;
    std::uint64_t m_published_ = 0;
    std::atomic<std::uint32_t> meter_seq_{0};
    std::atomic<std::uint64_t> meter_words_[kMeterWords] = {};

    // worker-side state (worker thread, or prepare() with the worker stopped)
    double fs_ = 0.0;
    int designated_ = 0;
    Config des_cfg_;                                    // the config last requested of a build (also if it failed)
};

}  // namespace mapvs
#endif

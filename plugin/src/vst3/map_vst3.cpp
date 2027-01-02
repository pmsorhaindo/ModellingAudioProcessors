/* map_vst3.cpp -- VST 3 processor, controller and factory for the DK stages (#22; two valve paths, #114).
 *
 * Thin glue over mapvs::Engine (../map_engine.h): parameters in, audio through, latency out. The editor is our own
 * IPlugView around the shared web editor (../ui/map_webui.h, #105). Built directly against the Steinberg VST 3 SDK
 * (MIT, 3.8.x); no VSTGUI.
 *
 * Factory presets (#144, map_presets.h): the controller is an EditControllerEx1 with one program list on the root unit
 * (IUnitInfo) and its program-change parameter (kProgramParamId). Selecting a program, in the host or in the editor,
 * applies it on both sides, as the VST 3 program-change model has it: the processor sets the preset's values in
 * process() through the same apply() as any parameter change (atomics; one block, so all at once), and the controller
 * sets its own copies and asks the host to re-read them (kParamValuesChanged). The saved state carries the values
 * and, as a label, the program last selected (extension v3), which a restore puts back without applying it; the
 * program parameter is not automatable (map_presets.h).
 */
#include "../map_engine.h"
#include "../map_identity.h"
#include "../map_meters.h"
#include "../map_params.h"
#include "../map_presets.h"
#include "../ui/map_webui.h"

#include "base/source/fstreamer.h"
#include "pluginterfaces/base/ibstream.h"
#include "pluginterfaces/vst/ivstparameterchanges.h"
#include "pluginterfaces/vst/vsttypes.h"
#include "public.sdk/source/common/pluginview.h"
#include "public.sdk/source/main/pluginfactory.h"
#include "public.sdk/source/vst/vstaudioeffect.h"
#include "public.sdk/source/vst/vsteditcontroller.h"
#include "public.sdk/source/vst/vstparameters.h"

#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstring>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

using namespace Steinberg;
using namespace Steinberg::Vst;

namespace mapvs {

static const FUID kProcessorUID(MAP_VST3_PROCESSOR_UID);
static const FUID kControllerUID(MAP_VST3_CONTROLLER_UID);

// state (map_params.h, "saved state"): the pre-#114 head (version 1, 5 values), then the #114 extension if present,
// whose v3 ends with the program last selected (#144; Init when absent). Refused (false, norm and program untouched)
// for another head version, a short stream or a NaN / inf value.
static bool read_state(IBStream* s, double (&norm)[kNumParams], int& program) {
    IBStreamer st(s, kLittleEndian);
    int32 version = 0;
    if (!st.readInt32(version) || version != kStateVersion) return false;
    double base[kNumParamsV1], ext[kNumParamsExt];
    for (double& v : base)
        if (!st.readDouble(v)) return false;
    int32 magic = 0, ext_version = 0;
    if (!st.readInt32(magic) || magic != kStateExtMagic) {                                // pre-#114
        if (!decode_state(base, nullptr, norm)) return false;
        program = kPresetDefault;
        return true;
    }
    if (!st.readInt32(ext_version) || ext_version < 1) return false;
    // Extension v1 ended at Filter. A truncated v2 must still fail before applying any value.
    const int count = ext_version == 1 ? int(kMath6) - kNumParamsV1 : kNumParamsExt;
    ext[kMath6 - kNumParamsV1] = default_norm(kMath6);
    for (int i = 0; i < count; ++i)
        if (!st.readDouble(ext[i])) return false;
    int prog = kPresetDefault;
    double pv = 0.0;
    if (ext_version >= 3 && (!st.readDouble(pv) || !decode_program(pv, prog))) return false;
    double tmp[kNumParams];
    if (!decode_state(base, ext, tmp)) return false;
    std::copy(tmp, tmp + kNumParams, norm);
    program = prog;
    return true;
}

static void write_state(IBStream* s, const double (&norm)[kNumParams], int program) {
    IBStreamer st(s, kLittleEndian);
    st.writeInt32(kStateVersion);
    for (int i = 0; i < kNumParamsV1; ++i) st.writeDouble(norm[i]);
    st.writeInt32(kStateExtMagic);
    st.writeInt32(kStateExtVersion);
    for (int i = kNumParamsV1; i < int(kNumParams); ++i) st.writeDouble(norm[i]);
    st.writeDouble(double(program));                    // v3 (#144)
}

/* A list parameter whose index is the processor's (index_from_norm: rounded to the nearest entry), so the host's
 * display and the DSP agree for any normalized value, also one between entries. StringListParameter's own toPlain
 * would floor n * count instead (at n = 0.3 of three entries: entry 0, where the processor runs entry 1). Quality
 * keeps the rounding the processor has always used, so a pre-#114 session sounds as it did. */
class ListParameter : public StringListParameter {
public:
    ListParameter(const char16* title, Steinberg::Vst::ParamID id, int count,
                  int32 flags = ParameterInfo::kCanAutomate | ParameterInfo::kIsList, UnitID unit = kRootUnitId)
        : StringListParameter(title, id, nullptr, flags, unit), count_(count) {}
    ParamValue toPlain(ParamValue n) const override { return ParamValue(index_from_norm(n, count_)); }

private:
    int count_;
};

static void to_string128(const char* ascii, String128& s) {
    s[0] = 0;
    int i = 0;
    for (; ascii[i] && i < 127; ++i) s[i] = char16(ascii[i]);   // ASCII names
    s[i] = 0;
}

static void add_list(ParameterContainer& params, const char16* title, Steinberg::Vst::ParamID id,
                     const char* const* names, int count, int def) {
    auto* p = new ListParameter(title, id, count);
    for (int k = 0; k < count; ++k) {
        String128 s{};
        to_string128(names[k], s);
        p->appendString(s);
    }
    p->getInfo().defaultNormalizedValue = index_to_norm(def, count);
    p->setNormalized(index_to_norm(def, count));
    params.addParameter(p);
}

// ---- processor ---------------------------------------------------------------------------------------------------

class Processor : public AudioEffect {
public:
    Processor() {
        setControllerClass(kControllerUID);
        for (int i = 0; i < kNumParams; ++i) apply(ParamID(i), default_norm(ParamID(i)));
    }
    static FUnknown* createInstance(void*) { return static_cast<IAudioProcessor*>(new Processor); }

    tresult PLUGIN_API initialize(FUnknown* context) override {
        const tresult r = AudioEffect::initialize(context);
        if (r != kResultOk) return r;
        addAudioInput(STR16("Input"), SpeakerArr::kStereo);
        addAudioOutput(STR16("Output"), SpeakerArr::kStereo);
        return kResultOk;
    }
    tresult PLUGIN_API terminate() override {
        engine_.release();
        return AudioEffect::terminate();
    }

    // mono -> mono or stereo -> stereo
    tresult PLUGIN_API setBusArrangements(SpeakerArrangement* inputs, int32 numIns, SpeakerArrangement* outputs,
                                          int32 numOuts) override {
        if (numIns == 1 && numOuts == 1 && inputs[0] == outputs[0] &&
            (inputs[0] == SpeakerArr::kMono || inputs[0] == SpeakerArr::kStereo))
            return AudioEffect::setBusArrangements(inputs, numIns, outputs, numOuts);
        return kResultFalse;
    }
    tresult PLUGIN_API canProcessSampleSize(int32 size) override {
        return size == kSample32 ? kResultTrue : kResultFalse;
    }
    // One constant per sample rate, whatever valve and quality run (Engine::reported_latency_for; the engine pads every
    // stage to it), so a switch never changes what the host compensates and needs no restartComponent. Hosts may
    // query after setupProcessing and before activation.
    uint32 PLUGIN_API getLatencySamples() override {
        const double fs = processSetup.sampleRate > 0.0 ? processSetup.sampleRate : 48000.0;
        return uint32(Engine::reported_latency_for(fs));
    }
    uint32 PLUGIN_API getTailSamples() override {
        const double fs = processSetup.sampleRate > 0.0 ? processSetup.sampleRate : 48000.0;
        const int valve = engine_.prepared() ? engine_.active_valve() : engine_.valve_target();
        return uint32(getLatencySamples() + std::lround(tail_seconds(valve) * fs));
    }

    // non-RT, never concurrently with process(): the host's activation is the one place where prepare() runs
    tresult PLUGIN_API setActive(TBool state) override {
        if (state) {
            if (!engine_.prepare(processSetup.sampleRate)) return kResultFalse;
        } else {
            engine_.release();
        }
        return AudioEffect::setActive(state);
    }
    tresult PLUGIN_API setProcessing(TBool state) override {
        flush_pending();                                // changes a restore deferred, if processing stops now
        if (state) engine_.request_reset();
        return kResultOk;
    }

    tresult PLUGIN_API process(ProcessData& data) override {
        // The block's parameter changes, applied while holding the writer slot (a restore cannot interleave), all at
        // once for a save (SnapshotWrite). If a restore holds the slot, the audio thread does not wait: the changes
        // are kept (pending_, fixed size), tagged with that restore's ticket, and applied at the next block, after
        // the restore they followed, unless a newer restore has completed since (then it wins and they are dropped).
        Changes block;
        if (data.inputParameterChanges) collect(data.inputParameterChanges, block);
        if (block.any() || pending_.any()) {
            std::uint64_t holder = kWriterFree;
            if (writer_.compare_exchange_strong(holder, kWriterAudio, std::memory_order_acquire,
                                                std::memory_order_acquire)) {
                drop_superseded_pending();
                {
                    const SnapshotWrite snap(*this);
                    apply_changes(pending_);
                    apply_changes(block);
                }
                pending_.clear();
                writer_release();
            } else {
                // holder is the restore's slot value, kWriterRestoreBase + its ticket (only restores contend here)
                const std::uint64_t ticket = holder - kWriterRestoreBase;
                if (pending_.any() && pending_ticket_ != ticket) pending_.clear();   // followed an older restore
                pending_.merge(block);
                pending_ticket_ = ticket;
            }
        }
        if (data.numSamples <= 0 || data.numInputs < 1 || data.numOutputs < 1) return kResultOk;
        AudioBusBuffers& in = data.inputs[0];
        AudioBusBuffers& out = data.outputs[0];
        const int32 nch = in.numChannels < out.numChannels ? in.numChannels : out.numChannels;
        if (nch < 1 || !in.channelBuffers32 || !out.channelBuffers32) return kResultOk;
        engine_.process(in.channelBuffers32, out.channelBuffers32, int(nch), int(data.numSamples));
        write_meters(data.outputParameterChanges);
        // channels beyond what the engine handles (none with the arrangements above) stay silent
        for (int32 c = nch; c < out.numChannels; ++c)
            for (int32 i = 0; i < data.numSamples; ++i) out.channelBuffers32[c][i] = 0.0f;
        out.silenceFlags = 0;
        return kResultOk;
    }

    // A restore is one complete write: it takes the writer slot (waiting, on the UI thread, for at most one block's
    // changes to finish), so a program change in process() lands wholly before it or wholly after it (#144 review).
    tresult PLUGIN_API setState(IBStream* state) override {
        double norm[kNumParams];
        int program = kPresetDefault;
        if (!state || !read_state(state, norm, program)) return kResultFalse;
        const std::uint64_t ticket = restore_tickets_.fetch_add(1, std::memory_order_relaxed) + 1;   // unique
        for (int attempt = 0;; ++attempt) {
            std::uint64_t free = kWriterFree;
            if (writer_.compare_exchange_strong(free, kWriterRestoreBase + ticket, std::memory_order_acquire,
                                                std::memory_order_relaxed))
                break;
            if (attempt >= 64) std::this_thread::yield();
        }
        {
            const SnapshotWrite snap(*this);
            for (int i = 0; i < kNumParams; ++i) apply(ParamID(i), norm[i]);
            program_.store(program, std::memory_order_relaxed);   // the label only: the values are the state's
        }
        last_restore_.store(ticket, std::memory_order_relaxed);   // published by the release below
        writer_release();
        return kResultOk;
    }
    // A coherent snapshot (PR #216 review): the SDK lets a host save on the UI thread while process() runs, and a
    // program change writes seven values and the program in one block. The values and the program are read until no
    // writer was inside a SnapshotWrite meanwhile; a save never holds up a writer.
    tresult PLUGIN_API getState(IBStream* state) override {
        if (!state) return kResultFalse;
        double norm[kNumParams];
        int program = kPresetDefault;
        for (int attempt = 0;; ++attempt) {
            const std::uint32_t v0 = snap_version_.load(std::memory_order_acquire);
            if (snap_writers_.load(std::memory_order_acquire) == 0) {
                for (int i = 0; i < kNumParams; ++i) norm[i] = norm_[i].load(std::memory_order_relaxed);
                program = program_.load(std::memory_order_relaxed);
                std::atomic_thread_fence(std::memory_order_acquire);
                // acquire: a 0 read from a leaving writer's decrement makes its version bump visible
                if (snap_writers_.load(std::memory_order_acquire) == 0 &&
                    snap_version_.load(std::memory_order_relaxed) == v0)
                    break;
            }
            if (attempt >= 64) std::this_thread::yield();   // a writer is inside (a block's changes): microseconds
        }
        write_state(state, norm, program);
        return kResultOk;
    }

private:
    // Audio thread (#105): each new meter window goes to the controller as read-only output parameters, one point
    // each at offset 0. The engine's snapshot read is lock-free; the queues are the host's (no allocation here).
    void write_meters(IParameterChanges* outs) {
        if (!outs) return;
        Engine::Meters m;
        if (!engine_.read_meters(m) || m.window == meter_window_) return;
        meter_window_ = m.window;
        auto put = [outs](Steinberg::Vst::ParamID id, double v) {
            int32 qi = 0, pi = 0;
            if (IParamValueQueue* q = outs->addParameterData(id, qi)) q->addPoint(0, v, pi);
        };
        put(kMeterPeakL, encode_level(m.peak[0]));
        put(kMeterPeakR, encode_level(m.peak[1]));
        put(kMeterRmsL, encode_level(m.rms[0]));
        put(kMeterRmsR, encode_level(m.rms[1]));
        put(kMeterInPeakL, encode_level(m.in_peak[0]));
        put(kMeterInPeakR, encode_level(m.in_peak[1]));
        put(kMeterInRmsL, encode_level(m.in_rms[0]));
        put(kMeterInRmsR, encode_level(m.in_rms[1]));
        put(kMeterSamples, encode_count(m.samples));
        put(kMeterIterations, encode_count(m.iterations));
        put(kMeterMaxIterations, encode_count(std::uint64_t(m.max_iterations < 0 ? 0 : m.max_iterations)));
        put(kMeterNonconverged, encode_count(m.nonconverged));
        put(kMeterRestarted, encode_count(m.restarted));
        put(kMeterOutOfLaw, encode_count(m.out_of_law));
        put(kMeterRecoveries, encode_count(m.recoveries));
        put(kMeterNonfiniteIn, encode_count(m.nonfinite_in));
        put(kMeterNonfiniteOut, encode_count(m.nonfinite_out));
        put(kMeterState, encode_state(m));
        put(kMeterBias6, encode_count(std::uint64_t(std::llround(m.bias6 * 1e6))));   // nA, exact
        put(kMeterLatency, encode_count(std::uint64_t(m.latency < 0 ? 0 : m.latency)));
        put(kMeterFs, encode_count(std::uint64_t(std::llround(m.fs))));
        put(kMeterRunning, m.running ? 1.0 : 0.0);
        put(kMeterWindow, encode_count(m.window));          // a new window number: the editor's timer resends
    }

    /* One block's parameter changes as the processor applies them (#144): the program change first, then each
     * parameter's last value. A change to a parameter the preset sets wins only if it comes at or after the program
     * change's offset (the host's order in time), whatever the order of the queues. Fixed size: no allocation. */
    struct Changes {
        int program = -1;                               // -1: none
        bool has[kNumParams] = {};
        double value[kNumParams] = {};
        bool any() const {
            if (program >= 0) return true;
            for (bool h : has)
                if (h) return true;
            return false;
        }
        void clear() {
            program = -1;
            for (bool& h : has) h = false;
        }
        // a later block's changes over these: its program replaces the preset's parameters kept so far
        void merge(const Changes& later) {
            if (later.program >= 0) {
                program = later.program;
                for (std::uint32_t id : kPresetParamIds) has[id] = false;
            }
            for (int i = 0; i < kNumParams; ++i)
                if (later.has[i]) { has[i] = true; value[i] = later.value[i]; }
        }
    };
    static void collect(IParameterChanges* changes, Changes& c) {
        // the last point of each queue; the engine's 20 ms ramps do the smoothing
        const int32 nq = changes->getParameterCount();
        int32 prog_offset = -1;
        for (int32 q = 0; q < nq; ++q) {
            IParamValueQueue* queue = changes->getParameterData(q);
            if (!queue || queue->getParameterId() != kProgramParamId) continue;
            int32 offset = 0;
            ParamValue v = 0.0;
            const int32 np = queue->getPointCount();
            if (np > 0 && queue->getPoint(np - 1, offset, v) == kResultTrue && std::isfinite(v)) {
                c.program = program_from_norm(v);
                prog_offset = offset;
            }
        }
        for (int32 q = 0; q < nq; ++q) {
            IParamValueQueue* queue = changes->getParameterData(q);
            if (!queue) continue;
            const Steinberg::Vst::ParamID id = queue->getParameterId();
            const int32 np = queue->getPointCount();
            int32 offset = 0;
            ParamValue v = 0.0;
            if (id >= kNumParams || np <= 0 || queue->getPoint(np - 1, offset, v) != kResultTrue) continue;
            if (prog_offset >= 0 && offset < prog_offset && preset_sets(id)) continue;   // the preset came later
            if (!std::isfinite(v)) continue;            // a NaN / inf host value is ignored (apply())
            c.has[id] = true;
            c.value[id] = v;
        }
    }
    void apply_changes(const Changes& c) {
        if (c.program >= 0) apply_program(c.program);
        for (int i = 0; i < kNumParams; ++i)
            if (c.has[i]) apply(Steinberg::Vst::ParamID(i), c.value[i]);
    }
    // not concurrently with process() (setProcessing, from either thread): what a restore deferred, if the slot is free
    void flush_pending() {
        std::uint64_t free = kWriterFree;
        if (!pending_.any() ||
            !writer_.compare_exchange_strong(free, kWriterAudio, std::memory_order_acquire, std::memory_order_relaxed))
            return;
        drop_superseded_pending();
        {
            const SnapshotWrite snap(*this);
            apply_changes(pending_);
        }
        pending_.clear();
        writer_release();
    }

    // a factory preset's values (map_presets.h), through apply(); the audio thread (a program change in process())
    void apply_program(int program) {
        program = clamp_index(program, kNumPresets);
        const Preset& p = kPresets[program];
        for (std::uint32_t id : kPresetParamIds) apply(Steinberg::Vst::ParamID(id), preset_norm(p, id));
        program_.store(program, std::memory_order_relaxed);
    }

    // any thread; realtime-safe (atomics only). A NaN / inf value from a host is ignored: it is neither applied nor
    // stored, so it cannot reach the saved state or an integer conversion.
    void apply(Steinberg::Vst::ParamID id, double n) {
        if (id >= kNumParams || !std::isfinite(n)) return;
        n = clamp01(n);
        norm_[id].store(n, std::memory_order_relaxed);
        switch (id) {
        case kDrive: engine_.set_drive(to_plain(kDriveRange, n)); break;
        case kBias: engine_.set_bias(to_plain(kBiasRange, n)); break;
        case kOutput: engine_.set_output(to_plain(kOutputRange, n)); break;
        case kQuality: engine_.set_quality(quality_from_norm(n)); break;
        case kBypass: engine_.set_bypass(n >= 0.5); break;
        case kValve: engine_.set_valve(index_from_norm(n, kNumValves)); break;
        case kBias6: engine_.set_bias6(to_plain(kBias6Range, n)); break;
        case kMode6: engine_.set_mode6(index_from_norm(n, kNumModes6)); break;
        case kFilter6: engine_.set_filter6(index_from_norm(n, kNumFilters6)); break;
        case kMath6: engine_.set_math6(index_from_norm(n, kNumMaths6)); break;
        default: break;
        }
    }

    Engine engine_;
    std::atomic<double> norm_[kNumParams]{};
    std::atomic<int> program_{kPresetDefault};          // the program last selected (#144): saved with the state
    /* The saved-state snapshot's writers (process() with parameter changes, setState): a count of those inside and a
     * version bumped as each leaves. Lock-free on the audio thread (two atomic increments and a decrement per block
     * with changes); any number of concurrent writers. getState reads around them. */
    std::atomic<std::uint32_t> snap_writers_{0}, snap_version_{0};
    /* The writer slot (#144 review): one writer of the parameters at a time, so a restore and a block's changes never
     * interleave. process() only tries (compare-and-swap) and defers its block to pending_ if a restore holds it;
     * setState waits for it on the UI thread. pending_ is the audio thread's (and setProcessing's, which never runs
     * with process()). */
    /* The slot's value says who holds it: free, the audio thread, or a restore with its ticket (kWriterRestoreBase +
     * ticket; 64-bit, unique per setState). A block deferred while a restore holds the slot is tagged with that
     * ticket (read from the slot by the failed compare-and-swap); when it is replayed, it applies only if that restore
     * is still the last one completed (last_restore_). A newer restore, completed in between, was the later complete
     * operation: it wins and the deferred changes are dropped (PR #216 review). Tickets need only be unique, not in
     * slot order: the check is equality with the last restore completed. */
    static constexpr std::uint64_t kWriterFree = 0, kWriterAudio = 1, kWriterRestoreBase = 2;
    std::atomic<std::uint64_t> writer_{kWriterFree};
    std::atomic<std::uint64_t> restore_tickets_{0};   // tickets handed out (setState, UI thread)
    std::atomic<std::uint64_t> last_restore_{0};      // the ticket of the last restore completed (written in the slot)
    static_assert(std::atomic<std::uint64_t>::is_always_lock_free, "lock-free writer slot");
    Changes pending_;
    std::uint64_t pending_ticket_ = 0;                 // the restore pending_ followed (audio thread)
    void writer_release() { writer_.store(kWriterFree, std::memory_order_release); }
    // holding the slot: deferred changes that a newer completed restore supersedes are dropped
    void drop_superseded_pending() {
        if (pending_.any() && pending_ticket_ != last_restore_.load(std::memory_order_relaxed)) pending_.clear();
    }
    static_assert(std::atomic<std::uint32_t>::is_always_lock_free, "lock-free snapshot counters");
    class SnapshotWrite {
    public:
        explicit SnapshotWrite(Processor& p) : p_(p) {
            p_.snap_writers_.fetch_add(1, std::memory_order_relaxed);
            std::atomic_thread_fence(std::memory_order_release);   // the count is visible before any value written
        }
        ~SnapshotWrite() {
            p_.snap_version_.fetch_add(1, std::memory_order_release);
            p_.snap_writers_.fetch_sub(1, std::memory_order_release);
        }
        SnapshotWrite(const SnapshotWrite&) = delete;
        SnapshotWrite& operator=(const SnapshotWrite&) = delete;

    private:
        Processor& p_;
    };
    std::uint64_t meter_window_ = 0;                    // audio thread
};

// ---- editor view (main thread) ------------------------------------------------------------------------------------

class Controller;

// The editor's logical size in points (macOS IPlugView coordinates are logical): the user view at 100 %. The page
// asks for the dev view's size (1200 x 800) and for zooms of 75-200 % itself; a host-driven resize is limited to
// 75 % of the smaller view up to 200 % of the larger one, and the page scales to fit.
inline constexpr int kEditorW = 1000, kEditorH = 600;
inline constexpr int kEditorMinW = 750, kEditorMinH = 450, kEditorMaxW = 2400, kEditorMaxH = 1600;

class EditorView : public CPluginView {
public:
    explicit EditorView(Controller* c);
    ~EditorView() override;

    tresult PLUGIN_API isPlatformTypeSupported(FIDString type) override {
        return type && std::strcmp(type, kPlatformTypeNSView) == 0 ? kResultTrue : kResultFalse;
    }
    tresult PLUGIN_API attached(void* parent, FIDString type) override;
    tresult PLUGIN_API removed() override;
    tresult PLUGIN_API canResize() override { return kResultTrue; }
    tresult PLUGIN_API checkSizeConstraint(ViewRect* r) override {
        if (!r) return kResultFalse;
        const int w = std::clamp(int(r->getWidth()), kEditorMinW, kEditorMaxW);
        const int h = std::clamp(int(r->getHeight()), kEditorMinH, kEditorMaxH);
        r->right = r->left + w;
        r->bottom = r->top + h;
        return kResultTrue;
    }
    tresult PLUGIN_API onSize(ViewRect* r) override {
        const tresult res = CPluginView::onSize(r);
        if (r && editor_) editor_->set_size(int(r->getWidth()), int(r->getHeight()));
        return res;
    }
    void param_changed(Steinberg::Vst::ParamID id, ParamValue v) {   // any thread (atomics in the editor)
        if (editor_) editor_->set_param(int(id), v);
    }

private:
    IPtr<Controller> ctl_;
    std::unique_ptr<ui::WebEditor> editor_;
};

// ---- controller --------------------------------------------------------------------------------------------------

class Controller : public EditControllerEx1 {
public:
    static FUnknown* createInstance(void*) { return static_cast<IEditController*>(new Controller); }

    tresult PLUGIN_API initialize(FUnknown* context) override {
        const tresult r = EditControllerEx1::initialize(context);
        if (r != kResultOk) return r;
        // ParamID order (map_params.h); the 6AS6 / 12AX7 prefix says which path a control acts on (README)
        parameters.addParameter(new RangeParameter(STR16("Drive"), kDrive, STR16("x"), kDriveRange.min,
                                                   kDriveRange.max, kDriveRange.def, 0, ParameterInfo::kCanAutomate));
        parameters.addParameter(new RangeParameter(STR16("12AX7 Bias"), kBias, STR16("x Rk"), kBiasRange.min,
                                                   kBiasRange.max, kBiasRange.def, 0, ParameterInfo::kCanAutomate));
        parameters.addParameter(new RangeParameter(STR16("Output"), kOutput, STR16("x"), kOutputRange.min,
                                                   kOutputRange.max, kOutputRange.def, 0,
                                                   ParameterInfo::kCanAutomate));
        add_list(parameters, STR16("Quality"), kQuality, kQualityNames, kNumQualities, kQualityDefault);
        parameters.addParameter(STR16("Bypass"), nullptr, 1, 0.0,
                                ParameterInfo::kCanAutomate | ParameterInfo::kIsBypass, kBypass);
        add_list(parameters, STR16("Valve"), kValve, kValveNames, kNumValves, kValveDefault);
        // T caps the built bias at kTBiasCapMa (0.35 mA, #113): above it, T runs 0.35 mA
        parameters.addParameter(new RangeParameter(STR16("6AS6 Bias"), kBias6, STR16("mA"), kBias6Range.min,
                                                   kBias6Range.max, kBias6Range.def, 0, ParameterInfo::kCanAutomate));
        add_list(parameters, STR16("6AS6 Mode"), kMode6, kMode6Names, kNumModes6, kMode6Default);
        add_list(parameters, STR16("6AS6 Filter"), kFilter6, kFilter6Names, kNumFilters6, kFilter6Default);
        add_list(parameters, STR16("6AS6 Maths"), kMath6, kMath6Names, kNumMaths6, kMath6Default);
        // #105: the meters, as read-only hidden output parameters (map_meters.h); not automatable, not in the state
        for (int i = 0; i < kNumMeterParams; ++i) {
            String128 t{};
            const std::string name = "Meter " + std::to_string(i);
            for (std::size_t k = 0; k < name.size() && k < 127; ++k) t[k] = char16(name[k]);
            parameters.addParameter(t, nullptr, 0, 0.0, ParameterInfo::kIsReadOnly | ParameterInfo::kIsHidden,
                                    Steinberg::Vst::ParamID(kMeterParamBase + i));
        }
        // #144: the factory presets, as the root unit's program list and its program-change parameter (after the meters,
        // so the earlier parameters keep their indices)
        addUnit(new Unit(STR16("Root"), kRootUnitId, kNoParentUnitId, kProgramListId));
        auto* list = new ProgramList(STR16("Factory Presets"), kProgramListId, kRootUnitId);
        // not automatable (map_presets.h): a recorded normalized value would change meaning when a preset is appended
        auto* prog = new ListParameter(STR16("Preset"), kProgramParamId, kNumPresets,
                                       ParameterInfo::kIsList | ParameterInfo::kIsProgramChange);
        for (const Preset& p : kPresets) {
            String128 s{};
            to_string128(p.name, s);
            list->addProgram(s);
            prog->appendString(s);
        }
        addProgramList(list);
        prog->getInfo().defaultNormalizedValue = program_to_norm(kPresetDefault);
        prog->setNormalized(program_to_norm(kPresetDefault));
        parameters.addParameter(prog);
        return kResultOk;
    }

    tresult PLUGIN_API setComponentState(IBStream* state) override {
        double norm[kNumParams];
        int program = kPresetDefault;
        if (!state || !read_state(state, norm, program)) return kResultFalse;
        for (int i = 0; i < kNumParams; ++i) setParamNormalized(Steinberg::Vst::ParamID(i), norm[i]);
        // the program the state was saved on, as a label: the base class's set, so no preset values are applied
        EditController::setParamNormalized(kProgramParamId, program_to_norm(program));
        return kResultOk;
    }

    // A NaN / inf value is refused. (The latency does not depend on any parameter: nothing to restart.)
    tresult PLUGIN_API setParamNormalized(Steinberg::Vst::ParamID tag, ParamValue value) override {
        if (!std::isfinite(value)) return kResultFalse;
        if (tag >= kMeterParamBase && tag < kMeterParamEnd) {   // a meter from the processor: for the editor only
            meters_[tag - kMeterParamBase].store(value, std::memory_order_relaxed);
            return EditController::setParamNormalized(tag, value);
        }
        const tresult r = EditController::setParamNormalized(tag, value);
        if (r == kResultOk && tag == kProgramParamId) {
            // a program selected (the host, or the editor through ui_preset): the controller's copies of the preset's
            // values, which the processor applies itself when the program change reaches it; then the host re-reads
            const Preset& p = kPresets[program_from_norm(value)];
            for (std::uint32_t id : kPresetParamIds) setParamNormalized(Steinberg::Vst::ParamID(id), preset_norm(p, id));
            if (componentHandler) componentHandler->restartComponent(kParamValuesChanged);
        } else if (r == kResultOk) {
            std::lock_guard<std::mutex> lk(views_mu_);  // controller side only, never the audio thread
            for (EditorView* v : views_) v->param_changed(tag, getParamNormalized(tag));
        }
        return r;
    }

    IPlugView* PLUGIN_API createView(FIDString name) override {
        if (!name || std::strcmp(name, ViewType::kEditor) != 0) return nullptr;
        return new EditorView(this);
    }

    // the web editor's edits (main thread): one gesture per begin/end, like a host-drawn control
    void ui_begin(int id) {
        if (id >= 0 && id < kNumParams) beginEdit(Steinberg::Vst::ParamID(id));
    }
    void ui_perform(int id, double norm) {
        if (id < 0 || id >= kNumParams) return;
        setParamNormalized(Steinberg::Vst::ParamID(id), norm);
        performEdit(Steinberg::Vst::ParamID(id), getParamNormalized(Steinberg::Vst::ParamID(id)));
    }
    void ui_end(int id) {
        if (id >= 0 && id < kNumParams) endEdit(Steinberg::Vst::ParamID(id));
    }
    // the editor's preset selector (#144): a program change, one gesture on the program parameter
    void ui_preset(int i) {
        if (i < 0 || i >= kNumPresets) return;
        const double n = program_to_norm(i);
        beginEdit(kProgramParamId);
        setParamNormalized(kProgramParamId, n);
        performEdit(kProgramParamId, n);
        endEdit(kProgramParamId);
    }
    double ui_norm(int id) {
        return id >= 0 && id < kNumParams ? getParamNormalized(Steinberg::Vst::ParamID(id)) : 0.0;
    }
    // the meters, decoded (main thread; the values are relaxed atomics, written by setParamNormalized)
    bool ui_meters(Meters& m) {
        auto v = [this](MeterParam p) { return meters_[p - kMeterParamBase].load(std::memory_order_relaxed); };
        m.window = decode_count(v(kMeterWindow));
        if (m.window == 0) return false;
        m.peak[0] = float(decode_level(v(kMeterPeakL)));
        m.peak[1] = float(decode_level(v(kMeterPeakR)));
        m.rms[0] = float(decode_level(v(kMeterRmsL)));
        m.rms[1] = float(decode_level(v(kMeterRmsR)));
        m.in_peak[0] = float(decode_level(v(kMeterInPeakL)));
        m.in_peak[1] = float(decode_level(v(kMeterInPeakR)));
        m.in_rms[0] = float(decode_level(v(kMeterInRmsL)));
        m.in_rms[1] = float(decode_level(v(kMeterInRmsR)));
        m.samples = decode_count(v(kMeterSamples));
        m.iterations = decode_count(v(kMeterIterations));
        m.max_iterations = std::int32_t(decode_count(v(kMeterMaxIterations)));
        m.nonconverged = decode_count(v(kMeterNonconverged));
        m.restarted = decode_count(v(kMeterRestarted));
        m.out_of_law = decode_count(v(kMeterOutOfLaw));
        m.recoveries = decode_count(v(kMeterRecoveries));
        m.nonfinite_in = decode_count(v(kMeterNonfiniteIn));
        m.nonfinite_out = decode_count(v(kMeterNonfiniteOut));
        decode_state(v(kMeterState), m);
        m.bias6 = double(decode_count(v(kMeterBias6))) * 1e-6;
        m.latency = std::int32_t(decode_count(v(kMeterLatency)));
        m.fs = double(decode_count(v(kMeterFs)));
        m.running = v(kMeterRunning) >= 0.5 ? 1 : 0;
        // The values are separate parameters: a host may deliver one window's values across two ticks, so a frame
        // here can mix two neighbouring windows. It is a display; the page tolerates that (no value is derived from
        // two fields of one window except the solver mean, which is then off by at most one window's samples).
        return true;
    }
    std::string ui_state_;                              // the page's state, per instance (main thread)
    void add_view(EditorView* v) {
        std::lock_guard<std::mutex> lk(views_mu_);
        views_.push_back(v);
    }
    void remove_view(EditorView* v) {
        std::lock_guard<std::mutex> lk(views_mu_);
        views_.erase(std::remove(views_.begin(), views_.end(), v), views_.end());
    }

private:
    std::mutex views_mu_;
    std::vector<EditorView*> views_;
    std::atomic<double> meters_[kNumMeterParams]{};
};

EditorView::EditorView(Controller* c) : CPluginView(nullptr), ctl_(c) {
    ViewRect r(0, 0, kEditorW, kEditorH);
    CPluginView::rect = r;
}
EditorView::~EditorView() {
    if (editor_) ctl_->remove_view(this);
    editor_.reset();
}

tresult PLUGIN_API EditorView::removed() {
    if (editor_) ctl_->remove_view(this);
    editor_.reset();                                    // removes the NSView from the host's parent
    return CPluginView::removed();
}

tresult PLUGIN_API EditorView::attached(void* parent, FIDString type) {
    if (!parent || editor_ || isPlatformTypeSupported(type) != kResultTrue) return kResultFalse;
    ui::Callbacks cb;
    Controller* c = ctl_.get();
    cb.begin_edit = [c](int id) { c->ui_begin(id); };
    cb.perform_edit = [c](int id, double n) { c->ui_perform(id, n); };
    cb.end_edit = [c](int id) { c->ui_end(id); };
    cb.select_preset = [c](int i) { c->ui_preset(i); };
    cb.get_norm = [c](int id) { return c->ui_norm(id); };
    cb.poll_meters = [c](Meters& m) { return c->ui_meters(m); };
    cb.get_ui_state = [c] { return c->ui_state_; };
    cb.set_ui_state = [c](const std::string& st) { c->ui_state_ = st; };
    cb.request_resize = [this](int w, int h) {
        if (!plugFrame) return false;
        ViewRect r(0, 0, w, h);
        checkSizeConstraint(&r);
        return plugFrame->resizeView(this, &r) == kResultTrue;   // the host then calls onSize
    };
    editor_ = std::make_unique<ui::WebEditor>(std::move(cb), int(rect.getWidth()), int(rect.getHeight()), "VST3");
    editor_->attach(parent);
    ctl_->add_view(this);
    return CPluginView::attached(parent, type);
}

}  // namespace mapvs

// ---- factory -----------------------------------------------------------------------------------------------------

BEGIN_FACTORY_DEF(MAP_VENDOR_NAME, MAP_VENDOR_URL, MAP_VENDOR_EMAIL)

DEF_CLASS2(INLINE_UID_FROM_FUID(mapvs::kProcessorUID), PClassInfo::kManyInstances, kVstAudioEffectClass,
           MAP_PRODUCT_NAME, Vst::kDistributable, MAP_VST3_CATEGORY, MAP_VERSION_STRING, kVstVersionString,
           mapvs::Processor::createInstance)

DEF_CLASS2(INLINE_UID_FROM_FUID(mapvs::kControllerUID), PClassInfo::kManyInstances, kVstComponentControllerClass,
           MAP_PRODUCT_NAME " Controller", 0, "", MAP_VERSION_STRING, kVstVersionString,
           mapvs::Controller::createInstance)

END_FACTORY

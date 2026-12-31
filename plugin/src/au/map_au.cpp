/* map_au.cpp -- AUv2 effect for the DK stages (#22; two valve paths, #114), built directly against Apple's
 * AudioUnitSDK (Apache-2.0).
 *
 * Thin glue over mapvs::Engine (../map_engine.h). The editor is a Cocoa view (kAudioUnitProperty_CocoaUI, factory in
 * map_au_view.mm, #105) around the shared web editor; it talks to the AU only through the AudioUnit parameter API.
 *   Initialize / Cleanup   engine prepare / release (non-RT; the host does not render meanwhile)
 *   Reset                  engine.request_reset(), honoured by the audio thread at its next block (not while
 *                          host-bypassed: see Reset)
 *   render                 the parameter store (RT-safe reads, sanitized) -> engine targets -> engine.process. Render
 *                          is the only place that publishes parameters to the engine (Initialize too, before
 *                          prepare), once per slice, so no older snapshot can overwrite a newer one.
 *   host bypass            kAudioUnitProperty_BypassEffect drives the engine's latency-aligned crossfade instead
 *                          of AUEffectBase's plain copy, so bypass is click-free and keeps the reported latency
 *   latency                kAudioUnitProperty_Latency: the engine's constant for the sample rate (every valve and
 *                          quality is padded to it), so no switch changes it and nothing needs a notification
 *   saved state            AUBase's ClassInfo plus our kAUStateKey (map_params.h). RestoreState starts every parameter
 *                          from its default, so a preset defines all of them; a preset without the key is from before
 *                          #114 and loads on the 12AX7 path; every value is sanitized (NaN, out of range). Render
 *                          never takes parameter values from a restore in progress (restore_seq_, a seqlock), and a
 *                          restore that fails or throws puts the previous values back and ends the seqlock (RAII).
 *   factory presets        map_presets.h (#144): kAudioUnitProperty_FactoryPresets lists them; setting
 *                          kAudioUnitProperty_PresentPreset to one (the host's preset menu, or the editor) sets the
 *                          parameters it holds inside the same seqlock as a restore, so render takes all of them or
 *                          none, then notifies the parameter listeners (the host and the editor). A new instance is on
 *                          preset 0, Init, whose values are the defaults.
 *                          Against scheduled parameters (below), a preset is a host write: an immediate event the host
 *                          scheduled before it and that is still in AUBase's list for the coming render is applied by
 *                          that render at its offset, after the preset (the host's timeline for that buffer; AUBase's
 *                          slices store it from the render thread, as for a SetParameter or a restore). What settle()
 *                          would apply later for a request from before the preset (an event at or past the render's
 *                          length, or from a cycle DoRender refused) is not applied: the preset wins (host_writes_).
 *   scheduled parameters   AUBase's own slicing: immediate events take effect at their buffer offsets (the render is
 *                          split there and the store updated per slice). Ours are queued directly (#194), not through
 *                          AUBase::ScheduleParameter, which also writes each event to the store when it is queued and
 *                          so would apply a lone event at a later offset from frame 0. One queued event per parameter
 *                          and offset: a later event at the same offset replaces the queued one's value, because
 *                          AUBase's sort of the list is not stable and would apply equal-offset events in any order.
 *                          The list is a std::vector: Initialize reserves kMaxScheduledEvents, and an event beyond
 *                          that capacity in one render cycle is not appended, so the render thread never grows it.
 *                          Such an event is applied at once (as AUBase applies every immediate event when it is
 *                          scheduled). The last value requested for each parameter is always the one kept (the
 *                          largest offset; at an equal offset the later call): after the render, each parameter
 *                          scheduled in the cycle is set to it, which also covers an event at or past the render's
 *                          length (the slices never reach it). A cycle that never reaches Render (AUBase::DoRender
 *                          refuses it, e.g. too many frames, and clears its list) has its values applied at the next
 *                          ScheduleParameter that starts a cycle or, failing that, at the start of the next Render.
 *                          A direct write by the host (SetParameter) or a restored preset after the request wins over
 *                          such a value: it is applied only if the parameter has not been written since (a per-parameter
 *                          atomic count, so a write from another thread is seen). The guarantee is for a host write that
 *                          completes before the render applying the value starts. One that overlaps that render in time
 *                          is unordered with it, either may win, exactly as with every scheduled event: AUBase's slices
 *                          store each event's value with a plain atomic store from the render thread (AUElement::
 *                          SetScheduledEvent), however recently the host wrote. Ordering overlapping writes would need
 *                          one atomic word of value and count that AUBase's slices also go through. Only the timing of those is lost (an overflowed event takes effect from the slice after it
 *                          is applied, the others from the next render). Ramped events are dropped: the pinned SDK sets nothing for them anyway
 *                          (AUElement::SetScheduledEvent ignores ramps), but it would still split slices at them and
 *                          log a warning through os_log on the render thread for every slice a ramp covers.
 */
#include "../map_engine.h"
#include "../map_identity.h"
#include "../map_meters.h"
#include "../map_params.h"
#include "../map_presets.h"

#include <AudioUnitSDK/AUEffectBase.h>
#include <AudioToolbox/AudioUnitUtilities.h>   // AUParameterListenerNotify

#include <atomic>
#include <cmath>
#include <cstring>
#include <cstddef>
#include <cstdint>
#include <mutex>
#include <string>

namespace mapvs {

class GyreAU : public ausdk::AUEffectBase {
    using Base = ausdk::AUEffectBase;

public:
    explicit GyreAU(AudioComponentInstance ci) : Base(ci, true) {
        CreateElements();
        Globals()->UseIndexedParameters(kNumParams);
        for (AudioUnitParameterID id = 0; id < kNumParams; ++id)
            Globals()->SetParameter(id, AudioUnitParameterValue(default_plain(id)));
        SetAFactoryPresetAsCurrent(factory_presets()[kPresetDefault]);   // Init: the defaults just set
    }
    ~GyreAU() override { engine_.release(); }

    static constexpr std::size_t kMaxScheduledEvents = 1024;   // per render cycle; beyond it: applied at once

    OSStatus Initialize() override {
        const OSStatus r = Base::Initialize();
        if (r != noErr) return r;
        GetParamEventList().reserve(kMaxScheduledEvents);      // non-RT; AUBase's own reserve(24) follows, a no-op
        push_parameters();
        engine_.set_host_bypass(IsBypassEffect());
        return engine_.prepare(GetSampleRate()) ? OSStatus(noErr) : OSStatus(kAudioUnitErr_FailedInitialization);
    }
    void Cleanup() override {
        engine_.release();
        Base::Cleanup();
    }
    OSStatus Reset(AudioUnitScope scope, AudioUnitElement element) override {
        // AUEffectBase also calls Reset when the host turns its bypass off. The stage keeps running on the input
        // while bypassed, so its state is current; resetting it there would restart it from rest under the
        // crossfade (a thump). So reset only while not bypassed.
        if (!IsBypassEffect()) engine_.request_reset();
        return Base::Reset(scope, element);
    }

    UInt32 SupportedNumChannels(const AUChannelInfo** outInfo) override {
        static constexpr AUChannelInfo kConfigs[] = {{1, 1}, {2, 2}};
        if (outInfo) *outInfo = kConfigs;
        return UInt32(sizeof kConfigs / sizeof kConfigs[0]);
    }

    Float64 GetLatency() AUSDK_RTSAFE override {
        const Float64 fs = GetSampleRate();
        return fs > 0.0 ? Float64(Engine::reported_latency_for(fs)) / fs : 0.0;
    }
    // the running valve's tail once prepared (it follows a switch once adopted), else the requested one's
    Float64 GetTailTime() AUSDK_RTSAFE override {
        return tail_seconds(engine_.prepared() ? engine_.active_valve() : engine_.valve_target());
    }
    bool SupportsTail() AUSDK_RTSAFE override { return true; }

    // ---- Cocoa view (#105) ------------------------------------------------------------------------------------
    OSStatus GetPropertyInfo(AudioUnitPropertyID id, AudioUnitScope scope, AudioUnitElement element, UInt32& size,
                             bool& writable) override {
        if (id == kAudioUnitProperty_CocoaUI && scope == kAudioUnitScope_Global) {
            size = sizeof(AudioUnitCocoaViewInfo);
            writable = false;
            return noErr;
        }
        if (id == kAUPropertyMeters && scope == kAudioUnitScope_Global) {
            size = sizeof(Meters);
            writable = false;
            return noErr;
        }
        if (id == kAUPropertyUIState && scope == kAudioUnitScope_Global) {
            std::lock_guard<std::mutex> lk(ui_mu_);
            size = UInt32(ui_state_.size() + 1);        // with the terminating NUL
            writable = true;
            return noErr;
        }
        return Base::GetPropertyInfo(id, scope, element, size, writable);
    }
    OSStatus GetProperty(AudioUnitPropertyID id, AudioUnitScope scope, AudioUnitElement element, void* data) override {
        if (id == kAudioUnitProperty_CocoaUI && scope == kAudioUnitScope_Global) {
            // the host releases both references
            CFBundleRef bundle = CFBundleGetBundleWithIdentifier(CFSTR(MAP_AU_BUNDLE_ID));
            if (!bundle) return kAudioUnitErr_InvalidProperty;
            CFURLRef url = CFBundleCopyBundleURL(bundle);
            if (!url) return kAudioUnitErr_InvalidProperty;
            AudioUnitCocoaViewInfo info{};
            info.mCocoaAUViewBundleLocation = url;
            info.mCocoaAUViewClass[0] = CFStringCreateWithCString(kCFAllocatorDefault, MAP_AU_VIEW_FACTORY_NAME,
                                                                  kCFStringEncodingUTF8);
            *static_cast<AudioUnitCocoaViewInfo*>(data) = info;
            return noErr;
        }
        if (id == kAUPropertyMeters && scope == kAudioUnitScope_Global) {
            // the editor's meters (#105): one lock-free snapshot read; never called on the render thread by us
            Meters m;
            if (!engine_.read_meters(m)) return kAudioUnitErr_CannotDoInCurrentContext;
            *static_cast<Meters*>(data) = m;
            return noErr;
        }
        if (id == kAUPropertyUIState && scope == kAudioUnitScope_Global) {
            std::lock_guard<std::mutex> lk(ui_mu_);
            std::memcpy(data, ui_state_.c_str(), ui_state_.size() + 1);
            return noErr;
        }
        return Base::GetProperty(id, scope, element, data);
    }
    OSStatus SetProperty(AudioUnitPropertyID id, AudioUnitScope scope, AudioUnitElement element, const void* data,
                         UInt32 size) override {
        if (id == kAUPropertyUIState && scope == kAudioUnitScope_Global) {
            // the editor's UI state (view, size, A/B slots): kept for this instance's life, not saved in the session
            if (!data || size > 65536) return kAudio_ParamError;
            const char* c = static_cast<const char*>(data);
            std::string v(c, size);
            if (!v.empty() && v.back() == '\0') v.pop_back();
            std::lock_guard<std::mutex> lk(ui_mu_);
            ui_state_ = std::move(v);
            return noErr;
        }
        return Base::SetProperty(id, scope, element, data, size);
    }

    // ---- parameters ------------------------------------------------------------------------------------------
    OSStatus GetParameterInfo(AudioUnitScope scope, AudioUnitParameterID id, AudioUnitParameterInfo& info) override {
        if (scope != kAudioUnitScope_Global) return kAudioUnitErr_InvalidScope;
        info.flags = kAudioUnitParameterFlag_IsWritable | kAudioUnitParameterFlag_IsReadable;
        switch (id) {
        case kDrive: fill(info, CFSTR("Drive"), kAudioUnitParameterUnit_LinearGain, kDriveRange); break;
        case kBias: fill(info, CFSTR("12AX7 Bias"), kAudioUnitParameterUnit_Ratio, kBiasRange); break;
        case kOutput: fill(info, CFSTR("Output"), kAudioUnitParameterUnit_LinearGain, kOutputRange); break;
        case kQuality: fill_list(info, CFSTR("Quality"), kNumQualities, kQualityDefault); break;
        case kBypass: fill(info, CFSTR("Bypass"), kAudioUnitParameterUnit_Boolean, Range{0.0, 1.0, 0.0}); break;
        case kValve: fill_list(info, CFSTR("Valve"), kNumValves, kValveDefault); break;
        // T caps the built bias at kTBiasCapMa (0.35 mA, #113): above it, T runs 0.35 mA
        case kBias6: fill(info, CFSTR("6AS6 Bias (mA)"), kAudioUnitParameterUnit_Generic, kBias6Range); break;
        case kMode6: fill_list(info, CFSTR("6AS6 Mode"), kNumModes6, kMode6Default); break;
        case kFilter6: fill_list(info, CFSTR("6AS6 Filter"), kNumFilters6, kFilter6Default); break;
        case kMath6: fill_list(info, CFSTR("6AS6 Maths"), kNumMaths6, kMath6Default); break;
        default: return kAudioUnitErr_InvalidParameter;
        }
        return noErr;
    }
    OSStatus GetParameterValueStrings(AudioUnitScope scope, AudioUnitParameterID id, CFArrayRef* outStrings) override {
        if (scope != kAudioUnitScope_Global) return kAudioUnitErr_InvalidProperty;
        const char* const* list = nullptr;
        int count = 0;
        switch (id) {
        case kQuality: list = kQualityNames; count = kNumQualities; break;
        case kValve: list = kValveNames; count = kNumValves; break;
        case kMode6: list = kMode6Names; count = kNumModes6; break;
        case kFilter6: list = kFilter6Names; count = kNumFilters6; break;
        case kMath6: list = kMath6Names; count = kNumMaths6; break;
        default: return kAudioUnitErr_InvalidProperty;
        }
        if (!outStrings) return noErr;                  // asking whether strings exist
        constexpr int kMaxNames = 3;
        static_assert(int(kNumQualities) <= kMaxNames && int(kNumValves) <= kMaxNames && int(kNumModes6) <= kMaxNames &&
                      int(kNumFilters6) <= kMaxNames && int(kNumMaths6) <= kMaxNames, "every list fits");
        CFStringRef names[kMaxNames];
        for (int i = 0; i < count; ++i)
            names[i] = CFStringCreateWithCString(kCFAllocatorDefault, list[i], kCFStringEncodingUTF8);
        *outStrings = CFArrayCreate(kCFAllocatorDefault, reinterpret_cast<const void**>(names), count,
                                    &kCFTypeArrayCallBacks);
        for (int i = 0; i < count; ++i) CFRelease(names[i]);
        return noErr;
    }
    // ---- scheduled parameters: AUBase's, within the reserved capacity (see the header comment) -----------------
    OSStatus ScheduleParameter(const AudioUnitParameterEvent* events, UInt32 count) AUSDK_RTSAFE override {
        if (!events && count > 0) return kAudio_ParamError;
        auto& list = GetParamEventList();
        // An empty list starts a cycle (AUBase empties it after every DoRender). If the last cycle never reached Render
        // (DoRender refused it), its values are still in the book: applied now, before this cycle's events.
        if (list.empty()) settle();
        for (UInt32 i = 0; i < count; ++i) {
            const AudioUnitParameterEvent& e = events[i];   // NOLINT subscript
            if (e.eventType != kParameterEvent_Immediate) continue;   // a ramp: see the header comment
            const UInt32 off = e.eventValues.immediate.bufferOffset;   // NOLINT union
            const AudioUnitParameterValue v = e.eventValues.immediate.value;   // NOLINT union
            const bool ours = e.scope == kAudioUnitScope_Global && e.element == 0 && e.parameter < kNumParams;
            if (!ours) {                                // not a Gyre parameter: AUBase's handling, within the reserve
                if (list.size() < list.capacity()) Base::ScheduleParameter(&e, 1);
                continue;
            }
            if (AudioUnitParameterEvent* q = sched_.find(list, e.parameter, off)) {
                q->eventValues.immediate.value = v;     // NOLINT union: the same parameter and offset, the later value
            } else if (list.size() < list.capacity()) {
                list.push_back(e);                      // AUBase's slicing applies it at its offset
                sched_.queued(e.parameter, off, list.size() - 1);
            } else {
                // past the reserve: applied at once (as AUBase does for every immediate event when it is scheduled)
                Globals()->SetParameter(e.parameter, v);
            }
            sched_.requested(e.parameter, off, v, host_writes_[e.parameter].load(std::memory_order_acquire));
        }
        return noErr;
    }
    // A write by the host, from any thread: AUBase's, and counted, so that a scheduled value not yet applied does not
    // overwrite it later (settle(), the header comment)
    OSStatus SetParameter(AudioUnitParameterID id, AudioUnitScope scope, AudioUnitElement element,
                          AudioUnitParameterValue value, UInt32 offset) AUSDK_RTSAFE override {
        const OSStatus r = Base::SetParameter(id, scope, element, value, offset);
        if (r == noErr && scope == kAudioUnitScope_Global && element == 0 && id < kNumParams)
            host_writes_[id].fetch_add(1, std::memory_order_release);
        return r;
    }
    // AUBase's render (its slices set the queued events per slice), then each scheduled parameter's last requested
    // value (the header comment): a no-op for one the slices applied. An empty list on entry means any values left in
    // the book are from a cycle DoRender refused, with no event scheduled since: applied before this render.
    OSStatus Render(AudioUnitRenderActionFlags& flags, const AudioTimeStamp& ts, UInt32 frames) AUSDK_RTSAFE override {
        if (GetParamEventList().empty()) settle();
        const OSStatus r = Base::Render(flags, ts, frames);
        settle();                                       // AUBase clears its event list after this render too
        return r;
    }

    // Our key next to AUBase's: marks a state as #114's layout (map_params.h, "saved state").
    OSStatus SaveState(CFPropertyListRef* outData) override {
        const OSStatus r = Base::SaveState(outData);
        if (r != noErr || !outData || !*outData || CFGetTypeID(*outData) != CFDictionaryGetTypeID()) return r;
        auto* dict = static_cast<CFMutableDictionaryRef>(const_cast<void*>(*outData));   // AUBase made it mutable
        const SInt32 version = kAUStateVersion;
        CFNumberRef num = CFNumberCreate(kCFAllocatorDefault, kCFNumberSInt32Type, &version);
        CFStringRef key = CFStringCreateWithCString(kCFAllocatorDefault, kAUStateKey, kCFStringEncodingUTF8);
        CFDictionarySetValue(dict, key, num);
        CFRelease(key);
        CFRelease(num);
        return r;
    }
    // Every parameter starts from its default, so the restored state does not depend on what was set before; a state
    // without our key is from before #114 (the 12AX7 plugin) and loads on the 12AX7 path (set before AUBase restores,
    // so its PresentPreset notification already sees the final Valve). Restored values are sanitized (a preset can
    // hold NaN or any float). If AUBase refuses the state, or throws while decoding it (AUBase::GetScope on a bad
    // scope), the previous values come back. The parameter store is shared with render, so the restore is bracketed
    // by restore_seq_ (odd while it runs; RestoreScope ends it on every exit): render publishes nothing meanwhile, and
    // publishes the final values at its next slice. RestoreState itself does not push to the engine.
    OSStatus RestoreState(CFPropertyListRef plist) override {
        bool ours = false;
        if (plist && CFGetTypeID(plist) == CFDictionaryGetTypeID()) {
            CFStringRef key = CFStringCreateWithCString(kCFAllocatorDefault, kAUStateKey, kCFStringEncodingUTF8);
            ours = CFDictionaryContainsKey(static_cast<CFDictionaryRef>(plist), key);
            CFRelease(key);
        }
        RestoreScope scope(*this);
        for (AudioUnitParameterID id = 0; id < kNumParams; ++id)
            Globals()->SetParameter(id, AudioUnitParameterValue(default_plain(id)));
        if (!ours) Globals()->SetParameter(kValve, AudioUnitParameterValue(kValveLegacy));
        const OSStatus r = Base::RestoreState(plist);   // may throw: ~RestoreScope rolls back
        if (r != noErr) return r;                         // ~RestoreScope rolls back
        for (AudioUnitParameterID id = 0; id < kNumParams; ++id) {
            Globals()->SetParameter(id, AudioUnitParameterValue(sanitize_plain(id, double(Globals()->GetParameter(id)))));
            host_writes_[id].fetch_add(1, std::memory_order_release);   // the preset wins over a pending request
        }
        scope.commit();
        return r;
    }

    // ---- factory presets (#144, map_presets.h) ---------------------------------------------------------------
    OSStatus GetPresets(CFArrayRef* outData) const override {
        if (!outData) return noErr;                     // asking whether there are any
        // the array holds pointers to the static AUPresets (no callbacks: nothing is retained or released)
        CFMutableArrayRef a = CFArrayCreateMutable(kCFAllocatorDefault, kNumPresets, nullptr);
        for (int i = 0; i < kNumPresets; ++i) CFArrayAppendValue(a, &factory_presets()[i]);
        *outData = a;
        return noErr;
    }
    // main thread (a property set). The parameters change as one, like a restore: render publishes all of them at its
    // next slice, or none while this runs (restore_seq_). Quality, Maths and Bypass keep their values.
    OSStatus NewFactoryPresetSet(const AUPreset& preset) override {
        const SInt32 n = preset.presetNumber;
        if (n < 0 || n >= kNumPresets) return kAudioUnitErr_InvalidPropertyValue;
        {
            RestoreScope scope(*this);
            for (std::uint32_t id : kPresetParamIds) {
                Globals()->SetParameter(id, AudioUnitParameterValue(preset_plain(kPresets[n], id)));
                host_writes_[id].fetch_add(1, std::memory_order_release);   // the preset wins over a pending request
            }
            scope.commit();
        }
        SetAFactoryPresetAsCurrent(factory_presets()[n]);
        // listeners (the host's controls, the editor) learn of the new values; AUBase then announces PresentPreset
        for (std::uint32_t id : kPresetParamIds) {
            AudioUnitParameter p{GetComponentInstance(), id, kAudioUnitScope_Global, 0};
            AUParameterListenerNotify(nullptr, nullptr, &p);
        }
        return noErr;
    }

    // ---- bypass and render -----------------------------------------------------------------------------------
    void SetBypassEffect(bool flag) override {
        Base::SetBypassEffect(flag);
        engine_.set_host_bypass(flag);
    }
    bool ShouldBypassEffect() AUSDK_RTSAFE override { return false; }   // the engine crossfades instead

    OSStatus ProcessBufferLists(AudioUnitRenderActionFlags& flags, const AudioBufferList& inBuffer,
                                AudioBufferList& outBuffer, UInt32 frames) AUSDK_RTSAFE override {
        push_parameters_rt();
        const UInt32 nin = inBuffer.mNumberBuffers, nout = outBuffer.mNumberBuffers;
        const UInt32 nch = nin < nout ? nin : nout;
        if (nch < 1) return noErr;
        const float* in[2] = {nullptr, nullptr};
        float* out[2] = {nullptr, nullptr};
        for (UInt32 c = 0; c < nch && c < 2; ++c) {
            in[c] = static_cast<const float*>(inBuffer.mBuffers[c].mData);    // NOLINT subscript
            out[c] = static_cast<float*>(outBuffer.mBuffers[c].mData);        // NOLINT subscript
            if (!in[c] || !out[c]) return kAudio_ParamError;
        }
        engine_.process(in, out, int(nch < 2 ? nch : 2), int(frames));
        flags &= ~kAudioUnitRenderAction_OutputIsSilence;
        return noErr;
    }

private:
    // the factory presets as AUPresets: built once (main thread, the first instance), never released
    static const AUPreset* factory_presets() {
        static const AUPreset* const presets = [] {
            static AUPreset p[kNumPresets];
            for (int i = 0; i < kNumPresets; ++i)
                p[i] = AUPreset{SInt32(i), CFStringCreateWithCString(kCFAllocatorDefault, kPresets[i].name,
                                                                     kCFStringEncodingUTF8)};
            return p;
        }();
        return presets;
    }
    static void fill(AudioUnitParameterInfo& info, CFStringRef name, AudioUnitParameterUnit unit, const Range& r) {
        FillInParameterName(info, name, false);
        info.unit = unit;
        info.minValue = AudioUnitParameterValue(r.min);
        info.maxValue = AudioUnitParameterValue(r.max);
        info.defaultValue = AudioUnitParameterValue(r.def);
    }
    static void fill_list(AudioUnitParameterInfo& info, CFStringRef name, int count, int def) {
        fill(info, name, kAudioUnitParameterUnit_Indexed, Range{0.0, double(count - 1), double(def)});
    }
    // atomics only; any float (NaN, out of range) lands on a valid value (sanitize_plain)
    void push_parameter(AudioUnitParameterID id, AudioUnitParameterValue raw) AUSDK_RTSAFE {
        if (id >= kNumParams) return;
        const double v = sanitize_plain(id, double(raw));
        switch (id) {
        case kDrive: engine_.set_drive(v); break;
        case kBias: engine_.set_bias(v); break;
        case kOutput: engine_.set_output(v); break;
        case kQuality: engine_.set_quality(int(v)); break;
        case kBypass: engine_.set_bypass(v >= 0.5); break;
        case kValve: engine_.set_valve(int(v)); break;
        case kBias6: engine_.set_bias6(v); break;
        case kMode6: engine_.set_mode6(int(v)); break;
        case kFilter6: engine_.set_filter6(int(v)); break;
        case kMath6: engine_.set_math6(int(v)); break;
        default: break;
        }
    }
    // render thread: a consistent snapshot of the parameter store, or nothing (seqlock reader: a restore was running
    // or ran meanwhile; the engine keeps its targets until the next slice publishes the restored values)
    void push_parameters_rt() AUSDK_RTSAFE {
        const unsigned seq = restore_seq_.load(std::memory_order_acquire);
        if (seq & 1u) return;
        AudioUnitParameterValue v[kNumParams];
        for (AudioUnitParameterID id = 0; id < kNumParams; ++id) v[id] = Globals()->GetParameterRT(id);
        std::atomic_thread_fence(std::memory_order_acquire);
        if (restore_seq_.load(std::memory_order_relaxed) != seq) return;
        for (AudioUnitParameterID id = 0; id < kNumParams; ++id) push_parameter(id, v[id]);
    }
    void push_parameters() {
        for (AudioUnitParameterID id = 0; id < kNumParams; ++id) push_parameter(id, Globals()->GetParameter(id));
    }

    // RestoreState's bracket: odd on entry; on every exit (return or exception) even again, and unless committed the
    // parameter store as it was on entry
    class RestoreScope {
    public:
        explicit RestoreScope(GyreAU& au) : au_(au) {
            for (AudioUnitParameterID id = 0; id < kNumParams; ++id) before_[id] = au_.Globals()->GetParameter(id);
            au_.restore_seq_.fetch_add(1, std::memory_order_relaxed);
            std::atomic_thread_fence(std::memory_order_release);
        }
        ~RestoreScope() {
            if (!committed_)
                for (AudioUnitParameterID id = 0; id < kNumParams; ++id) au_.Globals()->SetParameter(id, before_[id]);
            au_.restore_seq_.fetch_add(1, std::memory_order_release);
        }
        void commit() { committed_ = true; }
        RestoreScope(const RestoreScope&) = delete;
        RestoreScope& operator=(const RestoreScope&) = delete;

    private:
        GyreAU& au_;
        AudioUnitParameterValue before_[kNumParams];
        bool committed_ = false;
    };
    std::atomic<unsigned> restore_seq_{0};             // odd while RestoreState runs (main thread)

    // each parameter scheduled since the last settle() to its last requested value, unless the host has written it since
    // that request, and a new cycle's book. A host write that overlaps this call is unordered with it (the header
    // comment: as AUBase's own slice stores), so the check and the store need not be one atomic step.
    void settle() AUSDK_RTSAFE {
        for (AudioUnitParameterID id = 0; id < kNumParams; ++id) {
            AudioUnitParameterValue v;
            if (sched_.last(id, host_writes_[id].load(std::memory_order_acquire), v)) Globals()->SetParameter(id, v);
        }
        sched_.clear();
    }
    // host writes per parameter (SetParameter, RestoreState); any thread
    std::atomic<std::uint32_t> host_writes_[kNumParams] = {};
    static_assert(std::atomic<std::uint32_t>::is_always_lock_free, "lock-free host-write counts");

    // Render-thread bookkeeping of one render cycle's scheduled events (ScheduleParameter and Render run on the render
    // thread, as AUBase's own event list assumes). Per parameter: its last requested event, queued or overflowed (the
    // largest offset; at an equal offset the later call) with the host-write count when it was requested, and where its
    // events sit in AUBase's list (valid until the render sorts it; settle() clears the book after). Fixed size, no
    // allocation.
    struct ScheduleBook {
        using Event = AudioUnitParameterEvent;
        bool any[kNumParams] = {}, in_list[kNumParams] = {};
        UInt32 off[kNumParams] = {};
        AudioUnitParameterValue val[kNumParams] = {};
        std::uint32_t writes[kNumParams] = {};          // host_writes_ at the kept request
        UInt32 last_off[kNumParams] = {}, max_off[kNumParams] = {};   // the latest queued event's offset, the largest
        std::size_t last_idx[kNumParams] = {};                         // ... and the latest's index in the list
        void requested(AudioUnitParameterID id, UInt32 o, AudioUnitParameterValue v, std::uint32_t w) {
            if (any[id] && o < off[id]) return;         // an earlier offset than the one kept: superseded
            off[id] = o;
            val[id] = v;
            writes[id] = w;
            any[id] = true;
        }
        void queued(AudioUnitParameterID id, UInt32 o, std::size_t idx) {
            if (!in_list[id] || o > max_off[id]) max_off[id] = o;
            last_off[id] = o;
            last_idx[id] = idx;
            in_list[id] = true;
        }
        // the queued event of id at offset o, or null. The usual case (events in time order, or a repeat of the latest)
        // is constant time; an out-of-order offset scans the list (bounded by its reserve).
        template <class List> Event* find(List& list, AudioUnitParameterID id, UInt32 o) {
            if (!in_list[id] || o > max_off[id]) return nullptr;
            if (o == last_off[id]) return &list[last_idx[id]];
            for (std::size_t k = 0; k < list.size(); ++k) {
                Event& q = list[k];
                if (q.eventType == kParameterEvent_Immediate && q.parameter == id && q.scope == kAudioUnitScope_Global &&
                    q.element == 0 && q.eventValues.immediate.bufferOffset == o) {   // NOLINT union
                    last_off[id] = o;
                    last_idx[id] = k;
                    return &q;
                }
            }
            return nullptr;
        }
        // the kept value, if no host write came after its request (w: host_writes_ now)
        bool last(AudioUnitParameterID id, std::uint32_t w, AudioUnitParameterValue& v) const {
            if (!any[id] || w != writes[id]) return false;
            v = val[id];
            return true;
        }
        void clear() {
            for (AudioUnitParameterID id = 0; id < kNumParams; ++id) any[id] = in_list[id] = false;
        }
    };
    ScheduleBook sched_;
    Engine engine_;
    std::mutex ui_mu_;                                  // the UI-state property (main thread; never the render thread)
    std::string ui_state_;
};

}  // namespace mapvs

using GyreAU = mapvs::GyreAU;
AUSDK_COMPONENT_ENTRY(ausdk::AUBaseFactory, GyreAU)

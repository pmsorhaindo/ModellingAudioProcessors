/* null_au.cpp -- offline render through the installed AU (AudioComponent API) against the direct core (#22).
 *
 * Finds the component by type / subtype / manufacturer (map_identity.h, via CMake), so it tests the bundle that
 * the system registered (install it to ~/Library/Audio/Plug-Ins/Components first). Then:
 *   1. null: parameters set before AudioUnitInitialize, render in varying blocks, compare to the reference
 *   2. live: switch the quality and the bias, then the valve, while rendering; the latency property stays the rate's
 *      constant (the engine pads every stage to it), the tail-time property follows the running valve once adopted
 *   2b. AudioUnitScheduleParameters: 100 Valve events (more than AUBase's own reserve of 24) and a ramp, then 1100
 *      events (more than the wrapper's reserve): no allocation, lock or listed syscall in the call or in the render
 *      after it (rt_hooks.cpp), the last value wins; and two Drive points in one render (1 at frame 0, 8 at frame 128)
 *      take effect at their offsets: the output nulls exactly against an Engine given the same two slices; past the
 *      reserve the last value requested per parameter is kept (a final overflowed Valve wins over earlier queued
 *      ones; a later queued one wins over an earlier overflowed one)
 *   2d. lone immediate events of Output, Bias, 6AS6 Mode, Bias and Filter at offsets above 0 take effect at their
 *      offsets on each valve (exact null against an Engine given the same slices, #194), and one past the render's
 *      length is kept; 2e. events of a cycle DoRender refuses are kept and run from the next render; 2f. of many
 *      events of one parameter at one offset, the last scheduled wins in the render and in the store
 *   3. saved state (#114): ClassInfo round-trips every value of both paths; a rejected ClassInfo, and one whose decoding
 *      throws inside AUBase (a bad scope in the data), change nothing and leave render publishing parameters; a
 *      ClassInfo without our key (pre-#114) loads on the 12AX7 path with the 6AS6 values at their defaults, and a
 *      PresentPreset listener already sees the 12AX7 Valve; NaN / out-of-range values in a preset are sanitized
 * Exit status 0 only if the null is exact (max abs diff 0) and the live and state checks pass.
 *
 *   map_null_au [--fs 48000] [--quality 1] [--drive 2] [--bias 1.25] [--output 1.25] [--seconds 2]
 *               [--valve 1] [--bias6 0.3] [--mode6 0] [--filter6 0] [--math6 0]
 */
#include "null_common.h"

#include <AudioToolbox/AudioToolbox.h>

#include <chrono>
#include <thread>

extern "C" {                                            // rt_hooks.cpp (linked dylib)
void map_rt_arm(bool on);
long map_rt_count();
void map_rt_clear();
const char* map_rt_last();
}

using namespace nulltest;

namespace {

float g_valve_at_preset = -1.0f;                        // Valve when kAudioUnitProperty_PresentPreset was announced
void on_property(void*, AudioUnit au, AudioUnitPropertyID id, AudioUnitScope, AudioUnitElement) {
    if (id == kAudioUnitProperty_PresentPreset) {
        AudioUnitParameterValue v = -1.0f;
        AudioUnitGetParameter(au, mapvs::kValve, kAudioUnitScope_Global, 0, &v);
        g_valve_at_preset = v;
    }
}
double tail_property(AudioUnit au) {
    Float64 t = -1.0;
    UInt32 size = sizeof t;
    AudioUnitGetProperty(au, kAudioUnitProperty_TailTime, kAudioUnitScope_Global, 0, &t, &size);
    return t;
}


OSType fourcc(const char* s) {
    return OSType((std::uint32_t(std::uint8_t(s[0])) << 24) | (std::uint32_t(std::uint8_t(s[1])) << 16) |
                  (std::uint32_t(std::uint8_t(s[2])) << 8) | std::uint32_t(std::uint8_t(s[3])));
}

struct Input {
    const std::vector<float>* ch[2];
    std::size_t pos = 0;
};

OSStatus input_proc(void* ref, AudioUnitRenderActionFlags*, const AudioTimeStamp*, UInt32, UInt32 frames,
                    AudioBufferList* io) {
    auto* in = static_cast<Input*>(ref);
    for (UInt32 c = 0; c < io->mNumberBuffers && c < 2; ++c) {
        const std::vector<float>& src = *in->ch[c];
        if (!io->mBuffers[c].mData) return kAudio_ParamError;
        auto* dst = static_cast<float*>(io->mBuffers[c].mData);
        for (UInt32 i = 0; i < frames; ++i) {
            const std::size_t k = in->pos + i;
            dst[i] = k < src.size() ? src[k] : 0.0f;
        }
    }
    return noErr;
}

#define CHECK(x)                                                                                    \
    do {                                                                                            \
        const OSStatus st_ = (x);                                                                   \
        if (st_ != noErr) { std::fprintf(stderr, "FAIL %s: %d\n", #x, int(st_)); return 1; }        \
    } while (0)

struct Abl2 {                                           // an AudioBufferList with room for 2 buffers
    UInt32 mNumberBuffers;
    AudioBuffer mBuffers[2];
};

double latency_property(AudioUnit au) {
    Float64 lat = -1.0;
    UInt32 size = sizeof lat;
    AudioUnitGetProperty(au, kAudioUnitProperty_Latency, kAudioUnitScope_Global, 0, &lat, &size);
    return lat;
}

int render(AudioUnit au, Input& in, std::vector<float>& oL, std::vector<float>& oR, std::size_t n,
           double sample_time0, bool realtime_pace) {
    std::size_t pos = 0, k = 0;
    while (pos < n) {
        UInt32 frames = UInt32(block_pattern()[k++ % block_pattern().size()]);
        if (pos + frames > n) frames = UInt32(n - pos);
        Abl2 abl{};
        abl.mNumberBuffers = 2;
        for (int c = 0; c < 2; ++c) {
            abl.mBuffers[c].mNumberChannels = 1;
            abl.mBuffers[c].mDataByteSize = frames * sizeof(float);
            abl.mBuffers[c].mData = (c == 0 ? oL.data() : oR.data()) + pos;
        }
        AudioTimeStamp ts{};
        ts.mFlags = kAudioTimeStampSampleTimeValid;
        ts.mSampleTime = sample_time0 + double(pos);
        in.pos = pos;
        AudioUnitRenderActionFlags flags = 0;
        CHECK(AudioUnitRender(au, &flags, &ts, 0, frames, reinterpret_cast<AudioBufferList*>(&abl)));
        pos += frames;
        if (realtime_pace) std::this_thread::sleep_for(std::chrono::microseconds(500));
    }
    return 0;
}

float get_param(AudioUnit au, AudioUnitParameterID id) {
    AudioUnitParameterValue v = -1.0f;
    AudioUnitGetParameter(au, id, kAudioUnitScope_Global, 0, &v);
    return v;
}

// ClassInfo with one parameter's value replaced (the AUBase data blob: scope, element, count, then id / value pairs,
// big endian) and our key removed or kept
CFPropertyListRef edit_state(CFPropertyListRef src, bool drop_key, AudioUnitParameterID id, float value) {
    CFMutableDictionaryRef d = CFDictionaryCreateMutableCopy(kCFAllocatorDefault, 0, static_cast<CFDictionaryRef>(src));
    if (drop_key) {
        CFStringRef key = CFStringCreateWithCString(kCFAllocatorDefault, mapvs::kAUStateKey, kCFStringEncodingUTF8);
        CFDictionaryRemoveValue(d, key);
        CFRelease(key);
    }
    auto* data = static_cast<CFDataRef>(CFDictionaryGetValue(d, CFSTR(kAUPresetDataKey)));
    if (data) {
        CFMutableDataRef m = CFDataCreateMutableCopy(kCFAllocatorDefault, 0, data);
        UInt8* p = CFDataGetMutableBytePtr(m);
        const CFIndex n = CFDataGetLength(m);
        auto rd = [&](CFIndex at) { std::uint32_t x; std::memcpy(&x, p + at, 4); return CFSwapInt32BigToHost(x); };
        CFIndex at = 0;
        while (at + 12 <= n) {
            const std::uint32_t scope = rd(at), count = rd(at + 8);
            at += 12;
            for (std::uint32_t k = 0; k < count && at + 8 <= n; ++k, at += 8) {
                if (scope == kAudioUnitScope_Global && rd(at) == id) {
                    std::uint32_t bits;
                    std::memcpy(&bits, &value, 4);
                    bits = CFSwapInt32HostToBig(bits);
                    std::memcpy(p + at + 4, &bits, 4);
                }
            }
        }
        CFDictionarySetValue(d, CFSTR(kAUPresetDataKey), m);
        CFRelease(m);
    }
    return d;
}

// one render of `frames` (<= 4096) from input position `pos` into oL / oR at `pos`
OSStatus render_once(AudioUnit au, Input& in, std::vector<float>& oL, std::vector<float>& oR, std::size_t pos,
                     UInt32 frames, double sample_time) {
    Abl2 abl{};
    abl.mNumberBuffers = 2;
    for (int c = 0; c < 2; ++c) {
        abl.mBuffers[c].mNumberChannels = 1;
        abl.mBuffers[c].mDataByteSize = frames * sizeof(float);
        abl.mBuffers[c].mData = (c == 0 ? oL.data() : oR.data()) + pos;
    }
    AudioTimeStamp ts{};
    ts.mFlags = kAudioTimeStampSampleTimeValid;
    ts.mSampleTime = sample_time;
    in.pos = pos;
    AudioUnitRenderActionFlags flags = 0;
    return AudioUnitRender(au, &flags, &ts, 0, frames, reinterpret_cast<AudioBufferList*>(&abl));
}

// one parameter of an Engine as the wrapper pushes it (sanitized)
void set_param(mapvs::Engine& e, AudioUnitParameterID id, double raw) {
    const double v = mapvs::sanitize_plain(id, raw);
    switch (id) {
    case mapvs::kDrive: e.set_drive(v); break;
    case mapvs::kBias: e.set_bias(v); break;
    case mapvs::kOutput: e.set_output(v); break;
    case mapvs::kQuality: e.set_quality(int(v)); break;
    case mapvs::kBypass: e.set_bypass(v >= 0.5); break;
    case mapvs::kValve: e.set_valve(int(v)); break;
    case mapvs::kBias6: e.set_bias6(v); break;
    case mapvs::kMode6: e.set_mode6(int(v)); break;
    case mapvs::kMath6: e.set_math6(int(v)); break;
    case mapvs::kFilter6: e.set_filter6(int(v)); break;
    default: break;
    }
}
// an Engine with the AU's current parameter values
void set_from_au(AudioUnit au, mapvs::Engine& e) {
    for (AudioUnitParameterID id = 0; id < mapvs::kNumParams; ++id) set_param(e, id, double(get_param(au, id)));
}

}  // namespace

int main(int argc, char** argv) {
    Settings s;
    parse_args(argc, argv, s);
    // the AU's parameters are float: the reference uses the values the AU actually receives
    s.drive = double(float(s.drive));
    s.bias = double(float(s.bias));
    s.output = double(float(s.output));
    s.bias6 = double(float(s.bias6));

    AudioComponentDescription desc{fourcc(MAP_TEST_AU_TYPE), fourcc(MAP_TEST_AU_SUBTYPE),
                                   fourcc(MAP_TEST_AU_MANUFACTURER), 0, 0};
    AudioComponent comp = AudioComponentFindNext(nullptr, &desc);
    if (!comp) { std::fprintf(stderr, "FAIL: component %s %s %s not registered\n", MAP_TEST_AU_TYPE,
                              MAP_TEST_AU_SUBTYPE, MAP_TEST_AU_MANUFACTURER); return 1; }
    CFStringRef cfname = nullptr;
    AudioComponentCopyName(comp, &cfname);
    char name[256] = "?";
    if (cfname) { CFStringGetCString(cfname, name, sizeof name, kCFStringEncodingUTF8); CFRelease(cfname); }
    AudioUnit au = nullptr;
    CHECK(AudioComponentInstanceNew(comp, &au));

    AudioStreamBasicDescription fmt{};
    fmt.mSampleRate = s.fs;
    fmt.mFormatID = kAudioFormatLinearPCM;
    fmt.mFormatFlags = kAudioFormatFlagsNativeFloatPacked | kAudioFormatFlagIsNonInterleaved;
    fmt.mBytesPerPacket = 4;
    fmt.mFramesPerPacket = 1;
    fmt.mBytesPerFrame = 4;
    fmt.mChannelsPerFrame = 2;
    fmt.mBitsPerChannel = 32;
    CHECK(AudioUnitSetProperty(au, kAudioUnitProperty_StreamFormat, kAudioUnitScope_Input, 0, &fmt, sizeof fmt));
    CHECK(AudioUnitSetProperty(au, kAudioUnitProperty_StreamFormat, kAudioUnitScope_Output, 0, &fmt, sizeof fmt));
    UInt32 maxf = 4096;
    CHECK(AudioUnitSetProperty(au, kAudioUnitProperty_MaximumFramesPerSlice, kAudioUnitScope_Global, 0, &maxf,
                               sizeof maxf));
    std::vector<float> L, R;
    make_signal(s, L, R);
    Input in{{&L, &R}, 0};
    AURenderCallbackStruct cb{input_proc, &in};
    CHECK(AudioUnitSetProperty(au, kAudioUnitProperty_SetRenderCallback, kAudioUnitScope_Input, 0, &cb, sizeof cb));
    CHECK(AudioUnitSetParameter(au, mapvs::kDrive, kAudioUnitScope_Global, 0, float(s.drive), 0));
    CHECK(AudioUnitSetParameter(au, mapvs::kBias, kAudioUnitScope_Global, 0, float(s.bias), 0));
    CHECK(AudioUnitSetParameter(au, mapvs::kOutput, kAudioUnitScope_Global, 0, float(s.output), 0));
    CHECK(AudioUnitSetParameter(au, mapvs::kQuality, kAudioUnitScope_Global, 0, float(s.quality), 0));
    CHECK(AudioUnitSetParameter(au, mapvs::kValve, kAudioUnitScope_Global, 0, float(s.valve), 0));
    CHECK(AudioUnitSetParameter(au, mapvs::kBias6, kAudioUnitScope_Global, 0, float(s.bias6), 0));
    CHECK(AudioUnitSetParameter(au, mapvs::kMode6, kAudioUnitScope_Global, 0, float(s.mode6), 0));
    CHECK(AudioUnitSetParameter(au, mapvs::kFilter6, kAudioUnitScope_Global, 0, float(s.filter6), 0));
    CHECK(AudioUnitSetParameter(au, mapvs::kMath6, kAudioUnitScope_Global, 0, float(s.math6), 0));
    CHECK(AudioUnitInitialize(au));
    CHECK(AudioUnitAddPropertyListener(au, kAudioUnitProperty_PresentPreset, on_property, nullptr));

    // 1. null
    std::vector<float> pL(L.size()), pR(R.size()), rL, rR;
    if (render(au, in, pL, pR, L.size(), 0.0, false)) return 1;
    int ref_latency = 0;
    if (!reference(s, L, R, rL, rR, ref_latency)) { std::fprintf(stderr, "FAIL: reference prepare\n"); return 1; }
    const int reported = mapvs::Engine::reported_latency_for(s.fs), pad = reported - ref_latency;
    const Diff dl = compare(pL, delayed(rL, pad)), dr = compare(pR, delayed(rR, pad));
    const double lat = latency_property(au);
    std::printf("AU \"%s\" (%s %s %s)\n", name, MAP_TEST_AU_TYPE, MAP_TEST_AU_SUBTYPE, MAP_TEST_AU_MANUFACTURER);
    std::printf("settings: %s, drive %.6g, output %.6g, %zu samples (%.3g s), stereo, float32, blocks cycling "
                "1..4096\n", describe(s).c_str(), s.drive, s.output, L.size(), s.seconds);
    std::printf("latency: AU property %.9g s = %.3f samples = the rate's constant %d = core %d + pad %d\n", lat, lat * s.fs,
                reported, ref_latency, pad);
    std::printf("null L: max abs diff %.3g (at %zu, ref peak %.4g), nonfinite %zu\n", dl.max_abs, dl.at, dl.peak_ref,
                dl.nonfinite);
    std::printf("null R: max abs diff %.3g (at %zu, ref peak %.4g), nonfinite %zu\n", dr.max_abs, dr.at, dr.peak_ref,
                dr.nonfinite);
    bool ok = dl.max_abs == 0.0 && dr.max_abs == 0.0 && dl.nonfinite == 0 && dr.nonfinite == 0 &&
              std::lround(lat * s.fs) == reported;

    // 2. live quality and bias change, then the valve, while rendering (realtime-paced so the engine's worker runs)
    const int target_q = s.quality == mapvs::kHQ ? mapvs::kEco : mapvs::kHQ;
    const int other_valve = s.valve == mapvs::k6AS6 ? mapvs::k12AX7 : mapvs::k6AS6;
    const std::size_t nlive = std::size_t(0.25 * s.fs);
    std::vector<float> qL(nlive), qR(nlive);
    double t0 = double(L.size());
    for (int step = 0; step < 2; ++step) {
        if (step == 0) {
            CHECK(AudioUnitSetParameter(au, mapvs::kQuality, kAudioUnitScope_Global, 0, float(target_q), 0));
            CHECK(AudioUnitSetParameter(au, mapvs::kBias, kAudioUnitScope_Global, 0, 1.5f, 0));
        } else {
            CHECK(AudioUnitSetParameter(au, mapvs::kValve, kAudioUnitScope_Global, 0, float(other_valve), 0));
        }
        if (render(au, in, qL, qR, nlive, t0, true)) return 1;
        t0 += double(nlive);
        const int valve = step == 0 ? s.valve : other_valve;
        // the tail time follows the running valve (0.2 s / 0.8 s) once the switch is adopted; the latency never moves
        bool constant = std::lround(latency_property(au) * s.fs) == reported;
        for (int k = 0; k < 40 && tail_property(au) != mapvs::tail_seconds(valve); ++k) {
            if (render(au, in, qL, qR, std::size_t(0.02 * s.fs), t0, true)) return 1;
            t0 += 0.02 * s.fs;
            constant = constant && std::lround(latency_property(au) * s.fs) == reported;
        }
        const bool adopted = tail_property(au) == mapvs::tail_seconds(valve);
        std::size_t bad = 0;
        for (std::size_t i = 0; i < nlive; ++i) bad += !std::isfinite(qL[i]) || !std::isfinite(qR[i]);
        std::printf("live: quality -> %s, bias -> 1.5%s%s: latency property %.3f samples (the rate's constant %d "
                    "throughout: %s), running valve %s, nonfinite %zu\n",
                    quality_name(target_q), step ? ", valve -> " : "", step ? valve_name(valve) : "",
                    latency_property(au) * s.fs, reported, constant ? "yes" : "NO", adopted ? "adopted" : "NOT adopted", bad);
        ok = ok && constant && adopted && bad == 0;
    }

    // 2b. scheduled parameters: more events than AUBase's own reserve (24), then more than the wrapper's (1024); Valve
    // alternating and ending on the other valve (where step 1 left it), plus a Drive ramp (dropped: AUBase sets nothing for ramps)
    for (std::size_t nev : {std::size_t(100), std::size_t(1100)}) {
        std::vector<AudioUnitParameterEvent> ev(nev + 1);
        for (std::size_t k = 0; k < nev; ++k) {
            ev[k] = AudioUnitParameterEvent{};
            ev[k].scope = kAudioUnitScope_Global;
            ev[k].element = 0;
            ev[k].parameter = mapvs::kValve;
            ev[k].eventType = kParameterEvent_Immediate;
            // distinct offsets (one queued event per parameter and offset, #194), so that 1100 events overflow the
            // reserve; those at 512 and later are past the render, kept by the last-value rule
            ev[k].eventValues.immediate.bufferOffset = UInt32(k);
            ev[k].eventValues.immediate.value = float(k % 2 == 0 ? s.valve : other_valve);
        }
        AudioUnitParameterEvent& ramp = ev[nev];
        ramp = AudioUnitParameterEvent{};
        ramp.scope = kAudioUnitScope_Global;
        ramp.parameter = mapvs::kDrive;
        ramp.eventType = kParameterEvent_Ramped;
        ramp.eventValues.ramp.startBufferOffset = 0;
        ramp.eventValues.ramp.durationInFrames = 256;
        ramp.eventValues.ramp.startValue = 0.0f;
        ramp.eventValues.ramp.endValue = 7.0f;
        std::vector<float> zL(512), zR(512);
        // render once unarmed (first-call setup in AudioToolbox), then the scheduled cycle armed
        if (render(au, in, zL, zR, zL.size(), t0, false)) return 1;
        t0 += double(zL.size());
        map_rt_clear();
        map_rt_arm(true);
        const OSStatus st = AudioUnitScheduleParameters(au, ev.data(), UInt32(ev.size()));
        const long in_call = map_rt_count();
        Abl2 abl{};
        abl.mNumberBuffers = 2;
        for (int c = 0; c < 2; ++c) {
            abl.mBuffers[c].mNumberChannels = 1;
            abl.mBuffers[c].mDataByteSize = 512 * sizeof(float);
            abl.mBuffers[c].mData = (c == 0 ? zL.data() : zR.data());
        }
        AudioTimeStamp ts{};
        ts.mFlags = kAudioTimeStampSampleTimeValid;
        ts.mSampleTime = t0;
        in.pos = 0;
        AudioUnitRenderActionFlags flags = 0;
        const OSStatus rr = AudioUnitRender(au, &flags, &ts, 0, 512, reinterpret_cast<AudioBufferList*>(&abl));
        map_rt_arm(false);
        t0 += 512.0;
        const long total = map_rt_count();
        const bool last = std::lround(get_param(au, mapvs::kValve)) == other_valve && get_param(au, mapvs::kDrive) == float(s.drive);
        std::printf("AudioUnitScheduleParameters, %zu Valve events + a Drive ramp: status %d / render %d, hooked calls in "
                    "the call %ld, in call + render %ld %s; last Valve kept, the ramp set nothing (Drive %g): %s\n", nev,
                    int(st), int(rr), in_call, total, map_rt_last(), double(get_param(au, mapvs::kDrive)), last ? "yes" : "NO");
        ok = ok && st == noErr && rr == noErr && total == 0 && last;
    }

    // 2b'. past the reserve, the last value requested per parameter is the one kept. Offsets are distinct (one queued
    // event per parameter and offset, #194), so the events past the 1024th overflow; those at 512 and later are past
    // the render, kept by the last-value rule:
    //   (i)  1099 events select this valve (offsets 0-1098; 1024 queued, the rest overflowed), the 1100th, overflowed,
    //        the other at 1099: the other valve is kept and adopted (the reviewer's case, PR #160 round 2);
    //   (ii) 1023 queued events of this valve (offsets 0-1022), the 1024th the other valve at 1100, then an overflowed
    //        event of this valve at 1050: the queued later one is kept.
    for (int which = 0; which < 2; ++which) {
        // start from the engine running this valve, so that adopting the other one below means something
        CHECK(AudioUnitSetParameter(au, mapvs::kValve, kAudioUnitScope_Global, 0, float(s.valve), 0));
        {
            std::vector<float> wL(std::size_t(0.02 * s.fs)), wR(wL.size());
            for (int k = 0; k < 40 && tail_property(au) != mapvs::tail_seconds(s.valve); ++k) {
                if (render(au, in, wL, wR, wL.size(), t0, true)) return 1;
                t0 += double(wL.size());
            }
            if (tail_property(au) != mapvs::tail_seconds(s.valve)) { std::fprintf(stderr, "FAIL: settle\n"); return 1; }
        }
        std::vector<AudioUnitParameterEvent> ev(which == 0 ? 1100 : 1025);
        for (std::size_t k = 0; k < ev.size(); ++k) {
            ev[k] = AudioUnitParameterEvent{};
            ev[k].scope = kAudioUnitScope_Global;
            ev[k].parameter = mapvs::kValve;
            ev[k].eventType = kParameterEvent_Immediate;
            ev[k].eventValues.immediate.bufferOffset = UInt32(k);
            ev[k].eventValues.immediate.value = float(s.valve);
        }
        if (which == 0) {
            ev.back().eventValues.immediate.value = float(other_valve);      // at 1099, overflowed
        } else {
            ev[1023].eventValues.immediate.bufferOffset = 1100;        // still queued (the 1024th)
            ev[1023].eventValues.immediate.value = float(other_valve);
            ev.back().eventValues.immediate.bufferOffset = 1050;       // past the reserve, earlier than 1100
        }
        std::vector<float> zL(512), zR(512);
        map_rt_clear();
        map_rt_arm(true);
        const OSStatus st = AudioUnitScheduleParameters(au, ev.data(), UInt32(ev.size()));
        const OSStatus rr = render_once(au, in, zL, zR, 0, 512, t0);
        map_rt_arm(false);
        t0 += 512.0;
        const long hooked = map_rt_count();
        const bool kept = std::lround(get_param(au, mapvs::kValve)) == other_valve;
        std::vector<float> wL(std::size_t(0.02 * s.fs)), wR(wL.size());
        for (int k = 0; k < 40 && tail_property(au) != mapvs::tail_seconds(other_valve); ++k) {
            if (render(au, in, wL, wR, wL.size(), t0, true)) return 1;
            t0 += double(wL.size());
        }
        const bool adopted = tail_property(au) == mapvs::tail_seconds(other_valve);
        std::printf("scheduled past the reserve, %s: status %d / render %d, hooked calls %ld, Valve after the render %s "
                    "(want %s), adopted: %s\n",
                    which == 0 ? "1099 x this valve then the other at offset 1099 (overflowed)"
                               : "the other valve queued at offset 1100, this one overflowed at 1050",
                    int(st), int(rr), hooked, valve_name(int(std::lround(get_param(au, mapvs::kValve)))),
                    valve_name(other_valve), adopted ? "yes" : "NO");
        ok = ok && st == noErr && rr == noErr && hooked == 0 && kept && adopted;
    }

    // 2c. immediate events take effect at their buffer offsets (AUBase's slices): Drive 1 at frame 0, 8 and a Maths change at 128
    {
        CHECK(AudioUnitSetParameter(au, mapvs::kDrive, kAudioUnitScope_Global, 0, 1.0f, 0));
        AudioUnitUninitialize(au);
        CHECK(AudioUnitInitialize(au));                 // a fresh engine at the current parameters
        mapvs::Engine ref;                              // the same, by hand
        set_from_au(au, ref);
        if (!ref.prepare(s.fs)) { std::fprintf(stderr, "FAIL: reference engine\n"); return 1; }
        AudioUnitParameterEvent events[3] = {};
        for (int k = 0; k < 2; ++k) {
            events[k].scope = kAudioUnitScope_Global;
            events[k].parameter = mapvs::kDrive;
            events[k].eventType = kParameterEvent_Immediate;
            events[k].eventValues.immediate.bufferOffset = k ? 128u : 0u;
            events[k].eventValues.immediate.value = k ? 8.0f : 1.0f;
        }
        std::vector<float> aL(1024), aR(1024), eL(1024), eR(1024);
        events[2] = events[1];
        events[2].parameter = mapvs::kMath6;
        events[2].eventValues.immediate.value = float(1 - s.math6);
        CHECK(AudioUnitScheduleParameters(au, events, 3));
        CHECK(render_once(au, in, aL, aR, 0, 512, 0.0));
        CHECK(render_once(au, in, aL, aR, 512, 512, 512.0));   // no events: Drive stays 8
        const float* ri[2] = {L.data(), R.data()};
        float* ro[2] = {eL.data(), eR.data()};
        ref.set_drive(1.0);
        ref.process(ri, ro, 2, 128);
        ref.set_drive(8.0);
        ref.set_math6(1 - s.math6);
        const float* ri2[2] = {L.data() + 128, R.data() + 128};
        float* ro2[2] = {eL.data() + 128, eR.data() + 128};
        ref.process(ri2, ro2, 2, 384);
        const float* ri3[2] = {L.data() + 512, R.data() + 512};
        float* ro3[2] = {eL.data() + 512, eR.data() + 512};
        ref.process(ri3, ro3, 2, 512);
        ref.release();
        const Diff a = compare(aL, eL), b = compare(aR, eR);
        std::printf("scheduled Drive 1 @ frame 0, 8 and a Maths change @ frame 128: AU vs Engine max abs diff "
                    "L %.3g R %.3g\n", a.max_abs, b.max_abs);
        ok = ok && a.max_abs == 0.0 && b.max_abs == 0.0 && a.nonfinite == 0 && a.peak_ref > 0.0 &&
             get_param(au, mapvs::kMath6) == float(1 - s.math6);
        CHECK(AudioUnitSetParameter(au, mapvs::kDrive, kAudioUnitScope_Global, 0, float(s.drive), 0));
        t0 = 1024.0;
    }

    // 2d. lone immediate events of the other parameters at offsets above 0 (#194): AUBase writes an immediate event to
    //     the store when it is queued, which applied such an event from frame 0; #192 had fixed only Maths. Output
    //     at 64, 12AX7 Bias at 128, 6AS6 Mode at 192, Bias at 256 and Filter at 320, each alone in its parameter, in a
    //     512-frame render: each takes effect at its offset (exact null against an Engine given the same slices), on
    //     each valve in turn, so each path's own parameters are heard. And a Drive event at 700, past the render's
    //     length, which AUBase's slices never reach: the parameter keeps it and the next render runs it.
    const float valve_before_2d = get_param(au, mapvs::kValve);
    for (int valve : {mapvs::k6AS6, mapvs::k12AX7}) {
        CHECK(AudioUnitSetParameter(au, mapvs::kValve, kAudioUnitScope_Global, 0, float(valve), 0));
        AudioUnitUninitialize(au);
        CHECK(AudioUnitInitialize(au));                 // a fresh engine at the current parameters
        mapvs::Engine ref;
        set_from_au(au, ref);
        if (!ref.prepare(s.fs)) { std::fprintf(stderr, "FAIL: reference engine\n"); return 1; }
        struct Ev { AudioUnitParameterID id; UInt32 off; float value; };
        const float output = get_param(au, mapvs::kOutput), bias = get_param(au, mapvs::kBias),
                    bias6 = get_param(au, mapvs::kBias6);
        const Ev evs[] = {
            {mapvs::kOutput, 64, 0.5f * output},
            {mapvs::kBias, 128, bias > 1.0f ? 0.8f : 1.4f},
            {mapvs::kMode6, 192, float((int(get_param(au, mapvs::kMode6)) + 1) % mapvs::kNumModes6)},
            {mapvs::kBias6, 256, bias6 > 0.4f ? 0.3f : 0.5f},
            {mapvs::kFilter6, 320, float((int(get_param(au, mapvs::kFilter6)) + 1) % mapvs::kNumFilters6)},
            {mapvs::kDrive, 700, get_param(au, mapvs::kDrive) > 4.0f ? 1.0f : 2.0f * get_param(au, mapvs::kDrive)},
        };
        constexpr int ne = int(sizeof evs / sizeof evs[0]);
        AudioUnitParameterEvent events[ne] = {};
        float before[ne];
        for (int k = 0; k < ne; ++k) {
            before[k] = get_param(au, evs[k].id);
            events[k].scope = kAudioUnitScope_Global;
            events[k].parameter = evs[k].id;
            events[k].eventType = kParameterEvent_Immediate;
            events[k].eventValues.immediate.bufferOffset = evs[k].off;
            events[k].eventValues.immediate.value = evs[k].value;
        }
        CHECK(AudioUnitScheduleParameters(au, events, UInt32(ne)));
        std::vector<float> aL(1024), aR(1024), eL(1024), eR(1024);
        CHECK(render_once(au, in, aL, aR, 0, 512, 0.0));
        bool kept = true;
        for (const Ev& v : evs) kept = kept && get_param(au, v.id) == v.value;
        CHECK(render_once(au, in, aL, aR, 512, 512, 512.0));   // no events: the Drive from 700 runs here
        std::size_t from = 0;
        for (int k = 0; k <= ne; ++k) {                 // the same slices by hand; the last runs to the end
            const std::size_t to = k < ne - 1 ? evs[k].off : (k == ne - 1 ? 512 : 1024);
            const float* ri[2] = {L.data() + from, R.data() + from};
            float* ro[2] = {eL.data() + from, eR.data() + from};
            ref.process(ri, ro, 2, int(to - from));
            if (k < ne) set_param(ref, evs[k].id, double(evs[k].value));
            from = to;
        }
        ref.release();
        const Diff a = compare(aL, eL), b = compare(aR, eR);
        std::printf("scheduled lone Output @ 64, Bias @ 128, Mode @ 192, Bias6 @ 256, Filter @ 320 and Drive @ 700 (past "
                    "the 512-frame render, kept: %s), on %s: AU vs Engine max abs diff L %.3g R %.3g\n",
                    kept ? "yes" : "NO", valve_name(int(std::lround(get_param(au, mapvs::kValve)))), a.max_abs, b.max_abs);
        ok = ok && kept && a.max_abs == 0.0 && b.max_abs == 0.0 && a.nonfinite == 0 && b.nonfinite == 0 &&
             a.peak_ref > 0.0;
        for (int k = 0; k < ne; ++k)                    // back to the values before 2d
            CHECK(AudioUnitSetParameter(au, evs[k].id, kAudioUnitScope_Global, 0, before[k], 0));
        t0 = 1024.0;
    }
    CHECK(AudioUnitSetParameter(au, mapvs::kValve, kAudioUnitScope_Global, 0, valve_before_2d, 0));
    AudioUnitUninitialize(au);
    CHECK(AudioUnitInitialize(au));                     // that valve running, settled, for the checks below

    // 2e / 2f (#194 review): two renders by hand against an Engine given the same slices. sched(): the events to
    // schedule before render k (a refused render first if `refuse`); slices: (offset, parameter, value) applied to the
    // reference before the slice that starts at that offset of the 512-frame render.
    struct Set { UInt32 at; AudioUnitParameterID id; float value; };
    auto immediate = [](AudioUnitParameterID id, UInt32 off, float value) {
        AudioUnitParameterEvent e{};
        e.scope = kAudioUnitScope_Global;
        e.parameter = id;
        e.eventType = kParameterEvent_Immediate;
        e.eventValues.immediate.bufferOffset = off;
        e.eventValues.immediate.value = value;
        return e;
    };
    auto null_case = [&](const char* what, const std::vector<AudioUnitParameterEvent>& first,
                         const std::vector<AudioUnitParameterEvent>& before_render, bool refuse,
                         const std::vector<Set>& slices, bool& pass, const std::vector<Set>& direct = {}) -> int {
        AudioUnitUninitialize(au);
        CHECK(AudioUnitInitialize(au));
        mapvs::Engine ref;
        set_from_au(au, ref);
        if (!ref.prepare(s.fs)) { std::fprintf(stderr, "FAIL: reference engine\n"); return 1; }
        float before[mapvs::kNumParams];
        for (AudioUnitParameterID id = 0; id < mapvs::kNumParams; ++id) before[id] = get_param(au, id);
        CHECK(AudioUnitScheduleParameters(au, first.data(), UInt32(first.size())));
        OSStatus refused = noErr;
        if (refuse) {                                   // more frames than MaximumFramesPerSlice: DoRender refuses
            std::vector<float> bL(4097), bR(4097);
            refused = render_once(au, in, bL, bR, 0, 4097, 0.0);
        }
        for (const Set& d : direct)                     // the host's own writes (AudioUnitSetParameter) after it
            CHECK(AudioUnitSetParameter(au, d.id, kAudioUnitScope_Global, 0, d.value, 0));
        if (!before_render.empty())
            CHECK(AudioUnitScheduleParameters(au, before_render.data(), UInt32(before_render.size())));
        std::vector<float> aL(512), aR(512), eL(512), eR(512);
        CHECK(render_once(au, in, aL, aR, 0, 512, 0.0));
        std::size_t from = 0, k = 0;
        while (from < 512) {
            while (k < slices.size() && slices[k].at == from) { set_param(ref, slices[k].id, slices[k].value); ++k; }
            const std::size_t to = k < slices.size() ? slices[k].at : 512;
            const float* ri[2] = {L.data() + from, R.data() + from};
            float* ro[2] = {eL.data() + from, eR.data() + from};
            ref.process(ri, ro, 2, int(to - from));
            from = to;
        }
        ref.release();
        bool kept = true;                               // the store holds each set's last value after the render
        for (const Set& v : slices) {
            float last = v.value;
            for (const Set& w : slices) if (w.id == v.id) last = w.value;
            kept = kept && get_param(au, v.id) == last;
        }
        const Diff a = compare(aL, eL), b = compare(aR, eR);
        const bool ok_case = (!refuse || refused != noErr) && kept && a.max_abs == 0.0 && b.max_abs == 0.0 &&
                             a.nonfinite == 0 && b.nonfinite == 0 && a.peak_ref > 0.0;
        std::printf("%s: %srender refused (%d), last values kept: %s; AU vs Engine max abs diff L %.3g R %.3g: %s\n",
                    what, refuse ? "" : "no ", int(refused), kept ? "yes" : "NO", a.max_abs, b.max_abs,
                    ok_case ? "ok" : "FAIL");
        pass = pass && ok_case;
        for (AudioUnitParameterID id = 0; id < mapvs::kNumParams; ++id)
            CHECK(AudioUnitSetParameter(au, id, kAudioUnitScope_Global, 0, before[id], 0));
        return 0;
    };
    {
        // 2e. a cycle DoRender refuses before Render (4097 frames > MaximumFramesPerSlice; AUBase then clears its
        //     list): its deferred Output @ 64 is kept, and runs from the start of the next valid render, both with no
        //     event scheduled in between and with a lone 6AS6 Bias @ 128 scheduled before that render; unless the host
        //     sets Output itself in between, which then wins (in both cases)
        const float out = get_param(au, mapvs::kOutput) > 1.0f ? 0.6f : 1.7f;
        const float b6 = get_param(au, mapvs::kBias6) > 0.4f ? 0.3f : 0.5f;
        if (null_case("2e. Output @ 64, a refused render, then a render", {immediate(mapvs::kOutput, 64, out)}, {}, true,
                      {{0, mapvs::kOutput, out}}, ok)) return 1;
        if (null_case("2e. Output @ 64, a refused render, then Bias6 @ 128 and a render",
                      {immediate(mapvs::kOutput, 64, out)}, {immediate(mapvs::kBias6, 128, b6)}, true,
                      {{0, mapvs::kOutput, out}, {128, mapvs::kBias6, b6}}, ok)) return 1;
        // ... and the host setting Output itself after the refused render (review round 2): the newer write wins
        const float direct = out > 1.0f ? 0.8f : 1.4f;
        if (null_case("2e. Output @ 64, a refused render, then the host sets Output and renders",
                      {immediate(mapvs::kOutput, 64, out)}, {}, true, {{0, mapvs::kOutput, direct}}, ok,
                      {{0, mapvs::kOutput, direct}})) return 1;
        if (null_case("2e. Output @ 64, a refused render, then the host sets Output, Bias6 @ 128 and a render",
                      {immediate(mapvs::kOutput, 64, out)}, {immediate(mapvs::kBias6, 128, b6)}, true,
                      {{0, mapvs::kOutput, direct}, {128, mapvs::kBias6, b6}}, ok, {{0, mapvs::kOutput, direct}}))
            return 1;
        // 2f. 32 Output events at offset 96 with distinct values, each after a Drive event at 0 that repeats the
        //     current Drive: 64 events, enough for AUBase's unstable sort to reorder equal offsets with this libc++.
        //     The last Output wins from 96, in the render and in the store.
        std::vector<AudioUnitParameterEvent> evs;
        const float drive = get_param(au, mapvs::kDrive);
        float last = 0.0f;
        for (int k = 0; k < 32; ++k) {
            evs.push_back(immediate(mapvs::kDrive, 0, drive));
            last = 0.5f + 0.03f * float(k);
            evs.push_back(immediate(mapvs::kOutput, 96, last));
        }
        if (null_case("2f. 32 Output events @ 96 (and 32 Drive @ 0)", evs, {}, false,
                      {{0, mapvs::kDrive, drive}, {96, mapvs::kOutput, last}}, ok)) return 1;
    }
    AudioUnitUninitialize(au);
    CHECK(AudioUnitInitialize(au));

    // 3. saved state (#114)
    {
        CFPropertyListRef saved = nullptr;
        UInt32 size = sizeof saved;
        CHECK(AudioUnitGetProperty(au, kAudioUnitProperty_ClassInfo, kAudioUnitScope_Global, 0, &saved, &size));
        float values[mapvs::kNumParams];
        for (AudioUnitParameterID id = 0; id < mapvs::kNumParams; ++id) values[id] = get_param(au, id);
        bool has_key = false;
        {
            CFStringRef key = CFStringCreateWithCString(kCFAllocatorDefault, mapvs::kAUStateKey, kCFStringEncodingUTF8);
            has_key = CFDictionaryContainsKey(static_cast<CFDictionaryRef>(saved), key);
            CFRelease(key);
        }
        // round trip, after moving every parameter away
        for (AudioUnitParameterID id = 0; id < mapvs::kNumParams; ++id)
            CHECK(AudioUnitSetParameter(au, id, kAudioUnitScope_Global, 0, float(mapvs::sanitize_plain(id, 1e9)), 0));
        CHECK(AudioUnitSetParameter(au, mapvs::kMath6, kAudioUnitScope_Global, 0, 1.0f - values[mapvs::kMath6], 0));
        CHECK(AudioUnitSetProperty(au, kAudioUnitProperty_ClassInfo, kAudioUnitScope_Global, 0, &saved, sizeof saved));
        bool same = has_key && int(std::lround(values[mapvs::kValve])) == other_valve;
        for (AudioUnitParameterID id = 0; id < mapvs::kNumParams; ++id) same = same && get_param(au, id) == values[id];
        std::printf("ClassInfo round trip after the live path switch (our key present, every value of both paths): %s\n",
                    same ? "yes" : "NO");
        ok = ok && same;

        // a ClassInfo AUBase refuses (another subtype): an error, every value as it was, the running path unchanged.
        // (That render never takes a restore's intermediate values is the restore_seq_ seqlock in map_au.cpp: a race,
        // not reproducible on demand here.)
        {
            CFMutableDictionaryRef wrong = CFDictionaryCreateMutableCopy(kCFAllocatorDefault, 0, static_cast<CFDictionaryRef>(saved));
            const SInt32 bad_subtype = 0x7a7a7a7a;
            CFNumberRef n = CFNumberCreate(kCFAllocatorDefault, kCFNumberSInt32Type, &bad_subtype);
            CFDictionarySetValue(wrong, CFSTR(kAUPresetSubtypeKey), n);
            CFRelease(n);
            CFPropertyListRef wp = wrong;
            const double tail_before = tail_property(au);
            const OSStatus rs = AudioUnitSetProperty(au, kAudioUnitProperty_ClassInfo, kAudioUnitScope_Global, 0, &wp, sizeof wp);
            CFRelease(wrong);
            std::vector<float> zL(std::size_t(0.05 * s.fs)), zR(zL.size());
            if (render(au, in, zL, zR, zL.size(), t0, true)) return 1;
            t0 += double(zL.size());
            bool kept = rs != noErr && tail_property(au) == tail_before;
            for (AudioUnitParameterID id = 0; id < mapvs::kNumParams; ++id) kept = kept && get_param(au, id) == values[id];
            std::printf("rejected ClassInfo (other subtype): error %d, every value and the running %s path kept: %s\n",
                        int(rs), valve_name(other_valve), kept ? "yes" : "NO");
            ok = ok && kept;
        }
        // a ClassInfo whose data names scope 99: AUBase::GetScope throws while decoding it (the dispatcher turns that
        // into an error). Every value comes back, and render still publishes: a Valve change afterwards is adopted.
        {
            CFMutableDictionaryRef bad = CFDictionaryCreateMutableCopy(kCFAllocatorDefault, 0, static_cast<CFDictionaryRef>(saved));
            const UInt8 blob[16] = {0, 0, 0, 99, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0};   // scope 99, element 0, 0 params
            CFDataRef d = CFDataCreate(kCFAllocatorDefault, blob, sizeof blob);
            CFDictionarySetValue(bad, CFSTR(kAUPresetDataKey), d);
            CFRelease(d);
            CFPropertyListRef bp = bad;
            const OSStatus rs = AudioUnitSetProperty(au, kAudioUnitProperty_ClassInfo, kAudioUnitScope_Global, 0, &bp, sizeof bp);
            CFRelease(bad);
            bool kept = rs != noErr;
            for (AudioUnitParameterID id = 0; id < mapvs::kNumParams; ++id) kept = kept && get_param(au, id) == values[id];
            CHECK(AudioUnitSetParameter(au, mapvs::kValve, kAudioUnitScope_Global, 0, float(s.valve), 0));
            std::vector<float> zL(std::size_t(0.02 * s.fs)), zR(zL.size());
            for (int k = 0; k < 40 && tail_property(au) != mapvs::tail_seconds(s.valve); ++k) {
                if (render(au, in, zL, zR, zL.size(), t0, true)) return 1;
                t0 += double(zL.size());
            }
            const bool publishes = tail_property(au) == mapvs::tail_seconds(s.valve);
            CHECK(AudioUnitSetParameter(au, mapvs::kValve, kAudioUnitScope_Global, 0, float(other_valve), 0));
            for (int k = 0; k < 40 && tail_property(au) != mapvs::tail_seconds(other_valve); ++k) {
                if (render(au, in, zL, zR, zL.size(), t0, true)) return 1;
                t0 += double(zL.size());
            }
            std::printf("ClassInfo whose decoding throws (scope 99): error %d, every value kept, render publishes again "
                        "(a Valve change is adopted): %s\n", int(rs), kept && publishes ? "yes" : "NO");
            ok = ok && kept && publishes;
        }

        // pre-#114: no key, and no 6AS6 values (they were never saved); set them away from the defaults first
        CHECK(AudioUnitSetParameter(au, mapvs::kValve, kAudioUnitScope_Global, 0, float(mapvs::k6AS6), 0));
        CHECK(AudioUnitSetParameter(au, mapvs::kBias6, kAudioUnitScope_Global, 0, 0.2f, 0));
        CHECK(AudioUnitSetParameter(au, mapvs::kMode6, kAudioUnitScope_Global, 0, float(mapvs::kT), 0));
        CHECK(AudioUnitSetParameter(au, mapvs::kMath6, kAudioUnitScope_Global, 0, float(mapvs::kExact), 0));
        CFPropertyListRef legacy = edit_state(saved, true, 0xffffffffu, 0.0f);
        // a pre-#114 blob has only IDs 0..4: rename the new IDs to IDs no build defines, which AUBase ignores
        {
            CFMutableDictionaryRef d = const_cast<CFMutableDictionaryRef>(static_cast<CFDictionaryRef>(legacy));
            auto* data = static_cast<CFDataRef>(CFDictionaryGetValue(d, CFSTR(kAUPresetDataKey)));
            CFMutableDataRef m = CFDataCreateMutableCopy(kCFAllocatorDefault, 0, data);
            UInt8* p = CFDataGetMutableBytePtr(m);
            const CFIndex n = CFDataGetLength(m);
            CFIndex at = 0;
            while (at + 12 <= n) {
                std::uint32_t cnt;
                std::memcpy(&cnt, p + at + 8, 4);
                cnt = CFSwapInt32BigToHost(cnt);
                at += 12;
                for (std::uint32_t k = 0; k < cnt && at + 8 <= n; ++k, at += 8) {
                    std::uint32_t id;
                    std::memcpy(&id, p + at, 4);
                    id = CFSwapInt32BigToHost(id);
                    if (id >= std::uint32_t(mapvs::kNumParamsV1)) {
                        const std::uint32_t none = CFSwapInt32HostToBig(1000u + id);
                        std::memcpy(p + at, &none, 4);
                    }
                }
            }
            CFDictionarySetValue(d, CFSTR(kAUPresetDataKey), m);
            CFRelease(m);
        }
        g_valve_at_preset = -1.0f;
        CHECK(AudioUnitSetProperty(au, kAudioUnitProperty_ClassInfo, kAudioUnitScope_Global, 0, &legacy, sizeof legacy));
        bool old = int(std::lround(get_param(au, mapvs::kValve))) == mapvs::k12AX7 &&
                   g_valve_at_preset == float(mapvs::k12AX7) &&
                   get_param(au, mapvs::kBias6) == float(mapvs::kBias6Range.def) &&
                   get_param(au, mapvs::kMode6) == float(mapvs::kMode6Default) &&
                   get_param(au, mapvs::kFilter6) == float(mapvs::kFilter6Default) &&
                   get_param(au, mapvs::kMath6) == float(mapvs::kFast);
        for (AudioUnitParameterID id = 0; id < AudioUnitParameterID(mapvs::kNumParamsV1); ++id)
            old = old && get_param(au, id) == values[id];
        std::printf("pre-#114 ClassInfo (no key, IDs 0-4 only): the 12AX7 path (also when PresentPreset is announced: "
                    "Valve %g), its 5 values, the 6AS6 values at their defaults: %s\n", double(g_valve_at_preset),
                    old ? "yes" : "NO");
        ok = ok && old;
        CFRelease(legacy);

        // NaN and out-of-range values in a preset
        CFPropertyListRef bad1 = edit_state(saved, false, mapvs::kDrive, NAN);
        CHECK(AudioUnitSetProperty(au, kAudioUnitProperty_ClassInfo, kAudioUnitScope_Global, 0, &bad1, sizeof bad1));
        const float drive_nan = get_param(au, mapvs::kDrive);
        CFRelease(bad1);
        CFPropertyListRef bad2 = edit_state(saved, false, mapvs::kValve, 9.0f);
        CFPropertyListRef bad3 = edit_state(bad2, false, mapvs::kBias6, -4.0f);
        CHECK(AudioUnitSetProperty(au, kAudioUnitProperty_ClassInfo, kAudioUnitScope_Global, 0, &bad3, sizeof bad3));
        const float valve_hi = get_param(au, mapvs::kValve), bias6_lo = get_param(au, mapvs::kBias6);
        CFRelease(bad2);
        CFRelease(bad3);
        const bool clean = drive_nan == float(mapvs::kDriveRange.def) && valve_hi == float(mapvs::kNumValves - 1) &&
                           bias6_lo == float(mapvs::kBias6Range.min);
        std::printf("preset with NaN Drive, Valve 9, 6AS6 Bias -4: restored as %g, %g, %g (default, last, min): %s\n",
                    double(drive_nan), double(valve_hi), double(bias6_lo), clean ? "yes" : "NO");
        ok = ok && clean;
        std::vector<float> zL(std::size_t(0.05 * s.fs)), zR(zL.size());
        if (render(au, in, zL, zR, zL.size(), t0, true)) return 1;
        std::size_t bad = 0;
        for (std::size_t i = 0; i < zL.size(); ++i) bad += !std::isfinite(zL[i]) || !std::isfinite(zR[i]);
        ok = ok && bad == 0;
        CFRelease(saved);
    }

    AudioUnitUninitialize(au);
    AudioComponentInstanceDispose(au);
    std::printf("%s\n", ok ? "PASS" : "FAIL");
    return ok ? 0 : 1;
}

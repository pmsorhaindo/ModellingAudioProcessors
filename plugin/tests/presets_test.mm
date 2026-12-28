/* presets_test.mm -- the factory presets (#144) through both built plugins, without a window.
 *
 *   table   map_presets.h itself: preset 0 is Init and every value it sets is the parameter's default (the best-sound
 *           pick, #143); Quality, Maths and Bypass are not preset parameters; every value is valid as it stands
 *           (sanitize_plain leaves it unchanged); T never above the 0.35 mA cap (#113); P2 only in a preset marked
 *           experimental, whose name says so, and every experimental preset is P2; the inactive path at its defaults;
 *           names unique, printable ASCII, under 128 characters.
 *   VST 3   the root unit's program list (IUnitInfo) holds the presets by name; its program-change parameter is a list
 *           of them with kIsProgramChange. A new instance's state is the defaults (= Init). With Quality, Maths and
 *           Bypass away from their defaults and the preset parameters scrambled, each program selected as a host does
 *           (controller setParamNormalized, then the change in process()) sets exactly the preset's values in the
 *           processor's state and in the controller, and leaves Quality, Maths and Bypass alone; the process() call
 *           makes no allocation, lock or syscall (rt_hooks). In one block, a parameter change before the program
 *           change's offset loses to the preset, one after it wins. A NaN program value is ignored. The state round
 *           trips byte for byte through a new instance (processor and controller).
 *   AU      kAudioUnitProperty_FactoryPresets lists the presets (numbers and names); a new instance is on preset 0,
 *           Init, with every parameter at its default. Each preset set through kAudioUnitProperty_PresentPreset sets
 *           exactly its values, leaves Quality, Maths and Bypass alone, becomes the present preset and notifies a
 *           parameter listener for each value it sets; an unknown number is refused and changes nothing. ClassInfo
 *           round trips through a new instance (every value, the data bytes and the preset name).
 *
 *   map_presets_test [path.vst3] [--au-bundle path.component | --au-installed]
 * Exit status 0 only if every check passes. Nothing is installed or published.
 */
#import <AudioToolbox/AudioToolbox.h>
#import <Foundation/Foundation.h>

#include "map_identity.h"
#include "map_presets.h"

#include "base/source/fstreamer.h"
#include "pluginterfaces/vst/ivstaudioprocessor.h"
#include "pluginterfaces/vst/ivstcomponent.h"
#include "pluginterfaces/vst/ivsteditcontroller.h"
#include "pluginterfaces/vst/ivstunits.h"
#include "public.sdk/source/common/memorystream.h"
#include "public.sdk/source/vst/hosting/hostclasses.h"
#include "public.sdk/source/vst/hosting/module.h"
#include "public.sdk/source/vst/hosting/parameterchanges.h"
#include "public.sdk/source/vst/hosting/plugprovider.h"
#include "public.sdk/source/vst/hosting/processdata.h"

#include <cmath>
#include <cstdio>
#include <cstring>
#include <set>
#include <string>
#include <tuple>
#include <vector>

extern "C" {
void map_rt_arm(bool on);
long map_rt_count();
void map_rt_clear();
const char* map_rt_last();
}

using namespace Steinberg;
using namespace Steinberg::Vst;
using namespace mapvs;
using VParamID = Steinberg::Vst::ParamID;
constexpr std::uint32_t kOut = mapvs::kOutput;

namespace {

int g_fail = 0;
void check(bool ok, const std::string& what, const std::string& why = "") {
    std::printf("  %s  %s%s%s\n", ok ? "ok  " : "FAIL", what.c_str(), why.empty() ? "" : " -- ", why.c_str());
    if (!ok) ++g_fail;
}
std::string fmt(const char* f, double a, double b = 0.0, double c = 0.0) {
    char buf[200];
    std::snprintf(buf, sizeof buf, f, a, b, c);
    return buf;
}
bool is_list_id(std::uint32_t id) { return id == kQuality || id == kValve || id == kMode6 || id == kFilter6 || id == kMath6; }
// a valid value of each preset parameter, different for each (k, salt): a scrambled state to recall a preset over
double scrambled_plain(std::uint32_t id, int salt) {
    const double u = std::fmod(0.137 + 0.618 * double(salt) + 0.29 * double(id), 1.0);
    const double n = is_list_id(id) ? u : 0.05 + 0.9 * u;
    return param_to_plain(id, n);
}

// ---- the table ---------------------------------------------------------------------------------------------------
void table_checks() {
    std::printf("== the table (map_presets.h)\n");
    check(kNumPresets >= 4 && kNumPresets <= 8, fmt("%g presets (the issue: a handful, about 4-8)", kNumPresets));
    check(kPresetDefault == 0 && std::strcmp(kPresets[0].name, "Init") == 0 && !kPresets[0].experimental,
          "preset 0 is Init, the default, not experimental");
    bool init_defaults = true;
    for (std::uint32_t id = 0; id < kNumParams; ++id)
        init_defaults = init_defaults && preset_plain(kPresets[kPresetDefault], id) == default_plain(id);
    check(init_defaults, "Init's values are every parameter's default (6AS6 P1 0.45 mA, filter off, Drive and Output 1; "
                         "the #143 best-sound pick)");
    check(!preset_sets(kQuality) && !preset_sets(kMath6) && !preset_sets(kBypass) && kNumPresetParams == 7,
          "a preset sets Valve, both Bias, Mode, Filter, Drive, Output; never Quality, Maths or Bypass");
    std::set<std::string> names;
    bool names_ok = true, valid = true, tcap = true, p2 = true, inactive = true;
    std::string why;
    for (int i = 0; i < kNumPresets; ++i) {
        const Preset& p = kPresets[i];
        const std::string n = p.name ? p.name : "";
        bool printable = !n.empty() && n.size() < 128;
        for (unsigned char ch : n) printable = printable && ch >= 0x20 && ch < 0x7f;
        names_ok = names_ok && printable && names.insert(n).second;
        for (std::uint32_t id : kPresetParamIds) {
            const double v = preset_plain(p, id);
            if (sanitize_plain(id, v) != v) { valid = false; why += n + " id " + std::to_string(id) + "; "; }
        }
        if (p.valve == k6AS6 && p.mode6 == kT && p.bias6 > kTBiasCapMa) tcap = false;
        const bool is_p2 = p.valve == k6AS6 && p.mode6 == kP2;
        const bool labelled = n.find("(experimental)") != std::string::npos;
        if (is_p2 != p.experimental || p.experimental != labelled) p2 = false;
        if (p.valve == k6AS6 && p.bias12 != kBiasRange.def) inactive = false;
        if (p.valve == k12AX7 && (p.bias6 != kBias6Range.def || p.mode6 != kMode6Default || p.filter6 != kFilter6Default))
            inactive = false;
    }
    check(names_ok, "names: unique, printable ASCII, 1-127 characters");
    check(valid, "every value is valid as it stands (in range, a list index)", why);
    check(tcap, fmt("T presets at or below the %.2f mA cap (#113)", kTBiasCapMa));
    check(p2, "P2 only in presets marked experimental, named \"(experimental)\", and every experimental preset is P2");
    check(inactive, "the inactive path's controls at their defaults");
    for (int i = 0; i < kNumPresets; ++i) {
        const Preset& p = kPresets[i];
        if (p.valve == k12AX7)
            std::printf("  info  %d %-26s 12AX7 DK  Bias %.2f x Rk  Drive %.2f  Output %.2f\n", i, p.name, p.bias12,
                        p.drive, p.output);
        else
            std::printf("  info  %d %-26s 6AS6 DK   %s %.3f mA  Filter %s  Drive %.2f  Output %.2f\n", i, p.name,
                        kMode6Names[p.mode6], p.bias6, kFilter6Names[p.filter6], p.drive, p.output);
    }
}

// ---- VST 3 -------------------------------------------------------------------------------------------------------
std::string utf8(const String128 s) {
    std::string o;
    for (int i = 0; i < 128 && s[i]; ++i) o += char(s[i] < 0x80 ? s[i] : '?');
    return o;
}
std::vector<char> state_bytes(IComponent* comp) {
    IPtr<MemoryStream> st = owned(new MemoryStream);
    if (comp->getState(st) != kResultOk) return {};
    return std::vector<char>(st->getData(), st->getData() + st->getSize());
}
// the state's normalized values (map_params.h layout, extension v2)
bool state_norm(IComponent* comp, double (&v)[kNumParams]) {
    IPtr<MemoryStream> st = owned(new MemoryStream);
    if (comp->getState(st) != kResultOk) return false;
    st->seek(0, IBStream::kIBSeekSet, nullptr);
    IBStreamer r(st, kLittleEndian);
    int32 version = 0, magic = 0, ext = 0;
    if (!r.readInt32(version) || version != kStateVersion) return false;
    for (int i = 0; i < kNumParamsV1; ++i)
        if (!r.readDouble(v[i])) return false;
    if (!r.readInt32(magic) || magic != kStateExtMagic || !r.readInt32(ext) || ext != kStateExtVersion) return false;
    for (int i = kNumParamsV1; i < kNumParams; ++i)
        if (!r.readDouble(v[i])) return false;
    return true;
}

struct Vst3 {
    IPtr<PlugProvider> provider;
    IComponent* comp = nullptr;
    IEditController* ctrl = nullptr;
    IAudioProcessor* proc = nullptr;
};
bool make_vst3(VST3::Hosting::PluginFactory& factory, Vst3& v) {
    for (auto& ci : factory.classInfos())
        if (ci.category() == kVstAudioEffectClass) { v.provider = owned(new PlugProvider(factory, ci, true)); break; }
    if (!v.provider) return false;
    v.comp = v.provider->getComponent();
    v.ctrl = v.provider->getController();
    if (!v.comp || !v.ctrl) return false;
    FUnknownPtr<IAudioProcessor> p(v.comp);
    v.proc = p.getInterface();
    return v.proc != nullptr;
}

int vst3_checks(const std::string& path) {
    std::printf("== VST 3 (%s)\n", path.c_str());
    std::string err;
    auto module = VST3::Hosting::Module::create(path, err);
    if (!module) { check(false, "load the module", err); return 1; }
    HostApplication host;
    PluginContextFactory::instance().setPluginContext(static_cast<IHostApplication*>(&host));
    auto factory = module->getFactory();
    Vst3 a;
    if (!make_vst3(factory, a)) { check(false, "processor and controller"); return 1; }

    // the program list and its parameter
    {
        FUnknownPtr<IUnitInfo> units(a.ctrl);
        bool ok = units && units->getProgramListCount() == 1;
        ProgramListInfo li{};
        ok = ok && units->getProgramListInfo(0, li) == kResultOk && li.id == ProgramListID(kProgramListId) &&
             li.programCount == kNumPresets;
        std::string got;
        for (int i = 0; ok && i < kNumPresets; ++i) {
            String128 n{};
            ok = units->getProgramName(li.id, i, n) == kResultOk && utf8(n) == kPresets[i].name;
            got += utf8(n) + "|";
        }
        UnitInfo ui{};
        ok = ok && units->getUnitCount() == 1 && units->getUnitInfo(0, ui) == kResultOk && ui.id == kRootUnitId &&
             ui.programListId == ProgramListID(kProgramListId);
        check(ok, "IUnitInfo: the root unit's one program list holds the presets, by name, in table order", got);
        bool found = false;
        ParameterInfo pi{};
        for (int32 i = 0; i < a.ctrl->getParameterCount(); ++i)
            if (a.ctrl->getParameterInfo(i, pi) == kResultOk && pi.id == kProgramParamId) { found = true; break; }
        check(found && (pi.flags & ParameterInfo::kIsProgramChange) && (pi.flags & ParameterInfo::kIsList) &&
                  pi.stepCount == kNumPresets - 1 && pi.unitId == kRootUnitId && pi.defaultNormalizedValue == 0.0,
              "the program-change parameter: a list of the presets on the root unit, default Init");
    }
    // a new instance is Init: its state is every default
    {
        double v[kNumParams];
        bool ok = state_norm(a.comp, v);
        for (int i = 0; ok && i < kNumParams; ++i) ok = v[i] == default_norm(std::uint32_t(i)) &&
                                                        a.ctrl->getParamNormalized(VParamID(i)) == default_norm(std::uint32_t(i));
        check(ok && a.ctrl->getParamNormalized(kProgramParamId) == 0.0,
              "a new instance: the processor's state and the controller are the defaults (= Init), program Init");
    }

    SpeakerArrangement stereo = SpeakerArr::kStereo;
    a.proc->setBusArrangements(&stereo, 1, &stereo, 1);
    a.comp->activateBus(kAudio, kInput, 0, true);
    a.comp->activateBus(kAudio, kOut, 0, true);
    ProcessSetup setup{kRealtime, kSample32, 512, 48000.0};
    a.proc->setupProcessing(setup);
    if (a.comp->setActive(true) != kResultOk) { check(false, "setActive"); return 1; }
    a.proc->setProcessing(true);
    HostProcessData data;
    data.prepare(*a.comp, 512, kSample32);
    ParameterChanges changes(16);
    long rt_calls = 0;
    std::string rt_last;
    // one block with the given changes (id, offset, normalized), as a host sends them; armed: count RT violations
    auto block = [&](const std::vector<std::tuple<VParamID, int32, double>>& pts, bool armed) {
        changes.clearQueue();
        for (const auto& [id, off, v] : pts) {
            int32 qi = 0, pi = 0;
            if (IParamValueQueue* q = changes.addParameterData(id, qi)) q->addPoint(off, v, pi);
        }
        data.numSamples = 512;
        for (int c = 0; c < 2; ++c) std::memset(data.inputs[0].channelBuffers32[c], 0, 512 * sizeof(float));
        data.inputParameterChanges = &changes;
        if (armed) { map_rt_clear(); map_rt_arm(true); }
        const tresult r = a.proc->process(data);
        if (armed) {
            map_rt_arm(false);
            if (map_rt_count() > 0) { rt_calls += map_rt_count(); rt_last = map_rt_last(); }
        }
        data.inputParameterChanges = nullptr;
        return r == kResultOk;
    };
    // the host sets a parameter: on the controller and in the next block
    auto host_set = [&](VParamID id, double n) {
        a.ctrl->setParamNormalized(id, n);
        block({{id, 0, n}}, false);
    };
    const double q_hq = quality_to_norm(kHQ), m_exact = index_to_norm(kExact, kNumMaths6);
    host_set(kQuality, q_hq);
    host_set(kMath6, m_exact);
    host_set(kBypass, 1.0);

    bool all = true;
    std::string why;
    int salt = 0;
    for (int i : {1, 2, 3, 4, 5, 0, 3, 3}) {
        for (std::uint32_t id : kPresetParamIds) host_set(VParamID(id), param_to_norm(id, scrambled_plain(id, ++salt)));
        // a host selects the program: the controller, then the change reaches the processor
        const double pn = program_to_norm(i);
        a.ctrl->setParamNormalized(kProgramParamId, pn);
        block({{VParamID(kProgramParamId), 0, pn}}, true);
        double v[kNumParams];
        bool ok = state_norm(a.comp, v);
        for (std::uint32_t id : kPresetParamIds)
            ok = ok && v[id] == preset_norm(kPresets[i], id) && a.ctrl->getParamNormalized(id) == preset_norm(kPresets[i], id);
        ok = ok && v[kQuality] == q_hq && v[kMath6] == m_exact && v[kBypass] == 1.0 &&
             a.ctrl->getParamNormalized(kQuality) == q_hq && a.ctrl->getParamNormalized(kMath6) == m_exact &&
             a.ctrl->getParamNormalized(kBypass) == 1.0 && a.ctrl->getParamNormalized(kProgramParamId) == pn;
        if (!ok) { all = false; why += kPresets[i].name + std::string("; "); }
    }
    check(all, "each program (1 2 3 4 5 0 3 3, over scrambled values, Quality HQ, Maths Exact, Bypass on) sets exactly "
               "its values in the processor's state and the controller; Quality, Maths and Bypass stay", why);
    check(rt_calls == 0, "the process() calls with a program change: no allocation, lock or syscall on the audio thread",
          rt_calls ? std::to_string(rt_calls) + " calls, last " + rt_last : "");
    // the same block: Drive before the program change's offset loses, Output after it wins; queue order does not matter
    {
        const int i = 2;
        block({{kDrive, 50, 0.9}, {VParamID(kProgramParamId), 100, program_to_norm(i)}, {kOut, 200, 0.1}}, false);
        double v[kNumParams];
        const bool ok = state_norm(a.comp, v) && v[kDrive] == preset_norm(kPresets[i], kDrive) && v[kOut] == 0.1 &&
                        v[kBias6] == preset_norm(kPresets[i], kBias6);
        block({{kOut, 300, 0.2}, {VParamID(kProgramParamId), 100, program_to_norm(1)}, {kDrive, 10, 0.95}}, false);
        double w[kNumParams];
        const bool ok2 = state_norm(a.comp, w) && w[kOut] == 0.2 && w[kDrive] == preset_norm(kPresets[1], kDrive) &&
                         w[kMode6] == preset_norm(kPresets[1], kMode6);
        check(ok && ok2, "one block: a change before the program change's offset loses to the preset, one after it wins "
                         "(either queue order)");
    }
    // a NaN program value: ignored by the processor and refused by the controller
    {
        a.ctrl->setParamNormalized(kProgramParamId, program_to_norm(3));
        block({{VParamID(kProgramParamId), 0, program_to_norm(3)}}, false);
        host_set(kDrive, 0.5);
        const std::vector<char> before = state_bytes(a.comp);
        const double c_before = a.ctrl->getParamNormalized(kDrive);
        block({{VParamID(kProgramParamId), 0, std::nan("")}}, false);
        const bool refused = a.ctrl->setParamNormalized(kProgramParamId, std::nan("")) != kResultOk;
        check(state_bytes(a.comp) == before && refused && a.ctrl->getParamNormalized(kDrive) == c_before,
              "a NaN program value: the processor ignores it, the controller refuses it, nothing changes");
    }
    // round trip: the state of a recalled preset with Quality / Maths / Bypass of the user's, through a new instance
    {
        a.ctrl->setParamNormalized(kProgramParamId, program_to_norm(4));
        block({{VParamID(kProgramParamId), 0, program_to_norm(4)}}, false);
        const std::vector<char> bytes = state_bytes(a.comp);
        Vst3 b;
        bool ok = make_vst3(factory, b) && !bytes.empty();
        if (ok) {
            IPtr<MemoryStream> st = owned(new MemoryStream);
            int32 n = 0;
            st->write(const_cast<char*>(bytes.data()), int32(bytes.size()), &n);
            st->seek(0, IBStream::kIBSeekSet, nullptr);
            ok = b.comp->setState(st) == kResultOk;
            st->seek(0, IBStream::kIBSeekSet, nullptr);
            ok = ok && b.ctrl->setComponentState(st) == kResultOk && state_bytes(b.comp) == bytes;
            for (int i = 0; ok && i < kNumParams; ++i)
                ok = b.ctrl->getParamNormalized(VParamID(i)) == a.ctrl->getParamNormalized(VParamID(i));
        }
        check(ok, "state round trip (12AX7 preset, HQ, Exact, Bypass on): a new instance's getState is byte-identical "
                  "and its controller has every value");
    }
    a.proc->setProcessing(false);
    a.comp->setActive(false);
    return 0;
}

// ---- AU ----------------------------------------------------------------------------------------------------------
OSType fourcc(const char* s) { return OSType(s[0]) << 24 | OSType(s[1]) << 16 | OSType(s[2]) << 8 | OSType(s[3]); }
AudioComponent register_au_bundle(const std::string& path, const AudioComponentDescription& d) {
    NSBundle* b = [NSBundle bundleWithPath:[NSString stringWithUTF8String:path.c_str()]];
    if (![b load]) return nullptr;
    NSString* fn = nil;
    for (NSDictionary* c in [b objectForInfoDictionaryKey:@"AudioComponents"])
        if ([c[@"subtype"] isEqualToString:@MAP_AU_SUBTYPE]) fn = c[@"factoryFunction"];
    if (!fn) return nullptr;
    auto factory = (AudioComponentFactoryFunction)CFBundleGetFunctionPointerForName(
        CFBundleGetBundleWithIdentifier((CFStringRef)[b bundleIdentifier]), (CFStringRef)fn);
    if (!factory) return nullptr;
    return AudioComponentRegister(&d, CFSTR("MAP project: Gyre (map_presets_test)"), 0x7fffffff, factory);
}
float au_get(AudioUnit au, std::uint32_t id) {
    AudioUnitParameterValue v = -1;
    AudioUnitGetParameter(au, id, kAudioUnitScope_Global, 0, &v);
    return v;
}
void au_set(AudioUnit au, std::uint32_t id, double v) {
    AudioUnitSetParameter(au, id, kAudioUnitScope_Global, 0, AudioUnitParameterValue(v), 0);
}
bool au_present(AudioUnit au, SInt32& number, std::string& name) {
    AUPreset p{};
    UInt32 size = sizeof p;
    if (AudioUnitGetProperty(au, kAudioUnitProperty_PresentPreset, kAudioUnitScope_Global, 0, &p, &size) != noErr) return false;
    number = p.presetNumber;
    char buf[256] = {};
    if (p.presetName) {
        CFStringGetCString(p.presetName, buf, sizeof buf, kCFStringEncodingUTF8);
        CFRelease(p.presetName);
    }
    name = buf;
    return true;
}
OSStatus au_select(AudioUnit au, int i) {
    AUPreset p{SInt32(i), CFSTR("by number")};          // AUBase looks only at the number of a factory preset
    return AudioUnitSetProperty(au, kAudioUnitProperty_PresentPreset, kAudioUnitScope_Global, 0, &p, sizeof p);
}
struct Notified {
    std::set<std::uint32_t> ids;
};
void on_param(void* self, void*, const AudioUnitEvent* e, UInt64, AudioUnitParameterValue) {
    if (e && e->mEventType == kAudioUnitEvent_ParameterValueChange)
        static_cast<Notified*>(self)->ids.insert(e->mArgument.mParameter.mParameterID);
}
void spin(double s) { CFRunLoopRunInMode(kCFRunLoopDefaultMode, s, false); }

int au_checks(const std::string& bundle) {
    std::printf("== AU (%s %s %s %s)\n", bundle.empty() ? "installed" : bundle.c_str(), MAP_AU_TYPE, MAP_AU_SUBTYPE,
                MAP_AU_MANUFACTURER);
    AudioComponentDescription d{fourcc(MAP_AU_TYPE), fourcc(MAP_AU_SUBTYPE), fourcc(MAP_AU_MANUFACTURER), 0, 0};
    AudioComponent comp = bundle.empty() ? AudioComponentFindNext(nullptr, &d) : register_au_bundle(bundle, d);
    if (!comp) { check(false, "find the component"); return 1; }
    AudioUnit au = nullptr;
    if (AudioComponentInstanceNew(comp, &au) != noErr) { check(false, "instance"); return 1; }

    {
        CFArrayRef list = nullptr;
        UInt32 size = sizeof list;
        bool ok = AudioUnitGetProperty(au, kAudioUnitProperty_FactoryPresets, kAudioUnitScope_Global, 0, &list, &size) ==
                      noErr && list && CFArrayGetCount(list) == kNumPresets;
        std::string got;
        for (int i = 0; ok && i < kNumPresets; ++i) {
            const auto* p = static_cast<const AUPreset*>(CFArrayGetValueAtIndex(list, i));
            char buf[256] = {};
            ok = p && p->presetNumber == i && p->presetName &&
                 CFStringGetCString(p->presetName, buf, sizeof buf, kCFStringEncodingUTF8) && std::string(buf) == kPresets[i].name;
            got += std::string(buf) + "|";
        }
        if (list) CFRelease(list);
        check(ok, "kAudioUnitProperty_FactoryPresets: the presets, numbered 0.., by name, in table order", got);
    }
    {
        SInt32 n = -1;
        std::string name;
        bool ok = au_present(au, n, name) && n == 0 && name == "Init";
        for (std::uint32_t id = 0; id < kNumParams; ++id) ok = ok && au_get(au, id) == float(default_plain(id));
        check(ok, "a new instance: present preset 0 Init, every parameter at its default", name);
    }

    Notified notified;
    AUEventListenerRef listener = nullptr;
    AUEventListenerCreate(on_param, &notified, CFRunLoopGetCurrent(), kCFRunLoopDefaultMode, 0.0f, 0.0f, &listener);
    for (std::uint32_t id = 0; id < kNumParams; ++id) {
        AudioUnitEvent e{};
        e.mEventType = kAudioUnitEvent_ParameterValueChange;
        e.mArgument.mParameter = {au, id, kAudioUnitScope_Global, 0};
        AUEventListenerAddEventType(listener, nullptr, &e);
    }
    au_set(au, kQuality, kHQ);
    au_set(au, kMath6, kExact);
    au_set(au, kBypass, 1.0);
    bool all = true, told = true;
    std::string why;
    int salt = 0;
    for (int i : {1, 2, 3, 4, 5, 0, 3, 3}) {
        for (std::uint32_t id : kPresetParamIds) au_set(au, id, scrambled_plain(id, ++salt));
        spin(0.05);
        notified.ids.clear();
        bool ok = au_select(au, i) == noErr;
        for (std::uint32_t id : kPresetParamIds) ok = ok && au_get(au, id) == float(preset_plain(kPresets[i], id));
        ok = ok && au_get(au, kQuality) == float(kHQ) && au_get(au, kMath6) == float(kExact) && au_get(au, kBypass) == 1.0f;
        SInt32 n = -1;
        std::string name;
        ok = ok && au_present(au, n, name) && n == i && name == kPresets[i].name;
        if (!ok) { all = false; why += kPresets[i].name + std::string("; "); }
        spin(0.1);
        for (std::uint32_t id : kPresetParamIds) told = told && notified.ids.count(id);
    }
    check(all, "each preset (1 2 3 4 5 0 3 3, over scrambled values, Quality HQ, Maths Exact, Bypass on) through "
               "PresentPreset: exactly its values, Quality / Maths / Bypass stay, it becomes the present preset", why);
    check(told, "a parameter listener hears every value a preset sets");
    {
        au_set(au, kDrive, 3.25);
        bool ok = au_select(au, kNumPresets) != noErr && au_select(au, 99) != noErr && au_get(au, kDrive) == 3.25f;
        SInt32 n = -1;
        std::string name;
        ok = ok && au_present(au, n, name) && n == 3;
        check(ok, "an unknown preset number (kNumPresets, 99) is refused: nothing changes");
    }
    // ClassInfo round trip through a new instance
    {
        au_select(au, 1);
        au_set(au, kDrive, 2.5);                        // edited after the recall
        CFPropertyListRef cls = nullptr;
        UInt32 size = sizeof cls;
        bool ok = AudioUnitGetProperty(au, kAudioUnitProperty_ClassInfo, kAudioUnitScope_Global, 0, &cls, &size) == noErr;
        AudioUnit b = nullptr;
        ok = ok && AudioComponentInstanceNew(comp, &b) == noErr &&
             AudioUnitSetProperty(b, kAudioUnitProperty_ClassInfo, kAudioUnitScope_Global, 0, &cls, sizeof cls) == noErr;
        for (std::uint32_t id = 0; ok && id < kNumParams; ++id) ok = au_get(b, id) == au_get(au, id);
        CFPropertyListRef cls2 = nullptr;
        size = sizeof cls2;
        ok = ok && AudioUnitGetProperty(b, kAudioUnitProperty_ClassInfo, kAudioUnitScope_Global, 0, &cls2, &size) == noErr;
        if (ok) {
            auto* d1 = static_cast<CFDataRef>(CFDictionaryGetValue(static_cast<CFDictionaryRef>(cls), CFSTR(kAUPresetDataKey)));
            auto* d2 = static_cast<CFDataRef>(CFDictionaryGetValue(static_cast<CFDictionaryRef>(cls2), CFSTR(kAUPresetDataKey)));
            auto* n1 = static_cast<CFStringRef>(CFDictionaryGetValue(static_cast<CFDictionaryRef>(cls), CFSTR(kAUPresetNameKey)));
            auto* n2 = static_cast<CFStringRef>(CFDictionaryGetValue(static_cast<CFDictionaryRef>(cls2), CFSTR(kAUPresetNameKey)));
            ok = d1 && d2 && CFEqual(d1, d2) && n1 && n2 && CFEqual(n1, n2);
        }
        if (cls) CFRelease(cls);
        if (cls2) CFRelease(cls2);
        if (b) AudioComponentInstanceDispose(b);
        check(ok, "ClassInfo round trip (preset 1, then Drive edited): a new instance has every value, the same data "
                  "bytes and the preset name");
    }
    AUListenerDispose(listener);
    AudioComponentInstanceDispose(au);
    return 0;
}

}  // namespace

int main(int argc, char** argv) {
    @autoreleasepool {
        std::setvbuf(stdout, nullptr, _IOLBF, 0);
        std::string vst3 = MAP_TEST_VST3_PATH, au_bundle = MAP_TEST_AU_BUNDLE;
        bool installed = false;
        for (int i = 1; i < argc; ++i) {
            const std::string a = argv[i];
            if (a == "--au-bundle" && i + 1 < argc) au_bundle = argv[++i];
            else if (a == "--au-installed") installed = true;
            else vst3 = a;
        }
        table_checks();
        int r = vst3_checks(vst3);
        r |= au_checks(installed ? std::string() : au_bundle);
        std::printf("%s (%d failed checks)\n", (r == 0 && g_fail == 0) ? "PASS" : "FAIL", g_fail);
        return (r == 0 && g_fail == 0) ? 0 : 1;
    }
}

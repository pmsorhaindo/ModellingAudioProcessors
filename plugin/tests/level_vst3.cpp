/* level_vst3.cpp -- the two valve paths' levels, measured through the built VST 3 bundle (#181).
 *
 * For each setting below: a fresh instance of the plugin, its state set before activation (Drive, Output, Valve, the
 * path's Bias and Mode; Filter off, Bypass off, 6AS6 Maths at its default), Standard quality, 48 kHz, stereo. A sine on both channels at each
 * test level (100 Hz, 1 kHz or 10 kHz), 1.25 s: the first 1.0 s settles the stage (6AS6: the slowest coupling RC is
 * 0.127 s), and the last 0.25 s (whole cycles at each frequency) is measured with a single-bin DFT for the fundamental, and for the RMS and the sample peak.
 *
 * Levels are in dBFS for a sine (AES17: a full-scale sine is 0 dBFS, so a sine of peak p is 20 log10 p dBFS). The
 * gain is the output's fundamental over the input's, in dB, the same for its amplitude or RMS.
 *
 * Checked (exit status 1 otherwise), at the small-signal level (0.05 V peak at the stage, -26.0 dBFS at Drive 1, 1 kHz)
 * and Drive = Output = 1: each path's default setting (12AX7 Bias 1.0; 6AS6 P1 0.45 mA) is at unity gain within
 * kDefaultTolDb, and the two defaults match within kMatchTolDb. That is the reference level (plugin/README.md, "Host
 * full scale <-> volts"). The other 6AS6 settings (P1 0.3 mA, T 0.35 mA, P2 experimental), the other frequencies and
 * the driven levels are printed, not checked: there the paths differ by their own circuits' gain and compression.
 *
 *   map_level_vst3 [path.vst3] [--report]     --report: also print the per-volt gains (stage output volts over
 *                                             input volts) the reference constants come from
 */
#include "map_params.h"

#include "base/source/fstreamer.h"
#include "pluginterfaces/vst/ivstaudioprocessor.h"
#include "pluginterfaces/vst/ivstcomponent.h"
#include "pluginterfaces/vst/ivsteditcontroller.h"
#include "public.sdk/source/common/memorystream.h"
#include "public.sdk/source/vst/hosting/hostclasses.h"
#include "public.sdk/source/vst/hosting/module.h"
#include "public.sdk/source/vst/hosting/plugprovider.h"
#include "public.sdk/source/vst/hosting/processdata.h"

#include <algorithm>
#include <cmath>
#include <complex>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

using namespace Steinberg;
using namespace Steinberg::Vst;

namespace {

constexpr double kFs = 48000.0, kSettle = 1.0, kMeasure = 0.25;
constexpr int32 kBlock = 512;
constexpr double kPi = 3.14159265358979323846;
constexpr double kDefaultTolDb = 0.1;               // each path's default setting: unity small-signal gain
constexpr double kMatchTolDb = 0.1;                 // the two defaults against each other

// reference: the path's calibration case (exactly one per path, checked in main(); it must be the path's parameter
// defaults in map_params.h, so a change of default shows here as a failure rather than a silent re-reference)
struct Setting { const char* name; int valve; double bias12, bias6; int mode6; bool supported, reference; };
const Setting kSettings[] = {
    {"12AX7 Bias 1.0 (default)", mapvs::k12AX7, 1.0, 0.45, mapvs::kP1, true, true},
    {"6AS6 P1 0.3 mA", mapvs::k6AS6, 1.0, 0.3, mapvs::kP1, true, false},
    {"6AS6 P1 0.45 mA (default)", mapvs::k6AS6, 1.0, 0.45, mapvs::kP1, true, true},
    {"6AS6 T 0.35 mA (the T cap, #113)", mapvs::k6AS6, 1.0, 0.35, mapvs::kT, true, false},
    {"6AS6 P2 0.45 mA (experimental)", mapvs::k6AS6, 1.0, 0.45, mapvs::kP2, false, false},
};
struct Level { const char* name; double peak, drive, f0; };      // input sine peak (FS), Drive, frequency (Hz)
const Level kLevels[] = {
    {"small (0.05 V) 1 kHz", 0.05, 1.0, 1000.0},     // first: the checked level
    {"small 100 Hz", 0.05, 1.0, 100.0},
    {"small 10 kHz", 0.05, 1.0, 10000.0},
    {"-18 dBFS 1 kHz", std::pow(10.0, -18.0 / 20.0), 1.0, 1000.0},
    {"0 dBFS 1 kHz", 1.0, 1.0, 1000.0},
    {"0 dBFS Drive 4 1 kHz", 1.0, 4.0, 1000.0},
    {"0 dBFS Drive 8 1 kHz", 1.0, 8.0, 1000.0},
};

struct Result { double gain_db = 0.0, rms_dbfs = 0.0, peak_dbfs = 0.0; bool ok = false; };

double db(double x) { return 20.0 * std::log10(x); }

Result measure(VST3::Hosting::PluginFactory& factory, const VST3::Hosting::ClassInfo& ci, const Setting& s,
               const Level& lv) {
    Result r;
    IPtr<PlugProvider> provider = owned(new PlugProvider(factory, ci, true));
    IComponent* comp = provider->getComponent();
    IEditController* ctrl = provider->getController();
    FUnknownPtr<IAudioProcessor> proc(comp);
    if (!comp || !ctrl || !proc) return r;
    SpeakerArrangement stereo = SpeakerArr::kStereo;
    if (proc->setBusArrangements(&stereo, 1, &stereo, 1) != kResultTrue) return r;
    comp->activateBus(kAudio, kInput, 0, true);
    comp->activateBus(kAudio, kOutput, 0, true);

    const double norm[mapvs::kNumParams] = {
        mapvs::to_norm(mapvs::kDriveRange, lv.drive), mapvs::to_norm(mapvs::kBiasRange, s.bias12),
        mapvs::to_norm(mapvs::kOutputRange, 1.0), mapvs::quality_to_norm(mapvs::kStandard), 0.0,
        mapvs::index_to_norm(s.valve, mapvs::kNumValves), mapvs::to_norm(mapvs::kBias6Range, s.bias6),
        mapvs::index_to_norm(s.mode6, mapvs::kNumModes6), mapvs::index_to_norm(mapvs::kFilterOff, mapvs::kNumFilters6),
        mapvs::index_to_norm(mapvs::kMath6Default, mapvs::kNumMaths6)};
    static_assert(mapvs::kNumParams == 10, "level_vst3: set every parameter in the state above");
    {   // the VST 3 state layout of map_params.h: head version, 5 values, the #114 extension
        IPtr<MemoryStream> st = owned(new MemoryStream);
        IBStreamer w(st, kLittleEndian);
        w.writeInt32(mapvs::kStateVersion);
        for (int i = 0; i < mapvs::kNumParamsV1; ++i) w.writeDouble(norm[i]);
        w.writeInt32(mapvs::kStateExtMagic);
        w.writeInt32(mapvs::kStateExtVersion);
        for (int i = mapvs::kNumParamsV1; i < mapvs::kNumParams; ++i) w.writeDouble(norm[i]);
        static_assert(mapvs::kStateExtVersion == 3, "level_vst3: write the current extension's fields");
        w.writeDouble(0.0);                             // v3: the preset index (#144), Init
        st->seek(0, IBStream::kIBSeekSet, nullptr);
        if (comp->setState(st) != kResultOk) return r;
        st->seek(0, IBStream::kIBSeekSet, nullptr);
        if (ctrl->setComponentState(st) != kResultOk) return r;
    }
    ProcessSetup setup{kOffline, kSample32, kBlock, kFs};
    if (proc->setupProcessing(setup) != kResultOk || comp->setActive(true) != kResultOk) return r;
    proc->setProcessing(true);
    HostProcessData data;
    data.prepare(*comp, kBlock, kSample32);

    const std::size_t n = std::size_t(std::lround((kSettle + kMeasure) * kFs));
    const std::size_t m0 = std::size_t(std::lround(kSettle * kFs));
    std::vector<float> out(n);
    for (std::size_t pos = 0; pos < n; pos += std::size_t(kBlock)) {
        const int32 frames = int32(std::min<std::size_t>(std::size_t(kBlock), n - pos));
        data.numSamples = frames;
        for (int32 i = 0; i < frames; ++i) {
            const float x = float(lv.peak * std::sin(2.0 * kPi * lv.f0 * double(pos + std::size_t(i)) / kFs));
            data.inputs[0].channelBuffers32[0][i] = x;
            data.inputs[0].channelBuffers32[1][i] = x;
        }
        if (proc->process(data) != kResultOk) return r;
        for (int32 i = 0; i < frames; ++i) out[pos + std::size_t(i)] = data.outputs[0].channelBuffers32[0][i];
    }
    proc->setProcessing(false);
    comp->setActive(false);
    data.unprepare();

    // the input as the plugin received it (float), for its own fundamental: the gain is out / in, bin for bin
    std::complex<double> yo = 0.0, yi = 0.0;
    double ss = 0.0, pk = 0.0;
    for (std::size_t k = m0; k < n; ++k) {
        const double ph = 2.0 * kPi * lv.f0 * double(k) / kFs;
        const double x = double(float(lv.peak * std::sin(ph)));
        const std::complex<double> e(std::cos(ph), -std::sin(ph));
        yo += double(out[k]) * e;
        yi += x * e;
        ss += double(out[k]) * double(out[k]);
        pk = std::fmax(pk, std::fabs(double(out[k])));
    }
    const double cnt = double(n - m0);
    r.gain_db = db(std::abs(yo) / std::abs(yi));
    r.rms_dbfs = db(std::sqrt(2.0 * ss / cnt));     // AES17: a full-scale sine reads 0 dBFS
    r.peak_dbfs = db(pk);
    r.ok = std::isfinite(r.gain_db) && std::isfinite(r.rms_dbfs);
    return r;
}

}  // namespace

int main(int argc, char** argv) {
    std::string path = MAP_TEST_VST3_PATH;
    bool report = false;
    for (int i = 1; i < argc; ++i) {
        if (std::strcmp(argv[i], "--report") == 0) report = true;
        else path = argv[i];
    }
    std::string err;
    auto module = VST3::Hosting::Module::create(path, err);
    if (!module) { std::fprintf(stderr, "FAIL: load %s: %s\n", path.c_str(), err.c_str()); return 1; }
    HostApplication host;
    PluginContextFactory::instance().setPluginContext(static_cast<IHostApplication*>(&host));
    auto factory = module->getFactory();
    const VST3::Hosting::ClassInfo* ci = nullptr;
    auto infos = factory.classInfos();
    for (auto& c : infos)
        if (c.category() == kVstAudioEffectClass) { ci = &c; break; }
    if (!ci) { std::fprintf(stderr, "FAIL: no audio effect class\n"); return 1; }

    std::printf("levels through %s: Standard, 48 kHz, a sine at the level, Drive and frequency listed, Output 1, filter off, "
                "6AS6 Maths %s\n", path.c_str(), mapvs::kMath6Names[mapvs::kMath6Default]);
    std::printf("map: input %.6g V per FS; output FS per volt: 12AX7 1/%.6g, 6AS6 1/%.6g\n", mapvs::kVoltsPerFullScale,
                1.0 / mapvs::full_scale_per_volt(mapvs::k12AX7), 1.0 / mapvs::full_scale_per_volt(mapvs::k6AS6));
    constexpr std::size_t NS = sizeof kSettings / sizeof kSettings[0], NL = sizeof kLevels / sizeof kLevels[0];
    Result res[NS][NL];
    for (std::size_t si = 0; si < NS; ++si)
        for (std::size_t li = 0; li < NL; ++li) {
            res[si][li] = measure(factory, *ci, kSettings[si], kLevels[li]);
            if (!res[si][li].ok) { std::printf("FAIL: render %s at %s\n", kSettings[si].name, kLevels[li].name); return 1; }
        }
    std::printf("per setting and input: gain (fundamental out / in, dB), output RMS (dBFS, AES17), sample peak (dBFS)\n");
    for (std::size_t si = 0; si < NS; ++si) {
        std::printf("%s\n", kSettings[si].name);
        for (std::size_t li = 0; li < NL; ++li)
            std::printf("  %-22s gain %+7.2f dB  rms %+7.2f dBFS  peak %+7.2f dBFS\n", kLevels[li].name,
                        res[si][li].gain_db, res[si][li].rms_dbfs, res[si][li].peak_dbfs);
    }
    bool ok = true;
    double small[NS] = {};
    for (std::size_t si = 0; si < NS; ++si) small[si] = res[si][0].gain_db;
    if (report) {
        std::printf("stage gain at the small-signal level (output volts / input volts, the map removed):\n");
        for (std::size_t si = 0; si < NS; ++si) {
            const double fspv = mapvs::full_scale_per_volt(kSettings[si].valve);
            const double g = std::pow(10.0, small[si] / 20.0) * mapvs::kVoltsPerFullScale / fspv;
            std::printf("  %-32s %.6g x (%.4f dB)\n", kSettings[si].name, g, db(g));
        }
    }

    // the reference cases: exactly one per path, at the path's parameter defaults
    std::size_t ref[mapvs::kNumValves] = {}, nref[mapvs::kNumValves] = {};
    for (std::size_t si = 0; si < NS; ++si)
        if (kSettings[si].reference) { ref[kSettings[si].valve] = si; ++nref[kSettings[si].valve]; }
    if (nref[mapvs::k12AX7] != 1 || nref[mapvs::k6AS6] != 1) {
        std::printf("FAIL  expected one reference case per path, found 12AX7 %zu, 6AS6 %zu\n", nref[mapvs::k12AX7],
                    nref[mapvs::k6AS6]);
        return 1;
    }
    const std::size_t d12 = ref[mapvs::k12AX7], d6 = ref[mapvs::k6AS6];
    {
        const Setting &a = kSettings[d12], &b = kSettings[d6];
        const bool at_defaults = a.bias12 == mapvs::kBiasRange.def && b.bias6 == mapvs::kBias6Range.def &&
                                 b.mode6 == mapvs::kMode6Default;
        std::printf("%s  the reference cases are the paths' parameter defaults (12AX7 Bias %.3g; 6AS6 %s %.3g mA)\n",
                    at_defaults ? "ok  " : "FAIL", mapvs::kBiasRange.def, mapvs::kMode6Names[mapvs::kMode6Default],
                    mapvs::kBias6Range.def);
        ok = ok && at_defaults;
    }
    for (std::size_t si : {d12, d6}) {
        const bool pass = std::fabs(small[si]) <= kDefaultTolDb;
        std::printf("%s  %s: small-signal gain %+.3f dB, unity within %.2f dB\n", pass ? "ok  " : "FAIL",
                    kSettings[si].name, small[si], kDefaultTolDb);
        ok = ok && pass;
    }
    {
        const double d = small[d6] - small[d12];
        const bool pass = std::fabs(d) <= kMatchTolDb;
        std::printf("%s  the defaults match: 6AS6 - 12AX7 %+.3f dB, within %.2f dB\n", pass ? "ok  " : "FAIL", d,
                    kMatchTolDb);
        ok = ok && pass;
    }
    for (std::size_t si = 0; si < NS; ++si)
        if (!kSettings[si].reference)
            std::printf("info  %s - 12AX7 default: %+.3f dB (the stage's own gain at this bias and mode; not checked%s)\n",
                        kSettings[si].name, small[si] - small[d12], kSettings[si].supported ? "" : ", experimental");
    PluginContextFactory::instance().setPluginContext(nullptr);
    std::printf("%s\n", ok ? "PASS" : "FAIL");
    return ok ? 0 : 1;
}

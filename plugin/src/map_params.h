/* map_params.h -- parameters shared by the AU and VST 3 wrappers, the volts mapping (#22, #181) and the saved
 * state layout.
 *
 * Two valve paths in one plugin (#114): the 6AS6 DK stage (Gyre's v1 distortion stage, dk6as6_core.h) and the 12AX7 DK
 * stage (#75 option A, dk_core.h), chosen by the Valve parameter. The design (shared vs per-path state, parameter map,
 * saved state when the path changes) is in plugin/README.md, "Valve paths".
 *
 * Parameter IDs are what hosts store in sessions and automation: the first five are the pre-#114 IDs, unchanged, and
 * the new ones are appended. Never renumber them.
 */
#ifndef MAP_PARAMS_H
#define MAP_PARAMS_H

#include <cmath>
#include <cstdint>

namespace mapvs {

/* ---- host full scale <-> stage volts: the reference level (#181) ------------------------------------------------
 * The DK stages work in volts. This is the one place where host full scale maps to them. Numbers and reasoning:
 * plugin/README.md, "Host full scale <-> volts"; tests/level_vst3.cpp measures and checks them through the plugin.
 *   input (both paths): host sample 1.0 (0 dBFS) at Drive 1 = 1.0 V peak at the stage input, unchanged since #22. It is
 *           the convention render.py uses for a single render, and Drive 8 at 0 dBFS is the 8 V of every aliasing,
 *           smoothing and CPU record (#113, #143).
 *   output (per path): small signals at Drive = Output = 1 and the path's default setting come out at the level they
 *           went in, so the two paths play at the same level there and the bypass comparison is level-matched.
 *     12AX7: 1/64 FS per volt (#22, unchanged). Its small-signal gain through the plugin (1 kHz, 0.05 V peak, Standard,
 *            48 kHz, Bias 1.0) is 64.51x, so the path plays +0.07 dB above unity.
 *     6AS6:  1/9.772 FS per volt: the 12AX7 map times the ratio of the two stages' small-signal gains measured the
 *            same way (64.51x / 9.850x at P1 0.45 mA, grid current on, filter off), so its default matches the
 *            12AX7's (measured +0.07 dB, both). Other biases and modes keep the stage's own gain change (P1 0.3 mA
 *            -3.1 dB, T 0.45 mA +2.4 dB re P1 0.45 mA): the plugin does not compensate it.
 * Re-measure (map_level_vst3 --report) whenever a core's gain changes (re-measured after #164 on 27 Dec 2026: unchanged).
 * Neither is a calibration to hardware. */
inline constexpr double kVoltsPerFullScale = 1.0;
inline constexpr double kFullScalePerVolt12AX7 = 1.0 / 64.0;
inline constexpr double kFullScalePerVolt6AS6 = 1.0 / 9.772;

enum ParamID : std::uint32_t {
    kDrive = 0,      // shared
    kBias = 1,       // 12AX7 path: Rk scale
    kOutput = 2,     // shared
    kQuality = 3,    // shared
    kBypass = 4,     // shared
    kValve = 5,      // #114: the path
    kBias6 = 6,      // 6AS6 path: target DC cathode current, mA (#110)
    kMode6 = 7,      // 6AS6 path: P1 / T / P2 (experimental) (#111)
    kFilter6 = 8,    // 6AS6 path: post-distortion low-pass Off / 4k / 7k (#103)
    kMath6 = 9,      // 6AS6 valve law: Fast / Exact (#164)
    kNumParams = 10
};
inline constexpr int kNumParamsV1 = 5;               // the pre-#114 parameter set (Drive .. Bypass)

struct Range { double min, max, def; };
/* Drive: linear gain on the input (x). 8x at 0 dBFS is 8 V, the "driven" demo level (demo/README.md).
 * Bias (12AX7): Rk scale (1.0 = 1.5 kOhm, dk/stage.py). The core's vectors cover 1.0 and 1.5; 0.5 and 2.0 build a
 * pack and solve the DC point (checked by the engine test), but are not otherwise validated.
 * Output: linear gain after the stage (x).
 * Bias (6AS6): target DC cathode current in mA, dk6as6_core.h BIAS_RANGE_MA (0.1-0.6 mA, #110) and BIAS_MA (0.45);
 * the engine checks these equal the core's. Mode T caps it at kTBiasCapMa (below). */
inline constexpr Range kDriveRange{0.0, 8.0, 1.0};
inline constexpr Range kBiasRange{0.5, 2.0, 1.0};
inline constexpr Range kOutputRange{0.0, 4.0, 1.0};
inline constexpr Range kBias6Range{0.1, 0.6, 0.45};
/* T mode's supported bias ends at 0.35 mA with the default grid current (dk6as6_core.h envelope()): Michael's cap on
 * #113 (25 Dec 2026; it was 0.5 mA, #114). Above it Standard fails the inaudibility criterion at 8 V. In T the plugin
 * never builds a bias above this. */
inline constexpr double kTBiasCapMa = 0.35;

/* Quality, per valve:
 *   12AX7  Eco 4x (pre-warped), Standard 8x, HQ 16x at any host rate (dkcore::ECO / STANDARD / HQ; unchanged).
 *   6AS6   #113 (Michael, 25 Dec 2026): target internal rates, Eco 8x, Standard 16x, HQ 32x at 44.1 / 48 kHz, halved
 *          per doubling of the host rate (88.2 / 96 kHz: 4x / 8x / 16x; 176.4 / 192 kHz: 2x / 4x / 8x), always with
 *          the k140 resampler (dk6as6::tier_os). Standard meets the inaudibility criterion for inputs below 20 kHz
 *          over the supported envelope, HQ meets it by >= 18.5 dB (read at one decimal, HQ_BAR_DB 18.45) on the
 *          measured tone grid GRID_HZ up to 19,997 Hz (#217), and Eco is held only to its measured baseline
 *          (prototypes/fullstage/dk6as6/RESULTS.md, "Quality tiers (#113)").
 * The index of a saved state keeps its name: a pre-#113 6AS6 session on Eco ran Standard 8x and now runs Eco 8x (the
 * same factor); Standard and HQ run at twice their old factor.
 * The shipping default, with kValveDefault below: Standard (Michael's decision on #143, 27 Nov 2026), now 16x on the
 * 6AS6 path. Measured CPU before #113 (M1, quiet window, 1 Dec 2026; prototypes/fullstage/cpp/m1_timing/README.md):
 * stereo 8x at 48 kHz took 55-68 % of a core and stereo 16x 109-119 %, over a 64-sample callback at the median
 * (p50 106-115 %). 32x (HQ) is about twice 16x: a render tier, not for live use on that machine. */
enum Quality : int { kEco = 0, kStandard = 1, kHQ = 2, kNumQualities = 3 };
inline constexpr int kQualityDefault = kStandard;
inline constexpr const char* kQualityNames[kNumQualities] = {"Eco", "Standard", "HQ"};

/* Valve: list order is the parameter's value order (index 0 = 6AS6). A new instance starts on the 6AS6 path, Gyre's
 * v1 stage. A saved state from before #114 has no Valve value and was the 12AX7 plugin, so it loads on the 12AX7
 * path (kValveLegacy). */
enum Valve : int { k6AS6 = 0, k12AX7 = 1, kNumValves = 2 };
inline constexpr int kValveDefault = k6AS6;
inline constexpr int kValveLegacy = k12AX7;
inline constexpr const char* kValveNames[kNumValves] = {"6AS6 DK", "12AX7 DK"};
// the output map of the valve that runs (both paths share the input map, kVoltsPerFullScale)
inline constexpr double full_scale_per_volt(int valve) {
    return valve == k12AX7 ? kFullScalePerVolt12AX7 : kFullScalePerVolt6AS6;
}

// 6AS6 mode, dk6as6::Mode order. P2 is OUR hypothesis and never supported (README-6as6.md): experimental only.
enum Mode6 : int { kP1 = 0, kT = 1, kP2 = 2, kNumModes6 = 3 };
inline constexpr int kMode6Default = kP1;
inline constexpr const char* kMode6Names[kNumModes6] = {"P1", "T", "P2 (experimental)"};

// 6AS6 post-filter, dk6as6::Lpf order (off, 4k, 7k); the core's default is off
enum Filter6 : int { kFilterOff = 0, kFilter4k = 1, kFilter7k = 2, kNumFilters6 = 3 };
inline constexpr int kFilter6Default = kFilterOff;
inline constexpr const char* kFilter6Names[kNumFilters6] = {"Off", "4k", "7k"};

enum Math6 : int { kFast = 0, kExact = 1, kNumMaths6 = 2 };
inline constexpr int kMath6Default = kFast;
inline constexpr const char* kMath6Names[kNumMaths6] = {"Fast", "Exact"};

/* Reported tail beyond the latency, per path; provisional choices, not measured decays.
 *   12AX7: 0.2 s, about 6 time constants of Ck * Rk = 22 uF * 1.5 kOhm = 33 ms (the slowest RC of dk/circuit.py).
 *   6AS6: 0.8 s, about 6 time constants of its slowest coupling RC, Cout * (Ra + Rl) = 100 nF * 1.27 MOhm = 0.127 s
 *         (dk6as6/circuit.py VALUES, all inferred; Cin * (Rs + Rg) is 0.1 s). */
inline constexpr double kTailSeconds12AX7 = 0.2;
inline constexpr double kTailSeconds6AS6 = 0.8;
inline constexpr double kTailSeconds = kTailSeconds12AX7;   // the pre-#114 name
inline double tail_seconds(int valve) { return valve == k12AX7 ? kTailSeconds12AX7 : kTailSeconds6AS6; }

// 0..1; NaN goes to 0, so every conversion below is defined (no NaN reaches an integer cast). Callers that must not
// act on a NaN host value (the VST 3 processor and controller) refuse it before converting.
inline double clamp01(double n) { return n > 0.0 ? (n < 1.0 ? n : 1.0) : 0.0; }
inline double to_plain(const Range& r, double norm) { return r.min + clamp01(norm) * (r.max - r.min); }
inline double to_norm(const Range& r, double plain) { return clamp01((plain - r.min) / (r.max - r.min)); }
// a plain value inside the range; NaN goes to the default (inf clamps to the nearer end)
inline double clamp_range(const Range& r, double v) {
    if (std::isnan(v)) return r.def;
    return v < r.min ? r.min : (v > r.max ? r.max : v);
}

// list parameters (Quality, Valve, Mode, Filter, Maths): index <-> normalized, the VST 3 StringListParameter convention
inline int clamp_index(int i, int count) { return i < 0 ? 0 : (i >= count ? count - 1 : i); }
inline int index_from_norm(double norm, int count) { return clamp_index(int(clamp01(norm) * (count - 1) + 0.5), count); }
inline double index_to_norm(int i, int count) { return double(clamp_index(i, count)) / double(count - 1); }
// a plain list value (the AU's float) to an index: rounded, NaN to the default
inline int index_from_plain(double v, int count, int def) {
    if (std::isnan(v)) return def;
    if (v <= 0.0) return 0;
    if (v >= double(count - 1)) return count - 1;
    return clamp_index(int(std::lround(v)), count);
}
inline int clamp_quality(int q) { return clamp_index(q, kNumQualities); }
inline int quality_from_norm(double norm) { return index_from_norm(norm, kNumQualities); }
inline double quality_to_norm(int q) { return index_to_norm(q, kNumQualities); }

/* The 6AS6 bias the plugin builds: inside kBias6Range (NaN: the default), and in T at most kTBiasCapMa. P2 is
 * experimental at any bias of the range; P1 is supported over the whole range. */
inline double bias6_effective(int mode, double ma) {
    const double b = clamp_range(kBias6Range, ma);
    return mode == kT && b > kTBiasCapMa ? kTBiasCapMa : b;
}

/* Plain (host) values: the AU's parameter values, and what the VST 3 normalized values map to. sanitize_plain() puts
 * any value, including NaN / inf and out-of-range values from a saved preset or a host, on a valid one. */
inline double default_plain(std::uint32_t id) {
    switch (id) {
    case kDrive: return kDriveRange.def;
    case kBias: return kBiasRange.def;
    case kOutput: return kOutputRange.def;
    case kQuality: return double(kQualityDefault);
    case kBypass: return 0.0;
    case kValve: return double(kValveDefault);
    case kBias6: return kBias6Range.def;
    case kMode6: return double(kMode6Default);
    case kFilter6: return double(kFilter6Default);
    case kMath6: return double(kMath6Default);
    default: return 0.0;
    }
}
inline double sanitize_plain(std::uint32_t id, double v) {
    switch (id) {
    case kDrive: return clamp_range(kDriveRange, v);
    case kBias: return clamp_range(kBiasRange, v);
    case kOutput: return clamp_range(kOutputRange, v);
    case kQuality: return double(index_from_plain(v, kNumQualities, kQualityDefault));
    case kBypass: return std::isnan(v) ? 0.0 : (v >= 0.5 ? 1.0 : 0.0);
    case kValve: return double(index_from_plain(v, kNumValves, kValveDefault));
    case kBias6: return clamp_range(kBias6Range, v);
    case kMode6: return double(index_from_plain(v, kNumModes6, kMode6Default));
    case kFilter6: return double(index_from_plain(v, kNumFilters6, kFilter6Default));
    case kMath6: return double(index_from_plain(v, kNumMaths6, kMath6Default));
    default: return 0.0;
    }
}

// VST 3 normalized values
inline double default_norm(std::uint32_t id) {
    switch (id) {
    case kDrive: return to_norm(kDriveRange, kDriveRange.def);
    case kBias: return to_norm(kBiasRange, kBiasRange.def);
    case kOutput: return to_norm(kOutputRange, kOutputRange.def);
    case kQuality: return quality_to_norm(kQualityDefault);
    case kBypass: return 0.0;
    case kValve: return index_to_norm(kValveDefault, kNumValves);
    case kBias6: return to_norm(kBias6Range, kBias6Range.def);
    case kMode6: return index_to_norm(kMode6Default, kNumModes6);
    case kFilter6: return index_to_norm(kFilter6Default, kNumFilters6);
    case kMath6: return index_to_norm(kMath6Default, kNumMaths6);
    default: return 0.0;
    }
}

/* Normalized <-> plain for any parameter (the web editor, #105): the page works in normalized values for both formats,
 * the AU's values are plain. Both go through the sanitizers above, so NaN / inf and out-of-range values come out as a
 * valid value (NaN: the default) and never reach an integer cast. */
inline double param_to_plain(std::uint32_t id, double norm) {
    if (std::isnan(norm)) return default_plain(id);
    switch (id) {
    case kDrive: return to_plain(kDriveRange, norm);
    case kBias: return to_plain(kBiasRange, norm);
    case kOutput: return to_plain(kOutputRange, norm);
    case kBias6: return to_plain(kBias6Range, norm);
    case kQuality: return double(index_from_norm(norm, kNumQualities));
    case kValve: return double(index_from_norm(norm, kNumValves));
    case kMode6: return double(index_from_norm(norm, kNumModes6));
    case kFilter6: return double(index_from_norm(norm, kNumFilters6));
    case kMath6: return double(index_from_norm(norm, kNumMaths6));
    case kBypass: return clamp01(norm) >= 0.5 ? 1.0 : 0.0;
    default: return 0.0;
    }
}
inline double param_to_norm(std::uint32_t id, double plain) {
    const double v = sanitize_plain(id, plain);
    switch (id) {
    case kDrive: return to_norm(kDriveRange, v);
    case kBias: return to_norm(kBiasRange, v);
    case kOutput: return to_norm(kOutputRange, v);
    case kBias6: return to_norm(kBias6Range, v);
    case kQuality: return index_to_norm(int(v), kNumQualities);
    case kValve: return index_to_norm(int(v), kNumValves);
    case kMode6: return index_to_norm(int(v), kNumModes6);
    case kFilter6: return index_to_norm(int(v), kNumFilters6);
    case kMath6: return index_to_norm(int(v), kNumMaths6);
    case kBypass: return v;
    default: return 0.0;
    }
}

/* ---- saved state -------------------------------------------------------------------------------------------------
 * VST 3 (processor getState / setState, controller setComponentState), little endian (IBStreamer):
 *   int32 kStateVersion (1), then the 5 shared / 12AX7 normalized doubles (Drive, Bias, Output, Quality, Bypass):
 *     exactly the pre-#114 layout, which a pre-#114 build reads (it checks the version, reads 5 doubles and ignores
 *     what follows), so rolling back keeps those values;
 *   then the #114 extension: int32 kStateExtMagic, int32 kStateExtVersion, and the kNumParamsExt doubles Valve, 6AS6
 *     Bias, Mode, Filter (extension v1), followed by Maths (v2, defaults to Fast when absent), followed (v3, #144) by
 *     one double: the factory preset last selected, as its plain index (map_presets.h decode_program; absent: Init).
 *     It labels the state for the host's program display; loading a state never applies a preset's values.
 * A state that ends after the 5 values, or continues with anything but the magic, is from before #114 (the 12AX7
 * plugin): it loads on the 12AX7 path with the 6AS6 values at their defaults. An extension with a later version is
 * read for the values this build knows. Refused, and nothing changes: another head version, a stream short of the
 * 5 values or of the extension's values (v3: also its preset index), an extension version below 1, any NaN / inf
 * value. A finite value outside 0..1 is clamped; a preset index that is not one of this build's presets reads as Init.
 * AU: AUBase's ClassInfo dictionary (parameter ID -> value), plus the key kAUStateKey = kAUStateVersion, written by
 * our SaveState (a pre-#114 build ignores both the key and the IDs it does not have). A dictionary without the key is
 * from before #114: it loads on the 12AX7 path. Parameters a preset does not carry take their defaults, and every
 * restored value goes through sanitize_plain(). */
inline constexpr std::int32_t kStateVersion = 1;
inline constexpr std::int32_t kStateExtMagic = 0x47595232;   // "GYR2"
inline constexpr std::int32_t kStateExtVersion = 3;
inline constexpr int kNumParamsExt = int(kNumParams) - kNumParamsV1;
inline constexpr std::int32_t kAUStateVersion = 3;
inline constexpr const char* kAUStateKey = "gyre-state-version";

/* Decode the values of a VST 3 state (already read from the stream): base = the 5 head values, ext = the extension's
 * kNumParamsExt values, or null if the state had no extension (pre-#114). On success every one of the kNumParams
 * normalized values is set; on failure (a NaN / inf value) norm is untouched. */
inline bool decode_state(const double* base, const double* ext, double (&norm)[kNumParams]) {
    if (!base) return false;
    for (int i = 0; i < kNumParamsV1; ++i)
        if (!std::isfinite(base[i])) return false;
    for (int i = 0; ext && i < kNumParamsExt; ++i)
        if (!std::isfinite(ext[i])) return false;
    for (int i = 0; i < kNumParamsV1; ++i) norm[i] = clamp01(base[i]);
    for (int i = 0; i < kNumParamsExt; ++i)
        norm[kNumParamsV1 + i] = ext ? clamp01(ext[i]) : default_norm(std::uint32_t(kNumParamsV1 + i));
    if (!ext) norm[kValve] = index_to_norm(kValveLegacy, kNumValves);
    return true;
}

}  // namespace mapvs
#endif

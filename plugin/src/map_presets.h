/* map_presets.h -- the factory presets (#144): one table for the AU factory presets, the VST 3 program list and the
 * editor's preset selector, so the three cannot drift.
 *
 * A preset sets the sound: the valve, both paths' controls, Drive and Output (kPresetParamIds). It leaves Quality, the
 * 6AS6 Maths and Bypass as the user set them: Quality and Maths are CPU choices that do not change the sound (the
 * issue: "quality tier left at the user's choice"; Maths Fast and Exact differ by about -205 dB, #164), and Bypass is
 * the power switch. A preset on one path also sets the other path's controls to their defaults, so recalling it gives
 * the same state whatever came before.
 *
 * Preset 0 is Init: every value it sets is the parameter's default (map_params.h), which is the best-sound pick for a
 * new instance (6AS6, P1 at 0.45 mA, filter off, Drive and Output 1; with Quality Standard, Michael's decision on
 * #143). A new instance is on Init, and the tests check that Init equals the defaults.
 *
 * Where the other values come from: the "Suggested starting points" table of docs/gyre-user-manual.md (#185,
 * PR #193), taken unchanged. They are starting points, not a measured or listening-test voicing (#144: no new model or
 * voicing research). Within the supported envelope: T at most kTBiasCapMa (the 0.35 mA cap, #113), 12AX7 Bias at the
 * validated 1.0. P2 is our hypothesis and never supported (README-6as6.md): it appears only in the one preset marked
 * experimental, whose name says so, and never as the default.
 *
 * Preset changes go through each format's own parameter path (map_au.cpp NewFactoryPresetSet, map_vst3.cpp program
 * change), so the engine's smoothing and crossfades apply as for any other edit. The list order is the program number:
 * append new presets, do not reorder (a host may store the number).
 */
#ifndef MAP_PRESETS_H
#define MAP_PRESETS_H

#include "map_params.h"

#include <cmath>
#include <cstdint>

namespace mapvs {

struct Preset {
    const char* name;
    bool experimental;                                  // outside the supported envelope (P2)
    int valve;                                          // Valve
    double drive, output;                               // x
    double bias12;                                      // 12AX7 Bias, x Rk
    double bias6;                                       // 6AS6 Bias, mA
    int mode6, filter6;                                 // Mode6, Filter6
};

// the parameters a preset sets, in the order they are applied; every other parameter keeps its value
inline constexpr std::uint32_t kPresetParamIds[] = {kValve, kBias, kBias6, kMode6, kFilter6, kDrive, kOutput};
inline constexpr int kNumPresetParams = int(sizeof kPresetParamIds / sizeof kPresetParamIds[0]);

inline constexpr Preset kPresets[] = {
    // Init: the parameters' defaults (map_params.h; #143)
    {"Init", false, kValveDefault, kDriveRange.def, kOutputRange.def, kBiasRange.def, kBias6Range.def, kMode6Default,
     kFilter6Default},
    // the user manual's starting points (#185 / PR #193), as written there; the inactive path at its defaults
    {"Warm Triode Glue", false, k6AS6, 2.0, 1.2, kBiasRange.def, 0.35, kT, kFilter7k},
    {"Pentode Crunch", false, k6AS6, 4.0, 0.8, kBiasRange.def, 0.30, kP1, kFilterOff},
    {"Low-Bias Dark", false, k6AS6, 6.0, 1.0, kBiasRange.def, 0.15, kP1, kFilter4k},
    {"12AX7 Triode (legacy)", false, k12AX7, 2.0, 0.5, 1.0, kBias6Range.def, kMode6Default, kFilter6Default},
    {"P2 Extreme (experimental)", true, k6AS6, 5.0, 1.0, kBiasRange.def, 0.25, kP2, kFilter4k},
};
inline constexpr int kNumPresets = int(sizeof kPresets / sizeof kPresets[0]);
inline constexpr int kPresetDefault = 0;               // a new instance's preset (Init)

// a preset's plain value of parameter id (one of kPresetParamIds; any other id: its default)
inline double preset_plain(const Preset& p, std::uint32_t id) {
    switch (id) {
    case kValve: return double(p.valve);
    case kDrive: return p.drive;
    case kOutput: return p.output;
    case kBias: return p.bias12;
    case kBias6: return p.bias6;
    case kMode6: return double(p.mode6);
    case kFilter6: return double(p.filter6);
    default: return default_plain(id);
    }
}
inline double preset_norm(const Preset& p, std::uint32_t id) { return param_to_norm(id, preset_plain(p, id)); }
inline bool preset_sets(std::uint32_t id) {
    for (std::uint32_t q : kPresetParamIds)
        if (q == id) return true;
    return false;
}

/* VST 3: the program list of the root unit and its program-change parameter (IUnitInfo). The parameter's ID is outside
 * the plugin's parameters (0 .. kNumParams - 1) and the meters (map_meters.h, 100 ...).
 * It is not automatable (no kCanAutomate): its normalized value maps to a program through the list's length, so a
 * recorded value would select a different preset once one is appended (PR #216 review). The host's program menu and
 * the editor select programs; automation and saved sessions carry the values themselves.
 * The saved state (extension v3, map_params.h) carries the program last selected as its plain index, which does not
 * depend on the list's length, so a reopened session shows the program it was saved on; loading a state never applies
 * a preset's values over the saved ones. */
inline constexpr std::uint32_t kProgramListId = 1000;
inline constexpr std::uint32_t kProgramParamId = 1000;
inline int program_from_norm(double norm) { return index_from_norm(norm, kNumPresets); }
inline double program_to_norm(int i) { return index_to_norm(i, kNumPresets); }
// the saved state's preset index: refused (false) if not finite; one that is not a preset of this build (a later
// build's, or garbage) reads as Init
inline bool decode_program(double v, int& program) {
    if (!std::isfinite(v)) return false;
    program = v >= 0.0 && v < double(kNumPresets) && v == std::floor(v) ? int(v) : kPresetDefault;
    return true;
}

}  // namespace mapvs
#endif

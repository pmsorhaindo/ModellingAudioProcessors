/* map_ui_params.h -- the parameter table the web page gets (#105), built from map_params.h and map_identity.h.
 *
 * One JSON object, injected before the page's scripts run (window.gyreParams). The page converts normalized <-> plain
 * values with the same rules as map_params.h: ranges are linear (to_plain / to_norm), lists round to the nearest entry
 * (index_from_norm), booleans are >= 0.5. Nothing here is a new parameter: every id, range, default and name comes from
 * map_params.h, so the page cannot drift from what the plugin exposes. The oversampling factors the page shows come from
 * the cores (dk_core.h, dk6as6_core.h): the 12AX7 qualities' factors, and the 6AS6 tiers' target rates (#113), from
 * which the page works out the factor at the host rate as dk6as6::tier_os does. The factory presets (#144) come from
 * map_presets.h: each one's name, whether it is experimental, and the normalized value of every parameter it sets.
 */
#ifndef MAP_UI_PARAMS_H
#define MAP_UI_PARAMS_H

#include "../map_identity.h"
#include "../map_params.h"
#include "../map_presets.h"
#include "dk6as6_core.h"   // includes dk_core.h

#include <cstdio>
#include <string>

namespace mapvs::ui {

namespace detail {
inline std::string num(double v) {
    char b[40];
    std::snprintf(b, sizeof b, "%.17g", v);
    return b;
}
inline std::string str(const char* s) {
    std::string o = "\"";
    for (const char* p = s; *p; ++p) {
        if (*p == '"' || *p == '\\') o += '\\';
        o += *p;
    }
    return o + "\"";
}
inline std::string range(std::uint32_t id, const char* key, const char* name, const char* unit, const char* path,
                         const Range& r) {
    return "{\"id\":" + std::to_string(id) + ",\"key\":" + str(key) + ",\"name\":" + str(name) +
           ",\"kind\":\"range\",\"min\":" + num(r.min) + ",\"max\":" + num(r.max) + ",\"def\":" + num(r.def) +
           ",\"unit\":" + str(unit) + ",\"path\":" + str(path) + ",\"defNorm\":" + num(default_norm(id)) + "}";
}
inline std::string list(std::uint32_t id, const char* key, const char* name, const char* path,
                        const char* const* names, int count, int def) {
    std::string items = "[";
    for (int i = 0; i < count; ++i) items += (i ? "," : "") + str(names[i]);
    return "{\"id\":" + std::to_string(id) + ",\"key\":" + str(key) + ",\"name\":" + str(name) +
           ",\"kind\":\"list\",\"items\":" + items + "],\"def\":" + std::to_string(def) + ",\"path\":" + str(path) +
           ",\"defNorm\":" + num(default_norm(id)) + "}";
}
}  // namespace detail

inline std::string params_json() {
    using namespace detail;
    std::string p = "[";
    p += range(kDrive, "drive", "Drive", "x", "shared", kDriveRange) + ",";
    p += range(kBias, "bias12", "12AX7 Bias", "x Rk", "12ax7", kBiasRange) + ",";
    p += range(kOutput, "output", "Output", "x", "shared", kOutputRange) + ",";
    p += list(kQuality, "quality", "Quality", "shared", kQualityNames, kNumQualities, kQualityDefault) + ",";
    p += "{\"id\":" + std::to_string(kBypass) +
         ",\"key\":\"bypass\",\"name\":\"Bypass\",\"kind\":\"bool\",\"def\":0,\"path\":\"shared\",\"defNorm\":0},";
    p += list(kValve, "valve", "Valve", "shared", kValveNames, kNumValves, kValveDefault) + ",";
    p += range(kBias6, "bias6", "6AS6 Bias", "mA", "6as6", kBias6Range) + ",";
    p += list(kMode6, "mode6", "6AS6 Mode", "6as6", kMode6Names, kNumModes6, kMode6Default) + ",";
    p += list(kFilter6, "filter6", "6AS6 Filter", "6as6", kFilter6Names, kNumFilters6, kFilter6Default) + ",";
    p += list(kMath6, "math6", "6AS6 Maths", "6as6", kMath6Names, kNumMaths6, kMath6Default);
    p += "]";
    // the factors the Quality items run at (Engine::core_quality, Engine::core_quality_6as6)
    const std::string os12 = "[" + std::to_string(dkcore::ECO.os) + "," + std::to_string(dkcore::STANDARD.os) + "," +
                             std::to_string(dkcore::HQ.os) + "]";
    std::string tiers = "[";
    for (int t = 0; t < dk6as6::N_TIERS; ++t) tiers += (t ? "," : "") + std::to_string(dk6as6::TIER_OS_48K[t]);
    tiers += "]";
    std::string meta = "{\"product\":" + str(MAP_PRODUCT_NAME) + ",\"version\":" + str(MAP_VERSION_STRING) +
                       ",\"tBiasCapMa\":" + num(kTBiasCapMa) + ",\"numParams\":" + std::to_string(kNumParams) +
                       ",\"valve6AS6\":" + std::to_string(k6AS6) + ",\"valve12AX7\":" + std::to_string(k12AX7) +
                       ",\"modeP1\":" + std::to_string(kP1) + ",\"modeT\":" + std::to_string(kT) +
                       ",\"modeP2\":" + std::to_string(kP2) + ",\"os12AX7\":" + os12 + ",\"tierOs48k\":" + tiers +
                       ",\"tierBaseFs\":" + num(dk6as6::TIER_BASE_FS) + ",\"maxOs\":" + std::to_string(dkcore::MAX_OS) + "}";
    // the factory presets (map_presets.h): the page shows the one the current values match and selects them by index
    std::string presets = "[";
    for (int i = 0; i < kNumPresets; ++i) {
        const Preset& pr = kPresets[i];
        std::string vals = "{";
        for (int k = 0; k < kNumPresetParams; ++k)
            vals += (k ? ",\"" : "\"") + std::to_string(kPresetParamIds[k]) + "\":" + num(preset_norm(pr, kPresetParamIds[k]));
        presets += std::string(i ? "," : "") + "{\"name\":" + str(pr.name) + ",\"experimental\":" +
                   (pr.experimental ? "true" : "false") + ",\"values\":" + vals + "}}";
    }
    presets += "]";
    return "{\"params\":" + p + ",\"meta\":" + meta + ",\"presets\":" + presets + ",\"presetDefault\":" +
           std::to_string(kPresetDefault) + "}";
}

}  // namespace mapvs::ui
#endif

/* map_ui_params.h -- the parameter table the web page gets (#105), built from map_params.h and map_identity.h.
 *
 * One JSON object, injected before the page's scripts run (window.gyreParams). The page converts normalized <-> plain
 * values with the same rules as map_params.h: ranges are linear (to_plain / to_norm), lists round to the nearest entry
 * (index_from_norm), booleans are >= 0.5. Nothing here is a new parameter: every id, range, default and name comes from
 * map_params.h, so the page cannot drift from what the plugin exposes.
 */
#ifndef MAP_UI_PARAMS_H
#define MAP_UI_PARAMS_H

#include "../map_identity.h"
#include "../map_params.h"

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
    p += list(kFilter6, "filter6", "6AS6 Filter", "6as6", kFilter6Names, kNumFilters6, kFilter6Default);
    p += "]";
    std::string meta = "{\"product\":" + str(MAP_PRODUCT_NAME) + ",\"version\":" + str(MAP_VERSION_STRING) +
                       ",\"tBiasCapMa\":" + num(kTBiasCapMa) + ",\"numParams\":" + std::to_string(kNumParams) +
                       ",\"valve6AS6\":" + std::to_string(k6AS6) + ",\"valve12AX7\":" + std::to_string(k12AX7) +
                       ",\"modeP1\":" + std::to_string(kP1) + ",\"modeT\":" + std::to_string(kT) +
                       ",\"modeP2\":" + std::to_string(kP2) + "}";
    return "{\"params\":" + p + ",\"meta\":" + meta + "}";
}

}  // namespace mapvs::ui
#endif

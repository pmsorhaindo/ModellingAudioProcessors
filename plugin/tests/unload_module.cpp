/* unload_module.cpp -- engine_test 12 (PR #203 review): a loadable module with its own copy of the engine, as each plugin
 * bundle has, so the test can load, run and unload it again and again and see what each cycle leaves behind, and
 * reach LineCache::shared() from a static's destructor after the registry is gone. */
#include "map_engine.h"

#include <memory>
#include <vector>

namespace {
// Constructed when the module loads, so before LineCache::shared() first builds the registry, and so destroyed after
// it when the module unloads (statics go in the reverse order of their construction). When armed, its destructor asks
// for the shared cache twice (the registry's gone: two caches of their own, not one), builds the bias lines on it, and
// constructs and destroys an Engine (whose constructor asks too). It then prepares one, which must fail: the shared
// worker went with the module's statics before this one, and no thread may start inside dlclose(). The result goes to
// the armed int: 1 = as expected, 2 = one shared cache (the registry was still there), 3 = the lines did not build,
// 4 = prepare() succeeded.
struct LateStatic {
    int* result = nullptr;
    ~LateStatic() {
        if (!result) return;
        const std::shared_ptr<mapvs::LineCache> a = mapvs::LineCache::shared(), b = mapvs::LineCache::shared();
        if (!a || !b || a == b) {
            *result = 2;
            return;
        }
        mapvs::Engine::Config c;
        c.valve = mapvs::k6AS6;
        std::shared_ptr<const dk6as6::Lines> lines;
        const bool built = a->lines(lines, 48000.0 * 8, mapvs::Engine::settings_6as6(c, mapvs::kFilterOff)) ==
                               dk6as6::Status::ok && lines && lines->ok;
        { mapvs::Engine e; }
        bool prepared = false;
        {
            mapvs::Engine e;
            e.set_valve(mapvs::k12AX7);
            prepared = e.prepare(48000.0);
        }
        *result = !built ? 3 : prepared ? 4 : 1;
    }
};
LateStatic g_late;
}  // namespace

// One engine on the 6AS6 path (which builds the shared bias lines): prepared, a few blocks processed, destroyed.
// 1 if the 6AS6 path ran.
extern "C" __attribute__((visibility("default"))) int map_unload_cycle(double fs) {
    auto e = std::make_unique<mapvs::Engine>();
    e->set_valve(mapvs::k6AS6);
    e->set_quality(mapvs::kEco);
    if (!e->prepare(fs)) return 0;
    std::vector<float> a(256, 0.1f), b(256, -0.1f);
    const float* in[2] = {a.data(), b.data()};
    float* out[2] = {a.data(), b.data()};
    for (int k = 0; k < 4; ++k) e->process(in, out, 2, 256);
    const bool ran = e->active_valve() == mapvs::k6AS6;
    e->release();
    return ran ? 1 : 0;
}

// Arms g_late: at unload its destructor writes its result to *result.
extern "C" __attribute__((visibility("default"))) void map_unload_arm_late(int* result) { g_late.result = result; }

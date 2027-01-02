/* unload_module.cpp -- engine_test 12 (PR #203 review): a loadable module with its own copy of the engine, as each plugin
 * bundle has, so the test can load, run and unload it again and again and see what each cycle leaves behind. */
#include "map_engine.h"

#include <memory>
#include <vector>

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

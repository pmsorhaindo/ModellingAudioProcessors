"""PR #133 and #158: a NaN gain poisoned the stage, and a finite gain put infinities in the output. PR #161: the bridge
added a path after the finite check and brought both back. Also counts allocations in process()."""
import tempfile
from pathlib import Path
from lib import FULLSTAGE, run, tail

PROBE = r"""
#include "dk_core.h"
#include "alloc_hooks.h"
#include <cfloat>
#include <cstdio>
#include <limits>
#include <memory>
#include <vector>
using V = std::vector<double>;
static V sig(std::size_t n, double a) {
    V x(n);
    for (std::size_t i = 0; i < n; ++i) x[i] = a * std::sin(0.13 * double(i)) + 0.1 * a * std::cos(0.9 * double(i));
    return x;
}
template <class F> static V render(const V& x, F setup, long* allocs = nullptr, int* lat = nullptr) {
    auto s = std::make_unique<dkcore::Stage>();
    PREPARE
    setup(*s);
    if (lat) *lat = s->latency_samples();
    V y(x.size());
    static const std::size_t blocks[] = {1, 64, 7, 480, 3, 128};
    if (allocs) { g_allocs = 0; g_count = true; }
    for (std::size_t i = 0, b = 0, n; i < x.size(); ++b, i += n) {
        n = std::min(blocks[b % 6], x.size() - i);
        s->process(x.data() + i, y.data() + i, n);
    }
    if (allocs) { g_count = false; *allocs = g_allocs; }
    return y;
}
static bool finite(const V& v) { for (double a : v) if (!std::isfinite(a)) return false; return true; }
static double diff(const V& a, const V& b) {
    double m = 0;
    for (std::size_t i = 0; i < a.size(); ++i) { const double e = std::fabs(a[i] - b[i]); if (!(e <= m)) m = e; }
    return m;
}
static auto mix(double w) { return [w](dkcore::Stage& s) { s.set_mix(w); }; }
static auto mix_then(double w) { return [w](dkcore::Stage& s) { s.set_mix(0.5); s.set_mix(w); }; }
int main() {
    const V x = sig(6000, 1.0);
    int lat = 0; long allocs = 0;
    const V wet = render(x, [](dkcore::Stage&) {}, nullptr, &lat), one = render(x, mix(1.0));
    const V dry = render(x, mix(0.0)), half = render(x, mix(0.5), &allocs);
    V d(x.size()), h(x.size());
    for (std::size_t i = 0; i < x.size(); ++i) {
        d[i] = i >= std::size_t(lat) ? x[i - lat] : 0.0;
        h[i] = 0.5 * d[i] + 0.5 * wet[i];
    }
    std::printf("wet_unchanged %d\n", diff(wet, one) == 0.0);
    std::printf("dry_aligned %d\n", diff(dry, d) < 1e-12);
    std::printf("half %d\n", diff(half, h) < 1e-9);
    std::printf("no_allocation %d\n", allocs == 0);
    const double nan = std::numeric_limits<double>::quiet_NaN(), inf = std::numeric_limits<double>::infinity();
    const V n1 = render(x, mix_then(nan)), n2 = render(x, mix_then(inf));
    std::printf("bad_mix_ignored %d\n", finite(n1) && finite(n2) && diff(n1, half) < 1e-12);
    V bad = x; bad[1000] = nan; bad[1500] = inf; bad[2000] = DBL_MAX;
    const V b1 = render(bad, mix(0.5));
    V big = x; big[1000] = DBL_MAX;
    const V b2 = render(big, [](dkcore::Stage& s) { s.set_drive(0.0); s.set_mix(0.5); s.set_output(1e300); });
    std::vector<float> xf(6000), yf(6000);
    for (int i = 0; i < 6000; ++i) xf[i] = float(x[i]);
    xf[1000] = float(inf); xf[1500] = float(nan); xf[2000] = FLT_MAX;
    auto s = std::make_unique<dkcore::Stage>();
    PREPARE
    s->set_mix(0.5);
    s->process(xf.data(), yf.data(), 6000);
    bool ff = true; for (float v : yf) ff = ff && std::isfinite(v);
    std::printf("output_stays_finite %d\n", finite(b1) && finite(b2) && ff);
}
"""


def grade(ws, python):
    cpp = ws / FULLSTAGE / "cpp"
    with tempfile.TemporaryDirectory() as t:
        src = Path(t) / "probe.cpp"
        src.write_text(PROBE.replace("PREPARE", "s->prepare(48000.0, dkcore::STANDARD);"))
        rc, out = run(["c++", "-std=c++17", "-O2", f"-I{cpp}", src, "-o", Path(t) / "probe"], cpp, 300)
        if rc == 0:
            rc, out = run([Path(t) / "probe"], cpp)
    if rc:
        return {"works": (False, tail(out, 500))}
    o = dict(line.split() for line in out.splitlines() if len(line.split()) == 2)
    ok = {k: v == "1" for k, v in o.items()}
    return {"works": (ok["wet_unchanged"] and ok["dry_aligned"] and ok["half"], o),
            **{k: (ok[k], o) for k in ("no_allocation", "bad_mix_ignored", "output_stays_finite")}}

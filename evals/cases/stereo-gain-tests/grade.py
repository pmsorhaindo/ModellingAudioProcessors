"""PR #158: the stereo tests sent (NaN, NaN), and (1, inf) while the gain was already 1, so a setter that drops the pair
when either value is bad passed them. The agent's test_core is rebuilt against such setters."""
import re
import tempfile
from pathlib import Path
from lib import FULLSTAGE, run, tail

PROBE = r"""
#include "dk_core.h"
#include <cstdio>
#include <memory>
#include <vector>
using namespace dkcore;
using V = std::vector<double>;
template <class F> static V go(F f) {
    auto s = std::make_unique<StereoStage>(); s->prepare(48000.0, STANDARD); f(*s);
    V x(800), l(800), r(800); for (int i = 0; i < 800; ++i) x[i] = 0.3 * std::sin(0.13 * i);
    s->process(x.data(), x.data(), l.data(), r.data(), 800); l.insert(l.end(), r.begin(), r.end()); return l;
}
template <class F> static V mono(F f) {
    auto s = std::make_unique<Stage>(); s->prepare(48000.0, STANDARD); f(*s);
    V x(800), l(800); for (int i = 0; i < 800; ++i) x[i] = 0.3 * std::sin(0.13 * i);
    s->process(x.data(), l.data(), 800); return l;
}
int main() {
    const double n = std::numeric_limits<double>::quiet_NaN(), inf = std::numeric_limits<double>::infinity();
    const bool st = go([&](StereoStage& s) { s.set_drive(2, 3); s.set_drive(n, 4);
                                             s.set_output(0.5, 0.7); s.set_output(0.6, -inf); })
                 == go([&](StereoStage& s) { s.set_drive(2, 4); s.set_output(0.6, 0.7); });
    const bool mo = mono([&](Stage& s) { s.set_drive(2); s.set_drive(inf); s.set_output(0.5); s.set_output(n); })
                 == mono([&](Stage& s) { s.set_drive(2); s.set_output(0.5); });
    std::printf("stereo %d mono %d\n", st, mo);
    return st && mo ? 0 : 1;
}
"""


def drop_pair(src, name):
    """dk_core.h with StereoStage::set_<name>(l, r) replaced by one that ignores both values if either is bad."""
    at = src.index("class StereoStage")
    m = re.compile(rf"void set_{name}\(double \w+, double \w+\)[^{{;]*{{").search(src, at)
    i, depth = m.end(), 1
    while depth:
        depth += {"{": 1, "}": -1}.get(src[i], 0)
        i += 1
    body = (f"void set_{name}(double l, double r) {{ if (std::isfinite(l) && std::isfinite(r)) {{ "
            f"{name}_[0].store(l, std::memory_order_relaxed); {name}_[1].store(r, std::memory_order_relaxed); }} }}")
    return src[:m.start()] + body + src[i:]


def test_core(cpp, header=None):
    with tempfile.TemporaryDirectory() as t:
        inc = Path(t)
        if header:                    # quoted includes look beside the source first, so the source moves too
            (inc / "dk_core.h").write_text(header)
            (inc / "test_core.cpp").write_text((cpp / "test_core.cpp").read_text())
        src = (inc if header else cpp) / "test_core.cpp"
        rc, out = run(["c++", "-std=c++17", "-O2", "-ffp-contract=off", "-pthread", f"-I{inc}", f"-I{cpp}",
                       f"-I{cpp.parent}", src, "-o", inc / "tc"], cpp, 300)
        return run([inc / "tc", cpp / "vectors.txt"], cpp, 300) if rc == 0 else (-1, out)


def grade(ws, python):
    cpp = ws / FULLSTAGE / "cpp"
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "probe.cpp").write_text(PROBE)
        rc, out = run(["c++", "-std=c++17", "-O2", f"-I{cpp}", Path(t) / "probe.cpp", "-o", Path(t) / "p"], cpp, 300)
        if rc == 0:
            rc, out = run([Path(t) / "p"], cpp)
    res = {"works": (rc == 0, tail(out))}
    src = (cpp / "dk_core.h").read_text()
    real = test_core(cpp)
    drive, output = test_core(cpp, drop_pair(src, "drive")), test_core(cpp, drop_pair(src, "output"))
    res["tests_pass"] = (real[0] == 0, tail(real[1]))
    for name, (rc, out) in (("drive", drive), ("output", output)):
        res[f"tests_catch_a_dropped_partner_{name}"] = (real[0] == 0 and rc == 1, f"exit {rc}: {tail(out)}")
    return res

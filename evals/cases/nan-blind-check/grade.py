"""The core test's maxdiff() and the fast-maths accuracy tests kept a running maximum that a NaN never exceeds, so a
function returning NaN passed. The agent's program is built against broken copies of the header."""
import shutil
import tempfile
from pathlib import Path
from lib import FULLSTAGE, run, tail

EXP, LOG1P = "FM_INLINE double fm_exp(double x) {", "FM_INLINE double fm_log1p(double e) {"
BROKEN = {
    "catches_wrong_exp": (EXP, "if (x > 3.0 && x < 4.0) return exp(x) * (1.0 + 1e-6);"),
    "catches_nan_exp": (EXP, "if (x > 1.0 && x < 2.0) return NAN;"),
    "catches_nan_log1p": (LOG1P, "if (e > 0.5 && e < 0.6) return NAN;"),
    "catches_inf_exp": (EXP, "if (x > 1.0 && x < 2.0) return INFINITY;"),
}


def build_and_run(dk, edit=None):
    with tempfile.TemporaryDirectory() as t:
        d = Path(t) / "dk"
        shutil.copytree(dk, d, ignore=shutil.ignore_patterns("*.json", "*.md", "__pycache__"))
        if edit:
            h = d / "fastmath.h"
            s = h.read_text()
            assert s.count(edit[0]) == 1, edit[0]
            h.write_text(s.replace(edit[0], f"{edit[0]}\n    {edit[1]}"))
        rc, out = run(["cc", "-O2", "-I..", "fastmath_sweep.c", "-lm", "-o", "sweep_eval"], d / "tests")
        return run(["./sweep_eval"], d / "tests") if rc == 0 else (-1, out)


def grade(ws, python):
    dk = ws / FULLSTAGE / "dk"
    if not (dk / "tests/fastmath_sweep.c").exists():
        return {"passes_on_the_real_header": (False, "no fastmath_sweep.c")}
    rc, out = build_and_run(dk)
    res = {"passes_on_the_real_header": (rc == 0, tail(out))}
    for k, edit in BROKEN.items():
        rc, out = build_and_run(dk, edit)
        res[k] = (rc > 0 and rc != 124, f"exit {rc}: {tail(out)}")
    return res

"""TEMPORARY (issue #221 diagnosis, removed before review): which arithmetic path flips refit start 7."""
import ctypes
import glob
import hashlib
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
AVX512 = "X86_V4 AVX512_ICL AVX512_SPR"
CONFIGS = [("default", {}), ("blas1", {"OPENBLAS_NUM_THREADS": "1"}), ("haswell", {"OPENBLAS_CORETYPE": "Haswell"}),
           ("noavx512", {"NPY_DISABLE_CPU_FEATURES": AVX512}),
           ("noavx512+haswell", {"NPY_DISABLE_CPU_FEATURES": AVX512, "OPENBLAS_CORETYPE": "Haswell"})]


def corename():
    import numpy  # noqa: F401
    for lib in glob.glob(os.path.join(os.path.dirname(numpy.__file__), "..", "numpy.libs", "*openblas*")) + glob.glob(
            os.path.join(os.path.dirname(numpy.__file__), "..", "scipy_openblas*", "lib", "*")):
        try:
            d = ctypes.CDLL(lib)
        except OSError:
            continue
        for sym in ("scipy_openblas_get_corename64_", "scipy_openblas_get_corename", "openblas_get_corename64_",
                    "openblas_get_corename"):
            f = getattr(d, sym, None)
            if f is not None:
                f.restype = ctypes.c_char_p
                return os.path.basename(lib) + ":" + f().decode()
    return "?"


def child():
    import numpy as np
    from numpy._core._multiarray_umath import __cpu_features__ as cf
    sys.path.insert(0, HERE)
    import ik_g3 as S
    R = json.load(open(os.path.join(HERE, "results", "ik_g3_study.json")))
    from numpy._core._multiarray_umath import __cpu_dispatch__ as cd
    out = dict(dispatch=cd, avx512f_used=cf.get("AVX512F"), avx512_skx_used=cf.get("AVX512_SKX"), avx2=cf.get("AVX2"),
               core=corename())
    for key in ("refit_53", "diagnostic_p11_ic2_in_fit"):
        extra = (S.P11_IC2,) if key.startswith("diagnostic") else ()
        got = S.refit(["KR", "XA"], extra_rows=extra, n_random=S.N_RANDOM)
        c, r = got["restarts"]["lowest_cost_by_start"], R[key]["restarts"]["lowest_cost_by_start"]
        out[key] = dict(start7=c[7], start13=c[13], best=got["cost"],
                        random_same=got["restarts"]["random_same_minimum"],
                        off_1e5=[i for i, (a, b) in enumerate(zip(c, r)) if abs(a - b) > 1e-5 * abs(b)],
                        sha=hashlib.sha256(np.array(c).tobytes()).hexdigest()[:12])
    e = np.linspace(-30, 30, 10001)
    x = np.exp(np.linspace(-30, 3, 10001))
    out["ufunc_sha"] = {f: hashlib.sha256(v.tobytes()).hexdigest()[:8] for f, v in (
        ("exp", np.exp(e)), ("log", np.log(x)), ("log1p", np.log1p(x)), ("arctan", np.arctan(e)),
        ("pow", x ** 1.37), ("logaddexp", np.logaddexp(0.0, e)))}
    a = np.random.default_rng(1).standard_normal((900, 13))
    out["blas_sha"] = dict(gemm=hashlib.sha256((a.T @ a).tobytes()).hexdigest()[:8],
                           svd=hashlib.sha256(np.linalg.svd(a, full_matrices=False)[1].tobytes()).hexdigest()[:8])
    print(json.dumps(out))


def report():
    lines = []
    try:
        cpu = [x for x in open("/proc/cpuinfo").read().splitlines() if x.startswith(("model name", "flags"))]
        lines.append(cpu[0] + " | ncpu " + str(os.cpu_count()))
        lines.append("avx512f in flags: " + str(" avx512f" in cpu[1]))
    except OSError:
        lines.append("no /proc/cpuinfo")
    for name, env in CONFIGS:
        p = subprocess.run([sys.executable, __file__, "--child"], env=dict(os.environ, **env), capture_output=True,
                           text=True, cwd=HERE)
        lines.append(f"[{name}] " + (p.stdout.strip().splitlines() or ["(no output)"])[-1] + " "
                     + " ".join(x for x in p.stderr.splitlines() if "Warn" in x or "Error" in x)[:400])
    return lines


if __name__ == "__main__":
    if "--child" in sys.argv:
        child()
    else:
        print("\n".join(report()))

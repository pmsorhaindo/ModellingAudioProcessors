"""The compiled per-sample loop of the two DK stages (dk/kernel.c): a drop-in for the Python loop, bit for bit.

The Python code is the reference and the definition: dk/stage.py and dk6as6/stage.py with their solvers and valve laws.
kernel.c transcribes their per-sample loops, and Stage.process_internal() of each asks run_12ax7() / run_6as6() for a
block before running its own loop. Outputs, state, counters and iteration counts are bit-identical, so nothing else
changes; it is 20-40x faster (dk/RESULTS.md, "Compiled per-sample loop").

When the Python loop runs instead (a run_*() returned None):
  - $DK_KERNEL is "off" (or "0", "no", "python"): the off switch;
  - there is no C compiler ($CC, else cc / gcc / clang), the build or the load failed, or numpy's BLAS routine was not
    found. Silent: the results are the same, status() says why;
  - a check failed (below). This warns once per process (KernelMismatchWarning), and Python is used from then on;
  - the block is one the kernel does not cover: triode_math="fast", a solver or valve-law function replaced by a test,
    a `record` that is not a tuple or list (the Python loop iterates it twice, so a one-shot iterator gets what that
    loop makes of it), an empty, non-finite or non-1-D input, an ndarray subclass (a masked array: the Python loop sees
    its mask), an operation where Python would raise (kernel.c gives the block back), or a floating-point exception
    the kernel raised that numpy's error state (np.errstate / np.seterr) does not ignore: the Python loop's numpy
    operations could then warn, raise or call, so the block is run again in Python, which does what numpy says.

Checks, in every process, on first use:
  - numpy's `@` calls BLAS for these small products, and its rounding is the library's own. The kernel calls the same
    routine (GEMV_NAMES, found through numpy's own extension module), and every matrix shape it is used on is first
    compared with `@`, bit for bit, on random data;
  - each kind of stage (12AX7; 6AS6 with and without grid current; each matrix size) runs PROBE through both loops,
    from the state of the first stage that asks. Every signal, state and counter must be equal. A stage on which
    Python raises on PROBE (a very low max_it) gives no verdict: its block runs in Python and the next block asks.

The library is kept in $DKCORE_BUILD_CACHE/stage-kernel (default ~/.cache/dkcore-build, "" to compile in every
process), by the C++ harnesses' cache code (cpp/build.py, #199) in a store of its own: one process compiles while the
others wait, an entry appears whole or not at all, and pruning touches only that store's own entries. Its key holds
kernel.c, the command, the machine and the Python and numpy versions.
`python -m dk.kernel` prints the status."""
import contextlib
import copy
import ctypes
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import warnings
import numpy as np
from . import solver, triode

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, "kernel.c")
# -ffp-contract=off: no fused multiply-adds (Python has none). -fno-builtin-pow: pow(x, 2.0) must stay a libm call.
CFLAGS = ["-std=c11", "-O2", "-ffp-contract=off", "-fno-builtin-pow", "-fPIC", "-shared"]
STORE, NAME = "stage-kernel", "stage_kernel"                  # $DKCORE_BUILD_CACHE/stage-kernel/stage_kernel-<key>/
TAG = ("Signature: 8a477f597d28d172789f06886806bc55\n"
       "# The compiled DK stage loop of prototypes/fullstage/dk/kernel.py. See https://bford.info/cachedir/\n")
# cblas_dgemv as numpy links it, and whether its integers are 64-bit: Accelerate (macOS wheels), the bundled OpenBLAS of
# the Linux wheels (scipy-openblas64, then the older openblas64_), then 32-bit builds
GEMV_NAMES = (("cblas_dgemv$NEWLAPACK$ILP64", True), ("scipy_cblas_dgemv64_", True), ("cblas_dgemv64_", True),
              ("cblas_dgemv$NEWLAPACK", False), ("scipy_cblas_dgemv", False), ("cblas_dgemv", False))
MAX_DIM = 16                                                  # kernel.c
_RNG = np.random.default_rng(165)
# V at the stage's input: ordinary drive, then steps far outside it (line search, restarts, the best-iterate path)
PROBE = np.r_[_RNG.normal(0.0, 3.0, 40), _RNG.choice([-60.0, -25.0, 9.0, 40.0], 40), np.zeros(8)]


class KernelMismatchWarning(RuntimeWarning):
    """The compiled loop did not reproduce Python bit for bit in the load check; the Python loop is used."""


class Pristine:
    """Whether the functions and constants of `modules` are still the ones they were imported with: the kernel holds a
    copy of them, so a replaced one (a test's monkeypatch) needs the Python loop."""
    def __init__(self, *modules):
        self._defs = [(vars(m), {k: v for k, v in vars(m).items() if callable(v) or isinstance(v, (int, float))})
                      for m in modules]

    def __call__(self):
        return all(now.get(k) is v for now, defs in self._defs for k, v in defs.items())


_PRISTINE = Pristine(solver, triode)
SAMPLES = dict(kernel=0, python=0)                            # internal samples run by each loop in this process
FPE = ((1, "divide"), (2, "over"), (4, "under"), (8, "invalid"))  # kernel_fpe()'s bits, by np.geterr() name


# ---- build and load ------------------------------------------------------------------------------------------------
def compiler():
    """$CC, else cc / gcc / clang on PATH, else None."""
    for c in (os.environ.get("CC"), "cc", "gcc", "clang"):
        if c and shutil.which(c):
            return shutil.which(c)
    return None


def cache_dir():
    d = os.environ.get("DKCORE_BUILD_CACHE")
    return os.path.join(os.path.expanduser("~"), ".cache", "dkcore-build") if d is None else d


def build():
    """(the shared library's path, whether it is a temporary copy to delete once loaded), compiled if the cache does
    not have it. Raises FileNotFoundError without a compiler, CalledProcessError if it fails."""
    from cpp import build as cache                            # #199's store, locks and pruning (standard library)
    cc = compiler()
    if cc is None:
        raise FileNotFoundError("no C compiler (set CC)")
    cmd = [cc, *CFLAGS, SOURCE, "-lm"]

    def compile_to(path):
        subprocess.run([*cmd, "-o", path], check=True, capture_output=True, text=True)
    root = cache_dir()
    store = cache._store(root, STORE, TAG) if root and cache.fcntl else None
    if store is None:
        path = os.path.join(tempfile.mkdtemp(prefix="dkkernel_"), NAME)
        compile_to(path)
        return path, True
    with open(SOURCE, "rb") as f:
        key = hashlib.sha256(repr((f.read(), cc, CFLAGS, os.uname(), platform.architecture()[0], sys.version,
                                   np.__version__)).encode()).hexdigest()[:32]
    return cache._cached(store, NAME, key, compile_to), False


def _numpy_gemv():
    """(name, address, 64-bit integers) of the cblas_dgemv numpy's `@` calls, or None."""
    from numpy._core import _multiarray_umath
    lib = ctypes.CDLL(_multiarray_umath.__file__)             # symbols are looked up in it and in what it links
    for name, ilp64 in GEMV_NAMES:
        with contextlib.suppress(AttributeError):
            return name, ctypes.cast(getattr(lib, name), ctypes.c_void_p).value, ilp64
    return None


def _sum_is_compensated():
    """Python >= 3.12 adds floats in sum() with Neumaier's compensation; the 6AS6 solver uses sum()."""
    return sum([1.0, 1e100, 1.0, -1e100]) == 2.0


class _Kernel:
    """The loaded library, or why there is none; and the checks it has passed in this process."""
    def __init__(self):
        self.lib, self.gemv, self.shapes, self.stages, self.check_s = None, None, {}, {}, 0.0
        if os.environ.get("DK_KERNEL", "").lower() in ("off", "0", "no", "python"):
            self.why = "switched off by $DK_KERNEL"
            return
        t0 = time.perf_counter()
        try:
            found = _numpy_gemv()
            if found is None:
                raise OSError("numpy's cblas_dgemv not found")
            path, temporary = build()
            lib = ctypes.CDLL(path)
            if temporary:
                shutil.rmtree(os.path.dirname(path), ignore_errors=True)
            self.gemv, address, ilp64 = found
            lib.kernel_init(ctypes.c_void_p(address), int(ilp64), int(_sum_is_compensated()))
        except (OSError, ImportError, AttributeError, subprocess.CalledProcessError) as e:
            self.why = f"{type(e).__name__}: {(getattr(e, 'stderr', None) or str(e)).strip()[:300]}"
            return
        self.lib, self.why, self.load_s = lib, None, time.perf_counter() - t0

    def refuse(self, what):
        self.lib, self.why = None, f"check failed: {what}"
        warnings.warn(f"dk/kernel.c does not reproduce Python bit for bit here ({what}); using the Python loop",
                      KernelMismatchWarning, stacklevel=2)

    def gemv_ok(self, M):
        """Whether the kernel's product is numpy's `@` on M's shape (checked once per shape)."""
        ok = self.shapes.get(M.shape)
        if ok is None:
            rng, y, ok = np.random.default_rng(M.shape), np.empty(M.shape[0]), True
            for _ in range(24):
                A = rng.normal(size=M.shape) * 10.0 ** rng.uniform(-6, 3, M.shape)
                x = rng.normal(size=M.shape[1]) * 10.0 ** rng.uniform(-6, 3, M.shape[1])
                self.lib.kernel_gemv(_ptr(A), *A.shape, _ptr(x), _ptr(y))
                ok = ok and y.tobytes() == (A @ x).tobytes()
            self.shapes[M.shape] = ok
        return ok


_kernel = None
_lock = threading.RLock()
_local = threading.local()                                    # .python: python_loop() is on, on this thread


def _get():
    global _kernel
    if _kernel is None:
        with _lock:
            if _kernel is None:
                _kernel = _Kernel()
    return _kernel


@contextlib.contextmanager
def python_loop():
    """Run this thread's stages in Python inside the with block, whatever the kernel's status."""
    before, _local.python = getattr(_local, "python", False), True
    try:
        yield
    finally:
        _local.python = before


def reload():
    """Forget the library and its checks: the next block reads $DK_KERNEL and builds or loads again."""
    global _kernel
    with _lock:
        _kernel = None


def status():
    """One line: which loop this process uses, and why."""
    k = _get()
    if k.lib is None:
        return f"Python loop ({k.why})"
    checked = f", {len(k.stages)} stage kind(s) and {len(k.shapes)} matrix shapes checked" if k.stages else ""
    return f"compiled loop (dk/kernel.c, gemv {k.gemv}{checked})"


@contextlib.contextmanager
def counting():
    """The internal samples this thread's stages run in the with block, by loop: {"kernel": n, "python": n}."""
    n = dict(kernel=0, python=0)
    _local.counters = getattr(_local, "counters", ()) + (n,)
    try:
        yield n
    finally:
        _local.counters = tuple(c for c in _local.counters if c is not n)


def _count(loop, n):
    SAMPLES[loop] += n
    for c in getattr(_local, "counters", ()):
        c[loop] += n


def loop_name(counts):
    """What a CPU timing of Stage.process measures, from counting()'s counts for it: "pure Python", "compiled loop,
    dk/kernel.c", or both with the share of samples compiled."""
    total = counts["kernel"] + counts["python"]
    if counts["kernel"] == total:
        return "compiled loop, dk/kernel.c" if total else "no DK stage samples"
    if counts["kernel"] == 0:
        return "pure Python"
    return f"compiled loop, dk/kernel.c, for {counts['kernel']} of {total} internal samples, the rest pure Python"


# ---- one block -------------------------------------------------------------------------------------------------------
def _ptr(a):
    return ctypes.c_void_p(a.ctypes.data)


class _Circuit(ctypes.Structure):
    _fields_ = ([(k, ctypes.c_int) for k in ("nx", "ny", "np", "ni")]
                + [(k, ctypes.c_void_p) for k in ("A", "C", "D", "F", "G", "K", "B0", "E0", "H0", "p_dc", "y_dc",
                                                  "i_dc")])


class _Newton(ctypes.Structure):
    _fields_ = ([(k, ctypes.c_double) for k in ("vt", "vcrit", "tol_v", "tol_f")]
                + [(k, ctypes.c_int) for k in ("max_it", "ls_max")])


TRIODE = ("G", "mu", "gamma", "C", "Gg", "xi", "Cg", "Ig0")
PENTODE = ("MU", "EX", "KG1", "KP", "FMAX", "MU3", "V3C", "S3", "P3", "RI", "KVB", "KR", "XA",
           "VA0", "VG2_FLOOR", "VA_FLOOR", "GG", "XI", "CG")
PENTODE_DEFAULTS = dict(RI=0.0, KVB=1e-9, KR=0.0, XA=1.0)     # pentode.cathode_share's
SIGNALS = ("vgk", "vg2k", "vak", "ig1", "ipk")                # kernel_run_6as6's sig


class _Triode(ctypes.Structure):
    _fields_ = [(k, ctypes.c_double) for k in TRIODE]


class _Pentode(ctypes.Structure):
    _fields_ = [(k, ctypes.c_double) for k in PENTODE]


def _circuit(k, m, p_dc, y_dc, i_dc):
    """(_Circuit, the arrays it points to) of a stage, or None for one the kernel does not take."""
    mats = [m[n] for n in "ACDFG"] + [m["K"]]
    if not all(M.dtype == np.float64 and M.flags.c_contiguous and max(M.shape) <= MAX_DIM for M in mats):
        return None
    if not all(k.gemv_ok(M) for M in mats[:5]):
        k.refuse(f"{k.gemv} differs from numpy's @ on one of the shapes {[M.shape for M in mats[:5]]}")
        return None
    arrays = mats + [np.ascontiguousarray(m[n][:, 0]) for n in "BEH"] + [p_dc, y_dc, i_dc]
    (nx, _), (ny, _), (n_p, ni) = m["A"].shape, m["D"].shape, m["K"].shape
    return _Circuit(nx, ny, n_p, ni, *(a.ctypes.data for a in arrays)), arrays


def _newton(newton):
    max_it, tol_v, tol_f = newton
    return _Newton(solver.VT, solver.VCRIT, tol_v, tol_f, max_it, solver.LS_MAX)


def _run(stage, vin, record, covered, kind, function, circuit, state, block):
    """The shared part of run_*(): whether the kernel may take this block, its check, the recorded node voltages.
    block(lib, vin, _Circuit, x, state copies, (node count, their rows, their output), rec, iters) runs it in place and
    returns run_*()'s counters, or None."""
    n = len(vin)
    checking = getattr(_local, "checking", False)             # the kernel's own run of PROBE in _compare
    done = None
    if (covered and n and not getattr(_local, "python", False) and _plain(vin)
            and type(record) in (tuple, list)):                # re-iterable, as the Python loop needs it
        k, vin = _get(), np.asarray(vin)
        lib = k.lib                                           # another thread may refuse it meanwhile
        if (lib is not None and vin.ndim == 1 and vin.dtype.kind in "fiu" and vin.dtype.itemsize <= 8
                and 3 * stage.newton[0] < 2 ** 15):           # the iteration counts are int16
            vin = np.ascontiguousarray(vin, float)
            c = _circuit(k, stage.m, *circuit) if np.isfinite(vin).all() else None
            if c is not None and _checked(k, stage, kind + (stage.m["A"].shape, stage.m["K"].shape), function):
                names = stage.m["out_names"]
                rec = {r: np.empty(n) for r in record}
                nodes = [r for r in rec if r in names]
                idx = np.array([names.index(r) for r in nodes] or [0], dtype=np.int32)
                volts, iters = np.empty((max(len(nodes), 1), n)), np.empty(n, dtype=np.int16)
                x, state = stage.x.copy(), [np.array(s, dtype=float) for s in state]
                tail = block(lib, vin, c[0], x, state, (len(nodes), _ptr(idx), _ptr(volts)), rec, iters)
                if tail is not None and _numpy_would_act(lib.kernel_fpe()):
                    tail = None
                if tail is not None:
                    rec.update((r, volts[j]) for j, r in enumerate(nodes) if r not in SIGNALS)
                    done = (rec, x, *(s.tolist() for s in state), iters, *tail)
    if checking:
        _local.probe_ran = done is not None                   # this thread's own answer, not a shared counter
    else:
        _count("python" if done is None else "kernel", n)
    return done


def _plain(vin):
    """An ndarray itself, or a list or tuple of Python ints and floats: input whose values are all the Python loop
    sees. A subclass (np.ma.MaskedArray, np.matrix) has its own element access and arithmetic."""
    if type(vin) is np.ndarray:
        return True
    return type(vin) in (list, tuple) and all(type(v) in (int, float) for v in vin)


def _numpy_would_act(flags):
    """Whether numpy's error state acts (warns, raises, calls, logs or prints) on one of the floating-point exceptions
    in kernel_fpe()'s flags: then the Python loop must run the block."""
    err = np.geterr()
    return any(flags & bit and err[name] != "ignore" for bit, name in FPE)


def _checked(k, stage, kind, function):
    """Whether the kernel reproduces the Python loop on PROBE for this kind of stage (run once per process)."""
    if getattr(_local, "checking", False):                    # the kernel's own run in _compare
        return True
    ok = k.stages.get(kind)
    if ok is None:
        with _lock:
            if kind in k.stages:
                return k.stages[kind]
            t0, _local.checking = time.perf_counter(), True
            try:
                ran, differs = _compare(stage, function)
            finally:
                _local.checking = False
            ok = ran and not differs
            if ran:
                k.stages[kind] = ok                           # Python raised on PROBE: no verdict, so Python for this
            k.check_s += time.perf_counter() - t0             # block only, and the next one asks again
            if differs:
                k.refuse(f"{kind[0]} stage: {differs}")
    return ok


def _compare(stage, function):
    """(whether the kernel took PROBE, what differs or ""): function (the stage class's process_internal) with either
    loop, on copies of `stage`."""
    results, _local.probe_ran = [], False
    try:
        with warnings.catch_warnings(), np.errstate(all="ignore"):   # the bits, whatever the caller's error state
            warnings.simplefilter("ignore")
            for loop in (python_loop, contextlib.nullcontext):
                s = copy.copy(stage)
                s.iters = []
                record = tuple(stage.m["out_names"]) + (SIGNALS if stage.m["K"].shape[0] == 4 else ("vgk",))
                with loop():
                    rec = function(s, PROBE, record)
                state = {a: np.array(v) for a, v in vars(s).items() if a in STATE}
                results.append(dict(rec, **state, iters=s.iters[0]))
        ran = _local.probe_ran
    except (ArithmeticError, ValueError):                     # Python raises on PROBE at this setting
        return False, ""
    a, b = results
    return ran, ", ".join(sorted(n for n in a if a[n].astype(float).tobytes() != b[n].astype(float).tobytes()))


STATE = ("x", "v", "v_prev", "i", "i_prev", "nonconv", "nonconv_block", "restarted", "out_of_law", "out_of_law_block")


def run_12ax7(stage, vin, record, solve, function):
    """The block of dk.stage.Stage.process_internal(vin, record), function being that method and solve the solver it
    would call: (rec, x, v, v_prev, iters, non-converged samples), the stage itself unchanged; or None: use the Python
    loop."""
    def block(lib, vin, c, x, state, nodes, rec, iters):
        bad = ctypes.c_int64()
        t = _Triode(*(stage.par[p] for p in TRIODE))
        if lib.kernel_run_12ax7(ctypes.c_int64(len(vin)), _ptr(vin), ctypes.byref(c), ctypes.byref(t),
                                ctypes.byref(_newton(stage.newton)), _ptr(x), *map(_ptr, state), *nodes,
                                _ptr(rec["vgk"]) if "vgk" in rec else None, _ptr(iters), ctypes.byref(bad)):
            return None
        return (bad.value,)
    covered = (solve is solver.solve and stage.ev is triode.EVAL["libm"] and _PRISTINE()
               and all(p in stage.par for p in TRIODE))
    return _run(stage, vin, record, covered, ("12AX7",), function, (stage.p_dc, stage.y_dc, stage.i0),
                (stage.v, stage.v_prev), block)


def run_6as6(stage, vin, record, pristine, constants, function):
    """run_12ax7 for dk6as6.stage.Stage: (rec, x, i, i_prev, iters, non-converged, outside the law, restarted), or
    None. pristine: whether the stage's solver and law are the ones kernel.c transcribes; constants: pentode.py's
    VA0, VG2_FLOOR and VA_FLOOR."""
    grid = stage.grid is not None

    def block(lib, vin, c, x, state, nodes, rec, iters):
        count = (ctypes.c_int64 * 3)()
        p = dict(PENTODE_DEFAULTS, **{k: v for k, v in stage.par.items() if k in PENTODE}, **constants,
                 **({k: stage.grid[k] for k in ("GG", "XI", "CG")} if grid else dict(GG=0.0, XI=1.0, CG=1.0)))
        sig = (ctypes.c_void_p * len(SIGNALS))(*(rec[s].ctypes.data if s in rec else None for s in SIGNALS))
        if lib.kernel_run_6as6(ctypes.c_int64(len(vin)), _ptr(vin), ctypes.byref(c),
                               ctypes.byref(_Pentode(*(p[k] for k in PENTODE))), ctypes.byref(_newton(stage.newton)),
                               _ptr(x), *map(_ptr, state), *nodes, sig, _ptr(iters), count):
            return None
        return tuple(count)
    covered = pristine and all(k in stage.par for k in PENTODE[:9])
    return _run(stage, vin, record, covered, ("6AS6 with grid current" if grid else "6AS6",), function,
                (stage.p_dc, stage.y_dc, stage.i_dc), (stage.i, stage.i_prev), block)


if __name__ == "__main__":
    from dk import kernel, stage                              # the package's module, not this __main__ copy
    for quality in stage.QUALITY:
        stage.Stage(48000.0, quality=quality).process(np.zeros(8))
    print(kernel.status())
    if kernel._get().lib is not None:
        print(f"load {1e3 * kernel._get().load_s:.1f} ms, checks {1e3 * kernel._get().check_s:.1f} ms")

"""dk/kernel.c, the compiled per-sample loop, against the Python loops of dk/stage.py and dk6as6/stage.py: bit for bit
in every output, recorded signal, state and counter; and Python wherever the kernel is off, absent, wrong or replaced.
Without a C compiler the comparisons are skipped (the run's last lines say which loop was used)."""
import contextlib
import multiprocessing
import os
import sys
import threading
import time
import warnings
from concurrent.futures import ProcessPoolExecutor
import numpy as np
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from cpp import build as cache  # noqa: E402 -- after the sys.path setup
from dk import kernel, solver, stage as S12  # noqa: E402 -- after the sys.path setup
from dk6as6 import lpf, pentode, solver as solver6, stage as S6  # noqa: E402 -- after the sys.path setup

FS = 48000.0
STATE = kernel.STATE + ("iters",)
SIGNALS_12, SIGNALS_6 = ("out", "k", "vgk"), ("out", "a", "k", "vgk", "vg2k", "vak", "ig1", "ipk")
MODES = [(m, b, h, sh) for m, b in (("P1", 0.1), ("P1", 0.6), ("T", 0.5), ("P2", 0.25))
         for h, sh in ((1.0, "RSD-1"), (0.0, "RSD-1"))] + [("T", 0.6, 1.0, "RSD-2"), ("T", 0.6, 1.0, "EHX-1")]


@pytest.fixture
def fresh(monkeypatch, tmp_path):
    """The loader as a new process would find it, with an empty cache; restored afterwards."""
    monkeypatch.setenv("DKCORE_BUILD_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("DK_KERNEL", raising=False)
    kernel.reload()
    yield monkeypatch
    monkeypatch.undo()
    kernel.reload()


@pytest.fixture
def compiled():
    if kernel._get().lib is None:
        pytest.skip(kernel.status())


def stage6(mode="P1", bias=0.45, hardness=1.0, shape="RSD-1", fs=FS, **kw):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", S6.ExperimentalWarning)
        return S6.Stage(fs, mode=mode, bias=bias, grid_hardness=hardness, grid_shape=shape, experimental=True, **kw)


def blocks(drive, f, seed=0):
    """Consecutive input blocks of different lengths: a tone, noise far over the drive, silence."""
    n = np.arange(48)
    return [drive * np.sin(2 * np.pi * f * n / FS), np.random.default_rng(seed).normal(0.0, 3 * drive, 17), np.ones(1),
            np.zeros(6)]


def run(st, xs, record, between=lambda st, k: None):
    """Every array and counter st produces over the blocks xs, and the warnings it gives."""
    out = []
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        for k, x in enumerate(xs):
            r = st.process(x, record)
            out += [r[n] for n in record] + [r["_internal"][n] for n in record]
            out += [np.array(getattr(st, a)) for a in STATE if a != "iters" and hasattr(st, a)]
            between(st, k)
    return out + [np.concatenate(st.iters)], [(i.category, str(i.message)) for i in w]


def assert_same(make, xs, record, errstate=None, **kw):
    """make()'s stage gives the same bits, dtypes and warnings from both loops, the kernel running every sample. Only a
    block with a non-finite value may go to Python: with Newton capped the stage is chaotic, and one libm's rounding
    can take it there where another's does not. errstate: numpy's error state for both runs."""
    before = dict(kernel.SAMPLES)
    with np.errstate(**(errstate or {})):
        a, wa = run(make(), xs, record, **kw)
    ran = {k: kernel.SAMPLES[k] - before[k] for k in before}
    with kernel.python_loop(), np.errstate(**(errstate or {})):
        b, wb = run(make(), xs, record, **kw)
    assert ran["kernel"] + ran["python"] == sum(len(i) for i in xs) * make().os
    assert ran["python"] == 0 or not all(np.isfinite(p).all() for p in b), (ran, kernel.status())
    assert len(a) == len(b) and all(p.dtype == q.dtype and p.tobytes() == q.tobytes() for p, q in zip(a, b))
    assert wa == wb
    return a, wa


@pytest.mark.parametrize("drive,f", [(0.01, 1000.0), (2.0, 19037.0), (8.0, 5000.0), (40.0, 15037.0)])
@pytest.mark.parametrize("quality,filt,bias", [("hq", "fir", 1.0), ("standard", "iir", 2.0), ("eco", "fir", 0.5)])
def test_12ax7_is_bit_identical(compiled, quality, filt, bias, drive, f):
    assert_same(lambda: S12.Stage(FS, quality=quality, filt=filt, bias=bias), blocks(drive, f), SIGNALS_12)


@pytest.mark.parametrize("drive,f", [(0.01, 1000.0), (8.0, 15037.0), (40.0, 5000.0)])
@pytest.mark.parametrize("quality", ["standard", "hq"])
@pytest.mark.parametrize("mode,bias,hardness,shape", MODES)
def test_6as6_is_bit_identical(compiled, mode, bias, hardness, shape, quality, drive, f):
    assert_same(lambda: stage6(mode, bias, hardness, shape, quality=quality), blocks(drive, f), SIGNALS_6)


@pytest.mark.parametrize("fs", [44100.0, 96000.0])
@pytest.mark.parametrize("tier", S6.TIERS)
@pytest.mark.parametrize("mode,bias", [("P1", 0.45), ("T", 0.35)])
def test_6as6_offered_tiers_are_bit_identical(compiled, mode, bias, tier, fs):
    """#113's offered tiers (HQ is 32x at 44.1 kHz), at a host rate with its own k140 design and one without (#214)."""
    quality = S6.tier_quality(tier, fs)
    assert_same(lambda: stage6(mode, bias, quality=quality, fs=fs), blocks(8.0, 5000.0), SIGNALS_6)


def test_other_valve_parameters_and_subclasses(compiled):
    """REFIT_51 has no KR / XA (the law's defaults); lpf.Stage runs its filter on the base class's loop."""
    assert_same(lambda: stage6(pentode=pentode.REFIT_51), blocks(8.0, 1000.0), SIGNALS_6)
    assert_same(lambda: lpf.Stage(FS, lpf="7k"), blocks(8.0, 1000.0), ("out", "vgk"))


def capped(st, max_it):
    st.newton = (max_it, *st.newton[1:])                      # after the DC solve, which needs more
    return st


@pytest.mark.parametrize("make", [lambda: S12.Stage(FS), stage6, lambda: stage6("T", 0.5),
                                  lambda: stage6(hardness=0.0)])
def test_nonconverged_samples_keep_the_same_iterate_count_and_warning(compiled, make):
    """With 2 iterations, wild trial steps overflow the 6AS6 law: math's OverflowError in Python, which its solver
    catches, and the overflow flag in C, which under numpy's default state sends the block to Python (by design:
    test_numpy_error_state_is_obeyed). So the two loops are compared with those flags ignored."""
    make().process(np.ones(4))                                # the kind is checked (the probe raises at 2 iterations)
    _, warned = assert_same(lambda: capped(make(), 2), blocks(20.0, 5000.0), ("out", "vgk"),
                            errstate=dict(over="ignore", invalid="ignore"))
    assert any(c is S12.NonConvergenceWarning for c, _ in warned)


def test_restarts_are_counted_alike(compiled):
    """Newton capped so that some samples converge only from a later start, and some from none (#112)."""
    x = [40.0 * np.sin(2 * np.pi * 5000 * np.arange(200) / FS)]
    st = capped(stage6("T", 0.5), 4)
    run(st, x, ("out",))
    assert 0 < st.nonconv < st.restarted
    assert_same(lambda: capped(stage6("T", 0.5), 4), x, SIGNALS_6)


def test_samples_outside_the_law_are_counted_alike(compiled):
    _, warned = assert_same(lambda: stage6("T", 0.6, 0.0), blocks(8.0, 1000.0), ("out",))
    assert any(c is S6.OutOfLawWarning for c, _ in warned)


def test_python_raises_where_it_did(compiled):
    """A wild iterate overflows the law without grid current: the same exception, and the stage left as it was."""
    x = 40.0 * np.sin(2 * np.pi * 5000 * np.arange(200) / FS)
    states = []
    for loop in (kernel.python_loop, contextlib.nullcontext):
        st = capped(stage6(hardness=0.0), 3)
        with loop(), pytest.raises(OverflowError):
            st.process(x)
        states.append([np.array(getattr(st, a)).tobytes() for a in STATE if hasattr(st, a)])
    assert states[0] == states[1]


def test_a_stage_python_raises_on_does_not_turn_the_kernel_off(compiled, fresh):
    """The first stage of its kind to ask is one on which Python raises on the probe: the next one is still compiled."""
    with contextlib.suppress(ArithmeticError):
        capped(stage6(hardness=0.0), 2).process(np.ones(4))
    before = dict(kernel.SAMPLES)
    stage6(hardness=0.0).process(np.ones(4))
    assert kernel.SAMPLES == dict(before, kernel=before["kernel"] + 32)


def test_swap_bias_between_blocks(compiled):
    assert_same(lambda: S12.Stage(FS), blocks(8.0, 1000.0), SIGNALS_12,
                between=lambda st, k: st.swap_bias(1.0 + 0.5 * k))


def test_input_the_kernel_leaves_to_python(compiled):
    """Empty blocks, NaN, and the fast maths run in Python; a list, integers and float32 are converted exactly."""
    st, before = S12.Stage(FS), dict(kernel.SAMPLES)
    st.process(np.zeros(0))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        S12.Stage(FS).process_internal(np.array([0.0, np.nan]))
    S12.Stage(FS, triode_math="fast").process(np.ones(2))
    assert kernel.SAMPLES == dict(before, python=before["python"] + 2 + 16)
    for x in ([1, 2, 3], np.array([1, 2, 3]), np.array([0.1, 0.2], np.float32), np.arange(8.0)[::2]):
        a, b = S12.Stage(FS), S12.Stage(FS)
        with kernel.python_loop():
            want = b.process_internal(x)["out"]
        assert a.process_internal(x)["out"].tobytes() == want.tobytes()


MAKERS = [lambda: S12.Stage(FS), stage6, lambda: stage6(hardness=0.0)]


def outcome(make, x, loop, errstate=None, record=("out",)):
    """What process_internal(x, record) does with one loop under an error state: (its output's bits, or the
    exception's type and message; the warnings and error-state calls it gave; the samples each loop ran)."""
    st, before, calls = make(), dict(kernel.SAMPLES), []
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        try:
            with loop(), np.errstate(call=lambda kind, flag: calls.append(kind), **(errstate or {})):
                got = st.process_internal(x, record)["out"].tobytes()
        except Exception as e:                                # noqa: BLE001 -- the exception is the outcome
            got = (type(e), str(e))
    return (got, [(i.category, str(i.message)) for i in w] + calls), {k: kernel.SAMPLES[k] - before[k] for k in before}


@pytest.mark.parametrize("make", MAKERS)
def test_a_masked_array_runs_in_python(compiled, make):
    """The Python loop sees a masked array's mask (a masked sample is np.ma.masked), so only it runs one."""
    x = np.ma.masked_array([0.0, 25.0, 1.0], mask=[False, True, False])
    want, _ = outcome(make, x, kernel.python_loop)
    got, ran = outcome(make, x, contextlib.nullcontext)
    assert got == want and ran == dict(kernel=0, python=3)


@pytest.mark.parametrize("make", MAKERS)
@pytest.mark.parametrize("errstate", [dict(under="raise"), dict(under="warn"), dict(under="call"), dict(all="raise")])
@pytest.mark.parametrize("x,record", [([1e-310, 0.5], ("out",)),
                                      ([2.0 ** -999], ("out",)),        # underflows in an output row not recorded
                                      ([2.0 ** -999], ("out", "k"))])   # (#208 review, round 2)
def test_numpy_error_state_is_obeyed(compiled, make, errstate, x, record):
    """A sample that underflows in the Python loop's numpy operations: under an error state that acts on underflow the
    kernel's raised flags send the block to Python, which raises, warns or calls; under the default state, which
    ignores underflow, the block is compiled and equal."""
    x, n = np.array(x), len(x)                           # internal samples: process_internal takes them as they are
    want, _ = outcome(make, x, kernel.python_loop, errstate, record)
    got, ran = outcome(make, x, contextlib.nullcontext, errstate, record)
    assert want != outcome(make, x, kernel.python_loop, record=record)[0]    # the state does act here
    assert got == want and ran == dict(kernel=0, python=n)
    got, ran = outcome(make, x, contextlib.nullcontext, record=record)
    assert got == outcome(make, x, kernel.python_loop, record=record)[0] and ran == dict(kernel=n, python=0)


@pytest.mark.parametrize("make,signal", [(MAKERS[0], "vgk"), (MAKERS[1], "ig1"), (MAKERS[2], "vak"),
                                         (MAKERS[1], "out")])
def test_a_one_shot_record_iterator_runs_in_python(compiled, make, signal):
    """The Python loop iterates `record` twice (its dict, then the node rows), so an iterator gets what that loop makes
    of it: the kernel leaves it to Python (#208 review, round 2). A recorded valve signal is filled in; a node row,
    which the loop looks up on the second pass, is not (np.empty's contents), so only the names are compared there."""
    x = np.ones(4)
    with kernel.python_loop():
        want = make().process_internal(x, iter((signal,)))
    before = dict(kernel.SAMPLES)
    got = make().process_internal(x, iter((signal,)))
    assert kernel.SAMPLES == dict(before, python=before["python"] + 4)
    assert list(got) == list(want) == [signal]
    if signal != "out":
        assert got[signal].tobytes() == want[signal].tobytes()
    as_list, as_tuple = (make().process_internal(x, r)[signal].tobytes() for r in ([signal], (signal,)))
    assert as_list == as_tuple


@pytest.mark.parametrize("module,name", [(solver, "_resid"), (solver, "pnjlim"), (S12, "solve")])
def test_a_replaced_function_runs_in_python(compiled, monkeypatch, module, name):
    calls, orig = [], getattr(module, name)
    monkeypatch.setattr(module, name, lambda *a, **k: calls.append(0) or orig(*a, **k))
    S12.Stage(FS).process_internal(np.ones(3))
    assert len(calls) > 3


@pytest.mark.parametrize("module,name", [(solver6, "solve_grid"), (S6, "solve_grid_restarts"),
                                         (pentode, "cathode_share")])
def test_a_replaced_6as6_function_runs_in_python(compiled, monkeypatch, module, name):
    st, calls, orig = stage6(), [], getattr(module, name)
    monkeypatch.setattr(module, name, lambda *a, **k: calls.append(0) or orig(*a, **k))
    st.process_internal(np.ones(3))
    assert len(calls) >= 3


# ---- the loader ------------------------------------------------------------------------------------------------------
def output():
    x = blocks(8.0, 5000.0)[1]
    return [st.process(x)["out"].tobytes() for st in (S12.Stage(FS), stage6())]


def python_output():
    with kernel.python_loop():
        return output()


@pytest.mark.parametrize("setting", ["off", "0", "Python"])
def test_off_switch(fresh, setting):
    fresh.setenv("DK_KERNEL", setting)
    before = kernel.SAMPLES["kernel"]
    with kernel.counting() as ran:
        assert output() == python_output() and kernel.SAMPLES["kernel"] == before
    assert "switched off" in kernel.status() and kernel.loop_name(ran) == "pure Python"


def test_a_timing_is_labelled_by_the_loop_that_ran_it(compiled):
    """validate.py's CPU records name the loop from the samples they timed: the fast maths is never compiled."""
    labels = []
    for make in (lambda: S12.Stage(FS), lambda: S12.Stage(FS, triode_math="fast")):
        with kernel.counting() as ran:
            make().process(np.ones(4))
        labels.append(kernel.loop_name(ran))
    with kernel.counting() as ran:
        S12.Stage(FS).process(np.ones(4))
        S12.Stage(FS, triode_math="fast").process(np.ones(4))
    assert labels == ["compiled loop, dk/kernel.c", "pure Python"]
    assert kernel.loop_name(ran) == "compiled loop, dk/kernel.c, for 32 of 64 internal samples, the rest pure Python"


def test_a_probe_the_kernel_gives_back_is_no_verdict_whatever_other_threads_run(compiled, fresh):
    """While one thread checks a kind, a compiled block of another kind on another thread neither certifies the probe
    nor goes uncounted (#208 review)."""
    S12.Stage(FS).process(np.ones(4))                         # the 12AX7 kind is checked
    inside, other_done = threading.Event(), threading.Event()
    real = kernel._numpy_would_act

    def gives_back_in_the_probe(flags):                       # the probe's compiled run hands its block to Python
        if getattr(kernel._local, "checking", False):
            inside.set()
            assert other_done.wait(30)
            return True
        return real(flags)
    fresh.setattr(kernel, "_numpy_would_act", gives_back_in_the_probe)

    def other():
        assert inside.wait(30)
        S12.Stage(FS).process(np.ones(4))
        other_done.set()
    before, t = dict(kernel.SAMPLES), threading.Thread(target=other)
    t.start()
    stage6().process(np.ones(4))
    t.join()
    assert not any(kind[0].startswith("6AS6") for kind in kernel._get().stages)
    assert kernel.SAMPLES == dict(kernel=before["kernel"] + 32, python=before["python"] + 32)


def edited(fresh, tmp_path, old, new):
    """Point the loader at a kernel.c with one edit."""
    with open(kernel.SOURCE) as f:
        src = f.read()
    assert src.count(old) == 1
    (tmp_path / "kernel.c").write_text(src.replace(old, new))
    fresh.setattr(kernel, "SOURCE", str(tmp_path / "kernel.c"))


@pytest.mark.parametrize("old,new,what", [
    # the step limiting; Ig1 by a few ulps; the line search only; the BLAS product by one ulp
    ("vold + vt * log(arg)", "vold + 1.5 * vt * log(arg)", "12AX7"),
    ("const double ipk = ik - ig1;", "const double ipk = ik - ig1 * (1.0 + 1e-15);", "6AS6"),
    ("lam *= 0.5;\n                for", "lam *= 0.25;\n                for", "6AS6"),
    ("0.0, y, 1);\n    else", "0.0, y, 1), y[0] = nextafter(y[0], 9.0);\n    else", "@")])
def test_a_wrong_kernel_is_refused(compiled, fresh, tmp_path, old, new, what):
    """A kernel that differs from Python, however little, warns once and is not used: the results stay Python's."""
    if what == "@" and not dict(kernel.GEMV_NAMES)[kernel._get().gemv]:
        pytest.skip("numpy has a 32-bit BLAS here")
    edited(fresh, tmp_path, old, new)
    kernel.reload()
    want = python_output()
    with pytest.warns(kernel.KernelMismatchWarning, match=what) as w:
        assert output() == want
    assert len([i for i in w if i.category is kernel.KernelMismatchWarning]) == 1
    assert "check failed" in kernel.status()
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert output() == want


def test_no_compiler_or_a_failed_build_is_silent(fresh, tmp_path):
    want = python_output()
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with fresh.context() as m:
            m.setattr(kernel, "compiler", lambda: None)
            assert output() == want and "no C compiler" in kernel.status()
        if kernel.compiler() is None:
            return
        edited(fresh, tmp_path, "#include <math.h>", "not C")
        kernel.reload()
        assert output() == want and "CalledProcessError" in kernel.status()
        assert not [n for n in os.listdir(tmp_path / "cache" / kernel.STORE) if n.startswith(cache._TMP)]


def _worker(cache):
    os.environ["DKCORE_BUILD_CACHE"] = cache
    return S12.Stage(FS).process(np.ones(4))["out"].tobytes(), kernel.status()


def test_processes_starting_at_once_share_one_build(compiled, tmp_path):
    with ProcessPoolExecutor(4, mp_context=multiprocessing.get_context("spawn")) as ex:
        got = list(ex.map(_worker, [str(tmp_path / "cache")] * 8))
    assert len(set(got)) == 1 and got[0][1].startswith("compiled")
    assert os.listdir(tmp_path / "cache") == [kernel.STORE]
    tag, entry = sorted(e for e in os.listdir(tmp_path / "cache" / kernel.STORE) if not e.endswith(".lock"))
    assert tag == "CACHEDIR.TAG" and entry.startswith("stage_kernel-")


def test_the_cache_deletes_only_its_own_old_entries(compiled, fresh, tmp_path):
    """A build prunes old entries of its own store only: not the C++ harnesses' store, nor anything else in the cache
    (#208 review)."""
    root, old = tmp_path / "cache", time.time() - 2 * cache.CACHE_DAYS * 86400
    kernel.build()                                            # makes the store
    store = root / kernel.STORE
    harness = cache._store(str(root))                         # cpp/build.py's own store, with one old entry
    # old: a file and an entry-like directory in the cache, an entry of the harnesses' store, a file in this store
    paths = [root / "notes.txt", root / ("stage_kernel-" + "0" * 32), os.path.join(harness, "test_core-" + "1" * 32),
             store / "notes.txt"]
    stale = store / ("stage_kernel-" + "3" * 32)              # old, and this store's own: the one to prune
    for p in (paths[1], paths[2], stale):
        os.makedirs(p)
        open(os.path.join(p, os.path.basename(str(p)).split("-")[0]), "w").close()
    for p in (paths[0], paths[3]):
        open(p, "w").close()
    for p in [*paths, stale, harness]:
        os.utime(p, (old, old))
    edited(fresh, tmp_path, "#include <math.h>", "#include <math.h>\n/* another key */")
    kernel.build()                                            # a miss: compiles, and prunes
    assert all(os.path.exists(p) for p in [*paths, harness]) and not os.path.exists(stale)

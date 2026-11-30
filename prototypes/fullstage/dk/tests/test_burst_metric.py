"""The shared burst recovery-time metric (#124): analysis.tail_tau and dk/validate.burst_compare, used by the 12AX7
and 6AS6 stages, the WDF stage, the C++ parity checks and the ngspice convergence checks. Defined and documented in
analysis.py. These tests need no simulation: synthetic records and the committed records / references.
Run from prototypes/fullstage:  python -m pytest -q dk/tests/test_burst_metric.py
"""
import json
import math
import os
import sys
import numpy as np
import pytest
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
import analysis as A  # noqa: E402 -- after the sys.path setup
from dk import validate as V  # noqa: E402 -- after the sys.path setup

TG = np.arange(0.0, 0.119, 0.5e-3)          # spice/run_refs.burst_metrics' trajectory grid, 0-118.5 ms
REST = -1.5


def record(v, rest=REST, t=TG):
    """A burst_metrics-shaped record whose cycle-mean deviation from rest is v(t) (the post-burst part is what counts;
    min_vgk / t_min are the trajectory's)."""
    vv = v(t)
    i = int(np.argmin(vv))
    return dict(rest_vgk=rest, min_vgk=rest + float(vv[i]), t_min=float(t[i]), recovery_tau_s=float("nan"),
                traj_t=t.tolist(), traj_vgk=(rest + vv).tolist())


def expo(a, tau):
    return lambda t: np.where(t >= 0.030, a * np.exp(-(t - 0.030) / tau), -2.0)


def load(rel):
    return json.load(open(os.path.join(ROOT, rel)))


@pytest.mark.parametrize("tau", [5.2e-3, 12.75e-3, 40.3e-3, 87.6e-3, 300e-3])     # 1/e between grid samples
@pytest.mark.parametrize("a", [-1.4, 1.1e-4])
def test_single_exponential_gives_its_time_constant(tau, a):
    """Whether the recovery reaches 1/e inside the trace (fit to the first e-fold) or not (fit to 118 ms), the tail tau
    of a single exponential is its time constant, for either sign and any size of tail (P2 0.6 mA's is 110 uV)."""
    r = record(expo(a, tau))
    assert A.tail_tau(r) == pytest.approx(tau, rel=1e-9)
    w = A.tail_window(r)
    assert w[0] == pytest.approx(0.031)
    t_efold = 0.031 + tau                                   # v / v(31 ms) = 1/e
    assert w[1] == pytest.approx(min(0.118, np.floor((t_efold - 1e-12) / 5e-4) * 5e-4), abs=1e-12)


def test_overshoot_through_rest_still_has_a_recovery_time():
    """The 12AX7's bypass-cap recovery overshoots rest at ~77 ms. A fit over the whole tail cannot take the log
    there; the first e-fold ends before the crossing, so the recovery time is still measured (and not NaN)."""
    r = record(lambda t: np.where(t >= 0.030, -1.5 * np.exp(-(t - 0.030) / 12e-3) + 0.05 * np.exp(-(t - 0.030) / 60e-3)
                                  - 0.05 * np.exp(-(t - 0.030) / 2e-3), -2.0))
    v = np.array(r["traj_vgk"]) - REST
    assert np.any(v[TG > 0.031] > 0)                        # crosses rest inside the trace
    w = A.tail_window(r)
    assert w[1] < 0.06 and np.all(v[(TG >= w[0] - 1e-9) & (TG <= w[1] + 1e-9)] < 0)
    assert 10e-3 < A.tail_tau(r) < 14e-3


def test_samples_before_31ms_do_not_matter():
    """Defect 1 (analysis.py): the padded crossing took v0 from the 30.5 ms sample, whose window holds the burst's end.
    The tail tau ignores everything before 31 ms."""
    r = record(expo(1.1e-4, 87.6e-3))
    p = dict(r, traj_vgk=list(r["traj_vgk"]))
    for i in np.nonzero(TG < 0.031 - 1e-9)[0]:
        p["traj_vgk"][i] += 0.7e-4 * (1 + i % 3)
    assert A.tail_tau(p) == A.tail_tau(r)


def test_fails_closed():
    """No window in the reference (v0 = 0, or too fast for the 0.5 ms grid): the recovery is not tested. A DK record
    that crosses rest inside the reference's window has no decay constant there: tau_rel is inf and the burst fails."""
    ref = record(expo(-1.4, 12.75e-3))
    flat = record(lambda t: np.where(t >= 0.030, 0.0, -2.0))
    fast = record(expo(-1.4, 0.2e-3))
    assert A.tail_window(flat) is None and np.isnan(A.tail_tau(flat))
    assert A.tail_window(fast) is None and np.isnan(A.tail_tau(fast))
    b = V.burst_compare(ref, flat)
    assert b["tau_tested"] is False and b["tau_rel"] is None
    wrong = record(lambda t: np.where(t >= 0.030, -1.4 * np.exp(-(t - 0.030) / 12.75e-3) + 0.6, -2.0))
    b = V.burst_compare(wrong, ref)
    assert b["tau_tested"] and b["tau_rel"] == float("inf") and not V.burst_ok(b)
    b = V.burst_compare(record(expo(-1.4, 12.75e-3 * 1.02)), ref)    # 2 % slower: fails CRIT's 1 %
    assert b["tau_rel"] == pytest.approx(0.02, rel=1e-6) and not V.burst_ok(b)


def test_dk_record_is_fitted_on_the_reference_window():
    ref = record(expo(-1.4, 12.75e-3))
    dk = record(expo(-1.4, 13.5e-3))                        # its own first e-fold would end one sample later
    assert A.tail_window(dk) != A.tail_window(ref)
    b = V.burst_compare(dk, ref)
    assert b["tail_window_s"] == A.tail_window(ref)
    assert b["tail_tau_s"]["dk"] == A.tail_tau(dk, A.tail_window(ref))


def test_12ax7_reference_recovery_is_the_bypass_cap_e_fold():
    """reference_dz.json: the tail tau is fitted over 31-43.5 ms (its first e-fold) and matches the trajectory's own
    1/e crossing (linearly interpolated) to 3 %; the decay is not a pure exponential (the overshoot's slower term)."""
    r = load("spice/reference_dz.json")["burst"]
    w = A.tail_window(r)
    assert w == pytest.approx((0.031, 0.0435))
    t, v = np.array(r["traj_t"]), np.array(r["traj_vgk"]) - r["rest_vgk"]
    m = t >= 0.031 - 1e-9
    t, x = t[m], v[m] / v[m][0]
    j = int(np.nonzero(x < np.exp(-1))[0][0])
    crossing = t[j - 1] + (x[j - 1] - np.exp(-1)) / (x[j - 1] - x[j]) * (t[j] - t[j - 1]) - 0.031
    assert abs(A.tail_tau(r) / crossing - 1) < 0.03, (A.tail_tau(r), crossing)


def test_p2_0p6mA_committed_records():
    """The case #124 was opened for, from the committed DK records and reference (results_P2.json): the tail tau agrees
    to 0.03 % (CRIT 1 %) where the padded crossing was 52.5 % off."""
    ref = load("spice6as6/reference_dual_P2_0.6mA.json")["burst"]
    for q, r in load("dk6as6/results_P2.json")["0.6"].items():
        b = V.burst_compare(r["burst"], ref)
        assert b["tau_tested"] and b["tau_rel"] < 1e-3 and V.burst_ok(b), (q, b)
        assert b["padded_tau_rel"] > 0.5, (q, b)


def test_committed_12ax7_comparisons_are_current():
    """Every committed dk.validate.run record (RESCORE_FILES) holds the comparison burst_compare gives today, and its
    burst passes against (ii). A stale record means `python -m dk.validate --rescore` was not run."""
    R = {m: V.ref(m)["burst"] for m in ("dz", "koren")}
    n = 0
    for fn in V.RESCORE_FILES:
        for r in V._runs(load(fn)):
            for m, o in r["vs"].items():
                now = json.loads(json.dumps(V.burst_compare(r["burst"], R[m]), default=float))
                assert _same(now, o["burst"]), (fn, m)
            assert r["pass_vs_dz"]["burst"] is True and r["vs"]["dz"]["burst"]["tau_tested"], fn
            n += 1
    assert n == 66


def _same(a, b):
    """Equal, with NaN equal to NaN (6AS6 records hold NaN cross / padded taus) and floats to rounding: the fit's last
    bits differ between platforms' LAPACK (the committed records were rescored on macOS arm64; CI also runs Linux)."""
    if isinstance(a, dict):
        return isinstance(b, dict) and a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)):
        return isinstance(b, (list, tuple)) and len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, float) and isinstance(b, float):
        return bool((np.isnan(a) and np.isnan(b)) or a == b or math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12))
    return a == b


def test_committed_6as6_comparisons_are_current():
    """As above for every committed 6AS6 record (dk6as6/validate.rescore_files): rescoring changes nothing, and no burst
    pass, fail or not-compared status has moved from what is committed. A stale record means
    `python -m dk6as6.validate --rescore` was not run."""
    import copy
    import warnings
    from dk6as6 import validate as V6
    n = 0
    for fn in V6.rescore_files():
        res = json.load(open(fn))
        new = copy.deepcopy(res)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            rep = V6.rescore_record(new)
        assert _same(json.loads(json.dumps(new, default=float)), res), fn
        n += len(rep)
    assert n == 166


def test_spice6as6_convergence_uses_the_tail_tau(monkeypatch):
    """spice6as6/run_refs.convergence (the TIGHT ngspice check) compares the tail tau over the committed reference's
    window, as burst_compare does, and keeps the padded crossing as padded_tau_rel. ngspice is not run: the "TIGHT"
    result is the committed P2 0.6 mA DK record, so the expected numbers are burst_compare's."""
    from spice6as6 import run_refs as R6
    a = load("spice6as6/reference_dual_P2_0.6mA.json")
    dk = load("dk6as6/results_P2.json")["0.6"]["standard"]
    tight = dict(a, op=dict(a["op"]), burst=dk["burst"])
    written = {}
    monkeypatch.setattr(R6, "run", lambda *args, **kw: tight)
    monkeypatch.setattr(R6, "write_json", lambda path, d: written.setdefault(path, d))
    d = R6.convergence("dual", 0.6, "P2")
    want = V.burst_compare(dk["burst"], a["burst"])
    assert d["burst"]["tau_rel"] == want["tau_rel"] < 1e-3
    assert d["burst"]["padded_tau_rel"] == want["padded_tau_rel"] > 0.5
    assert list(written.values()) == [d]

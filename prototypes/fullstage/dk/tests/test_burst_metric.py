"""The shared burst metrics: the recovery time (#124, analysis.tail_tau) and the shift (#167, analysis.burst_shift),
through dk/validate.burst_compare, used by the 12AX7 and 6AS6 stages, the WDF stage, the C++ parity checks and the
ngspice convergence checks. Defined and documented in analysis.py. These tests need no simulation: synthetic records
and the committed records / references.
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


def GROW(t):          # PR #168 review: a tail growing with tau = -100 ms
    return np.where(t >= 0.030, 1e-3 * np.exp(10 * (t - 0.031)), -2.0)


def OFFSET(t):        # flat: no recovery
    return np.where(t >= 0.030, 1e-4, -2.0)


@pytest.mark.parametrize("v", [GROW, OFFSET,
                               lambda t: np.where(t >= 0.030, 1e-4 * (1 + 1e-15 * np.sin(1e4 * t)), -2.0),  # rounding
                               expo(-1.4, 2.0)],                                   # 23 windows long: under 9.5 % decay
                         ids=["growing", "flat", "flat_with_rounding", "too_slow_to_resolve"])
def test_a_tail_that_does_not_decay_has_no_recovery_time(v):
    """PR #168 review, finding 1: a fit whose slope is not finite and negative, or whose tau exceeds TAU_MAX_SPANS
    window lengths, is "no decay" (NaN), not a recovery time."""
    r = record(v)
    assert A.tail_window(r) is not None and np.isnan(A.tail_tau(r))


def test_slowest_measurable_tail_is_well_beyond_every_committed_one():
    span = A.TAU_T1 - A.TAU_T0
    assert A.tail_tau(record(expo(-1.4, 0.9 * A.TAU_MAX_SPANS * span))) == pytest.approx(
        0.9 * A.TAU_MAX_SPANS * span, rel=1e-9)
    assert 0.114 / span < A.TAU_MAX_SPANS / 5                     # longest committed tail: 114 ms over 87 ms


def test_comparison_reports_invalid_candidate_and_reference():
    """An invalid candidate (DK) fails on the recovery; an invalid reference leaves recovery untested and says why
    (the shift and trajectory criteria still compare the whole trajectory)."""
    good = record(expo(-1.4, 12.75e-3))
    b = V.burst_compare(record(GROW), good)
    assert b["tau_tested"] and b["tau_rel"] == float("inf") and not V.burst_ok(b)
    b = V.burst_compare(record(OFFSET), good)
    assert b["tau_tested"] and b["tau_rel"] == float("inf") and not V.burst_ok(b)
    for ref in (record(GROW), record(OFFSET)):
        b = V.burst_compare(ref, ref)                            # the review's case: growing DK against growing ref
        assert not b["tau_tested"] and b["tau_rel"] is None
        assert b["tau_untested"] == "reference: no decay (flat or growing tail)"
        assert np.isnan(b["tail_tau_s"]["dk"]) and np.isnan(b["tail_tau_s"]["ref"])
    b = V.burst_compare(good, record(lambda t: np.where(t >= 0.030, 0.0, -2.0)))
    assert not b["tau_tested"] and b["tau_untested"] == "reference: no tail window"


def test_committed_tight_convergence_records_compare_the_tail_tau():
    """PR #168 review, finding 2: every committed TIGHT ngspice convergence record (P1 0.1-0.6 mA, rescored from their
    archived burst traces by spice6as6/run_refs.rescore_convergence; T 0.45 mA; P2 0.1-0.6 mA, #125) compares the
    recovery, to < 1e-5, as it does the shift and trajectory. The dual references without one are
    run_refs.TIGHT_NOT_RUN (#125)."""
    from spice6as6 import run_refs as R6
    done = [(m, b) for m in R6.MODE_BIASES for b in R6.MODE_BIASES[m] if (m, b) not in R6.TIGHT_NOT_RUN]
    assert {("P1", 0.1), ("P1", 0.25), ("P1", 0.45), ("P1", 0.6), ("T", 0.45)} <= set(done)
    for mode, bias in done:
        b = json.load(open(R6.convergence_file("dual", bias, mode)))["burst"]
        assert all(b[k] < 1e-5 for k in ("shift_rel", "tau_rel", "traj_rel")), (mode, bias, b)
        if (mode, bias) != ("P2", 0.6):   # the padded crossing saw only P2 0.6 mA's reference tail cross
            assert np.isnan(b["padded_tau_rel"])


def test_rescore_convergence_refuses_a_different_trace(tmp_path, monkeypatch):
    """rescore_convergence rewrites a committed record only from the trace it was made from: its shift_rel and
    traj_rel must reproduce exactly."""
    from spice6as6 import run_refs as R6
    ref = load("spice6as6/reference_dual_0.45mA.json")["burst"]
    fn = tmp_path / "convergence.json"
    old = dict(R6.convergence_burst(ref, ref), tau_rel=float("nan"))
    del old["padded_tau_rel"]
    fn.write_text(json.dumps(dict(model="dual", bias_ma=0.45, burst=old)))
    monkeypatch.setattr(R6, "convergence_file", lambda *a: str(fn))
    monkeypatch.setattr(R6, "write_json", lambda path, d: open(path, "w").write(json.dumps(d)))
    monkeypatch.setattr(R6, "burst_from_dir", lambda *a: load("dk6as6/results.json")["0.45"]["standard"]["burst"])
    with pytest.raises(ValueError):
        R6.rescore_convergence("dual", 0.45, "P1", "elsewhere")
    monkeypatch.setattr(R6, "burst_from_dir", lambda *a: ref)
    before, after = R6.rescore_convergence("dual", 0.45, "P1", "elsewhere")
    assert np.isnan(before["tau_rel"]) and after["tau_rel"] == 0.0
    assert json.loads(fn.read_text())["burst"]["tau_rel"] == 0.0


def test_rescore_convergence_reads_a_pre_167_record(tmp_path, monkeypatch):
    """#167: a committed convergence record written before #167 holds the straddle shift as shift_rel. The rescore
    checks the trace against that, writes the #167 shift_rel and keeps the old one as straddle_shift_rel, and a second
    rescore of the rewritten record checks against straddle_shift_rel."""
    from spice6as6 import run_refs as R6
    ref = load("spice6as6/reference_dual_0.45mA.json")["burst"]
    trace = load("dk6as6/results.json")["0.45"]["standard"]["burst"]     # stands in for the TIGHT trace
    new = R6.convergence_burst(trace, ref)
    assert new["shift_rel"] != new["straddle_shift_rel"]
    old = {k: v for k, v in new.items() if k != "straddle_shift_rel"} | dict(shift_rel=new["straddle_shift_rel"])
    fn = tmp_path / "convergence.json"
    monkeypatch.setattr(R6, "convergence_file", lambda *a: str(fn))
    monkeypatch.setattr(R6, "write_json", lambda path, d: open(path, "w").write(json.dumps(d)))
    monkeypatch.setattr(R6, "burst_from_dir", lambda *a: trace)
    fn.write_text(json.dumps(dict(burst=dict(old, shift_rel=new["shift_rel"]))))     # not the record's straddle
    with pytest.raises(ValueError):
        R6.rescore_convergence("dual", 0.45, "P1", "elsewhere")
    fn.write_text(json.dumps(dict(burst=old)))
    assert _same(R6.rescore_convergence("dual", 0.45, "P1", "elsewhere")[1], new)     # NaN padded_tau_rel
    assert _same(json.loads(fn.read_text())["burst"], new)
    assert _same(R6.rescore_convergence("dual", 0.45, "P1", "elsewhere")[1], new)


# --- the burst shift (#167) -------------------------------------------------------------------------------------------

def inburst(shift, tail=1.1e-4, half_cycle=-0.15):
    """A record shaped like a 6AS6 burst: a flat in-burst shift, a single-signed tail, and a 30.0 ms sample (window
    half burst, half silence) holding the burst's last half-cycle."""
    def v(t):
        out = np.where(t >= 0.0305, tail * np.exp(-(t - 0.0305) / 0.09), np.where(t >= 0.0105, shift, 0.0))
        return np.where(np.isclose(t, 0.030), half_cycle, out)
    return record(v)


def test_burst_shift_is_the_29ms_full_window_sample():
    """The shift is the cycle-mean Vgk minus rest at 29.0 ms. The straddling 30.0 ms sample, and the 29.5 / 30.5 ms
    samples whose windows the interpolator's smearing of the burst's end reaches, do not move it."""
    r = inburst(-0.0607)
    assert A.burst_shift(r) == pytest.approx(-0.0607, abs=1e-15)
    assert A.straddle_shift(r) == pytest.approx(-0.15, abs=1e-15)     # what min_vgk - rest reads
    p = dict(r, traj_vgk=list(r["traj_vgk"]))
    for ms in (29.5, 30.0, 30.5):
        p["traj_vgk"][int(round(ms / 0.5))] += 0.3
    assert A.burst_shift(p) == A.burst_shift(r)
    with pytest.raises(ValueError):
        A.burst_shift(dict(r, traj_t=(TG + 0.25e-3).tolist()))        # no sample at 29.0 ms


def test_burst_compare_tests_the_shift_not_the_straddling_sample():
    """min_rel (CRIT burst_min_rel) compares the burst shifts: a DK record whose last half-cycle differs but whose bias
    matches passes it; one whose bias is 1 % off fails it, though its 30.0 ms sample matches. The pre-#167 number is
    kept as straddle_min_rel; traj_rel keeps its pre-#167 scale (#169)."""
    ref = inburst(-0.0607)
    b = V.burst_compare(inburst(-0.0607, half_cycle=-0.16), ref)
    assert b["min_rel"] == 0.0 and b["straddle_min_rel"] == pytest.approx(1 / 15, rel=1e-9)
    assert b["shift_v"] == dict(dk=A.burst_shift(ref), ref=A.burst_shift(ref))
    b = V.burst_compare(inburst(-0.0607 * 1.01), ref)
    assert b["min_rel"] == pytest.approx(0.01, rel=1e-6) and b["straddle_min_rel"] == 0.0 and not V.burst_ok(b)
    rms = np.sqrt(np.mean((np.array(inburst(-0.0607 * 1.01)["traj_vgk"]) - np.array(ref["traj_vgk"])) ** 2))
    assert b["traj_rel"] == pytest.approx(rms / 0.15, rel=1e-12)


def test_burst_shift_is_signed():
    """T 0.6 mA's in-burst shift is positive (+58 mV) and its tail negative: a minimum over the trajectory would read
    the -1 mV tail. The shift is the signed 29.0 ms value, and a 0.2 % error is a 0.2 % error."""
    ref = inburst(+0.0577, tail=-1.0e-3)
    assert A.burst_shift(ref) == pytest.approx(0.0577, abs=1e-15)
    assert V.burst_compare(inburst(0.0577 * 1.002, tail=-1.0e-3), ref)["min_rel"] == pytest.approx(0.002, rel=1e-6)


def test_every_committed_reference_minimum_straddles_the_burst_end():
    """The evidence for #167, from the committed references: min_vgk falls on the 30.0 ms sample in every one (koren:
    30.001 ms, its own grid) and is 1.5-20 times the 29.0 ms shift in size (opposite in sign in T 0.6 mA)."""
    import glob
    fns = sorted(glob.glob(os.path.join(ROOT, "spice", "reference_*.json"))
                 + glob.glob(os.path.join(ROOT, "spice6as6", "reference_*.json")))
    assert len(fns) == 52
    for fn in fns:
        b = json.load(open(fn))["burst"]
        assert b["t_min"] == pytest.approx(0.030, abs=1.5e-6), fn
        assert 1.5 < abs(A.straddle_shift(b) / A.burst_shift(b)) < 20, fn


def test_committed_comparisons_pass_the_shift():
    """Every committed comparison that is compared (not spice_exp_capped) passes CRIT's shift with the #167 shift, with
    at least 6x margin; the 12AX7 against (ii) and every 6AS6 one at 48 kHz with over 50x."""
    from dk6as6 import validate as V6
    worst = {}
    for fn in V.RESCORE_FILES:
        for r in V._runs(load(fn)):
            worst["12ax7"] = max(worst.get("12ax7", 0.0), r["vs"]["dz"]["burst"]["min_rel"])
    for fn in V6.rescore_files():
        for _, r in V6._runs(json.load(open(fn))):
            b = r["vs"] if "burst_amp_v" in r else r["vs"][r["model"]]["burst"]
            if not b.get("spice_exp_capped"):
                fs = r.get("fs_base", 48000.0)
                worst[fs] = max(worst.get(fs, 0.0), b["min_rel"])
    assert set(worst) == {"12ax7", 48000.0, 44100.0}, worst
    assert worst["12ax7"] < V.CRIT["burst_min_rel"] / 6 and worst[44100.0] < V.CRIT["burst_min_rel"] / 6, worst
    assert worst[48000.0] < V.CRIT["burst_min_rel"] / 50, worst


def test_grid_tables_report_the_burst_shift():
    """dk6as6/grid._burst_row (the grid DC tables in dk6as6/RESULTS.md): shift_v is the #167 shift, the straddling
    value is kept as straddle_shift_v."""
    from dk6as6 import grid as GR
    ref = load("spice6as6/reference_dualg_T_0.45mA.json")["burst"]
    row = GR._burst_row(ref)
    assert row["shift_v"] == A.burst_shift(ref) and row["straddle_shift_v"] == A.straddle_shift(ref)


def test_adaa_rescore_rewrites_only_reproduced_burst_comparisons(tmp_path):
    """dk6as6/adaa_validate.rescore_file (#167, the ADAA research records, which store no trajectory): a row is
    rewritten only if its re-render reproduces every other field, every pass flag but the burst's, and its pre-#167
    shift; the status follows the committed flags and the new burst flag; nothing else in the file changes; otherwise
    ValueError and nothing is written. A rescored file rescores to itself (PR #172 review)."""
    from dk6as6 import adaa_validate as AV
    rows = [dict(config="os2", model="dual", mode="P1", bias=0.1, passed=dict(op=True, burst=True), status="passed",
                 burst=dict(min_rel=6e-4, traj_rel=6e-5, tau_rel=2e-5)),
            dict(config="os2", model="dual", mode="P1", bias=0.25, status="excluded")]
    text = ('{\n  "provenance": {"x": 1},\n  "validation": [\n    ' + ",\n    ".join(json.dumps(r) for r in rows)
            + '\n  ]\n}\n')
    fn = tmp_path / "adaa.json"
    fn.write_text(text)

    def good(r, min_rel=2e-5, burst_ok=True):
        passed = dict(r["passed"], burst=burst_ok)
        return dict(r, burst=dict(min_rel=min_rel, traj_rel=6e-5, tau_rel=2e-5, straddle_min_rel=6e-4), passed=passed,
                    status="passed" if all(passed.values()) else "failed")

    for bad in (lambda r: dict(good(r), op_rel=1.0),
                lambda r: dict(good(r), passed=dict(op=False, burst=True), status="failed"),    # an unrelated flag
                lambda r: dict(good(r), burst=dict(good(r)["burst"], straddle_min_rel=6.1e-4)),
                lambda r: dict(good(r), burst=dict(good(r)["burst"], traj_rel=7e-5))):
        with pytest.raises(ValueError):
            AV.rescore_file(fn, bad)
        assert fn.read_text() == text
    assert AV.rescore_file(fn, good) == [("os2 dual P1 0.1", 6e-4, 2e-5, True, True)]
    after = fn.read_text()
    assert after == text.replace(json.dumps(rows[0]["burst"]), json.dumps(good(rows[0])["burst"]))
    assert AV.rescore_file(fn, good) == [("os2 dual P1 0.1", 2e-5, 2e-5, True, True)]        # a second rescore
    assert fn.read_text() == after
    AV.rescore_file(fn, lambda r: good(r, min_rel=0.006, burst_ok=False))                     # the burst decides
    row = json.loads(fn.read_text())["validation"][0]
    assert row["passed"] == dict(op=True, burst=False) and row["status"] == "failed"


def test_committed_records_without_trajectories_are_rescored():
    """#167: the ADAA research records (no stored trajectory) were re-rendered and rescored (adaa_validate /
    grid_adaa_validate --rescore), and the TIGHT convergence records rescored from their traces: each burst comparison
    carries the pre-#167 shift beside the #167 one, and every compared one passes CRIT's shift."""
    from spice6as6 import run_refs as R6
    n = 0
    for fn in ("dk6as6/adaa_results.json", "dk6as6/grid_adaa_results.json"):
        for r in load(fn)["validation"]:
            if "burst" in r:
                assert set(r["burst"]) == {"min_rel", "traj_rel", "tau_rel", "straddle_min_rel"}, (fn, r["config"])
                if r["passed"]["burst"] is not None:
                    assert r["burst"]["min_rel"] < V.CRIT["burst_min_rel"], (fn, r["config"], r["burst"])
                n += 1
    assert n == 352 + 144
    for m, o in load("dk6as6/fit_comparison.json")["models"].items():     # rescored with its shipped FIR (PR #172)
        b = o["vs_own_reference"]["burst"]
        assert b["min_rel"] < V.CRIT["burst_min_rel"] and "straddle_min_rel" in b and b["tau_tested"], (m, b)
    for mode, bias in (("P1", 0.1), ("P1", 0.25), ("P1", 0.45), ("P1", 0.6), ("T", 0.45)):
        b = json.load(open(R6.convergence_file("dual", bias, mode)))["burst"]
        assert b["shift_rel"] < 1e-5 and b["straddle_shift_rel"] < 1e-5, (mode, bias, b)


def test_12ax7_tight_convergence_record_is_current():
    """#167 (PR #172, rerun authorised by Michael): spice/convergence_dz_burst.json, the dz burst at the committed
    SOLVER and at the three TIGHT variants of spice/RESULTS.md v3. Every comparison is what burst_compare gives today
    from the stored burst record; the committed-SOLVER run (toolchain check) is within TOOLCHAIN_TOL of the reference;
    the TIGHT runs move every burst criterion by far less than CRIT (the reference is converged)."""
    from spice import run_refs as R
    rec = json.load(open(R.CONVERGENCE_FILE))
    ref = V.ref("dz")["burst"]
    assert set(rec["runs"]) == {"committed", *R.TIGHT}
    for name, r in rec["runs"].items():
        assert r["solver"] == (R.SOLVER if name == "committed" else R.TIGHT[name]), name
        assert _same(json.loads(json.dumps(V.burst_compare(r["burst"], ref), default=float)), r["vs_reference"]), name
        b = r["vs_reference"]
        limit = R.TOOLCHAIN_TOL if name == "committed" else 1e-6
        assert all(b[k] < limit for k in ("min_rel", "straddle_min_rel", "tau_rel", "traj_rel")), (name, b)
        assert b["tau_tested"], name


# --- #171: the one-cycle mean over exactly one period -----------------------------------------------------------------
def _uniform_1mhz():
    """fs as spice/run_refs.burst_metrics computes it for an ngspice reference (resample_uniform's 1 us grid)."""
    t = np.arange(0.0, 0.12, 1.0 / 1e6)
    return 1.0 / (t[1] - t[0])


@pytest.mark.parametrize("fs", [_uniform_1mhz(), 48000.0, 192000.0, 384000.0, 768000.0, 96000.0 * 8])
def test_cycle_mean_at_an_integer_period_is_the_boxcar_bit_for_bit(fs):
    """Where fs / f0 is an integer (every ngspice reference, the 48 kHz family's internal rates) cycle_mean is the
    n = fs / f0 sample boxcar it was before #171, bit for bit: the references and the 48 kHz records do not change."""
    x = np.random.default_rng(171).standard_normal(20000) * 3.0 - 1.5
    n = int(round(fs / 1e3))
    assert np.array_equal(A.cycle_mean(x, fs, 1e3), np.convolve(x, np.ones(n) / n, "same"))


def _tone(fs, h, phase, n=8000):
    return np.sin(2 * np.pi * h * 1e3 * np.arange(n) / fs + phase)


@pytest.mark.parametrize("fs", [176400.0, 352800.0, 705600.0])       # 44.1 kHz at 4x / 8x / 16x
def test_cycle_mean_removes_a_tone_at_a_non_integer_period(fs):
    """At the 44.1 kHz family's rates fs / f0 = P is not an integer. The one-period mean of a tone at harmonic h of f0
    (any phase) is ~0: |mean| < h^2 / P^3 of its amplitude for h <= 10 (measured <= 0.64 h^2 / P^3: 1.2e-7 / 1.1e-8 /
    1.8e-9 of the fundamental at P = 176.4 / 352.8 / 705.6), at the samples (cycle_mean) and between them
    (cycle_mean_at). The rounded n = round(P) boxcar used before #171 leaks > 4e-4 of the fundamental there. A
    constant passes unchanged; a ramp reads half a sample early, as the even integer boxcar's window does."""
    p = fs / 1e3
    n = int(round(p))
    inner = slice(1000, -1000)                    # whole windows only (np.convolve's zero padding at the ends)
    u = np.arange(1000.0, 7000.0, 37.3)           # between samples
    for phase in np.linspace(0.0, 2 * np.pi, 37):
        for h in (1, 2, 3, 5, 10):
            x = _tone(fs, h, phase)
            bound = h ** 2 / p ** 3
            assert np.max(np.abs(A.cycle_mean(x, fs, 1e3)[inner])) < bound, (h, phase)
            assert np.max(np.abs(A.cycle_mean_at(x, fs, 1e3, u))) < bound, (h, phase)
    rounded = max(np.max(np.abs(np.convolve(_tone(fs, 1, ph), np.ones(n) / n, "same")[inner]))
                  for ph in np.linspace(0.0, np.pi, 19))
    assert rounded > 4e-4
    dc = A.cycle_mean(np.full(8000, -1.75) + 4.0 * _tone(fs, 1, 0.3), fs, 1e3)[inner]
    assert np.max(np.abs(dc + 1.75)) < 4.0 / p ** 3
    ramp = np.arange(8000.0) * 1e-3
    assert np.max(np.abs(A.cycle_mean(ramp, fs, 1e3)[inner] - (ramp[inner] - 0.5e-3))) < 1e-12
    assert np.max(np.abs(A.cycle_mean_at(ramp, fs, 1e3, u) - (u - 0.5) * 1e-3)) < 1e-12


@pytest.mark.parametrize("fs", [176400.0, 352800.0, 705600.0, 192000.0, _uniform_1mhz()])
def test_cycle_mean_edge_windows_match_the_references(fs):
    """The trace's first trajectory samples (#169's edge samples) hold the same share of signal at every rate, so the
    44.1 kHz family's are compared like for like with the references' (1 MHz, even n): at 0.0 ms the window
    [-0.5, 0.5) ms holds exactly half a period of the record, and at 0.5 ms the window [0, 1) ms exactly the first
    period. Read on a record that is a constant from t = 0 (the stage at rest), through burst_metrics."""
    from spice.run_refs import burst_metrics
    t = np.arange(round(0.12 * fs)) / fs
    tr = np.array(burst_metrics(t, np.full(len(t), -8.0))["traj_vgk"])
    assert tr[0] == pytest.approx(-4.0, abs=1e-12) and tr[1] == pytest.approx(-8.0, abs=1e-12)
    assert np.allclose(tr[1:], -8.0, rtol=0, atol=1e-11)


@pytest.mark.parametrize("fs", [176400.0, 352800.0, 705600.0])
def test_burst_shift_at_44k1_rates_is_the_bias(fs):
    """burst_metrics at a 44.1 kHz-family internal rate: a 4 V 1 kHz burst (10-30 ms, shifted 1 rad as Vgk is) on a
    -60 mV in-burst bias shift that decays after it. The 29.0 ms sample (window [28.5, 29.5) ms, wholly in the burst)
    reads the shift to 1e-5 of it; the pre-#171 rounded window read part of the fundamental too (#171's leak)."""
    from spice.run_refs import burst_metrics
    from rerun_cycle_mean import burst_metrics_pre171
    t = np.arange(round(0.12 * fs)) / fs
    on = (t > 10e-3) & (t < 30e-3)
    vgk = (-1.5 + on * (-0.06 + 4.0 * np.sin(2 * np.pi * 1e3 * t + 1.0))
           - (t >= 30e-3) * 0.06 * np.exp(-(t - 30e-3) / 20e-3))
    assert A.burst_shift(burst_metrics(t, vgk)) == pytest.approx(-0.06, rel=1e-5)
    assert abs(A.burst_shift(burst_metrics_pre171(t, vgk)) / -0.06 - 1) > 1e-3


@pytest.mark.parametrize("fs", [192000.0, 384000.0, 768000.0, _uniform_1mhz()])
def test_rerun_reproduces_with_the_pre_171_burst_metrics(fs):
    """rerun_cycle_mean checks each re-render against its committed record with burst_metrics_pre171, so that must be
    burst_metrics as it was: at an integer period, where #171 changes nothing, the two agree bit for bit."""
    from spice.run_refs import burst_metrics
    from rerun_cycle_mean import burst_metrics_pre171
    t = np.arange(round(0.12 * fs)) / fs
    on = (t > 10e-3) & (t < 30e-3)
    vgk = (-1.5 + on * (-0.06 + 4.0 * np.sin(2 * np.pi * 1e3 * t + 1.0))
           - (t >= 30e-3) * 0.06 * np.exp(-(t - 30e-3) / 0.02))
    assert json.dumps(burst_metrics_pre171(t, vgk)) == json.dumps(burst_metrics(t, vgk))

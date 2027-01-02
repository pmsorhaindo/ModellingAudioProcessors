"""Issue #53: g3-dependent cathode current (KR) and plate power (XA) in model6as6.py, and the study in ik_g3.py.
The study is on the #25-#53 data split; its BEFORE is the #51 model (refit_51; dual_control until #55). Values at the
time of writing in brackets (README, issue #53)."""
import json
import os
import sys
import numpy as np
import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import model6as6 as M  # noqa: E402
import ik_g3 as S  # noqa: E402  (imports fit.py, which reruns its fits)
import heldout as H  # noqa: E402
from test_fit6as6 import _spice_eval  # noqa: E402

R = json.load(open(os.path.join(HERE, "results", "ik_g3_study.json")))
FIT = json.load(open(os.path.join(HERE, "results", "fit_results.json")))
HO = json.load(open(os.path.join(HERE, "results", "heldout_checks.json")))
KEYS = ("refit_53", "refit_53_kr_only", "refit_53_xa_only", "diagnostic_p11_ic2_in_fit")
RNG = np.random.default_rng(53)
V = dict(g1=RNG.uniform(-5, 0, 400), g2=RNG.uniform(60, 140, 400), g3=RNG.uniform(-14, 12, 400),
         va=RNG.uniform(0, 420, 400))


def test_defaults_are_the_51_model():
    """KR = 0, XA = 1 (absent or explicit) gives the #51 equations exactly (refit_51, the #51 fit)."""
    p = FIT["refit_51"]["params"]
    assert p["MU3"] == pytest.approx(43.2167, rel=1e-5) and "KR" not in p and "XA" not in p
    g1, g2, g3, va = V["g1"], V["g2"], V["g3"], V["va"]
    ik = M.dual_ik(g1, g2, p["MU"], p["EX"], p["KG1"], p["KP"])
    z = (g3 + va / p["MU3"] - p["V3C"] - p["RI"] * ik) / p["S3"]
    f = p["FMAX"] * 2 / np.pi * np.arctan(va / p["KVB"]) * (1 + np.exp(-z)) ** -p["P3"]
    for q in (p, dict(p, KR=0.0, XA=1.0)):
        assert np.allclose(M.dual_ip(g1, g2, g3, va, q), ik * f, rtol=1e-12, atol=0)
        assert np.allclose(M.dual_ig2(g1, g2, g3, va, q), ik * (1 - f), rtol=1e-12, atol=0)
        assert np.array_equal(M.dual_cathode(g1, g2, g3, va, q), ik)


def test_extension_is_bounded_and_finite():
    """Ik stays in [(1 - KR) Ik0, Ik0]; no overflow at extreme g3 / plate voltages; finite slope at Va -> 0."""
    p = R["refit_53"]["params"]
    g3 = np.array([-1e4, -200, -14, 0, 12, 200, 1e4])
    va = np.array([0, 1e-9, 1, 120, 420, 1e4, 1e5])
    for x in va:
        ik = M.dual_cathode(-2.0, 120.0, g3, x, p)
        ik0 = M.dual_ik(-2.0, 120.0, p["MU"], p["EX"], p["KG1"], p["KP"])
        assert (np.all(np.isfinite(ik)) and np.all(ik <= ik0 * (1 + 1e-12))
                and np.all(ik >= ik0 * (1 - p["KR"]) * (1 - 1e-12)))
        assert np.all(np.isfinite(M.dual_ip(-2.0, 120.0, g3, x, p))) and np.all(M.dual_ip(-2.0, 120.0, g3, x, p) >= 0)
    d = (M.plate_term(2e-3, p["MU3"], p["XA"]) - M.plate_term(1e-3, p["MU3"], p["XA"])) / 1e-3
    assert np.isfinite(d) and d < 10


@pytest.mark.parametrize("key", ["refit_53", "diagnostic_p11_ic2_in_fit"])
def test_study_refit_reproduces(key):
    """refit() itself, all 19 starts through one residual (the diagnostic with the p.11 screen rows), gives the
    committed result: optimum, best start, the cost from every start and the restart counts. Start 7 of refit_53
    stops far from the minimum [cost 3.6e4], where the platforms differ by 6e-6 (relative).
    Issue #221: a start recorded as stopping away from the minimum [7 and 13 of both fits] lies on the edge of the
    minimum's basin. Whether it stalls or reaches the minimum depends on the last bit of numpy's exp/log, which
    differs between CPUs: the record was made with the AVX-512 code paths, and on a CI runner without them the
    diagnostic's start 7 reaches the minimum [27.34, not 3.6e4]. A 1e-15 relative change of the start moves each of
    the four the same way, and never moves a start recorded at the minimum. So such a start may reach the minimum
    instead, and the restart counts must then grow by exactly the starts that did; every other cost holds to 1e-5."""
    names = [n for n in ("KR", "XA") if n in R[key]["params"]]
    extra = (S.P11_IC2,) if key.startswith("diagnostic") else ()
    got, rep = S.refit(names, extra_rows=extra, n_random=S.N_RANDOM), R[key]
    assert got["cost"] == pytest.approx(rep["cost"], rel=1e-9)
    for n, v in rep["params"].items():
        assert got["params"][n] == pytest.approx(v, rel=1e-4, abs=1e-6), n
    assert got["best_start"] == pytest.approx(rep["best_start"], rel=1e-12)
    assert got["params_at_bound"] == rep["params_at_bound"]
    check_restarts(got["restarts"], rep["restarts"], rep["cost"])


def check_restarts(g, r, cost):
    """The refit's restarts g against the record r (best cost `cost`); see test_study_refit_reproduces."""
    def at_min(c):
        return abs(c - cost) <= S.SAME * cost
    assert len(g["lowest_cost_by_start"]) == len(r["lowest_cost_by_start"]) == r["seeded"] + r["random"]
    reached = [i for i, (a, b) in enumerate(zip(g["lowest_cost_by_start"], r["lowest_cost_by_start"]))
               if at_min(a) and not at_min(b)]
    for i, (a, b) in enumerate(zip(g["lowest_cost_by_start"], r["lowest_cost_by_start"])):
        if i not in reached:
            assert a == pytest.approx(b, rel=1e-5), i
    seeded = sum(i < r["seeded"] for i in reached)
    assert {k: v for k, v in g.items() if k != "lowest_cost_by_start"} == dict(
        {k: v for k, v in r.items() if k != "lowest_cost_by_start"},
        seeded_same_minimum=r["seeded_same_minimum"] + seeded,
        random_same_minimum=r["random_same_minimum"] + len(reached) - seeded)


def test_restart_check_takes_only_a_stall_that_reaches_the_minimum():
    """check_restarts passes the record itself and the diagnostic's restarts from a CI runner without AVX-512
    (start 7 at 27.34066455317561, 11 of 12 random starts at the minimum; #221), and nothing else nearby: a stall
    without the count, a start recorded at the minimum that stalls, a stall that stops somewhere else, or a cost list
    of the wrong length (empty, one short, one long, one long ending in NaN)."""
    rep = R["diagnostic_p11_ic2_in_fit"]
    r, cost = rep["restarts"], rep["cost"]

    def restarts(costs, **counts):
        return dict(r, lowest_cost_by_start=costs, **counts)
    c = list(r["lowest_cost_by_start"])
    check_restarts(r, r, cost)
    check_restarts(restarts(c[:7] + [27.34066455317561] + c[8:], random_same_minimum=11), r, cost)
    for bad in (restarts(c[:7] + [27.34066455317561] + c[8:]),
                restarts([35592.6] + c[1:], seeded_same_minimum=6),
                restarts(c[:7] + [850.3793693038482] + c[8:]),
                restarts([]), restarts(c[:-1]), restarts(c + [c[-1]]), restarts(c + [float("nan")])):
        with pytest.raises(AssertionError):
            check_restarts(bad, r, cost)


def test_kr_profile_reproduces():
    """kr_profile() rerun from the committed refit_53 optimum gives the committed profile at every KR. The absolute
    tolerance is for split_mean_rel, a signed mean that nearly cancels [8e-4 at KR = 0.8] while the refitted
    parameters drift by ~1e-8 between runs; a profile that ignored KR would move the cost by ~4 %."""
    got = S.kr_profile(R["refit_53"]["params"])
    assert [g["KR"] for g in got] == [r["KR"] for r in R["kr_profile"]]
    for g, r in zip(got, R["kr_profile"]):
        for k, v in r.items():
            assert g[k] == pytest.approx(v, rel=1e-6, abs=1e-7), (r["KR"], k)


@pytest.mark.parametrize("key", ("before_refit_51",) + KEYS)
def test_study_checks_reproduce(key):
    """Every reported metric reproduces from the committed parameters."""
    got, rep = S.checks(R[key]["params"]), R[key]["checks"]

    def walk(a, b, path):
        if isinstance(b, dict):
            for k in b:
                walk(a[k], b[k], path + (k,))
        elif isinstance(b, (int, float)) and b is not None:
            assert a == pytest.approx(b, rel=1e-6, abs=1e-9), path
        else:
            assert a == b, path
    walk(got, rep, (key,))


def test_restarts_reach_the_same_minimum():
    for key, need in (("refit_53", 10), ("diagnostic_p11_ic2_in_fit", 10)):
        r = R[key]["restarts"]
        assert r["seeded_same_minimum"] == r["seeded"] == 7                    # [7 / 7]
        assert r["random"] == 12 and r["random_same_minimum"] >= need           # [10 / 10 of 12; refit_53
                                                                                # was 11 before #55's
                                                                               # shared-exp change moved one start]
        assert min(r["lowest_cost_by_start"]) == pytest.approx(R[key]["cost"], rel=1e-12)


def test_fit_set_does_not_pin_kr():
    """On the #51 fit set (no screen current under g3 control) the cost changes by < 5 % over KR = 0..0.9, and the
    minimum sits where the cathode-current drop is far larger than on the sheet: KR is not identified (README)."""
    prof = R["kr_profile"]
    c = [r["cost"] for r in prof]
    assert (max(c) - min(c)) / min(c) < 0.05                                       # [4.4 %]
    for key in ("refit_53", "refit_53_kr_only"):
        ck = R[key]["checks"]
        assert R[key]["params"]["KR"] > 0.6                                       # [0.79, 0.75]
        for e1, v in ck["cathode_current_p11"].items():
            assert v["model_ratio_m10_to_0"] < v["sheet_ratio_m10_to_0"] - 0.3, e1   # [0.36-0.40 vs 0.75-0.87]
        # and the held-out screen check gets much worse than #51 [0.40, 0.42 vs 0.18]
        assert (ck["split_check_heldout"]["all"]["rms_log"]
                > 2 * R["before_refit_51"]["checks"]["split_check_heldout"]["all"]["rms_log"])


def test_diagnostic_with_screen_data_pins_kr():
    """With p.11 top Ic2 in the fit, KR is pinned and the cathode-current drop is the sheet's; the screen curves
    that are still held out (p.10 bottom Ic2 vs Ec3, p.8 bottom Ic2) are predicted no worse than by #51."""
    d, b = R["diagnostic_p11_ic2_in_fit"]["checks"], R["before_refit_51"]["checks"]
    assert 0.15 < R["diagnostic_p11_ic2_in_fit"]["params"]["KR"] < 0.4                 # [0.274]
    for e1, v in d["cathode_current_p11"].items():
        # [model 0.79-0.81 vs sheet 0.75-0.87: the sheet's drop shrinks with current faster than the model's]
        assert v["model_ratio_m10_to_0"] == pytest.approx(v["sheet_ratio_m10_to_0"], abs=0.07), e1
        assert v["model_ratio_p10_to_0"] == pytest.approx(1.0, abs=0.03)              # [1.01]; sheet 0.95-1.02
    def p10(c):
        return c["split_by_graph"]["p10_bottom_Ic2_vs_Ec3"]["all"]["rms_log"]
    assert p10(d) < p10(b) + 0.01                                                     # [0.199 vs 0.199]
    assert (abs(d["p8_bottom_heldout"]["Ic2_Ec3_-14"]["mean_rel"])
            < abs(b["p8_bottom_heldout"]["Ic2_Ec3_-14"]["mean_rel"]))                # [-8 vs +14 %]
    assert d["gm_summary"]["gm3"]["rms_log"] < b["gm_summary"]["gm3"]["rms_log"]       # [0.507 vs 0.625]


@pytest.mark.parametrize("key", ("before_refit_51",) + KEYS)
def test_plate_mu_stays_in_the_sheet_range(key):
    """Issue #53 requirement: the plate-to-g3 mu stays in the sheet's range. The sheet's chord mu over the p.8 bottom
    cut-off lines is 39.0 (0.3 mA) / 45.5 (1 mA); the model's, measured the same way, must be within 15 % of it.
    With XA = 1, MU3 is that mu and must lie in [39, 46]; with XA < 1 MU3 is the local mu at Eb = 120 V [33.4-33.6],
    and the local mu at 250 V must lie in the sheet's chord range (README)."""
    c = R[key]["checks"]["g3_cutoff_vs_plate_voltage"]
    p = R[key]["params"]
    for lv in ("Ib_0.3_mA", "Ib_1.0_mA"):
        assert c[lv]["model_plate_mu"] == pytest.approx(c[lv]["plate_mu"], rel=0.15), lv
    lo, hi = c["Ib_0.3_mA"]["plate_mu"], c["Ib_1.0_mA"]["plate_mu"]
    assert 38 < lo < hi < 47                                                    # [39.0, 45.5]
    if p.get("XA", 1.0) == 1.0:
        assert lo <= p["MU3"] <= hi                                              # [43.2, 43.4]
    else:
        assert 0.5 < p["XA"] < 0.65                                              # [0.565-0.576]
        mu250 = R[key]["checks"]["local_plate_mu_at_Eb_V"]["250.0"]
        assert lo * 0.95 <= mu250 <= hi * 1.15                                   # [45.6-46.2]


def test_spice_expressions_match_python_for_the_extension():
    import emit_spice as E
    for key in ("refit_53", "diagnostic_p11_ic2_in_fit"):
        p = R[key]["params"]
        e = E.expressions(p)
        for i in range(200):
            v = dict(G1=V["g1"][i], G2=V["g2"][i], G3=V["g3"][i], P=max(V["va"][i], 20.0))
            v["ik0"] = _spice_eval(e["ik0"], v)
            v["ik"] = _spice_eval(e["ik"], v)
            ip = v["ik"] * _spice_eval(e["share"], v)
            assert ip == pytest.approx(M.dual_ip(v["G1"], v["G2"], v["G3"], v["P"], p), rel=1e-4), key
    # since #55 the committed include is the KR/XA form; #51 parameters still give the old two-node form
    assert set(E.EXPR) == {"ik0", "ik", "share"} and "Bik0 ik0 0" in E.text()
    assert set(E.expressions(FIT["refit_51"]["params"])) == {"ik", "share"}


def test_heldout_gm_bands_reproduce():
    for q in ("gm1", "gm3"):
        for band, v in HO["gm_check"]["by_Ec3_band"][q].items():
            for m, x in v.items():
                assert H.gm_by_band[q][band][m] == pytest.approx(x, rel=1e-6, abs=1e-9), (q, band, m)
    b, b51 = HO["gm_check"]["by_Ec3_band"]["gm3"], HO["before_refit_51"]["gm_by_Ec3_band"]["gm3"]
    assert b51["Ec3_5_and_above"]["mean_rel"] < -0.7                             # [-76 %], README #51
    assert b["Ec3_5_and_above"]["mean_rel"] < -0.6                               # [-65 %], #55: still far too low

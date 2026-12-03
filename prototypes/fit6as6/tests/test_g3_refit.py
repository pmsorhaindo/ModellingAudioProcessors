"""Issue #123: the g3 cut-off refit (g3_refit.py -> results/g3_refit.json) and the findings README.md quotes from it
("g3 cut-off refit (issue #123)"). Values at the time of writing in brackets."""
import json
import os
import sys
import numpy as np
import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import g3_refit as G  # noqa: E402
import fit  # noqa: E402  (reruns its fits on import, as in the other test modules)
import heldout  # noqa: E402

R = json.load(open(os.path.join(HERE, "results", "g3_refit.json")))
E = R["errors"]
FITS = ("g3_refit", "per_curve", "with_gm", "p2_window", "cathode_free")


@pytest.fixture(scope="module")
def live():
    """g3_refit.run() rerun once for this module (~10 s): every refit, error and gm ratio recomputed."""
    return json.loads(json.dumps(G.run()))


def test_shares_the_fit_and_heldout_definitions():
    """Same residual offset, gm offset and step, low-current band and #55 bounds as fit.py / heldout.py."""
    assert (G.I0, G.LOW) == (fit.I0, tuple(x * 1e3 for x in fit.LOW))
    assert (G.G0, G.H) == (heldout.G0, heldout.H)
    assert [G.LO[k] for k in fit.DN55] == fit.d_lo55 and [G.HI[k] for k in fit.DN55] == fit.d_hi55
    assert set(G.FREE) | set(G.FIXED) == set(fit.DN55) and not set(G.FREE) & set(G.FIXED)


def test_region_and_split():
    """Region = every Raytheon current point with Ec3 < 0 (1324); fit rows are its share of the #55 fit set (1139),
    held out its share of the #55 held-out screen check (185); gm at Ec3 < 0 held out (504); Ic3 is not used."""
    assert R["points"] == dict(region=1324, fit_rows=1139, held_out_screen=185, held_out_gm=504,
                               p2_window_variant_fit_rows=len(G.P2_WINDOW_FIT))
    key = ("graph", "curve", "Ec1_V", "Ec2_V", "Ec3_V", "Eb_V", "I_mA")

    def keys(rows):
        return sorted(tuple(r[k] for k in key) for r in rows)
    assert keys(G.FIT_ROWS) == keys([r for r in fit.R_FIT + fit.R_P8 if r["Ec3_V"] < 0])
    assert keys(G.HELD_ROWS) == keys([r for r in fit.R_SPLIT if r["Ec3_V"] < 0])
    assert all(r["Ec3_V"] < 0 and r["quantity"] in ("Ib", "Ic2") for r in G.REGION)


def test_ic3_data_lie_only_at_positive_g3():
    """The only digitised g3 current (p.8 bottom Ic3) is at Ec3 = +0.5 / +1 / +2 V: none in the region P2 uses
    (Vg3k = -Vk <= 0), so the sheet gives nothing to fit an Ig3 there, and a negative g3 collects no electrons."""
    ic3 = [r for r in G.load("raytheon_5725_p8bottom.csv") if r["quantity"] == "Ic3"]
    assert ic3 and sorted({r["Ec3_V"] for r in ic3}) == [0.5, 1.0, 2.0]


def test_refit_reproduces(live):
    """g3_refit.run() reproduces the committed record (refits ~10 s): parameters, restarts and every error.
    Tolerances: an earlier import of fit.py in the same session rewrites fit_results.json, whose last digits are
    platform-dependent (#55's MU moves by 6e-8 relative between macOS and Linux). Perturbing every held #55
    parameter by up to 1e-7 relative moves the refits' parameters by <= 2.3e-3 (with_gm's RI, a weakly determined
    direction; the others <= 2.2e-4), their errors by <= 1.8e-4 and their costs by <= 1.1e-6 (measured for #123).
    So: parameters to 5e-3, errors to 1e-3 (the README quotes 3-4 figures), costs to 5e-6."""
    new = live
    for n in FITS:
        a, b = new["fits"][n], R["fits"][n]
        assert a["free"] == b["free"] and a["params_at_bound"] == b["params_at_bound"]
        assert a["cost"] == pytest.approx(b["cost"], rel=5e-6)
        assert a["seeded_same_minimum"] == b["seeded_same_minimum"]
        assert abs(a["random_same_minimum"] - b["random_same_minimum"]) <= 1      # platform rounding at a far start
        for k in b["params"]:
            assert a["params"][k] == pytest.approx(b["params"][k], rel=5e-3, abs=1e-6), (n, k)
    for s, sub in R["errors"].items():
        for name, st in sub.items():
            for k, v in st.items():
                assert new["errors"][s][name][k] == pytest.approx(v, rel=1e-3, abs=1e-6), (s, name, k)


def test_gm_ratio_reproduces_live(live):
    """The decisive gm3/gm1 table at Ec1 = -4 V, recomputed: the sheet baseline (interpolated from data/, no fitted
    parameter) exactly, every model row to 1e-4 relative (perturbing the held #55 parameters by up to 1e-7 moves them
    by <= 7.3e-6, measured for #123). Also the finding quoted from it, on the live values."""
    q, r = live["gm3_over_gm1_at_Ec1_m4V"], R["gm3_over_gm1_at_Ec1_m4V"]
    assert set(q) == set(r) and all(set(q[s]) == set(r[s]) for s in r)
    for s in r:
        for e in r[s]:
            for k, v in r[s][e].items():
                assert q[s][e][k] == pytest.approx(v, rel=1e-12 if s == "sheet" else 1e-4), (s, e, k)
    pts = ("Ec3_-4", "Ec3_-4.5", "Ec3_-5")
    sheet = np.array([q["sheet"][e]["ratio"] for e in pts])
    for s in ("refit_51", "dual_control_55", "g3_refit", "per_curve", "with_gm", "cathode_free"):
        assert np.all(np.array([q[s][e]["ratio"] for e in pts]) >= 1.4 * sheet), s


def test_refit_holds_the_rest_at_55_and_converges():
    """Only FREE moves; both seeded starts and >= 10 of 12 random starts reach the minimum [2 / 10]; none on a
    bound; the refit lowers the fit rows' cost from #55's [15.30 -> 13.52]."""
    f = R["fits"]["g3_refit"]
    # approx: importing fit.py (any test module) rewrites fit_results.json, last digits platform-dependent
    assert all(f["params"][k] == pytest.approx(float(fit.dual[k]), rel=1e-6) for k in G.FIXED)
    assert f["seeded_same_minimum"] == 2 and f["random_same_minimum"] >= 10 and not f["params_at_bound"]
    assert f["cost"] < 0.9 * f["cost_at_55"]


def test_refit_improves_the_region_but_not_p2s_window():
    """README findings. The refit is better than #55 over the region [0.163 -> 0.153], at 0.1-0.6 mA [0.275 ->
    0.244], on the held-out screen currents [0.160 -> 0.147] and held-out gm(g3) [0.341 -> 0.316]; but worse in P2's
    window, Ec1 <= -3 V [0.142 -> 0.195] and its held-out gm(g1) [0.199 -> 0.277]. #55 beats #51 over the region
    [0.213] and on p.8 bottom at P2's plate voltages [0.085 vs 0.143]."""
    def r(s, k):
        return E[s][k]["rms_log"]
    for k in ("region_all", "region_0.1_to_0.6_mA", "held_out_screen_p10_bottom_and_p8_bottom_Ic2",
              "held_out_gm3_Ec3_lt_0"):
        assert r("g3_refit", k) < r("dual_control_55", k), k
    for k in ("p2_window_Ec1_le_-3V", "held_out_gm1_p2_window"):
        assert r("g3_refit", k) > 1.3 * r("dual_control_55", k), k
    assert r("dual_control_55", "region_all") < 0.8 * r("refit_51", "region_all")
    assert r("dual_control_55", "p2_plate_range_p8_bottom_Ib_Eb_130_200V") < 0.7 * r(
        "refit_51", "p2_plate_range_p8_bottom_Ib_Eb_130_200V")


def test_no_region_fit_gets_p2s_g3_to_g1_balance():
    """At Eb = Ec2 = 120 V, Ec1 = -4 V, Ec3 = -4 / -4.5 / -5 V (nearest P2's rest point) the sheet's gm3/gm1 is
    0.16-0.23; #51, #55, the refit and every variant fitted to the whole region read >= 1.4x that [1.50-1.72x]. Only
    p2_window comes near [1.09-1.13x], with KR and XA on their bounds and the rest of the region lost [0.356]."""
    q = R["gm3_over_gm1_at_Ec1_m4V"]
    pts = ("Ec3_-4", "Ec3_-4.5", "Ec3_-5")
    sheet = np.array([q["sheet"][e]["ratio"] for e in pts])
    assert np.all((sheet > 0.15) & (sheet < 0.24))
    for s in ("refit_51", "dual_control_55", "g3_refit", "per_curve", "with_gm", "cathode_free"):
        assert np.all(np.array([q[s][e]["ratio"] for e in pts]) >= 1.4 * sheet), s
    assert np.all(np.array([q["p2_window"][e]["ratio"] for e in pts]) < 1.2 * sheet)
    assert set(R["fits"]["p2_window"]["params_at_bound"]) == {"KR", "XA"}
    assert E["p2_window"]["region_all"]["rms_log"] > 2 * E["dual_control_55"]["region_all"]["rms_log"]

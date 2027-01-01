"""The DK stage's 6AS6 law (dk6as6/pentode.py) is fit6as6's dual_control (model6as6.dual_ip_ig2), with a correct
Jacobian, for both the #55 parameters (the stage's default) and the #51 ones (the comparison); and with the optional
g1 grid current (#112), Dempwolf & Zoelzer's eq. (11) taken out of Ik before the split, against its numpy reference.
Run from prototypes/fullstage:  python -m pytest -q dk6as6/tests
"""
import itertools
import json
import math
import os
import sys
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from dk6as6 import pentode as P

SETS = {"dual_control": P.DUAL_CONTROL, "refit_51": P.REFIT_51}
# Vg1k, Vg2k, Vg3k, Vak: cut-off to positive grid, below / at / above the 120 V screen, g3 cut-off to positive,
# plate from the knee to above HT (the #102 stage stays inside at 0.1-0.6 mA: Vg1k ~ -4.3 to -5.3 V, Vg2k ~ 115 V,
# Vg3k = 0 with g3 on the cathode, Vak ~ 100-180 V at rest and swinging over the knee and up to HT when driven)
GRID = list(itertools.product([-8.0, -3.3, -1.0, 0.0, 2.0, 8.0], [0.5, 60.0, 116.7, 140.0],
                              [-12.0, -6.0, -3.3, 0.0, 4.0], [0.3, 2.0, 20.0, 120.0, 181.7, 300.0]))


def test_parameters_are_the_fit_results():
    fr = json.load(open(P.FIT_RESULTS))
    assert P.DUAL_CONTROL == fr["dual_control"]["params"] and P.REFIT_51 == fr["refit_51"]["params"]
    assert round(P.DUAL_CONTROL["KR"], 4) == 0.2737 and round(P.DUAL_CONTROL["XA"], 4) == 0.5743   # issue #55
    assert "KR" not in P.REFIT_51 and "XA" not in P.REFIT_51                                       # issue #51


@pytest.mark.parametrize("name", SETS)
def test_currents_match_model6as6(name):
    p = SETS[name]
    for v in GRID:
        ip, ig2, _ = P.currents(*v, p)
        rp, rg2 = P.reference(*v, p)
        for a, b in ((ip, rp), (ig2, rg2)):
            assert abs(a - b) <= 1e-12 * abs(b) + 1e-30, (v, a, b)


@pytest.mark.parametrize("name", SETS)
def test_jacobian_matches_central_differences(name):
    p = SETS[name]
    for v in GRID:
        _, _, J = P.currents(*v, p)
        scale = max(abs(x) for row in J for x in row)
        for j in range(4):
            h = 1e-5 * max(1.0, abs(v[j]))
            vp, vm = list(v), list(v)
            vp[j] += h
            vm[j] -= h
            fp, fm = P.reference(*vp, p), P.reference(*vm, p)
            for k in range(2):
                d = (fp[k] - fm[k]) / (2 * h)
                # 1e-5: central-difference truncation where the law is steep (Vg2k = 0.5 V, deep cut-off)
                assert abs(J[k][j] - d) <= 1e-5 * (scale + abs(d)), (name, v, k, j, J[k][j], d)


def test_without_grid_current_the_cathode_current_is_the_sum():
    """Without grid current (hardness 0) the valve has only the plate and screen current ports; Ig3 = 0 always."""
    from dk6as6 import circuit
    assert circuit.NLI == circuit.nli(False) == [("a", "k"), ("g2", "k")]
    assert circuit.nli(True) == [("a", "k"), ("g2", "k"), ("g", "k")]
    for v in GRID[::7]:
        ip, ig2, _ = P.currents(*v)
        assert P.model6as6.dual_cathode(*v, P.DUAL_CONTROL) == pytest.approx(ip + ig2, rel=1e-12, abs=1e-30)


# --- g1 grid current (#112) ---------------------------------------------------------------------------------
# Vg1k from deep cut-off through the DZ onset (-1 ... 0 V) to a positive grid, the rest as GRID
GRID_G1 = list(itertools.product([-8.0, -3.3, -1.0, -0.5, -0.16, 0.0, 0.2, 0.7, 2.0, 8.0], [0.5, 60.0, 116.7, 140.0],
                                 [-12.0, -3.3, 0.0, 4.0], [0.3, 2.0, 20.0, 120.0, 300.0]))


def test_grid_parameters_are_dz_rsd1_scaled_by_the_stated_perveance_ratio():
    """XI and CG are Dempwolf & Zoelzer's 12AX7 RSD-1 values (DAFx-11 Table 1, as dk/triode.py), Gg is scaled by the
    6AS6 fit's cathode coefficient 2 / KG1 over RSD-1's G (= 1.2808), times the hardness; Ig0 is not used."""
    from dk.triode import DZ_12AX7_RSD1 as dz
    assert (dz["G"], dz["Gg"], dz["xi"], dz["Cg"]) == (2.242e-3, 6.177e-4, 1.314, 9.901)
    assert P.PERVEANCE_RATIO == (2.0 / P.DUAL_CONTROL["KG1"]) / dz["G"] and round(P.PERVEANCE_RATIO, 4) == 1.2808
    assert P.HARDNESS == 1.0 and P.GRID == P.grid(1.0)
    for h in (0.0, 0.5, 1.0, 3.0):
        g = P.grid(h)
        assert g["GG"] == pytest.approx(h * P.PERVEANCE_RATIO * dz["Gg"], rel=1e-15)
        assert (g["XI"], g["CG"], g["hardness"]) == (dz["xi"], dz["Cg"], h)
    assert P.grid(1.0, P.REFIT_51)["GG"] == pytest.approx(2.0 / P.REFIT_51["KG1"] / dz["G"] * dz["Gg"], rel=1e-15)
    with pytest.raises(ValueError):
        P.grid(-0.1)


def test_grid_current_values():
    """Ig1 at the onset and above (the DZ RSD-1 shape x 1.2808): 24.0 uA at Vg1k = 0, 0.79 mA at +1 V, 87 pA at -1 V."""
    assert P.grid_current(0.0)[0] == pytest.approx(P.GRID["GG"] * (math.log(2.0) / 9.901) ** 1.314, rel=1e-14)
    assert P.grid_current(0.0)[0] == pytest.approx(24.03e-6, rel=1e-3)
    assert P.grid_current(1.0)[0] == pytest.approx(0.7912e-3, rel=1e-3)
    assert P.grid_current(-1.0)[0] == pytest.approx(87.05e-12, rel=1e-3)
    assert P.grid_current(-100.0) == (0.0, 0.0) and P.grid_current(0.3, P.grid(0.0)) == (0.0, 0.0)


@pytest.mark.parametrize("hardness", [0.5, 1.0, 3.0])
def test_currents_grid_match_the_reference(hardness):
    """currents_grid against reference_grid (model6as6.dual_ip_ig2 and DZ eq. (11) in numpy) to 1e-12. Ip = Ip0 - f Ig1
    and Ig2 = Ig20 - (1 - f) Ig1 are differences, so (as dk/tests/test_triode.py's Ia = Ik - Ig) their error is relative
    to the sum of the magnitudes, |Ip0| + f Ig1 and |Ig20| + (1 - f) Ig1; Ig1 is relative to itself."""
    g = P.grid(hardness)
    for v in GRID_G1:
        ip, ig2, ig1, _ = P.currents_grid(*v, P.DUAL_CONTROL, g)
        rp, rg2, rg1 = P.reference_grid(*v, P.DUAL_CONTROL, g)
        ip0, ig20, _ = P.currents(*v)
        f = ip0 / (ip0 + ig20) if ip0 + ig20 > 0.0 else 1.0
        for a, b, scale in ((ip, rp, abs(ip0) + f * ig1), (ig2, rg2, abs(ig20) + (1.0 - f) * ig1), (ig1, rg1, ig1)):
            assert abs(a - b) <= 1e-12 * scale + 1e-30, (v, a, b)


def test_currents_grid_conserve_the_cathode_current():
    """Ip + Ig2 + Ig1 is the fit's cathode current: the grid takes its current from Ik, it adds none (to 1e-12 of
    Ik + Ig1, the scale of the differences)."""
    for v in GRID_G1[::3]:
        ip, ig2, ig1, _ = P.currents_grid(*v)
        ik = P.model6as6.dual_cathode(*v, P.DUAL_CONTROL)
        assert abs(ip + ig2 + ig1 - ik) <= 1e-12 * (ik + ig1) + 1e-30, v


def test_currents_grid_off_is_the_111_law():
    """Hardness 0: exactly currents(), with Ig1 = 0 and a zero Jacobian row."""
    g0 = P.grid(0.0)
    for v in GRID_G1[::5]:
        ip, ig2, ig1, J = P.currents_grid(*v, P.DUAL_CONTROL, g0)
        a, b, J0 = P.currents(*v)
        assert (ip, ig2, ig1, J) == (a, b, 0.0, (J0[0], J0[1], (0.0, 0.0, 0.0, 0.0)))


@pytest.mark.parametrize("hardness", [1.0, 3.0])
def test_currents_grid_jacobian_matches_central_differences(hardness):
    g = P.grid(hardness)
    for v in GRID_G1:
        _, _, _, J = P.currents_grid(*v, P.DUAL_CONTROL, g)
        scale = max(abs(x) for row in J for x in row)
        for j in range(4):
            h = 1e-5 * max(1.0, abs(v[j]))
            vp, vm = list(v), list(v)
            vp[j] += h
            vm[j] -= h
            fp, fm = P.reference_grid(*vp, P.DUAL_CONTROL, g), P.reference_grid(*vm, P.DUAL_CONTROL, g)
            for k in range(3):
                d = (fp[k] - fm[k]) / (2 * h)
                assert abs(J[k][j] - d) <= 1e-5 * (scale + abs(d)), (v, k, j, J[k][j], d)
        assert J[2][1:] == (0.0, 0.0, 0.0)          # DZ: Ig1 depends on Vg1k only


# The cut-off transition (#112 review): T's screen strapped to a plate near the cathode and g1 below it, where Ik
# underflows. Newton can visit these voltages on its way to a root.
CUTOFF = [(vg1, vs, vs, vs) for vg1 in (-0.6, -0.8, -1.0, -1.1, -1.2, -1.5, -3.0, -8.0) for vs in (0.303, 0.5, 2.0)]


def test_currents_grid_stay_finite_and_continuous_into_cutoff():
    """No NaN / inf anywhere in the currents or the Jacobian, the split matches reference_grid (model6as6._f's share,
    as the dualg subckt) to 1e-12 of the magnitudes, and the plate takes the same share f of (Ik - Ig1) on either side
    of Ik's underflow: no switch to "all of -Ig1 on the plate"."""
    for v in CUTOFF:
        ip, ig2, ig1, J = P.currents_grid(*v)
        assert all(math.isfinite(x) for x in (ip, ig2, ig1)) and all(math.isfinite(x) for r in J for x in r), v
        rp, rg2, rg1 = P.reference_grid(*v)
        ik, _, f, _ = P.cathode_share(*v)
        scale = abs(ik) + ig1
        assert abs(ip - rp) <= 1e-12 * scale + 1e-300 and abs(ig2 - rg2) <= 1e-12 * scale + 1e-300, (v, ip, rp)
        assert ip == pytest.approx((ik - ig1) * f, rel=1e-15, abs=1e-300)
    ip, ig2, ig1, _ = P.currents_grid(-1.0, 0.303, 0.303, 0.303)        # the review's point: Ik ~ 1e-323 A
    assert ip == pytest.approx(-5.0018e-12, rel=1e-4) and ip < 0.0 and ig2 < 0.0


def test_currents_grid_jacobian_in_cutoff_matches_central_differences():
    for v in CUTOFF:
        _, _, _, J = P.currents_grid(*v)
        scale = max(abs(x) for row in J for x in row)
        for j in range(4):
            h = 1e-6 * max(1.0, abs(v[j]))
            vp, vm = list(v), list(v)
            vp[j] += h
            vm[j] -= h
            fp, fm = P.reference_grid(*vp), P.reference_grid(*vm)
            for k in range(3):
                d = (fp[k] - fm[k]) / (2 * h)
                assert abs(J[k][j] - d) <= 1e-5 * (scale + abs(d)) + 1e-30, (v, k, j, J[k][j], d)


def _same(a, b):
    """a and b are the same value of the same type (NaN equal to NaN)."""
    return type(a) is type(b) and (a == b or (math.isnan(a) and math.isnan(b)))


def test_softplus_sigmoid_is_softplus_and_sigmoid_bit_for_bit_and_type_for_type():
    """The fused helper cathode_share uses (PR #198) returns exactly softplus(x) and sigmoid(x), including their types
    for NumPy scalars: at x = 0 softplus' addend is the float 0.0, not x (PR #198 review)."""
    import numpy as np
    xs = [0.0, -0.0, 5e-324, -5e-324, 1e-300, -1e-17, 0.3, -0.3, 1.0, -1.0, 36.7, -36.7, 750.0, -750.0, 1e308, -1e308,
          math.inf, -math.inf, math.nan]
    for t in (float, np.float64, np.float32):
        with np.errstate(over="ignore"):                   # float32(+-1e308) is +-inf
            ts = [t(x) for x in xs]
        for x in ts:
            sp, sg = P.softplus_sigmoid(x)
            assert _same(sp, P.softplus(x)) and _same(sg, P.sigmoid(x)), (t, x, sp, sg)


def test_currents_at_the_softplus_origin_keep_the_unfused_result_for_numpy_scalars(monkeypatch):
    """currents() with a NumPy scalar grid voltage that puts the softplus argument a = KP (1/MU + Vg1k/Vg2k) exactly at
    0 (PR #198 review: float32 -1/MU, Vg2k = 1 V) gives the same current and Jacobian, type for type, as computing
    softplus and sigmoid separately."""
    import numpy as np
    mu = P.DUAL_CONTROL["MU"]
    cases = [(t(-1.0 / mu), 1.0, 0.0, 50.0) for t in (float, np.float64, np.float32)]
    cases += [(np.float32(-4.5), 115.0, np.float32(0.0), 150.0), (np.float64(-1.0), np.float64(60.0), -3.3, 20.0)]
    fused = [P.currents(*v) for v in cases]
    monkeypatch.setattr(P, "softplus_sigmoid", lambda x: (P.softplus(x), P.sigmoid(x)))
    for v, (ip, ig2, J) in zip(cases, fused):
        rp, rg2, rJ = P.currents(*v)
        assert _same(ip, rp) and _same(ig2, rg2), (v, ip, rp, ig2, rg2)
        assert all(_same(a, b) for row, rrow in zip(J, rJ) for a, b in zip(row, rrow)), (v, J, rJ)

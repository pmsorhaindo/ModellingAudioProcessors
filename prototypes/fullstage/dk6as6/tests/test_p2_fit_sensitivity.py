"""#123: how much P2 depends on the g3 cut-off fit (dk6as6/p2_fit_sensitivity.py -> p2_fit_sensitivity.json;
dk6as6/RESULTS.md, "g3 cut-off refit and P2 (#123)"). The record takes ~15 min; these tests read it, check that it was
made with today's parameters and stage, and check the findings quoted from it. Values at the time of writing in
brackets."""
import json
import os
import sys
import numpy as np
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from dk6as6 import p2_fit_sensitivity as S  # noqa: E402
from dk6as6 import linear  # noqa: E402

R = json.load(open(os.path.join(S.HERE, "p2_fit_sensitivity.json")))
MODES = json.load(open(os.path.join(S.HERE, "modes.json")))
WHOLE_REGION = ("refit_51", "dual_control_55", "g3_refit", "per_curve", "with_gm", "cathode_free")   # all but p2_window


def pt(name, bias):
    return next(p for p in R["points"] if p["set"] == name and p["bias_ma"] == bias)


def test_record_uses_todays_parameter_sets():
    """The record's sets are fit_results.json's #51 / #55 and every g3_refit.json fit, with their parameters
    (approx: importing fit6as6/fit.py elsewhere rewrites fit_results.json's last digits)."""
    sets = S.param_sets()
    assert list(R["params"]) == list(sets) == list(WHOLE_REGION[:3]) + ["per_curve", "with_gm", "p2_window",
                                                                        "cathode_free"]
    for n, p in sets.items():
        assert set(R["params"][n]) == set(p)
        assert all(R["params"][n][k] == pytest.approx(v, rel=1e-6) for k, v in p.items()), n
    assert len(R["points"]) == len(sets) * len(S.BIASES)


def test_55_is_the_modes_record():
    """#55's P2 here is modes.json's (#111): the same Rk and small-signal gain exactly, and H2 at 2 V within 1e-4 dB
    (modes.json predates #134's k140 default FIR [<= 3e-5 dB])."""
    for b in S.BIASES:
        p = pt("dual_control_55", b)
        d = next(x for x in MODES["dc"] if x["mode"] == "P2" and x["bias_ma"] == b)
        t = next(x for x in MODES["tones"] if x["mode"] == "P2" and x["bias_ma"] == b and x["drive"] == 2.0)
        assert p["rk"] == d["rk"] and p["gain_1k_db"] == pytest.approx(d["gain_1k_db"], abs=1e-9)
        assert p["tones"]["2.0"]["H_dBc"][0] == pytest.approx(t["H_dBc"][0], abs=1e-4)


@pytest.mark.parametrize("name", ["g3_refit", "p2_window"])
def test_small_signal_reproduces(name):
    """Rebuild the stage with the record's parameters at 0.45 mA: Rk, operating point, gain and the two paths."""
    p = pt(name, 0.45)
    st = S.stage(R["params"][name], 0.45)
    h, = linear.analog_response(st, [1000.0])
    assert st.rk == pytest.approx(p["rk"], rel=1e-9) and st.dc["ip"] == pytest.approx(p["ip"], rel=1e-9)
    assert 20 * np.log10(abs(h)) == pytest.approx(p["gain_1k_db"], abs=1e-6)
    q = S.paths(st)
    assert all(q[k] == pytest.approx(p["paths"][k], rel=1e-6) for k in q)


def test_p2_is_a_small_difference_of_two_paths():
    """P2's gain is the difference of the g1 path and the cathode path: they cancel to within 40 % of the g1 path in
    every whole-region fit at every current [10-39 %], and in p2_window to within 12 % with the sign reversed (the
    stage turns inverting there: phase 180 deg against 0 deg)."""
    for p in R["points"]:
        a = p["paths"]
        net = (a["g1_term"] + a["cathode_term"]) / a["g1_term"]
        if p["set"] == "p2_window":
            assert 0 < net < 0.12 and abs(abs(p["phase_1k_deg"]) - 180) < 1, p["bias_ma"]
        else:
            assert -0.4 < net < 0 and abs(p["phase_1k_deg"]) < 1, (p["set"], p["bias_ma"])


def test_the_tested_fits_do_not_settle_p2():
    """Among the like-quality sets (S.like_quality(): #55 and the four whole-region refits, region RMS log <= #55's
    0.163) the 1 kHz small-signal gain spreads by >= 3 dB at every current [3.17-4.87 dB] and H2 - H1 at 2 V by
    >= 3.4 dB [3.46-6.07 dB]; at 0.15-0.25 mA some of them double at 2 V and some do not; none inverts. Over all seven
    sets (with #51, 0.213, and the window-only fit, 0.356) the spreads are wider [gain 7.0-21.7 dB, H2 6.7-32.1 dB].
    #51 never doubles at 2 V; #55 does from 0.15 mA. Every set doubles (H2 >= H1) by 4 V at every current, with no
    Newton failure. These are the tested fits: they do not show that no possible fit could settle P2."""
    like = S.like_quality()
    assert like == ["dual_control_55", "g3_refit", "per_curve", "with_gm", "cathode_free"]
    for b in S.BIASES:
        g = [pt(n, b)["gain_1k_db"] for n in like]
        h2 = [pt(n, b)["tones"]["2.0"]["H_dBc"][0] for n in like]
        assert 3.0 <= max(g) - min(g) <= 5.0 and 3.4 <= max(h2) - min(h2) <= 6.2, b
        assert all(abs(pt(n, b)["phase_1k_deg"]) < 1 for n in like)
        if b in (0.15, 0.2, 0.25):
            assert max(h2) >= 0 > min(h2), b
        ga = [pt(n, b)["gain_1k_db"] for n in R["params"]]
        ha = [pt(n, b)["tones"]["2.0"]["H_dBc"][0] for n in R["params"]]
        assert max(ga) - min(ga) >= 6.5 and max(ha) - min(ha) >= 6.0, b
        assert pt("refit_51", b)["tones"]["2.0"]["H_dBc"][0] < 0
        assert (pt("dual_control_55", b)["tones"]["2.0"]["H_dBc"][0] >= 0) == (b >= 0.15)
    for p in R["points"]:
        assert p["doubling_from_drive"] is not None and p["doubling_from_drive"] <= 4.0, (p["set"], p["bias_ma"])
        assert all(t["nonconverged"] == 0 for t in p["tones"].values())


@pytest.mark.parametrize("name", ["g3_refit", "with_gm"])
def test_2v_tone_reproduces_live(name):
    """The nonlinear measurement, rerun (~5 s each): the 2 V, 1 kHz tone at 0.25 mA with two refits that straddle the
    doubling threshold there [g3_refit H2 +1.02 dBc, with_gm -1.22 dBc]. H1, H2-H5 and convergence against the record
    (1e-3 dB / 1e-6 relative: cross-platform rounding only; on macOS it reproduces bit for bit)."""
    t, r = S.tone(R["params"][name], 0.25, 2.0), pt(name, 0.25)["tones"]["2.0"]
    assert t["nonconverged"] == 0 == r["nonconverged"]
    assert t["H1_V_peak"] == pytest.approx(r["H1_V_peak"], rel=1e-6)
    assert np.allclose(t["H_dBc"], r["H_dBc"], rtol=0, atol=1e-3), (t["H_dBc"], r["H_dBc"])
    assert (t["H_dBc"][0] >= 0) == (name == "g3_refit")

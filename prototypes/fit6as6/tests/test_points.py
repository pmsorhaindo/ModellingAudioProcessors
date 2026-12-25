"""The fits' cached model (model6as6.Points and the predictors built on it) is the plain model6as6 one, bit for bit."""
import json
import os
import sys
import numpy as np
import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import model6as6 as M  # noqa: E402
import fit as F  # noqa: E402
import g3_refit as G  # noqa: E402
import heldout as H  # noqa: E402

FIT = json.load(open(os.path.join(HERE, "results", "fit_results.json")))
# every fitted parameter set (with and without KR, XA) and 20 random ones of each kind inside the fit bounds
PARAMS = ([v["params"] for k, v in FIT.items() if isinstance(v, dict) and "KVB" in v.get("params", {}) and k != "koren"]
          + [F.P(x) for x in F.random_starts(F.d_lo, F.d_hi, 20, 1)]
          + [F.P(x, F.DN55) for x in F.random_starts(F.d_lo55, F.d_hi55, 20, 2)])
DATA = {"ge": F.GE, "raytheon_p8-11": F.RAY, "raytheon_p8_bottom": F.P8B, "raytheon_gm": H.GM}


@pytest.mark.parametrize("name", DATA)
def test_points_equal_the_plain_model(name):
    assert len(PARAMS) == 46
    v = H.arr(DATA[name], "Ec1_V", "Ec2_V", "Ec3_V", "Eb_V")
    pts = M.Points(*v)
    assert len(pts.vg1) < len(v[0])              # some (Ec1, Ec2) pairs do repeat
    for p in PARAMS:
        for got, plain in zip(pts.ip_ig2(p), M.dual_ip_ig2(*v, p)):
            assert np.array_equal(got, plain)


def test_predictors_equal_the_plain_model():
    """Ib rows -> plate, Ic2 rows -> screen; gm rows -> the central differences heldout.py takes with M.dual_ip."""
    rows = F.R_FIT + F.R_P8 + F.R_SPLIT
    p = PARAMS[0]
    ip, ig2 = M.dual_ip_ig2(*F.arr(rows)[:4], p)
    plain = np.array([a if r["quantity"] == "Ib" else b for r, a, b in zip(rows, ip, ig2)])
    assert np.array_equal(F.predictor(rows)(p), plain) and np.array_equal(G.current(rows, p), plain)
    for q in ("gm1", "gm3"):
        r = [r for r in H.GM if r["quantity"] == q]
        assert np.array_equal(G.gm(r, p), H.gm_rows_model(r, p))

"""#170: dk6as6/fit_comparison.json (python -m dk6as6.compare_fits) is current, checked without a rerun.
Its #55 column is the same DK run as the committed validation row P1 0.45 mA standard in results.json (the stage's
default model, mode and bias), so compare_fits.entry() of that stored row must give that column exactly. A change to
the stage, a criterion's metric or compare_fits' schema that reruns or rescores results.json without regenerating
fit_comparison.json fails here, as does a change of the stage's default resampler.
Run from prototypes/fullstage:  python -m pytest -q dk6as6/tests/test_compare_fits.py
"""
import json
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from dk6as6 import compare_fits as C, stage  # noqa: E402
from spice.run_refs import AMPS  # noqa: E402

D6 = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(name):
    with open(os.path.join(D6, name)) as f:
        return json.load(f)


def test_record_is_the_stage_default():
    rec = load("fit_comparison.json")
    assert rec["fir"] == stage.FIR and rec["quality"] == "standard" and rec["amps_V_peak"] == AMPS
    assert set(rec["models"]) == set(C.LABEL)
    assert all(o["vs_own_reference"]["passed"] == {k: True for k in o["vs_own_reference"]["passed"]}
               for o in rec["models"].values())


def test_dual_column_is_the_committed_validation_run():
    rec = load("fit_comparison.json")
    row = load("results.json")[str(stage.BIAS_MA)][rec["quality"]]
    assert row["model"] == "dual" and row["fir"] == rec["fir"] and row["oversampling"] == rec["oversampling"]
    row["sine"] = {a: row["sine"][str(a)] for a in AMPS}         # JSON keys back to the in-memory AMPS keys
    row["vs"]["dual"]["harm"] = {a: row["vs"]["dual"]["harm"][str(a)] for a in AMPS}
    assert json.loads(json.dumps(C.entry("dual", row), default=float)) == rec["models"]["dual"]

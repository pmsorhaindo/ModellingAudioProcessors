"""#170: dk6as6/fit_comparison.json (python -m dk6as6.compare_fits) is current, checked without a rerun.
Its #55 column is the same DK run as the committed validation row P1 0.45 mA standard in results.json (validate's
default model "dual", i.e. the #55 fit without g1 grid current, at the stage's default mode and bias), so
compare_fits.entry() of that stored row must give that column exactly. A change to the stage, a criterion's metric or
compare_fits' schema that reruns or rescores results.json without regenerating fit_comparison.json fails here, as does
a change of the stage's default resampler. The #51 column has no committed twin: its parameters are checked against
validate.PARAMS and the difference block against the two columns. rescore() is tested with a stubbed compare().
Run from prototypes/fullstage:  python -m pytest -q dk6as6/tests/test_compare_fits.py
"""
import json
import os
import sys
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from dk6as6 import compare_fits as C, stage, validate as V  # noqa: E402
from spice.run_refs import AMPS  # noqa: E402

D6 = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(name):
    with open(os.path.join(D6, name)) as f:
        return json.load(f)


def test_record_is_the_stage_default():
    rec = load("fit_comparison.json")
    assert rec["fir"] == stage.FIR and rec["quality"] == "standard" and rec["amps_V_peak"] == AMPS
    assert set(rec["models"]) == set(C.LABEL)
    for m, o in rec["models"].items():
        assert o["label"] == C.LABEL[m] and o["params"] == json.loads(json.dumps(V.PARAMS[m], default=float)), m
    assert rec["difference_55_minus_51"] == C.difference(rec["models"])
    assert all(o["vs_own_reference"]["passed"] == {k: True for k in o["vs_own_reference"]["passed"]}
               for o in rec["models"].values())


def test_dual_column_is_the_committed_validation_run():
    rec = load("fit_comparison.json")
    row = load("results.json")[str(stage.BIAS_MA)][rec["quality"]]
    assert row["model"] == "dual" and row["fir"] == rec["fir"] and row["oversampling"] == rec["oversampling"]
    row["sine"] = {a: row["sine"][str(a)] for a in AMPS}         # JSON keys back to the in-memory AMPS keys
    row["vs"]["dual"]["harm"] = {a: row["vs"]["dual"]["harm"][str(a)] for a in AMPS}
    assert json.loads(json.dumps(C.entry("dual", row), default=float)) == rec["models"]["dual"]


def _burst_moved(rec, by):
    """rec with each model's burst min_rel scaled by `by` (what a burst metric change does)."""
    new = json.loads(json.dumps(rec))
    for o in new["models"].values():
        o["vs_own_reference"]["burst"]["min_rel"] *= by
    return new


OTHER = {"k140": "shipped", "shipped": "k140"}


@pytest.fixture(params=sorted(OTHER))
def record(request, tmp_path, monkeypatch):
    """A copy of the committed record labelled with each FIR in turn, the caller's validate.FIR set to the other one,
    and a stubbed compare() that returns stub["result"] and logs the validate.FIR it ran with."""
    rec = dict(load("fit_comparison.json"), fir=request.param)
    path = tmp_path / "fit_comparison.json"
    path.write_text(json.dumps(rec, indent=1))
    stub = dict(result=_burst_moved(rec, 2.0), firs=[])

    def compare(quality):
        stub["firs"].append(V.FIR)
        return stub["result"]
    monkeypatch.setattr(C, "compare", compare)
    monkeypatch.setattr(V, "FIR", OTHER[rec["fir"]])
    return rec, path, stub


def test_rescore_reruns_with_the_recorded_fir_and_rewrites_only_the_burst(record):
    rec, path, stub = record
    rep = C.rescore(str(path))
    assert stub["firs"] == [rec["fir"]] and V.FIR == OTHER[rec["fir"]]
    assert json.loads(path.read_text()) == stub["result"]
    assert rep == {m: (o["vs_own_reference"]["burst"]["min_rel"], 2.0 * o["vs_own_reference"]["burst"]["min_rel"])
                   for m, o in rec["models"].items()}


@pytest.mark.parametrize("change", ["harmonic", "traj_rel", "difference"])
def test_rescore_refuses_a_rerun_that_does_not_reproduce(record, change):
    rec, path, stub = record
    new = stub["result"]
    if change == "harmonic":
        new["models"]["r51"]["harmonics"]["8"]["H5"] += 1e-9
    elif change == "traj_rel":
        new["models"]["dual"]["vs_own_reference"]["burst"]["traj_rel"] *= 1.001
    else:
        new["difference_55_minus_51"]["8"]["H2"] += 1e-9
    before = path.read_bytes()
    with pytest.raises(ValueError, match=f"does not reproduce with the {rec['fir']} FIR"):
        C.rescore(str(path))
    assert stub["firs"] == [rec["fir"]] and V.FIR == OTHER[rec["fir"]] and path.read_bytes() == before


def test_rescore_refuses_a_record_without_a_fir(record):
    rec, path, stub = record
    path.write_text(json.dumps({k: v for k, v in rec.items() if k != "fir"}, indent=1))
    before = path.read_bytes()
    with pytest.raises(ValueError, match="names no FIR"):
        C.rescore(str(path))
    assert stub["firs"] == [] and V.FIR == OTHER[rec["fir"]] and path.read_bytes() == before

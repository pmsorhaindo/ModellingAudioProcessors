"""#113: the offered quality tiers on the C++ 6AS6 core (cpp/inaudible_6as6.py): the committed sweep meets each tier's
bar over the supported envelope, the guard's keys and baselines are derived from it, and the guard's comparison fails
what it must (behaviour on synthetic margins, and one live point against its committed baseline)."""
import json
import os
import sys
import numpy as np
import pytest
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
from cpp import inaudible_6as6 as I  # noqa: E402 -- after the sys.path setup
from dk6as6 import stage as S  # noqa: E402 -- after the sys.path setup

DATA = I.committed()
MAIN = [r for r in DATA if r["fs"] in I.RATES]


def test_the_sweep_covers_the_whole_grid_once():
    """Every tier x rate x supported setting x drive x position x tone below 20 kHz, exactly once, at the tier's
    factor, with no Newton failure."""
    want = {(fs, t, m, b, d, lp, f) for t in I.TIERS for fs in I.RATES for (m, b) in I.SETTINGS for d in I.DRIVES
            for lp in I.LPFS for f in I.TONES}
    got = [I.point(r) for r in MAIN]
    assert len(got) == len(set(got)) and set(got) == want
    assert all(r["os"] == S.tier_os(r["tier"], r["fs"]) for r in DATA)
    assert all(r["tone"] < 20000 for r in DATA)
    assert all(r["nonconverged"] == 0 and r["out_of_law"] == 0 for r in DATA)
    assert all(r["supported"] and S.supported(r["mode"], r["bias_ma"]) for r in DATA)
    assert {tuple(s) for s in json.load(open(I.SWEEP_JSON))["settings"]} == set(I.SETTINGS)


def test_the_settings_are_the_supported_envelope():
    """P1 at both ends and inside, T from 0.1 up to its 0.35 mA cap (#113); P2 is never supported."""
    for mode, (lo, hi) in S.SUPPORTED_MA.items():
        bs = sorted(b for m, b in I.SETTINGS if m == mode)
        assert bs[0] == lo and bs[-1] == hi
    assert S.SUPPORTED_MA["T"] == (0.1, 0.35) and "P2" not in {m for m, _ in I.SETTINGS}


@pytest.mark.parametrize("tier", ["standard", "hq"])
def test_standard_and_hq_meet_their_bar_on_the_tone_grid(tier):
    """Standard: every product under the criterion (margin >= 0); HQ: margin >= HQ_BAR_DB (the decision's 18.5 dB at its
    one-decimal precision), on every point of the sweep at 44.1 and 48 kHz: the measured tone grid GRID_HZ, up to
    19997 Hz. HQ's claim is stated on that grid only (#217: +18.33 dB at 19999 Hz at 44.1 kHz)."""
    sel = [r for r in MAIN if r["tier"] == tier]
    worst = min(sel, key=lambda r: r["margin_db"])
    assert worst["margin_db"] >= I.bar_db(tier), worst
    assert all(r["passed"] for r in sel)


def test_eco_is_recorded_and_held_only_to_its_ratchet():
    """Eco is not held to the criterion (decision 4): the sweep records it, and its guard bar is the ratchet alone."""
    assert I.bar_db("eco") is None and I.bar_db("standard") == 0.0 and S.HQ_MARGIN_DB == 18.5
    assert I.bar_db("hq") == S.HQ_BAR_DB == 18.45
    eco = [r for r in MAIN if r["tier"] == "eco"]
    assert len(eco) == len(MAIN) // 3
    assert all(np.isfinite(r["margin_db"]) for r in eco)


def test_higher_rates_run_the_scaled_factor():
    """The spot check at 88.2-192 kHz runs each tier at its scaled factor."""
    hi = [r for r in DATA if r["fs"] in I.HIGH_RATES]
    assert {r["fs"] for r in hi} == set(I.HIGH_RATES)
    for r in hi:
        assert r["os"] == S.TIER_OS[r["tier"]] // (2 if r["fs"] < 150000 else 4)


@pytest.mark.parametrize("fs", I.RATES)
def test_guard_keys_and_baselines_come_from_the_sweep(fs):
    """One key per tier x setting x drive x position, at the sweep's worst tone; the committed baseline holds every key
    at that point's margin (the guard re-measures the same deterministic point)."""
    pts = I.guard_points(fs)
    assert len(pts) == len(I.TIERS) * len(I.SETTINGS) * len(I.DRIVES) * len(I.LPFS)
    base = I.read_baseline(fs)
    assert set(base["values"]) == set(pts)
    by = {(I.gkey(r), r["tone"]): r for r in MAIN if r["fs"] == fs}
    for k, tone in pts.items():
        r = by[(k, tone)]
        assert all(r["margin_db"] <= x["margin_db"] for x in MAIN if x["fs"] == fs and I.gkey(x) == k)
        assert base["values"][k]["tone"] == tone
        assert abs(base["values"][k]["margin_db"] - r["margin_db"]) < 1e-3, k
        assert base["values"][k]["os"] == S.tier_os(k.split("/")[0], fs)
        assert not I.solver_failed(base["values"][k]), k        # no baseline from a point with solver failures


def _m(x, nonconverged=0, out_of_law=0):
    return {"margin_db": x, "nonconverged": nonconverged, "out_of_law": out_of_law}


def test_compare_fails_under_the_bar_and_on_the_ratchet():
    base = {"eco/P1 0.6 mA/8V/4k": _m(-40.0), "standard/T 0.35 mA/8V/4k": _m(9.8), "hq/T 0.35 mA/8V/4k": _m(20.0)}
    st = {k: s for k, _, _, _, _, s in I.compare(dict(base), base)}
    assert set(st.values()) == {"ok"}
    # eco: no criterion bar, only the ratchet
    assert I.compare({"eco/P1 0.6 mA/8V/4k": _m(-41.4)}, {"eco/P1 0.6 mA/8V/4k": _m(-40.0)})[0][-1] == "ok"
    assert I.compare({"eco/P1 0.6 mA/8V/4k": _m(-41.6)}, {"eco/P1 0.6 mA/8V/4k": _m(-40.0)})[0][-1] == "FAIL ratchet"
    # standard: under 0 fails the criterion even within the ratchet; within the bar but 1.6 dB down fails the ratchet
    assert I.compare({"standard/x": _m(-0.1)}, {"standard/x": _m(0.5)})[0][-1] == "FAIL criterion"
    assert I.compare({"standard/x": _m(8.1)}, {"standard/x": _m(9.8)})[0][-1] == "FAIL ratchet"
    # hq: 18.5 dB to one decimal (18.45) is the bar
    assert I.compare({"hq/x": _m(18.44)}, {"hq/x": _m(18.6)})[0][-1] == "FAIL criterion"
    assert I.compare({"hq/x": _m(18.45)}, {"hq/x": _m(18.6)})[0][-1] == "ok"
    # NaN never passes; a key missing on either side fails
    assert I.compare({"hq/x": _m(float("nan"))}, {"hq/x": _m(20.0)})[0][-1] == "FAIL criterion"
    assert I.compare({"eco/x": _m(float("nan"))}, {"eco/x": _m(-40.0)})[0][-1] == "FAIL ratchet"
    assert I.compare({}, {"hq/x": _m(20.0)})[0][-1] == "FAIL missing"
    assert I.compare({"hq/x": _m(20.0)}, {})[0][-1] == "FAIL missing"


@pytest.mark.parametrize("tier,margin", [("eco", -40.0), ("standard", 9.8), ("hq", 20.0)])
def test_compare_fails_any_solver_failure(tier, margin):
    """A point that passes its bar and ratchet still fails with one non-converged or out-of-law sample (as #104's
    guard), or when the counters are missing."""
    base = {f"{tier}/x": _m(margin)}
    assert I.compare({f"{tier}/x": _m(margin)}, base)[0][-1] == "ok"
    assert I.compare({f"{tier}/x": _m(margin, nonconverged=1)}, base)[0][-1] == "FAIL solver"
    assert I.compare({f"{tier}/x": _m(margin, out_of_law=1)}, base)[0][-1] == "FAIL solver"
    assert I.compare({f"{tier}/x": {"margin_db": margin}}, base)[0][-1] == "FAIL solver"


def test_one_live_guard_point_reproduces_its_baseline():
    """The tightest Standard key at 44.1 kHz, measured now on the C++ core, reads its committed margin."""
    fs = 44100
    base = I.read_baseline(fs)["values"]
    k = min((k for k in base if k.startswith("standard/")), key=lambda k: base[k]["margin_db"])
    tier, setting, drive, lpf = k.split("/")
    r = I.measure(fs, tier, setting.split()[0], float(setting.split()[1]), float(drive[:-1]), lpf, base[k]["tone"])
    assert r["os"] == 16 and r["nonconverged"] == 0 and r["out_of_law"] == 0
    assert abs(r["margin_db"] - base[k]["margin_db"]) < 0.01
    assert r["margin_db"] >= 0.0


def test_stereo_guard_measures_both_lanes():
    """PR #210: `guard --stereo` puts a key's 2 V and 8 V points on the two lanes of one run, one each: every key once,
    one setting per run, and each lane reads what the mono stage reads for that point alone (a 0.1 s window; 1e-6 dB,
    bit-equal on builds that guarantee it), with its own Newton statistics. The mono guard runs one point per run."""
    jobs = [j for _, j in I.guard_jobs(48000)]
    assert len(jobs) == len(I.guard_points(48000))
    assert I.lane_groups(jobs, False) == [[j] for j in jobs]
    groups = I.lane_groups(jobs, True)
    assert len(groups) == len(jobs) // 2 and sorted(map(I.jpoint, sum(groups, []))) == sorted(map(I.jpoint, jobs))
    assert all(len(g) == 2 and {j["drive"] for j in g} == set(I.DRIVES) for g in groups)
    assert all(len({(j["tier"], j["mode"], j["bias"], j["lpf"]) for j in g}) == 1 for g in groups)
    with pytest.raises(ValueError):
        I.measure_lanes(48000, "hq", "T", 0.35, "4k", [(2.0, 1037), (8.0, 1037)], opts={})
    a, b = (8.0, 19037), (2.0, 4037)
    kw = dict(window=0.1, settle=0.02)
    mono = [I.measure(48000, "hq", "T", 0.35, drive, "4k", tone, opts={}, **kw) for drive, tone in (a, b)]
    pair = I.measure_lanes(48000, "hq", "T", 0.35, "4k", [a, b], opts=dict(stereo=True), **kw)
    for m, p in zip(mono, pair):
        assert p["margin_db"] == pytest.approx(m["margin_db"], abs=1e-6), (m, p)
        assert (p["drive"], p["tone"], p["f_hz"], p["stereo"]) == (m["drive"], m["tone"], m["f_hz"], True)
        assert all(p[f] == m[f] for f in ("nonconverged", "restarted", "out_of_law")), (m, p)
    assert abs(mono[0]["margin_db"] - mono[1]["margin_db"]) > 1.0          # swapped lanes would show


def _guard_one_pair(monkeypatch, fs=48000, key="eco/T 0.35 mA/{}/4k"):
    """Narrows guard() to one key's 2 V and 8 V points, with their committed baselines; returns (left, right) keys."""
    pair = [(k, j) for k, j in I.guard_jobs(fs) if k in (key.format("2V"), key.format("8V"))]
    base = I.read_baseline(fs)
    monkeypatch.setattr(I, "guard_jobs", lambda f: pair)
    monkeypatch.setattr(I, "read_baseline", lambda f: dict(base, values={k: base["values"][k] for k, _ in pair}))
    monkeypatch.setattr(I, "CLI_OPTS", dict(math="fast", stereo=True))
    (g,) = I.lane_groups([j for _, j in pair], True)
    return tuple(next(k for k, j in pair if j is x) for x in g)


def _rows(path):
    return {r[0]: r[-1] for r in json.load(open(path))["rows"]}


def test_fast_stereo_guard_in_forked_workers(monkeypatch, tmp_path):
    """PR #210 review: Linux's ProcessPoolExecutor forks, and a forked worker's initializer was handed the module's own
    CLI_OPTS, cleared it and ran the libm mono path. In a fork pool the fast stereo guard runs both lanes on the fast
    law and passes; a worker that measured another path than asked makes the guard raise."""
    import functools
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor
    left, right = _guard_one_pair(monkeypatch)
    I.VC.exe()
    monkeypatch.setattr(I, "ProcessPoolExecutor",
                        functools.partial(ProcessPoolExecutor, mp_context=multiprocessing.get_context("fork")))
    assert I.guard(48000, 2, json_out=str(tmp_path / "fork.json")) == 0
    assert _rows(tmp_path / "fork.json") == {left: "ok", right: "ok"}
    monkeypatch.setattr(I, "_lanes_job", lambda g: [dict(r, math="libm") for r in I.measure_lanes(
        g[0]["fs"], g[0]["tier"], g[0]["mode"], g[0]["bias"], g[0]["lpf"], [(x["drive"], x["tone"]) for x in g])])
    with pytest.raises(RuntimeError, match="not measured on math=fast stereo=True"):
        I.guard(48000, 1)


def test_stereo_guard_fails_a_right_lane_solver_failure(monkeypatch, tmp_path):
    """PR #210 review: one non-converged sample on the right lane only fails the right lane's key (FAIL solver), not the
    left one, and the guard exits nonzero."""
    left, right = _guard_one_pair(monkeypatch)
    real = I.VC.cli

    def right_fails(*a, **kw):
        y, internal, info = real(*a, **kw)
        assert "right" in kw
        info["stats_right"] = dict(info["stats_right"], nonconverged=1)
        return y, internal, info
    monkeypatch.setattr(I.VC, "cli", right_fails)
    assert I.guard(48000, 1, json_out=str(tmp_path / "r.json")) == 1
    assert _rows(tmp_path / "r.json") == {left: "ok", right: "FAIL solver"}

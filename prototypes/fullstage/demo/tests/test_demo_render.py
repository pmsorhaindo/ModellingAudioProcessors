"""demo/render.py's excerpt and loudness-match guards. No audio files, soundfile or pyloudnorm: the loader and the
meter are stubbed.  Run from prototypes/fullstage:  python -m pytest -q demo/tests"""
import math
import os
import sys
import numpy as np
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from demo import render as R  # noqa: E402 -- after the sys.path setup

N = int(R.MIN_EXCERPT_S * R.FS)


def tone(n, amp=0.5):
    return amp * np.sin(2 * np.pi * 1000 * np.arange(n) / R.FS)[:, None]


def rms_lufs(y):
    """A stand-in meter with the property that matters: it moves dB for dB with gain and reads -inf on silence."""
    return R.db(float(np.sqrt(np.mean(y ** 2))))


def result(y):
    return dict(y=y, latency_samples=0, runtime_s=0.1, nonconverged=0, newton_mean=2.0, newton_max=3)


@pytest.mark.parametrize("n", [100, N - 1])           # shorter than the fade-out (a broadcast error before); the meter
def test_excerpt_too_short_to_match_exits_with_a_message(monkeypatch, n):
    monkeypatch.setattr(R, "load_audio", lambda p: (tone(n), R.FS))
    with pytest.raises(SystemExit, match="loudness matching needs"):
        R.excerpt("x.wav", 0, None)


def test_shortest_excerpt_is_accepted_and_faded(monkeypatch):
    monkeypatch.setattr(R, "load_audio", lambda p: (np.ones((N, 2)), R.FS))
    x = R.excerpt("x.wav", 0, None)
    assert x.shape == (N, 2)
    assert np.all(x[0] == 0) and np.all(x[-1] == 0) and np.all(x[N // 2] == 1)


def test_silence_exits_instead_of_writing_nan(monkeypatch):
    monkeypatch.setattr(R, "lufs", rms_lufs)
    with pytest.raises(SystemExit, match="the dry excerpt is silent"):
        R.matchable_lufs(np.zeros((N, 1)), "the dry excerpt")
    with pytest.raises(SystemExit, match="the rendered output is silent"):
        R.finish([result(np.zeros(N))], [0], np.zeros((N, 1)), -20.0, R.CEILING_DBTP)


def test_finish_matches_the_target_loudness(monkeypatch):
    monkeypatch.setattr(R, "lufs", rms_lufs)
    y, info = R.finish([result(tone(N)[:, 0])], [0], tone(N), -20.0, R.CEILING_DBTP)
    assert np.all(np.isfinite(y)) and not info["limited"]
    assert math.isclose(rms_lufs(y), -20.0, abs_tol=1e-9)

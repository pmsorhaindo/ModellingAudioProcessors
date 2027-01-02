"""plots/ is gitignored, so a fresh checkout has none: the scripts must create it, not fail after the fit. And an
import (what every test module does) must leave the committed results/ alone (#223)."""
import hashlib
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import digitise  # noqa: E402

# One residual evaluation per start is enough to reach fit.py's savefig.
QUICK_FIT = """
import runpy
import scipy.optimize as o
full = o.least_squares
o.least_squares = lambda *a, **k: full(*a, **{**k, "max_nfev": 1})
runpy.run_path("fit.py", run_name="__main__")
"""


def test_fit_creates_its_plots_directory(tmp_path):
    work = tmp_path / "fit6as6"            # a copy: fit.py rewrites results/
    shutil.copytree(HERE, work, ignore=shutil.ignore_patterns("plots", "tests", "__pycache__", "datasheets"))
    p = subprocess.run([sys.executable, "-c", QUICK_FIT], cwd=work, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert (work / "plots" / "fit_comparison.png").stat().st_size > 0


# Every module a test here imports. The fits still run on import; only `python <module>.py` may write results/.
IMPORTED = ("model6as6", "fit", "heldout", "g3_refit", "ik_g3", "digitise", "bench_eval")
QUICK_IMPORT = QUICK_FIT.split("runpy.run_path")[0] + "import " + ", ".join(IMPORTED) + "\n"


def _digests(d):
    return {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(d.iterdir())}


def test_importing_the_modules_leaves_results_alone(tmp_path):
    """In a copy whose results/*.json carry sentinel bytes (the same values, re-encoded with indent=3, which no writer
    here uses: they dump with indent=1), importing every module the tests import changes no byte of results/. A write
    by fit.py or heldout.py at import, as before #223's fix, fails this whatever the values it writes."""
    work = tmp_path / "fit6as6"
    shutil.copytree(HERE, work, ignore=shutil.ignore_patterns("plots", "tests", "__pycache__", "datasheets"))
    res = work / "results"
    for f in res.glob("*.json"):
        f.write_text(json.dumps(json.loads(f.read_text()), indent=3) + "\n")
    before = _digests(res)
    env = {k: v for k, v in os.environ.items() if k != "IK_G3_REFIT"}     # ik_g3.py's opt-in rewrite
    p = subprocess.run([sys.executable, "-c", QUICK_IMPORT], cwd=work, capture_output=True, text=True,
                       env={**env, "MPLBACKEND": "Agg"})
    assert p.returncode == 0, p.stderr
    assert _digests(res) == before
    assert not (work / "plots").exists()                  # no plot on import either


def test_digitise_creates_its_plots_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(digitise, "HERE", str(tmp_path))
    assert digitise.plot_path("a.png") == str(tmp_path / "plots" / "a.png")
    assert (tmp_path / "plots").is_dir()

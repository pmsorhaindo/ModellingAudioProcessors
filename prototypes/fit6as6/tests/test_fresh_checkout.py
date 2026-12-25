"""plots/ is gitignored, so a fresh checkout has none: the scripts must create it, not fail after the fit."""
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


def test_digitise_creates_its_plots_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(digitise, "HERE", str(tmp_path))
    assert digitise.plot_path("a.png") == str(tmp_path / "plots" / "a.png")
    assert (tmp_path / "plots").is_dir()

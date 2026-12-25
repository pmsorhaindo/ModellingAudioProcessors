"""plots/ is gitignored, so a fresh checkout has none: the scripts must create it, not fail after the fit. And importing
them, as the tests do, must leave the committed results/ alone."""
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import digitise  # noqa: E402

# fit.py fits at import. One residual evaluation per start is enough to reach its savefig.
QUICK_FIT = """
import scipy.optimize as o
full = o.least_squares
o.least_squares = lambda *a, **k: full(*a, **{**k, "max_nfev": 1})
import fit
import heldout
"""


def test_importing_the_fits_creates_plots_and_leaves_results_alone(tmp_path):
    work = tmp_path / "fit6as6"
    shutil.copytree(HERE, work, ignore=shutil.ignore_patterns("plots", "tests", "__pycache__", "datasheets"))

    def written():
        return {f.name: f.stat().st_mtime_ns for f in (work / "results").iterdir()}
    before = written()
    p = subprocess.run([sys.executable, "-c", QUICK_FIT], cwd=work, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert (work / "plots" / "fit_comparison.png").stat().st_size > 0
    assert written() == before


def test_digitise_creates_its_plots_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(digitise, "HERE", str(tmp_path))
    assert digitise.plot_path("a.png") == str(tmp_path / "plots" / "a.png")
    assert (tmp_path / "plots").is_dir()

"""conftest.py's grouping: under xdist, each value of a module-scoped fixture is set up in one worker only, and the
values are spread over the workers (one group per value, not one per file)."""
import os
import shutil
import subprocess
import sys
import pytest

CONFTEST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "conftest.py")
SUITE = '''
import os, pytest, time

@pytest.fixture(scope="module", params=[("a", 1), ("b", 2), ("c", 3)], ids=str)
def res(request):
    with open("setups.txt", "a") as f:
        f.write(request.param[0] + " " + os.environ["PYTEST_XDIST_WORKER"] + "\\n")
    time.sleep(0.2)

@pytest.mark.parametrize("k", range(6))
def test_shared(res, k):
    time.sleep(0.02)
'''


def test_a_module_fixture_value_is_set_up_once(tmp_path):
    pytest.importorskip("xdist")
    shutil.copy(CONFTEST, tmp_path)
    (tmp_path / "test_suite.py").write_text(SUITE)
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-n", "3", "--dist", "loadgroup"], cwd=tmp_path, env=env,
                       capture_output=True, text=True)
    assert p.returncode == 0 and "18 passed" in p.stdout, p.stdout + p.stderr
    setups = [line.split() for line in (tmp_path / "setups.txt").read_text().splitlines()]
    assert sorted(v for v, _ in setups) == ["a", "b", "c"], setups               # each value set up once
    # on three workers: xdist gives every worker one group before any gets a second, so a regression to one group
    # per file (all values on one worker, the others shut down) fails here
    assert len({w for _, w in setups}) == 3, setups

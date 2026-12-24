"""Which halves of CI a pull request needs, from the files it changes. Prints `python=` and `plugin=` lines for
$GITHUB_OUTPUT. Only pull requests are filtered: pushes to main and manual runs always run everything.

  documentation (*.md, docs/, LICENSE)       neither half (no test reads them)
  plugin/                                    the plugin job
  prototypes/                                the Python test and aliasing jobs; also the plugin job for the C++ core
                                             (prototypes/fullstage/cpp/) and any other header (dk/fastmath*.h)
  anything else (.github/, ruff.toml, ...)   both

  git diff --name-only --no-renames HEAD^1 HEAD | python .github/scripts/ci_changes.py
  python .github/scripts/ci_changes.py --self-test
"""
import sys


def is_doc(path):
    return path.endswith(".md") or path.startswith("docs/") or path == "LICENSE"


def needs(paths):
    """(python, plugin) for a list of changed paths. No paths at all means the diff failed: run everything."""
    if not paths:
        return True, True
    code = [p for p in paths if not is_doc(p)]
    python = any(not p.startswith("plugin/") for p in code)
    plugin = any(not p.startswith("prototypes/") or p.startswith("prototypes/fullstage/cpp/") or p.endswith(".h")
                 for p in code)
    return python, plugin


def self_test():
    cases = [
        (["README.md", "docs/gyre-user-manual.txt", "prototypes/fullstage/dk/RESULTS.md"], (False, False)),
        (["plugin/src/map_engine.cpp", "plugin/README.md"], (False, True)),
        (["prototypes/fullstage/dk6as6/stage.py", "prototypes/fullstage/dk6as6/RESULTS.md"], (True, False)),
        (["prototypes/fullstage/cpp/dk6as6_core.h"], (True, True)),
        (["prototypes/fullstage/dk/fastmath.h"], (True, True)),
        (["prototypes/fit6as6/results/fit.json"], (True, False)),
        (["prototypes/fullstage/requirements.txt"], (True, False)),
        ([".github/workflows/ci.yml"], (True, True)),
        (["README.md", "ruff.toml"], (True, True)),
        (["plugin/CMakeLists.txt", "prototypes/wdf/wdf/stage.py"], (True, True)),
        ([], (True, True)),
    ]
    bad = [(p, needs(p), want) for p, want in cases if needs(p) != want]
    for p, got, want in bad:
        print(f"self-test FAILED: {p}: {got}, expected {want}", file=sys.stderr)
    return not bad


if __name__ == "__main__":
    if not self_test():
        sys.exit("ci changes: self-test failed")
    if "--self-test" not in sys.argv:
        python, plugin = needs(sys.stdin.read().splitlines())
        print(f"python={str(python).lower()}\nplugin={str(plugin).lower()}")

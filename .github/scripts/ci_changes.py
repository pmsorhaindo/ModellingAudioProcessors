"""Which halves of CI a pull request needs, from the files it changes. Prints `python=` and `plugin=` lines for
$GITHUB_OUTPUT. Only pull requests are filtered: pushes to main and manual runs always run everything.

  other documentation (*.md, docs/)          neither half (no test reads them)
  plugin/, and PACKAGED (LICENSE,            the plugin job (its package check copies and scans PACKAGED)
  THIRD_PARTY_NOTICES.md, the user manual)
  prototypes/                                the Python test and aliasing jobs; also the plugin job for the C++ core
                                             (prototypes/fullstage/cpp/) and any other header (dk/fastmath*.h)
  anything else (.github/, ruff.toml, ...)   both

  git diff --name-only --no-renames HEAD^1 HEAD | python .github/scripts/ci_changes.py
  python .github/scripts/ci_changes.py --self-test
"""
import sys

# Copied into the release zip by plugin/release/package.sh, which the plugin job runs; it fails if one is missing or
# names a home directory. Keep in step with package.sh's `cp "$repo/..."` line.
PACKAGED = {"LICENSE", "THIRD_PARTY_NOTICES.md", "docs/gyre-user-manual.txt", "docs/gyre-user-manual.md"}


def is_doc(path):
    return (path.endswith(".md") or path.startswith("docs/") or path == "LICENSE") and path not in PACKAGED


def plugin_only(path):
    return path.startswith("plugin/") or path in PACKAGED


def needs(paths):
    """(python, plugin) for a list of changed paths. No paths at all means the diff failed: run everything."""
    if not paths:
        return True, True
    code = [p for p in paths if not is_doc(p)]
    python = any(not plugin_only(p) for p in code)
    plugin = any(not p.startswith("prototypes/") or p.startswith("prototypes/fullstage/cpp/") or p.endswith(".h")
                 for p in code)
    return python, plugin


def self_test():
    cases = [
        (["README.md", "docs/licensing-and-wrapper-plan.md", "prototypes/fullstage/dk/RESULTS.md"], (False, False)),
        (["docs/gyre-user-manual.txt"], (False, True)),           # packaged: the plugin job's package check reads them
        (["docs/gyre-user-manual.md", "README.md"], (False, True)),
        (["THIRD_PARTY_NOTICES.md"], (False, True)),
        (["LICENSE"], (False, True)),
        (["plugin/release/INSTALL.txt"], (False, True)),
        (["plugin/tests/test_run_checks.sh"], (False, True)),     # its self-test runs in ruff, on every event
        ([".github/actions/plugin-build-check/action.yml"], (True, True)),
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

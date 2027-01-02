"""The CI merge gate (#113): pass only if every expected job of this workflow run passed.

It reads the run's jobs from the GitHub API, not the `needs` context: `needs` gives one aggregated result per job id,
and a matrix leg cancelled before a runner picks it up can leave that aggregate "success" (PR #129 re-review). Here
every job is checked by its own name and conclusion:
  1. every required name in EXPECTED is present (the macOS fullstage jobs are optional on drafts and main,
     the macOS plugin job on drafts, and the Python or the plugin jobs where the `changes` job found them unaffected);
  2. every present job concluded "success", except optional jobs, which may be "skipped";
  3. no other job is present (a new job must be added to EXPECTED, so it cannot escape the gate), skipped or not; the
     one exception is a skipped matrix job listed under one of the known unexpanded names (TEMPLATE,
     PYTHON_TEMPLATES) where that matrix does not run.
The gate job itself is excluded. Making the "ci gate" check required on main is a repository setting.

Env: GITHUB_REPOSITORY, GITHUB_RUN_ID, GITHUB_RUN_ATTEMPT, GITHUB_TOKEN (actions: read),
FULLSTAGE_MACOS_EXPECTED, PLUGIN_EXPECTED and PYTHON_EXPECTED ("true" / "false").
  python .github/scripts/ci_gate.py               check this run (in CI)
  python .github/scripts/ci_gate.py --self-test   offline checks of the rules
"""
import json
import os
import sys
import urllib.request

GATE = "ci gate"
PLUGIN = "plugin (AU + VST3, macos arm64)"
# The name GitHub gave the skipped macOS matrix job on main's push run 44887386353 (after #128).
TEMPLATE = "test (fullstage${{ ((matrix.shard && format(' {0}', matrix.shard)) || '') }}, macos arm64)"
# The names GitHub gave the Linux Python matrix jobs when `changes` skipped them (docs-only run 51681635767). Only these
# exact names pass as skipped placeholders; a new or renamed matrix job fails the gate until it is listed here.
PYTHON_TEMPLATES = (
    "test (${{ matrix.prototype }}${{ ((matrix.shard && format(' {0}', matrix.shard)) || '') }})",
    "aliasing (6as6, ${{ matrix.fs }} Hz)",
    "aliasing (6as6 C++ core, ${{ matrix.fs }} Hz)",
)
ALWAYS = ("changes", "ruff", "release publish test")  # run on every event, whatever changed
EXPECTED = [
    "changes",
    "test (valvelab)",
    "test (fullstage)",
    "test (fullstage 6as6 validation)",
    "test (fullstage 6as6 envelope)",
    "test (fullstage 6as6 rest)",
    "test (fit6as6)",
    "test (wdf)",
    "test (fullstage, macos arm64)",
    "test (fullstage 6as6 validation, macos arm64)",
    PLUGIN,
    "aliasing",
    "aliasing (6as6, 48000 Hz)",
    "aliasing (6as6, 44100 Hz)",
    "aliasing (6as6 C++ core, 48000 Hz)",
    "aliasing (6as6 C++ core, 44100 Hz)",
    "ruff",
    "release publish test",
]


def is_macos(name):
    return "macos" in name


def check(jobs, fullstage_macos_expected, plugin_expected, python_expected=True, expected=EXPECTED):
    """jobs: [{"name", "conclusion"}] of the run (the gate itself included or not). Returns a list of problems."""
    jobs = [j for j in jobs if j["name"] != GATE]
    names = [j["name"] for j in jobs]
    optional = set()
    if not fullstage_macos_expected:
        optional.update(n for n in expected if is_macos(n) and n != PLUGIN)
    if not plugin_expected:
        optional.add(PLUGIN)
    if not python_expected:
        optional.update(n for n in expected if n != PLUGIN and n not in ALWAYS)
    bad = [f"{n}: listed {names.count(n)} times" for n in sorted(set(names)) if names.count(n) > 1]
    for j in jobs:
        n, c = j["name"], j.get("conclusion")
        template = c == "skipped" and (n == TEMPLATE and not (fullstage_macos_expected and python_expected)
                                       or n in PYTHON_TEMPLATES and not python_expected)
        skip_ok = n in optional or template
        if not (c == "success" or (c == "skipped" and skip_ok)):
            bad.append(f"{n}: {c}")
        # An unlisted name passes only as a skipped matrix job that was never expanded: GitHub lists a skipped matrix
        # job once, under its unexpanded name ("test (fullstage${{ ... }}, macos arm64)"). Only TEMPLATE and
        # PYTHON_TEMPLATES qualify, and only where that matrix does not run. Any other unlisted job fails, skipped or
        # not.
        if n not in expected and not template:
            bad.append(f"{n}: not in the gate's expected jobs (add it to .github/scripts/ci_gate.py)")
    for n in expected:
        if n not in names and n not in optional:
            bad.append(f"{n}: missing from the run")
    return bad


def run_jobs():
    repo, run, attempt = (os.environ[k] for k in ("GITHUB_REPOSITORY", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"))
    jobs, page = [], 1
    while True:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/actions/runs/{run}/attempts/{attempt}/jobs?per_page=100&page={page}",
            headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.load(resp)
        jobs += [dict(name=j["name"], conclusion=j["conclusion"]) for j in data["jobs"]]
        if len(jobs) >= data["total_count"] or not data["jobs"]:
            return jobs
        page += 1


def self_test():
    ok = [dict(name=n, conclusion="success") for n in EXPECTED]
    lin = [j for j in ok if not is_macos(j["name"])]
    skipped = lin + [dict(name=n, conclusion="skipped") for n in EXPECTED if is_macos(n)]
    main = lin + [dict(name=TEMPLATE, conclusion="skipped")]
    docs = [dict(name=n, conclusion="success") for n in ALWAYS] + [
        dict(name=n, conclusion="skipped") for n in (TEMPLATE, *PYTHON_TEMPLATES, "aliasing", PLUGIN)]
    no_python = [j for j in docs if j["name"] != PLUGIN]
    cases = [
        ("everything passed", ok, True, True, True),
        ("draft: macOS skipped", skipped, False, False, True),
        ("draft: macOS jobs absent", lin, False, False, True),
        ("ready PR: macOS skipped", skipped, True, True, False),
        ("a leg cancelled before a runner", [dict(j, conclusion="cancelled") if j["name"] ==
                                             "aliasing (6as6, 44100 Hz)" else j for j in ok], True, True, False),
        ("a leg missing", [j for j in ok if j["name"] != "aliasing (6as6, 44100 Hz)"], True, True, False),
        ("ready PR: a macOS leg missing",
         [j for j in ok if j["name"] != "test (fullstage 6as6 validation, macos arm64)"], True, True, False),
        ("the 48 kHz leg twice for the 44.1 kHz one", [dict(j, name="aliasing (6as6, 48000 Hz)") if j["name"] ==
                                                       "aliasing (6as6, 44100 Hz)" else j for j in ok], True, True, False),
        ("a timeout", [dict(j, conclusion="timed_out") if j["name"] == "test (fullstage 6as6 rest)" else j
                       for j in ok], True, True, False),
        ("still running", [dict(j, conclusion=None) if j["name"] == "ruff" else j for j in ok], True, True, False),
        ("an unlisted job", ok + [dict(name="test (new)", conclusion="success")], True, True, False),
        ("main push: plugin passed, macOS fullstage skipped",
         main + [dict(name=PLUGIN, conclusion="success")], False, True, True),
        ("main push: plugin skipped", main + [dict(name=PLUGIN, conclusion="skipped")], False, True, False),
        ("main push: plugin failed", main + [dict(name=PLUGIN, conclusion="failure")], False, True, False),
        ("main push: plugin missing", main, False, True, False),
        ("draft: an unlisted macOS job skipped", lin + [dict(name="test (new, macos arm64)", conclusion="skipped")],
         False, False, False),
        ("ready PR: the unexpanded macOS matrix skipped",
         ok + [dict(name=TEMPLATE, conclusion="skipped")], True, True, False),
        ("the gate itself is ignored", ok + [dict(name=GATE, conclusion=None)], True, True, True),
        ("Python jobs skipped where they are expected", docs, True, True, False),
        ("`changes` failed, so everything was skipped",
         [dict(j, conclusion="failure") if j["name"] == "changes" else j for j in docs], True, True, False),
    ]
    cases = [(*c[:4], True, c[4]) for c in cases] + [          # (name, jobs, macOS, plugin, python expected, passes)
        ("docs only: both halves skipped", docs, True, False, False, True),
        ("docs only: ruff failed", [dict(j, conclusion="failure") if j["name"] == "ruff" else j for j in docs],
         True, False, False, False),
        ("docs only: release publish test skipped",
         [dict(j, conclusion="skipped") if j["name"] == "release publish test" else j for j in docs],
         True, False, False, False),
        ("docs only: `changes` failed", [dict(j, conclusion="failure") if j["name"] == "changes" else j for j in docs],
         True, False, False, False),
        ("plugin only: plugin passed", no_python + [dict(name=PLUGIN, conclusion="success")], True, True, False, True),
        ("plugin only: plugin skipped", docs, True, True, False, False),
        ("Python only: plugin skipped", [dict(j, conclusion="skipped") if j["name"] == PLUGIN else j for j in ok],
         True, False, True, True),
        ("docs only: an unlisted skipped matrix job",
         docs + [dict(name="test (new${{ matrix.x }})", conclusion="skipped")], True, False, False, False),
        ("docs only: the Python matrix placeholder failed",
         [dict(j, conclusion="failure") if j["name"] == PYTHON_TEMPLATES[0] else j for j in docs],
         True, False, False, False),
        ("docs only: a job ran and failed", docs + [dict(name="test (wdf)", conclusion="failure")],
         True, False, False, False),
    ]
    fails = []
    for name, jobs, mac, plugin, python, want in cases:
        problems = check(jobs, mac, plugin, python)
        if (not problems) != want:
            fails.append((name, problems))
    for name, probs in fails:
        print(f"self-test FAILED: {name}: {probs}")
    print(f"ci gate self-test: {len(cases) - len(fails)} / {len(cases)} cases as expected")
    return not fails


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(0 if self_test() else 1)
    if not self_test():
        sys.exit("ci gate: self-test failed")
    jobs = run_jobs()
    for j in sorted(jobs, key=lambda j: j["name"]):
        print(f"{j['name']}: {j['conclusion']}")
    problems = check(jobs, *(os.environ[k] == "true" for k in ("FULLSTAGE_MACOS_EXPECTED", "PLUGIN_EXPECTED",
                                                              "PYTHON_EXPECTED")))
    if problems:
        sys.exit("ci gate: not passed:\n  " + "\n  ".join(problems))
    print("ci gate: every expected job passed")

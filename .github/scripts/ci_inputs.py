"""A key for "this CI job has passed on exactly these files": a hash of every tracked file the job reads.

ci.yml stores the key in the Actions cache when a job passes, and a pull request run skips the job's slow step when the
key is already there: a draft marked ready runs again on the commit it was already green on, and most PRs leave a
guard's stage untouched. Pushes to main and manual runs always do the work, and main's keys are visible to every PR.

  python3 .github/scripts/ci_inputs.py <job>      print the key (standard library and git only)
  python3 .github/scripts/ci_inputs.py --check <job> -- <module>
                                                  fail if importing <module> loads a file under prototypes/ that the job
                                                  does not list (run from the job's directory, with its packages)
"""
import glob
import hashlib
import importlib
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
F, FIT = "prototypes/fullstage/", "prototypes/fit6as6/"
COMMON = [".github/workflows/ci.yml", ".github/actions", ".github/scripts/ci_inputs.py"]
DK = [F + "requirements.txt", F + "dk/*.py", F + "dk/*.h", F + "dk/aliasing_baseline*.json"]
DK6AS6 = DK + [F + "analysis.py", F + "dk6as6/*.py", F + "dk6as6/aliasing_baseline*.json", F + "spice/*.py",
               F + "spice6as6/*.py", FIT + "*.py", FIT + "results/fit_results.json"]
# git pathspecs per job; "*" does not cross "/". A directory means everything in it.
INPUTS = {
    "test-valvelab": ["prototypes/valvelab"],
    "test-fit6as6": ["prototypes/fit6as6"],
    "test-wdf": ["prototypes/wdf", F + "requirements.txt", F + "analysis.py", F + "dk/*.py", F + "spice"],
    "test-fullstage": ["prototypes/fullstage", "prototypes/fit6as6"],          # every shard
    "test-fullstage-macos": ["prototypes/fullstage", "prototypes/fit6as6"],
    "plugin-macos": ["plugin", F + "cpp/*.h", F + "dk/*.h"],
    "aliasing": DK,
    "aliasing-6as6": DK6AS6,
    "aliasing-6as6-cpp": DK6AS6 + [F + "cpp/*.py", F + "cpp/*.h", F + "cpp/*.cpp", F + "cpp/*.json"],
}


def job_inputs(job):
    """INPUTS[job], also for "<job>/<shard>" (a matrix leg has its own key over the same files)."""
    return COMMON + INPUTS[job.split("/")[0]]


def key(job, root=ROOT):
    spec = [f":(glob){p}" for p in job_inputs(job)]
    files = subprocess.run(["git", "ls-files", "-s", "--", *spec], cwd=root, capture_output=True, text=True, check=True)
    for p in spec:                       # a renamed file must not silently drop out of the key
        if subprocess.run(["git", "ls-files", "--error-unmatch", "--", p], cwd=root, capture_output=True).returncode:
            sys.exit(f"ci_inputs: {p} of {job} matches no tracked file")
    name = "".join(c if c.isalnum() else "-" for c in job)
    return f"ci-pass-v1-{name}-{hashlib.sha256(files.stdout.encode()).hexdigest()[:32]}"


def unlisted(job, module):
    """The files under prototypes/ that importing `module` loads and the job does not list."""
    sys.path.insert(0, os.getcwd())
    importlib.import_module(module)
    listed = {os.path.realpath(f) for p in job_inputs(job) for f in glob.glob(os.path.join(ROOT, p))}
    loaded = {os.path.realpath(m.__file__) for m in list(sys.modules.values()) if getattr(m, "__file__", None)}
    proto = os.path.realpath(os.path.join(ROOT, "prototypes")) + os.sep
    return sorted(os.path.relpath(f, ROOT) for f in loaded - listed if f.startswith(proto))


if __name__ == "__main__":
    if sys.argv[1] == "--check":
        bad = unlisted(sys.argv[2], sys.argv[4])
        sys.exit(f"ci_inputs: {sys.argv[4]} loads files {sys.argv[2]} does not list: {bad}" if bad else 0)
    print(key(sys.argv[1]))

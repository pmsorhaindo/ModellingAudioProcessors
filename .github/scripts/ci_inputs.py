"""A key for "this CI job has passed on exactly these inputs": a hash of every tracked file the job reads, the runner
image it ran on, and for a Python job the Python and pip versions and every package pip resolved (ci-pass-check).

ci.yml stores the key in the Actions cache when a job passes, and a pull request run skips the job's slow steps when the
key is already there: a draft marked ready runs again on the commit it was already green on, and most PRs leave a
guard's stage untouched. A PR run checks out the PR's merge with its base, so the key is over the merged tree: when a
newer main changes a file the job reads, the key changes. Pushes to main and manual runs always do the work, and main's
keys are visible to every PR.

The lists are checked on every run that does the work: the job's Python runs with ci_inputs_trace/ on PYTHONPATH, which
logs every file each process (and every worker) opens and every file a subprocess it starts is given (a compiler's
sources), and --verify fails the job, before its pass is stored, if one of those tracked files, or a file one of their
C / C++ sources includes with #include "...", is not listed.

  python3 .github/scripts/ci_inputs.py <job> [--env FILE]      print the key (standard library and git only); FILE
                                                               is hashed too (Python, pip, the resolved packages)
  python3 .github/scripts/ci_inputs.py --lock <report.json>    a `pip install --dry-run --report` as pip constraints,
                                                               each package with its file's hash
  python3 .github/scripts/ci_inputs.py --installed <report.json> <constraints>
                                                               fail unless the install's report locks to exactly the
                                                               constraints the key was made from (pip reads the hashes
                                                               as comments, so this is what holds the files to them)
  python3 .github/scripts/ci_inputs.py --verify <job> <log>    fail if the trace log names a file <job> does not list
  python3 .github/scripts/ci_inputs.py --self-test             offline checks of the key and the verification
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ci_changes import PACKAGED  # noqa: E402  (the files plugin/release/package.sh copies)

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
F, FIT = "prototypes/fullstage/", "prototypes/fit6as6/"
COMMON = [".github/workflows/ci.yml", ".github/actions", ".github/scripts/ci_inputs.py",
          ".github/scripts/ci_inputs_trace", ".github/scripts/ci_changes.py"]
# Optional: absent today, but pytest finds its configuration and rootdir in the parent directories of a job's tests
# (no prototype has its own), so adding one of these must change every key. A match is not required.
PYTEST_FILES = ("pytest.toml", ".pytest.toml", "pytest.ini", ".pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg",
                "setup.py", "conftest.py")  # pytest 9's config files, then its rootdir marker and a parent conftest
OPTIONAL = [d + n for d in ("", "prototypes/") for n in PYTEST_FILES]
# The runner: a new image can bring a new compiler or Python patch release, so a pass is not reused on another image.
RUNNER = ("RUNNER_OS", "RUNNER_ARCH", "ImageOS", "ImageVersion")
# dk/kernel.py (#208) keeps its compiled library in cpp/build.py's store (#199).
DK = [F + "requirements.txt", F + "dk/*.py", F + "dk/*.[ch]*", F + "dk/*.json",
      F + "cpp/__init__.py", F + "cpp/build.py"]
DK6AS6 = DK + [F + "analysis.py", F + "dk6as6/*.py", F + "dk6as6/*.[ch]*", F + "dk6as6/*.json",
               F + "spice/*.py", F + "spice6as6/*.py", FIT + "*.py", FIT + "results/fit_results.json"]
FULLSTAGE = ["prototypes/fullstage", "prototypes/fit6as6", "prototypes/wdf/wdf/results.json"]
# git pathspecs per job; "*" does not cross "/". A directory means everything in it.
INPUTS = {
    "test-valvelab": ["prototypes/valvelab"],
    "test-fit6as6": ["prototypes/fit6as6"],
    "test-wdf": ["prototypes/wdf", F + "analysis.py", F + "spice"] + DK,
    # every shard; dk/tests/test_burst_metric.py re-scores wdf/results.json (dk.validate.RESCORE_FILES)
    "test-fullstage": FULLSTAGE,
    "test-fullstage-macos": FULLSTAGE,
    "plugin-macos": ["plugin", F + "cpp/*.h", F + "dk/*.h", *sorted(PACKAGED)],
    "aliasing": DK,
    "aliasing-6as6": DK6AS6,
    "aliasing-6as6-cpp": DK6AS6 + [F + "cpp/*.py", F + "cpp/*.h", F + "cpp/*.cpp", F + "cpp/*.json"],
}
C_EXT = (".c", ".cc", ".cpp", ".h", ".hpp", ".m", ".mm")
INCLUDE = re.compile(r'^\s*#\s*include\s*"([^"]+)"', re.M)


def job_inputs(job, inputs=None):
    """The pathspecs of a job, also for "<job>/<shard>" (a matrix leg has its own key over the same files)."""
    return COMMON + (INPUTS if inputs is None else inputs)[job.split("/")[0]]


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout


def listed(job, root=ROOT, inputs=None):
    """The job's tracked files (`git ls-files -s`). A pattern that matches none is an error: a renamed file must not
    silently drop out of the key."""
    spec = [f":(glob){p}" for p in job_inputs(job, inputs)]
    for p in spec:
        if subprocess.run(["git", "ls-files", "--error-unmatch", "--", p], cwd=root, capture_output=True).returncode:
            sys.exit(f"ci_inputs: {p} of {job} matches no tracked file")
    return git(root, "ls-files", "-s", "--", *spec, *(f":(literal){p}" for p in OPTIONAL))


def key(job, root=ROOT, inputs=None, env=os.environ, extra=""):
    """extra: what else the pass depends on (ci-pass-check: the Python and pip versions and the resolved packages)."""
    runner = "".join(f"{v}={env.get(v, '')}\n" for v in RUNNER)
    digest = hashlib.sha256((runner + extra + "\0" + listed(job, root, inputs)).encode()).hexdigest()[:32]
    name = "".join(c if c.isalnum() else "-" for c in job)
    return f"ci-pass-v2-{name}-{digest}"


def lock(report):
    """`pip install --dry-run --ignore-installed --report` JSON -> constraints: one "name==version  # sha256=..." line
    per package, sorted. The hash pins the file pip chose, so a new wheel for the same version changes the key too."""
    lines = []
    for item in report["install"]:
        meta, info = item["metadata"], item.get("download_info", {})
        hashes = info.get("archive_info", {}).get("hashes") or {}
        digest = (f"sha256={hashes['sha256']}" if "sha256" in hashes else
                  info.get("archive_info", {}).get("hash") or info.get("url", ""))
        lines.append(f"{meta['name'].lower()}=={meta['version']}  # {digest}")
    return "".join(f"{line}\n" for line in sorted(lines))


def installed(report, constraints):
    """The lines that differ between what an install's report locks to and the constraints its key names (empty: the
    same packages, versions and files)."""
    got, want = set(lock(report).splitlines()), set(constraints.splitlines())
    return sorted(f"- {line}" for line in want - got) + sorted(f"+ {line}" for line in got - want)


def source(path):
    """An opened path as the tracked file it stands for: a .pyc in __pycache__ is its module's source."""
    d, base = os.path.split(path)
    if os.path.basename(d) == "__pycache__" and base.endswith(".pyc"):
        return os.path.join(os.path.dirname(d), base.split(".")[0] + ".py")
    return path


def includes(files, root, tracked):
    """files and, transitively, the tracked files their #include "..." lines name (relative to the including file).
    Conservative: an include inside #if counts too."""
    todo, seen = list(files), set(files)
    while todo:
        f = todo.pop()
        if not f.endswith(C_EXT):
            continue
        with open(os.path.join(root, f), errors="replace") as fh:
            names = INCLUDE.findall(fh.read())
        for n in names:
            p = os.path.normpath(os.path.join(os.path.dirname(f), n))
            if p in tracked and p not in seen:
                seen.add(p)
                todo.append(p)
    return seen


def unlisted(job, log, root=ROOT, inputs=None):
    """The tracked files the log says the job read (opened, or gave a subprocess), with what their C / C++ sources
    include, that the job does not list. An empty trace is an error: the hook did not run, so nothing was checked."""
    real = os.path.realpath(root)
    tracked = set(git(root, "ls-files").splitlines())
    have = {line.split("\t", 1)[1] for line in listed(job, root, inputs).splitlines()}
    read = set()
    with open(log) as fh:
        for line in fh.read().splitlines():
            p = os.path.relpath(os.path.realpath(source(line)), real)
            if p in tracked:
                read.add(p)
    if not read:
        sys.exit(f"ci_inputs: {log} names no tracked file; was {job} run with ci_inputs_trace on PYTHONPATH?")
    return sorted(includes(read, root, tracked) - have)


def self_test():
    fails = []
    with tempfile.TemporaryDirectory() as tmp:
        def write(rel, text="x\n"):
            os.makedirs(os.path.join(tmp, os.path.dirname(rel)), exist_ok=True)
            with open(os.path.join(tmp, rel), "w") as fh:
                fh.write(text)

        def commit():
            git(tmp, "add", "-A")

        for rel in [*COMMON[:3], ".github/scripts/ci_inputs_trace/sitecustomize.py", ".github/scripts/ci_changes.py",
                    "a/mod.py", "a/data.json", "a/README.md", "b/other.py", "b/util.h"]:
            write(rel)
        write("a/core.h", '#include "../b/util.h"\n#include <math.h>\n')
        write("a/kern.c", '#include "core.h"\n')
        git(tmp, "init", "-q")
        commit()
        inputs = {"job": ["a/*.py", "a/*.[ch]", "a/*.json"], "no-h": ["a/*.py", "a/*.c", "a/*.json"],
                  "full": ["a", "b"], "gone": ["a/*.py", "a/renamed.py"]}

        def k(job="job", env=None):
            return key(job, tmp, inputs, env or {})

        def check(name, ok):
            if not ok:
                fails.append(name)

        k0 = k()
        check("the key is stable", k() == k0)
        check("a shard has its own key", k("job/s1") not in (k0, k("job/s2")))
        check("the runner image is in the key", k(env={"ImageVersion": "2"}) != k0)
        check("another job has another key", k("no-h") != k0)
        write("a/README.md", "y\n")
        commit()
        check("an unlisted file leaves the key", k() == k0)
        write("a/data.json", "y\n")
        commit()
        k1 = k()
        check("a listed file changes the key", k1 != k0)
        write("a/new.py")
        commit()
        k2 = k()
        check("a new file under a listed pattern changes the key", k2 != k1)
        os.chmod(os.path.join(tmp, "a/mod.py"), 0o755)
        commit()
        check("a mode change changes the key", k() != k2)
        os.remove(os.path.join(tmp, "a/new.py"))
        commit()
        check("a deleted file changes the key", k() not in (k2, k1))
        try:
            k("gone")
            check("a pattern matching no file fails", False)
        except SystemExit:
            pass
        k3 = k()
        check("the environment text is in the key", key("job", tmp, inputs, {}, "numpy==1\n") not in
              (k3, key("job", tmp, inputs, {}, "numpy==2\n")))
        for cfg in ("pytest.ini", "pytest.toml", ".pytest.toml", "prototypes/pyproject.toml"):
            write(cfg, "[pytest]\n")
            commit()
            check(f"adding a parent pytest configuration ({cfg}) changes the key", k() != k3)
            os.remove(os.path.join(tmp, cfg))
            commit()
        check("an optional file that is absent is not an error", k() == k3)
        report = {"install": [
            {"metadata": {"name": "Pluggy", "version": "1.6.0"},
             "download_info": {"url": "u1", "archive_info": {"hashes": {"sha256": "aa"}}}},
            {"metadata": {"name": "execnet", "version": "2.1.1"},
             "download_info": {"url": "u2", "archive_info": {"hash": "sha256=bb"}}}]}
        check("a pip report becomes sorted, hashed constraints",
              lock(report) == "execnet==2.1.1  # sha256=bb\npluggy==1.6.0  # sha256=aa\n")
        check("an install of exactly the locked files passes", installed(report, lock(report)) == [])
        other = json.loads(json.dumps(report))
        other["install"][0]["download_info"]["archive_info"]["hashes"]["sha256"] = "cc"
        check("an install of another file of the same version fails",
              installed(other, lock(report)) == ["- pluggy==1.6.0  # sha256=aa", "+ pluggy==1.6.0  # sha256=cc"])
        check("an install missing a locked package fails",
              installed({"install": report["install"][1:]}, lock(report)) == ["- pluggy==1.6.0  # sha256=aa"])

        def verify(job, paths):
            log = os.path.join(tmp, "log")
            with open(log, "w") as fh:
                fh.write("".join(os.path.join(tmp, p) + "\n" for p in paths))
            try:
                return unlisted(job, log, tmp, inputs)
            except SystemExit:
                return None

        check("listed reads pass; untracked and outside files are ignored",
              verify("job", ["a/mod.py", "a/data.json", "a/out.json", "/etc/hosts"]) == [])
        check("the .pyc of a listed module passes", verify("job", ["a/__pycache__/mod.cpython-313.pyc"]) == [])
        check("a compiled source's includes must be listed, transitively",
              verify("job", ["a/mod.py", "a/kern.c"]) == ["b/util.h"])
        check("an unlisted header fails", verify("no-h", ["a/kern.c"]) == ["a/core.h", "b/util.h"])
        check("a C file beside a loaded module is not needed unless it is read", verify("no-h", ["a/mod.py"]) == [])
        check("an unlisted module fails", verify("job", ["a/mod.py", "b/__pycache__/other.cpython-313.pyc"]) ==
              ["b/other.py"])
        check("an unlisted data file fails", verify("job", ["a/data.json", "a/README.md"]) == ["a/README.md"])
        check("a directory lists everything in it", verify("full", ["a/mod.py", "b/other.py", "a/README.md"]) == [])
        check("an empty trace fails", verify("job", ["/etc/hosts"]) is None)

        # The hook itself, in a real interpreter: a read, a compiler-style argv, and a spawned worker process.
        log = os.path.join(tmp, "trace.log")
        prog = ("import multiprocessing as mp, subprocess, sys\n"
                "def child(p):\n    open(p).read()\n"
                "if __name__ == '__main__':\n"
                "    open('a/data.json').read()\n"
                "    subprocess.run([sys.executable, '-c', 'pass', 'a/kern.c', '-O2'], check=True)\n"
                "    q = mp.get_context('spawn').Process(target=child, args=('b/other.py',)); q.start(); q.join()\n"
                "    sys.exit(q.exitcode)\n")
        with open(os.path.join(tmp, "prog.py"), "w") as fh:
            fh.write(prog)
        env = dict(os.environ, CI_INPUTS_LOG=log, PYTHONPATH=os.path.join(ROOT, ".github/scripts/ci_inputs_trace"))
        run = subprocess.run([sys.executable, "prog.py"], cwd=tmp, env=env, capture_output=True, text=True)
        got = set(open(log).read().splitlines()) if os.path.exists(log) else set()
        real = os.path.realpath(tmp)
        got = {os.path.relpath(os.path.realpath(p), real) for p in got}
        check("the hook logs reads, subprocess arguments and spawned workers",
              run.returncode == 0 and {"a/data.json", "a/kern.c", "b/other.py"} <= got)
    for name in fails:
        print(f"self-test FAILED: {name}", file=sys.stderr)
    return not fails


if __name__ == "__main__":
    if sys.argv[1] == "--self-test":
        sys.exit(0 if self_test() else "ci_inputs: self-test failed")
    if sys.argv[1] == "--lock":
        with open(sys.argv[2]) as fh:
            sys.exit(print(lock(json.load(fh)), end=""))
    if sys.argv[1] == "--installed":
        with open(sys.argv[2]) as fh, open(sys.argv[3]) as gh:
            diff = installed(json.load(fh), gh.read())
        sys.exit("ci_inputs: the install differs from the packages in the key:\n  " + "\n  ".join(diff) if diff else 0)
    if sys.argv[1] == "--verify":
        bad = unlisted(sys.argv[2], sys.argv[3])
        sys.exit(f"ci_inputs: {sys.argv[2]} opened files it does not list (add them to INPUTS): {bad}" if bad else 0)
    extra = ""
    if sys.argv[2:3] == ["--env"]:
        with open(sys.argv[3]) as fh:
            extra = fh.read()
    print(key(sys.argv[1], extra=extra))

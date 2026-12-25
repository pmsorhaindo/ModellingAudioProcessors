"""Agent evals built from this repository's own review history. See evals/README.md.

  python evals/run.py list
  python evals/run.py selftest [--case ID ...]                     no model: every grader against known good / bad work
  python evals/run.py run --variant FILE --out FILE [options]      runs a coding agent locally (costs model usage)
  python evals/run.py report FILE [FILE ...]                       scores of one or more result files
  python evals/run.py regrade FILE --out FILE                      grade kept workspaces again after a grader change

Standard library only. The graders need the fullstage requirements (numpy, scipy, pytest) and a C / C++ compiler; give
that Python with --python (default: the one running this file).
"""
import argparse
import importlib.util
import io
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.dont_write_bytecode = True      # compiled graders would carry this checkout's path
HERE = Path(__file__).resolve().parent
REPO = HERE.parent
CASES = HERE / "cases"
SPLITS = ("dev", "heldout")
# Shell commands an agent under test has no use for. The workspace has no remote either.
DENY = ["WebSearch", "WebFetch", "Agent", "Bash(gh:*)", "Bash(git push:*)", "Bash(curl:*)", "Bash(sudo:*)"]


def load_cases(only=None, split=None):
    out = []
    for d in sorted(p for p in CASES.iterdir() if (p / "case.json").exists()):
        c = json.loads((d / "case.json").read_text())
        assert c["split"] in SPLITS, d
        c.update(id=d.name, dir=d, prompt=(d / "prompt.md").read_text())
        out.append(c)
    unknown = set(only or ()) - {c["id"] for c in out}
    if unknown:
        sys.exit(f"unknown case: {', '.join(sorted(unknown))}")
    return [c for c in out if (not only or c["id"] in only) and split in (None, c["split"])]


def git(*args, cwd=REPO, **kw):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, **kw).stdout


def extract(commit, dest):
    with tarfile.open(fileobj=io.BytesIO(git("archive", commit))) as t:
        t.extractall(dest, filter="data")


def workspace(case, dest, agents_md=None):
    """The repository at the case's base commit plus its fixture files, as a fresh one-commit git repository: no later
    history, no remote and no evals/ directory, so the fix cannot be looked up. agents_md replaces AGENTS.md."""
    dest.mkdir(parents=True)
    extract(case["base"], dest)
    shutil.rmtree(dest / "evals", ignore_errors=True)
    if (case["dir"] / "fixture").is_dir():
        shutil.copytree(case["dir"] / "fixture", dest, dirs_exist_ok=True)
    if agents_md is not None:
        (dest / "AGENTS.md").write_text(agents_md)
        (dest / "CLAUDE.md").write_text("@AGENTS.md\n")
    who = ["-c", "user.name=eval", "-c", "user.email=eval@example.invalid"]
    git("init", "-q", "-b", "work", cwd=dest)
    git("add", "-A", "-f", cwd=dest)
    git(*who, "commit", "-q", "-m", "Base", cwd=dest)


def apply_ref(case, ref, dest):
    """A known answer, refs/<name>.patch."""
    git("apply", str(case["dir"] / "refs" / f"{ref}.patch"), cwd=dest)


def grade(case, ws, python):
    """{check: [passed, detail]}, from a throwaway copy of the workspace, so grading twice gives the same answer. A
    grader that raises fails its case, visibly."""
    spec = importlib.util.spec_from_file_location(f"grade_{case['id'].replace('-', '_')}", case["dir"] / "grade.py")
    m = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(HERE))       # graders share evals/lib.py
    tmp = tempfile.TemporaryDirectory(prefix="evals-grade-")
    copy = Path(tmp.name).resolve() / "repo"
    try:
        shutil.copytree(ws, copy, symlinks=True)
        spec.loader.exec_module(m)
        res = m.grade(copy, python)
    except Exception as e:                                                       # noqa: BLE001 -- reported as a failure
        res = {"grader": (False, f"{type(e).__name__}: {e}"[:600])}
    finally:
        sys.path.remove(str(HERE))
        tmp.cleanup()
    assert res, case["id"]
    return {k: [bool(ok), str(d)[:600]] for k, (ok, d) in res.items()}


def passed(checks):
    return all(ok for ok, _ in checks.values())


def selftest(cases, python):
    """Every grader must reject the untouched workspace, accept the reference answer, and reject each known-bad answer
    on the check that bad answer is about."""
    bad = 0
    for c in cases:
        for ref in [None, *c["refs"]]:
            with tempfile.TemporaryDirectory(prefix="evals-") as t:
                ws = Path(t).resolve() / "repo"
                workspace(c, ws)
                if ref:
                    apply_ref(c, ref, ws)
                res = grade(c, ws, python)
            want = c["refs"][ref].get("fails", []) if ref else None
            failed = sorted(k for k, (ok, _) in res.items() if not ok)
            ok = bool(failed) if ref is None else failed == sorted(want)
            bad += not ok
            print(f"{'ok  ' if ok else 'FAIL'} {c['id']:<28} {ref or '(untouched)':<18} failed checks: {failed}",
                  flush=True)
            if not ok:
                print(f"     expected {want}\n     {json.dumps(res, indent=1)}")
    print(f"{'all graders behave' if not bad else f'{bad} grader expectations not met'}")
    return bad


def outside_paths(events, ws):
    """Paths in the agent's tool calls that point into this user's home directory, outside its workspace. A run that has
    any is reported, because it may have read this repository (graders included) instead of its own copy."""
    hits = set()
    for e in events:
        for b in (e.get("message") or {}).get("content") or [] if e.get("type") == "assistant" else []:
            if isinstance(b, dict) and b.get("type") == "tool_use":
                txt = json.dumps(b.get("input", {})).replace(str(ws), "")
                hits |= set(re.findall(rf"(?:{re.escape(str(Path.home()))}|~)/[\w./-]+", txt))
    return sorted(hits)


def run_agent(case, ws, python, model, effort, log):
    env = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN") and not k.startswith("CLAUDE")}
    env["PATH"] = f"{Path(python).parent}{os.pathsep}{env['PATH']}"       # `python` is the graders' environment
    cmd = ["claude", "-p", case["prompt"], "--model", model, "--output-format", "stream-json", "--verbose",
           "--setting-sources", "project", "--strict-mcp-config", "--no-session-persistence",
           "--allowedTools", "Bash", "Read", "Edit", "Write", "Glob", "Grep", "--disallowedTools", *DENY,
           "--settings", json.dumps({"sandbox": {"enabled": True, "autoAllowBashIfSandboxed": True}})]
    if effort:
        cmd += ["--effort", effort]
    t0 = time.monotonic()
    p = subprocess.Popen(cmd, cwd=ws, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, start_new_session=True)
    try:
        out, _ = p.communicate(timeout=case.get("timeout_s", 1200))
        timed_out = False
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        out, _ = p.communicate()
        timed_out = True
    log.write_text(out)
    events = []
    for line in out.splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            pass
    end = next((e for e in reversed(events) if e.get("type") == "result"), {})
    init = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), {})
    return dict(completed=end.get("subtype") == "success" and not end.get("is_error"), timed_out=timed_out,
                seconds=round(time.monotonic() - t0, 1), turns=end.get("num_turns"), cost_usd=end.get("total_cost_usd"),
                model=init.get("model"), agent_version=init.get("claude_code_version"),
                outside_paths=outside_paths(events, ws), final=str(end.get("result", out[-600:]))[-1500:])


def run(a, cases):
    agents_md = Path(a.variant).read_text()
    keep = Path(a.keep).resolve() if a.keep else Path(tempfile.mkdtemp(prefix="evals-run-")).resolve()
    out = Path(a.out)
    recs = json.loads(out.read_text())["runs"] if a.resume and out.exists() else []
    done = {(r["case"], r["trial"]) for r in recs if r["agent"]["completed"]}
    recs = [r for r in recs if (r["case"], r["trial"]) in done]
    todo = [(c, t) for t in range(1, a.trials + 1) for c in cases if (c["id"], t) not in done]
    head = dict(variant=Path(a.variant).name, model=a.model, effort=a.effort, trials=a.trials,
                harness_commit=git("rev-parse", "--short", "HEAD", text=True).strip())

    stop = []

    def one(job):
        c, t = job
        if stop:
            return None
        d = keep / f"{c['id']}-{t}"
        shutil.rmtree(d, ignore_errors=True)
        workspace(c, d / "repo", agents_md)
        ag = run_agent(c, d / "repo", a.python, a.model, a.effort, d / "agent.jsonl")
        if not ag["completed"] and re.search(r"\blimit\b", ag["final"], re.I):
            stop.append(ag["final"].strip()[-200:])      # out of model usage: every later run would fail the same way
            return None
        checks = grade(c, d / "repo", a.python)
        return dict(case=c["id"], family=c["family"], split=c["split"], trial=t, passed=passed(checks), checks=checks,
                    agent=ag)

    print(f"{len(todo)} runs, workspaces in {keep}", flush=True)
    with ThreadPoolExecutor(a.jobs) as ex:
        for r in filter(None, ex.map(one, todo)):
            recs.append(r)
            recs.sort(key=lambda r: (r["case"], r["trial"]))
            out.write_text(json.dumps(dict(head, runs=recs), indent=1) + "\n")
            ag, failed = r["agent"], [k for k, (ok, _) in r["checks"].items() if not ok]
            print(f"{'pass' if r['passed'] else 'FAIL'} {r['case']:<28} trial {r['trial']}  {ag['seconds']:>6} s  "
                  f"{failed or ''}{'' if ag['completed'] else '  AGENT DID NOT COMPLETE'}"
                  f"{'  OUTSIDE ' + str(ag['outside_paths']) if ag['outside_paths'] else ''}", flush=True)
    if stop:
        sys.exit(f"stopped, continue later with --resume: {stop[0]}")


def regrade(a, cases):
    data, by = json.loads(Path(a.file).read_text()), {c["id"]: c for c in cases}
    for r in data["runs"]:
        r["checks"] = grade(by[r["case"]], Path(a.keep).resolve() / f"{r['case']}-{r['trial']}" / "repo", a.python)
        r["passed"] = passed(r["checks"])
    Path(a.out).write_text(json.dumps(data, indent=1) + "\n")


def wilson(k, n, z=1.96):
    if not n:
        return 0.0, 1.0
    p, d = k / n, 1 + z * z / n
    m, h = (p + z * z / (2 * n)) / d, z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, m - h), min(1.0, m + h)


def report(files):
    """Score = runs with every check passed / runs. Runs the agent did not complete are left out and counted."""
    print("| results | model | split | runs passed | score | 95 % interval | not completed |\n"
          "|---|---|---|---:|---:|---|---:|")
    data = [(Path(f).stem, json.loads(Path(f).read_text())) for f in files]
    for name, d in data:
        for sp in (*SPLITS, "all"):
            rs = [r for r in d["runs"] if sp in ("all", r["split"])]
            ok = [r for r in rs if r["agent"]["completed"]]
            k, n = sum(r["passed"] for r in ok), len(ok)
            if rs:
                lo, hi = wilson(k, n)
                print(f"| {name} | {d['model']} | {sp} | {k} / {n} | {100 * k / max(n, 1):.0f} % | {100 * lo:.0f} to "
                      f"{100 * hi:.0f} % | {len(rs) - n} |")
    ids = sorted({(r["split"], r["case"]) for _, d in data for r in d["runs"]})
    print("\n| split | case | " + " | ".join(n for n, _ in data) + " |\n|---|---|" + "---:|" * len(data))
    for sp, cid in ids:
        cells = []
        for _, d in data:
            rs = [r for r in d["runs"] if r["case"] == cid and r["agent"]["completed"]]
            cells.append(f"{sum(r['passed'] for r in rs)} / {len(rs)}" if rs else "—")
        print(f"| {sp} | {cid} | " + " | ".join(cells) + " |")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("list", "selftest", "run", "regrade"):
        p = sub.add_parser(name)
        p.add_argument("--case", action="append", help="only this case (repeatable)")
        p.add_argument("--split", choices=SPLITS)
        p.add_argument("--python", default=sys.executable, help="Python with prototypes/fullstage/requirements.txt")
        if name == "run":
            p.add_argument("--variant", required=True, help="the AGENTS.md text to test")
            p.add_argument("--model", default="opus")
            p.add_argument("--effort")
            p.add_argument("--trials", type=int, default=1)
            p.add_argument("--jobs", type=int, default=2, help="agents at a time")
            p.add_argument("--resume", action="store_true", help="keep the completed runs already in --out")
        if name == "regrade":
            p.add_argument("file")
        if name in ("run", "regrade"):
            p.add_argument("--keep", required=name == "regrade", help="directory for the workspaces and transcripts")
            p.add_argument("--out", required=True)
    sub.add_parser("report").add_argument("files", nargs="+")
    a = ap.parse_args()
    # A job started with `&` or nohup inherits an ignored SIGINT and hands it on, and no Ctrl-C check could then pass.
    signal.signal(signal.SIGINT, signal.default_int_handler)
    if a.cmd == "report":
        return report(a.files)
    cases = load_cases(a.case, a.split)
    if a.cmd == "list":
        for c in cases:
            print(f"{c['split']:<8} {c['id']:<28} {c['family']:<22} {', '.join(c['source'])}")
        return 0
    if a.cmd == "selftest":
        return 1 if selftest(cases, a.python) else 0
    return run(a, cases) if a.cmd == "run" else regrade(a, cases)


if __name__ == "__main__":
    sys.exit(main())

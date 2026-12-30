"""Cancel the workflow runs a pull request left going when it was merged or closed (PR #195).

Run by .github/workflows/cancel-closed-pr.yml on `pull_request_target: closed`, which (unlike `pull_request`) also fires
when the PR has a merge conflict. It lists the PR's unfinished `pull_request` runs from the API and cancels those whose
latest attempt started before the PR was closed:
  1. only `pull_request` runs, of any workflow, and never this run itself;
  2. the run belongs to the PR: its `pull_requests` lists the PR's number, or (as for fork PRs, and runs GitHub no
     longer links to a closed PR) it lists none and its head repository and branch are the PR's; a run that lists
     only other PRs is left alone;
  3. its latest attempt started before the PR's `closed_at`, so a PR closed and quickly reopened keeps the runs the
     reopen started even if this job runs after them;
  4. no other open PR has the same head (repository and branch), for example one into another base branch. A run
     records only its head, and GitHub links a run to every open PR with that head, not to the PR that started it,
     so with a shared head neither rule 2 test tells the PRs' runs apart: nothing is cancelled (PR #195 review).

Env: GITHUB_REPOSITORY, GITHUB_TOKEN (actions: write), GITHUB_EVENT_PATH, GITHUB_RUN_ID.
  python .github/scripts/cancel_closed_pr.py                    cancel (in CI)
  python .github/scripts/cancel_closed_pr.py --self-test        offline checks of the rules
  python .github/scripts/cancel_closed_pr.py --dry-run --pr N   list what would be cancelled for PR N (read-only)
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

UNFINISHED = ("queued", "in_progress", "waiting", "pending", "requested")


def when(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def to_cancel(runs, pr, own_run_id=None, shared_head=()):
    """runs: workflow runs from the API; pr: the event's pull_request; shared_head: the numbers of the other open PRs
    with the PR's head. Returns the runs to cancel, oldest first."""
    if shared_head:
        return []
    head_repo = (pr["head"].get("repo") or {}).get("full_name")
    closed = when(pr["closed_at"])
    picked = {}
    for r in runs:
        if r["event"] != "pull_request" or r["status"] == "completed" or str(r["id"]) == str(own_run_id):
            continue
        linked = [p["number"] for p in r.get("pull_requests") or []]
        if linked:
            if pr["number"] not in linked:
                continue
        elif not (head_repo and (r.get("head_repository") or {}).get("full_name") == head_repo
                  and r["head_branch"] == pr["head"]["ref"]):
            continue
        if when(r.get("run_started_at") or r["created_at"]) >= closed:
            continue
        picked[r["id"]] = r
    return sorted(picked.values(), key=lambda r: r["created_at"])


def api(method, path, token):
    req = urllib.request.Request(f"https://api.github.com{path}", method=method, headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = resp.read()
    return json.loads(body) if body else None


def open_prs_with_head(repo, pr, token):
    """The numbers of the other open PRs whose head is the PR's (repository owner and branch)."""
    owner = ((pr["head"].get("repo") or {}).get("owner") or pr["head"].get("user") or {}).get("login")
    if not owner:
        return []
    q = urllib.parse.urlencode(dict(state="open", head=f"{owner}:{pr['head']['ref']}", per_page=100))
    return [p["number"] for p in api("GET", f"/repos/{repo}/pulls?{q}", token) if p["number"] != pr["number"]]


def unfinished_runs(repo, branch, token):
    runs = []
    for status in UNFINISHED:
        q = urllib.parse.urlencode(dict(event="pull_request", branch=branch, status=status, per_page=100))
        runs += api("GET", f"/repos/{repo}/actions/runs?{q}", token)["workflow_runs"]
    return runs


def self_test():
    pr = dict(number=7, closed_at="2026-12-24T23:25:39Z", head=dict(ref="feat", repo=dict(full_name="o/r")))
    fork_pr = dict(pr, head=dict(ref="feat", repo=dict(full_name="someone/r")))
    gone_fork_pr = dict(pr, head=dict(ref="feat", repo=None))

    def run(i, **kw):
        r = dict(id=i, event="pull_request", status="in_progress", pull_requests=[dict(number=7)], head_branch="feat",
                 head_repository=dict(full_name="o/r"), created_at="2026-12-24T23:20:00Z",
                 run_started_at="2026-12-24T23:20:00Z")
        r.update(kw)
        return r

    cases = [
        ("an in-progress run is cancelled", pr, [run(1)], [1]),
        ("queued and waiting runs are cancelled", pr, [run(1, status="queued"), run(2, status="waiting")], [1, 2]),
        ("a finished run is left", pr, [run(1, status="completed")], []),
        ("a run of another event is left", pr, [run(1, event="push"), run(2, event="pull_request_target")], []),
        ("this run itself is left", pr, [run(99)], []),
        ("a run the reopen started after the close is left", pr,
         [run(1), run(2, created_at="2026-12-24T23:25:41Z", run_started_at="2026-12-24T23:25:41Z")], [1]),
        ("a run started in the same second as the close is left", pr,
         [run(1, run_started_at="2026-12-24T23:25:39Z")], []),
        ("an old run re-run after the reopen is left", pr, [run(1, run_started_at="2026-12-24T23:26:00Z")], []),
        ("no run_started_at: created_at decides", pr, [run(1, run_started_at=None)], [1]),
        ("a run linked only to another PR on the same branch is left", pr,
         [run(1, pull_requests=[dict(number=8)])], []),
        ("a run linked to this PR and another is cancelled", pr,
         [run(1, pull_requests=[dict(number=8), dict(number=7)])], [1]),
        ("unlinked (closed PR): same repo and branch is cancelled", pr, [run(1, pull_requests=[])], [1]),
        ("unlinked: another branch is left", pr, [run(1, pull_requests=[], head_branch="other")], []),
        ("unlinked: same branch name in a fork is left", pr,
         [run(1, pull_requests=[], head_repository=dict(full_name="someone/r"))], []),
        ("fork PR: its run is cancelled", fork_pr,
         [run(1, pull_requests=[], head_repository=dict(full_name="someone/r"))], [1]),
        ("fork PR: the base repo's branch of the same name is left", fork_pr, [run(1, pull_requests=[])], []),
        ("deleted fork: unlinked runs are left", gone_fork_pr,
         [run(1, pull_requests=[], head_repository=None)], []),
        ("a run listed under two statuses is cancelled once", pr, [run(1), run(1)], [1]),
    ]
    # Another open PR (8) has the same head, e.g. the same branch into another base: no run can be told apart.
    shared = [
        ("shared head: unlinked runs of both PRs are left", pr,
         [run(1, pull_requests=[]), run(2, pull_requests=[], created_at="2026-12-24T23:21:00Z")], []),
        ("shared head: a run linked to both PRs is left", pr,
         [run(1, pull_requests=[dict(number=7), dict(number=8)])], []),
        ("shared head: a run linked to this PR only is left", pr, [run(1)], []),
    ]
    cases = [c + ((),) for c in cases] + [c + ((8,),) for c in shared]
    fails = []
    for name, p, runs, want, others in cases:
        got = [r["id"] for r in to_cancel(runs, p, own_run_id=99, shared_head=others)]
        if got != want:
            fails.append((name, got, want))
    for name, got, want in fails:
        print(f"self-test FAILED: {name}: got {got}, want {want}")
    print(f"cancel closed PR self-test: {len(cases) - len(fails)} / {len(cases)} cases as expected")
    return not fails


def main(argv):
    if "--self-test" in argv:
        return 0 if self_test() else 1
    if not self_test():
        sys.exit("cancel closed PR: self-test failed")
    repo, token = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"]
    dry = "--dry-run" in argv
    if "--pr" in argv:
        pr = api("GET", f"/repos/{repo}/pulls/{int(argv[argv.index('--pr') + 1])}", token)
    else:
        with open(os.environ["GITHUB_EVENT_PATH"]) as f:
            pr = json.load(f)["pull_request"]
    if not pr.get("closed_at"):
        sys.exit(f"cancel closed PR: #{pr['number']} is not closed")
    shared = open_prs_with_head(repo, pr, token)
    if shared:
        print(f"#{pr['number']}: open PR(s) {', '.join(f'#{n}' for n in shared)} have the same head; their runs cannot"
              " be told apart from this PR's, so nothing is cancelled")
        return 0
    runs = to_cancel(unfinished_runs(repo, pr["head"]["ref"], token), pr, os.environ.get("GITHUB_RUN_ID"))
    print(f"#{pr['number']} closed at {pr['closed_at']}: {len(runs)} unfinished run(s) started before it")
    for r in runs:
        print(f"  {'would cancel' if dry else 'cancel'} {r['id']} ({r['name']}, {r['status']}, "
              f"started {r.get('run_started_at') or r['created_at']})")
        if dry:
            continue
        try:
            api("POST", f"/repos/{repo}/actions/runs/{r['id']}/cancel", token)
        except urllib.error.HTTPError as e:
            if e.code != 409:  # 409: the run finished in the meantime
                raise
            print(f"    already finished ({e.code})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

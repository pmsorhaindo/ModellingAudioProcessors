# Agent guidelines
Instructions for coding agents (Claude Code, Codex, Antigravity, Cursor agents) working in this repository.

## Review process
Every pull request is reviewed by a different model from the one that implemented it.

| implementer | reviewer |
|---|---|
| Claude | Codex |
| Codex | Claude |
| Antigravity | Claude |
| Cursor cloud agent | Codex |

1. **Draft first.** Open the PR as a draft while iterating, and mark it ready for review when the work is done. The
   macOS CI jobs run only on ready PRs (and manual dispatch), not on drafts or pushes to main, so drafts don't spend
   macOS minutes (#99).
2. **Review.** The reviewer posts its findings on the PR with `gh pr review --comment` and inline comments
   (`gh api repos/{owner}/{repo}/pulls/{n}/comments`). Start every review body and comment with
   `Review by <model name>` (for example `Review by Claude Opus 5.5`). Look for, in order:
   - correctness and bugs;
   - realtime safety: no allocation, locks, blocking calls or syscalls on the audio thread;
   - numerical and DSP validity, checked against the references (ngspice, the ground-truth renders, the Python
     model), and pass limits that were not loosened to fit a result;
   - tests: does each change have one, and does it test behaviour rather than implementation;
   - maintainability.

   Say which comments block the merge and which are suggestions.
3. **Address.** The implementer resumes its previous session for the PR, so it keeps its context, and answers every
   comment on the PR: what it changed (with the commit), or why it did not. Rerun the affected tests and push.
4. **Push back when it is right to.** Pushback is allowed and encouraged when it leads to code that is more
   maintainable, correct and bug-free. Reply with the reasoning and evidence instead of complying blindly. Reviewers
   should likewise accept good pushback, and say so on the PR. The reviewer does one short re-review pass to confirm
   each comment is resolved or the pushback is accepted.
5. **Refactor when it helps.** Refactoring is encouraged when it makes the code more extensible and future work
   easier. Keep it within the PR's scope as a clearly separate commit, or open a follow-up issue if it is larger.
6. **Never merge without Michael's approval.**

## Before you hand work over
Reviews here keep finding these mistakes. Check your work against them before you open or update a PR.

- **Missing evidence is not a pass.** NaN, `None`, a missing field and a skipped comparison have to fail a check or be
  reported as not measured. `if (err > worst) worst = err;` never sees a NaN; test `!(err <= limit)`.
- **Claims stay inside the data.** Before you write all, every, none or neither, count the rows for each configuration
  the sentence covers. Say which configurations were not measured, and give exceptions as counts.
- **A test has to fail without the change.** Put the old behaviour back and watch the new test fail. Checking a committed
  record does not test the code that writes it.
- **Some files are pinned by hash.** Before you edit a file, even a comment or docstring, look for a pin:
  `git grep -nE "sha256|byte for byte" -- '*test*'`. Leave a pinned file and its hash alone, and write the new text
  somewhere else.
- **Old results must not answer new questions.** A new option goes into every cache key and saved record it affects.
- **Stop what you start.** A child process is killed and waited for when another one fails, and on Ctrl-C.
- **PR text.** Write `Part of #N` unless the PR finishes everything the issue lists. GitHub also closes the issue on
  "do not close #N", because it only looks for `close #N`. No home-directory paths or user names.

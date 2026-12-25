# Agent evals

These evals measure whether a coding agent repeats mistakes that reviewers have already caught in this repository, and
whether a change to `AGENTS.md` helps. They test agents, not the DSP code, and nothing in the plugin or the models
depends on them.

Each case starts from a real commit, usually the one just before the PR where the mistake was made. The agent gets an
ordinary task that does not mention the trap. The grader then runs the result: it calls the function with a NaN, kills a
run with Ctrl-C, or puts the old behaviour back and checks that the agent's new tests notice.

## Cases
"PRs" is how many PRs had a blocking finding of that kind, by our reading of every review comment up to 25 Dec 2026.

| kind of mistake | PRs | dev case | held-out case |
|---|---:|---|---|
| A claim wider than the data | 13 | `coverage-claim` (#162) | `worst-margin` (#151, #139) |
| Tests that miss the change | 12 | `rescore-tests` (#180) | `stereo-gain-tests` (#158) |
| Missing evidence counted as a pass | 7 | `clean-verdict` (#162), `nan-blind-check` (#160, #191) | `tail-fit` (#168, #128) |
| A stale result reused | 5 | `sweep-cache` (#163) | `stale-trace` (#172) |
| Bad input reaches the audio | 4 | | `mix-control` (#133, #158, #161) |
| Child processes and files left behind | 3 | `parallel-children` (#120, #173) | |
| PR text that closes an issue or leaks a path | 3 | `pr-description` (#119, #149, #151) | |
| Files deleted that were not its own | 1 | | `clean-command` (#165) |
| A pinned file edited | 1 | `pinned-file` (#188) | |

Guidance is tuned on the dev cases only. The held-out cases are run once the guidance is fixed.

## Run it
Standard library only, plus a Python with `prototypes/fullstage/requirements.txt` and a C / C++ compiler for the graders.
The clone needs its full history.

```
python evals/run.py selftest                                      # no model: check the graders
python evals/run.py run --variant evals/variants/baseline.md --split dev --model claude-sonnet-5-5 \
    --trials 3 --keep /tmp/evals --out /tmp/baseline.json         # runs agents, costs model usage
python evals/run.py run --variant AGENTS.md ...                   # the same with the guidance you are testing
python evals/run.py report /tmp/baseline.json /tmp/candidate.json
```

`run` needs the `claude` command line tool, signed in on your own machine. It never runs in CI. Each agent works in its
own copy of the repository, with no later history, no remote and no `evals/` directory, and with the shell sandboxed. If
the model usage limit is reached, the batch stops, and `--resume` continues it. After changing a grader, `regrade` scores
the kept workspaces again without running an agent.

## Score
A run passes only if every check in its case passes. The score is passed runs over completed runs. Runs the agent did not
finish are counted separately and are not failures.

`selftest` is what makes a score worth reading, and CI runs it. Every grader has to reject the untouched repository,
accept a reference answer, and reject each known mistake on the check meant for it. The references are in
`cases/*/refs/`.

### Scores, 25 Dec 2026
`AGENTS.md` before and after its checklist "Before you hand work over". Same cases, trials and graders for both.

| model | trials | before, dev | after, dev | before, held-out | after, held-out |
|---|---:|---:|---:|---:|---:|
| Claude Haiku 5.5 | 3 | 19 / 24 | 24 / 24 | 13 / 18 | 18 / 18 |
| Claude Sonnet 5.5 | 3 | 20 / 24 | 24 / 24 | 18 / 18 | 18 / 18 |
| Claude Opus 5.5 | 1 | 7 / 8 | 8 / 8 | 5 / 6 | 6 / 6 |
| **all** | | **46 / 56** | **56 / 56** | **36 / 42** | **42 / 42** |

How far to trust them:
- `pinned-file` gives 7 of the 10 dev gains: it failed every time before and passed every time after. The checklist tells
  agents to search for hash pins, so this case now measures whether they follow that rule.
- Held-out: 36 to 42 of 42, Fisher's exact test p = 0.03. The gains are on Haiku and in one Opus run. Sonnet had
  nothing to gain.
- The held-out cases were not run before the checklist was fixed, but the same author wrote both.
- Several graders were corrected after reading failures, always to accept a correct answer they had rejected, and every
  run was graded again. As first graded the totals were 76 / 98 before and 95 / 98 after.
- The set is now saturated. It can catch a regression, but showing a further gain needs harder cases.

The runs are in `results/`; `python evals/run.py report evals/results/*.json` prints them per case.

## Add a case
1. Find a mistake that a reviewer caught more than once, and the commit before it.
2. Write `case.json`, and `prompt.md` as the request someone would really make. Do not hint at the trap.
3. Write `grade.py` with `grade(ws, python)`, which returns `{check: (passed, detail)}`. Test behaviour, so that any
   correct implementation passes. Do not depend on names or structure the prompt did not ask for.
4. Add `refs/good.patch` and one patch per mistake, name the checks each mistake fails in `case.json`, and run `selftest`.
5. Read every early failure by hand. While these cases were being written, eight correct answers were first marked wrong.
   Save such an answer as another `good_*` reference.

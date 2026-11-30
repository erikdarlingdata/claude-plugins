---
name: agent-evals
description: Build and run evals for an agent setup, from Erik Darling's AI for Database Teams courses. Use when someone wants tests for a hook, a tool or wrapper, a query harness, an instructions file, a plugin or a model change, asks "how do I know this still works", fixed a bug in an agent tool and needs a regression case, or is about to switch models. Writes a JSON case file and runs it with scripts/run_evals.py. Covers deterministic cases (hook, command) and model cases (several runs, regex graders).
---

# Agent evals

The word "eval" covers two different things. Keep them apart, because they cost different amounts and prove different things.

- **Deterministic cases** have no model in the test. You feed a tool a fixed input and check a fixed answer. Same result every time, in seconds, free. They prove the tool. This runner has two kinds: `hook` and `command`.
- **Model cases** ask a model a question and grade the answers. They are statistics, and each run costs usage. They tell you what the model does with your instructions and tools. This runner's third kind is `model`.

The runner is `scripts/run_evals.py` in this plugin's folder, two folders above this skill (`<this-skill-dir>/../../scripts/run_evals.py`). Python 3.8 or later, standard library only. `examples/sample-cases.json` next to it has one working case of each kind.

## What a good case is

1. **A real miss.** A case is something the tool got wrong, or that you know it could. A set that grows from misses covers where the tool is weak. One written in an afternoon covers where you were thinking that afternoon.
2. **A fixed expected answer, written before the run.** If you cannot write the answer down first, you are exploring, not testing. Work the answer out from the source (the arithmetic, the documentation, the rule), never from what the tool printed. A case whose expected answer was copied from the tool's output tests that the tool agrees with itself.
3. **Cheap.** A case you run after every edit catches the edit that broke it. A case you run twice a month does not.
4. **Both ways.** Allow and deny. A planted problem and a clean control. A guard that blocks everything passes every block test, and a reviewer that flags everything passes every planted-problem test. The clean cases are what keep the tool usable.
5. **It records what you chose not to fix.** Mark a case `"by_design"` with the reason when the tool's current behavior is a known limit you accepted. The case then says what the limit is, and tells you the day it moves.

Also test the setup the protection depends on, not only the code. A hook that fails open (if its interpreter is not on the path, every command runs) needs a check that the interpreter is there.

## One case per bug

When someone finds a bug in a tool, hook, wrapper or instruction:

1. Write the case first, with the answer the tool should have given.
2. Run it against the old code and watch it fail. If it passes on the old code it is not testing the bug.
3. Fix the code, run it again, and see it pass.
4. Put the case and the fix in the same pull request.

## When to rerun

- The **model** changes (a new version, or a bigger or smaller one). Aliases such as `sonnet` and `opus` move to new versions on their own, so keep the model name with the results.
- The **tool** changes (a new plugin version, a procedure you edited, a new release of something you call).
- The **instructions** change. One added line can move a result.
- The **server** changes. Database engines pick plans differently between builds.

Change one thing at a time. If two land together and a case changes, you cannot say which one did it. Run with `--save`, make the change, run again with `--compare` against the saved file, and read the list of what changed.

## Writing the case file

A JSON file with a `cases` list. Every case has an `id` (unique, no commas) and a `kind`. `note` (why the case exists) and `by_design` (a reason) are optional. A mistyped field name is refused, because it would silently grade nothing.

Paths in a case are relative to the case file's folder. `{python}` in a command is the Python that runs the script, so the file works where only `python3` exists.

**`hook`**: feeds a payload on stdin to a hook command, the way Claude Code does, and checks the decision.

```json
{"id": "deny-drop-table", "kind": "hook",
 "command": "{python} hooks/block_writes.py",
 "payload": "sqlcmd -S TESTBOX -Q \"DROP TABLE dbo.Orders;\"",
 "expect": "deny", "reason_contains": "table"}
```

`payload` is a string (sent as a `Bash` tool call, with the string as the command) or a full JSON object (sent as it is, for other tools). `expect` is `allow` or `deny`. Always set `reason_contains` on a deny, so a hook that blocks for the wrong reason, or a mistyped hook path, does not pass. The decision is read the way Claude Code reads it: exit code 2 is a deny with stderr as the reason, exit 0 with no output is allow (no objection), exit 0 with JSON uses `hookSpecificOutput.permissionDecision`. A hook that crashes, times out, exits with any code but 0 or 2, or prints output that is not JSON FAILS the case, whatever it expected, because a crashed hook lets the command run.

**`command`**: runs a shell command and checks the exit code and its stdout.

```json
{"id": "avg-elapsed-3-runs", "kind": "command",
 "command": "sqlcmd -S TESTBOX -E -i harness/avg_elapsed.sql -h -1 -W",
 "exit_code": 0,
 "must_match": ["(?m)^v2\\s+1\\.500\\s+pass$"],
 "must_not_match": "FAIL"}
```

This covers known-answer SQL: a harness query that stands in a table of rows you chose for the real source, and prints `pass` or `FAIL` for each case. The expected answers come from arithmetic you did by hand, such as 4500 microseconds over 3 runs is 1.5 milliseconds, and a source with no runs has no average (NULL, not 0).

**`model`**: asks `claude -p` with no tools and grades each answer.

```json
{"id": "review-finds-nolock", "kind": "model",
 "prompt": "Review this change: ...",
 "runs": 5, "min_hits": 4,
 "must_match": ["(?i)nolock|read ?uncommitted|dirty read"],
 "must_not_match": []}
```

A run is a hit when every `must_match` pattern matches and no `must_not_match` pattern does. The case passes when at least `min_hits` of `runs` are hits (default: all of them). Use `prompt_file` for a long prompt. Put the text of your instructions inside the prompt: the runner starts claude with `--safe-mode`, so your own CLAUDE.md, plugins and memory do not load, and the test measures only what is in the prompt.

`must_match` and `must_not_match` take one regular expression or a list. They are case-sensitive unless the case sets `"ignore_case": true` or the pattern starts with `(?i)`. Model answers have their whitespace collapsed first, so a phrase can wrap across lines.

## Running it

```
python <path>/run_evals.py cases.json                       # hook and command cases
python <path>/run_evals.py cases.json --only deny-drop-table,review-finds-nolock
python <path>/run_evals.py cases.json --models --model sonnet --save results/2026-11-30-sonnet.json
python <path>/run_evals.py cases.json --models --model sonnet --compare results/2026-11-30-sonnet.json
```

- Model cases run only with `--models`, and the runner first prints how many calls it will make. Tell the person that number before you run it. Each call costs usage, so do not run model cases on your own initiative, and do not run them after every small edit.
- Exit code 0 means every case that ran passed. 1 means one failed. 2 means the run could not start (a bad case file, an unknown id, no claude CLI).
- The hook and command cases run the commands written in the case file. Read a case file you did not write before you run it.

## Reading the output

- Read the failures first, then read the misses on model cases. The grader is code you or an agent wrote, and it is wrong too. A run graded a miss may have found the problem in words the pattern does not cover, and a run graded a hit may have matched a phrase about something else. Open the saved answer behind each miss and skim the matched phrase on each hit.
- When a pattern was wrong, fix the pattern, then rerun. Do not loosen a pattern just to turn a miss into a hit when the answer really did miss.
- A model case with 5 runs separates one in five from five in five. It cannot separate four in five from five in five. Say how many runs the result rests on.
- Model cost is the CLI's own estimate. Cost per run swings a lot from one day to the next, so measure it more than once before you quote it.
- A set where every answer comes back the same cannot tell you anything. If every run of a clean control misses, check that the prompt contains everything the model needs before you blame the model.

## Rules for you, the agent

- Never write an expected answer from the tool's own output. Ask for the source (the arithmetic, the documentation, the person's rule) and work it out from that. If you cannot, say the case is unverified.
- Every planted-problem case gets a clean control, and every deny gets an allow.
- Do not rewrite a failing case so that it passes. A failing case is either a bug in the tool, a wrong expected answer (say which), or a limit to record as `by_design` with the person's agreement.
- Report the numbers as they came out: hits out of runs, the model that answered, the cost, and which misses you read.

## What an eval cannot tell you

- Whether the cases you did not write would pass. A green run says none of your cases failed, not that nothing is wrong.
- Whether the expected answer is right. If the code and the reference agree on the same wrong value, a case copied from either passes.
- Whether the agent uses the tool well. Deterministic cases check what the tool returns, and none of them asks a model anything. Model cases cover that part, with runs and a grader whose false passes you have to read.
- Safety. A hundred passing hook cases mean the hook does what a hundred commands expect. A clever enough command can still get through, and a read-only login is the real lock.
- Which change did it, if you made two.

None of that is a reason not to have them. Read a pass as "nothing I know about broke."

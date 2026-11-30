---
name: agent-evals
description: Build and run evals for an agent setup, from Erik Darling's AI for Database Teams courses. Use when someone wants tests for a hook, a tool or wrapper, a query harness, an instructions file, a plugin or a model change, asks "how do I know this still works", fixed a bug in an agent tool and needs a regression case, or is about to switch models. Writes a JSON case file and runs it with scripts/run_evals.py. Covers deterministic cases (hook, command) and model cases (several runs, regex graders).
---

# Agent evals

The word "eval" covers two different things. Keep them apart, because they cost different amounts and prove different things.

- **Deterministic cases** have no model in the test. You feed a tool a fixed input and check a fixed answer. Same result every time, in seconds, free. They prove the tool. This runner has two kinds: `hook` and `command`.
- **Model cases** ask a model a question and grade the answers. They are statistics, and each run costs usage. They tell you what the model does with your instructions and tools. This runner's third kind is `model`.

The runner is `scripts/run_evals.py` in this plugin's folder, two folders above this skill (`<this-skill-dir>/../../scripts/run_evals.py`). Python 3.8 or later, standard library only. `<this-skill-dir>/../../examples/sample-cases.json` has working cases of each kind: three hook cases, one command case and two model cases.

## What a good case is

1. **A real miss.** A case is something the tool got wrong, or that you know it could. A set that grows from misses covers where the tool is weak. One written in an afternoon covers where you were thinking that afternoon.
2. **A fixed expected answer, written before the run.** If you cannot write the answer down first, you are exploring, not testing. Work the answer out from the source (the arithmetic, the documentation, the rule), never from what the tool printed. A case whose expected answer was copied from the tool's output tests that the tool agrees with itself.
3. **Cheap.** A case you run after every edit catches the edit that broke it. A case you run twice a month does not.
4. **Both ways.** Allow and deny. A planted problem and a clean control. A guard that blocks everything passes every block test, and a reviewer that flags everything passes every planted-problem test. The clean cases are what keep the tool usable.
5. **It records what you chose not to fix.** Mark a case `"by_design"` with the reason when the tool's current behavior is a known limit you accepted. The case then says what the limit is, and tells you the day it moves.
6. **Start with the plain case, the empty case and the likely miss.** Write a plain case (the ordinary input the tool exists for), the case where there is nothing (no rows, no matching command, a clean file), and the case your tool is most likely to get wrong.
7. **A planted problem the line was not written for.** A test for a rule you just added, using the example you had in mind when you wrote it, is the easy one. A fairer test plants a problem the instruction was not written for, and checks that it still catches it.
8. **The cases live in source control, next to the instructions file.** They change in the same pull request as the instructions, and the history shows which edit moved a result.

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

`payload` is a string (sent as a `Bash` tool call, with the string as the command) or a full JSON object (sent as it is, for other tools). `expect` is `allow` or `deny`. A deny case must have a `reason_contains`: the runner refuses the file without one, so a hook that blocks for the wrong reason, or a mistyped hook path, does not pass. The decision is read the way Claude Code reads it: exit code 2 is a deny with stderr as the reason (or the reason in the hook's JSON, if it printed a blocking decision), exit 0 with no output is allow (no objection), exit 0 with JSON uses `hookSpecificOutput.permissionDecision`, and that object needs `"hookEventName": "PreToolUse"`. The only top-level `decision` values are `approve` and `block`. JSON in any other shape is an error, because Claude Code rejects it and runs the command. A hook that crashes, times out, exits with any code but 0 or 2, prints output that is not a decision, or exits 2 because Python could not open the script FAILS the case, whatever it expected, because a crashed hook lets the command run.

**`command`**: runs a shell command and checks the exit code and its stdout.

```json
{"id": "avg-elapsed-3-runs", "kind": "command",
 "command": "sqlcmd -S TESTBOX -E -b -i harness/avg_elapsed.sql -h -1 -W",
 "exit_code": 0,
 "must_match": ["(?m)^v1\\s+1\\.500\\s+pass$", "(?m)^v2\\s+NULL\\s+pass$"],
 "must_not_match": "FAIL"}
```

This covers known-answer SQL: a harness query that stands in a table of rows you chose for the real source, and prints `pass` or `FAIL` for each case. The expected answers come from arithmetic you did by hand, such as 4500 microseconds over 3 runs is 1.5 milliseconds, and a source with no runs has no average (NULL, not 0).

Two things keep a broken harness from passing. Add a `must_match` for every `pass` row the harness should print, because a harness whose join returns no rows prints no `FAIL` row either, and `must_not_match` alone passes it. And run `sqlcmd` with `-b`, so a T-SQL error ends it with a nonzero exit code that the case's `exit_code` sees. A `must_match` pattern that matches the empty string is refused.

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
python <path>/run_evals.py cases.json --count                # how many model calls --models would make. Calls nothing
python <path>/run_evals.py cases.json --models --model sonnet --save results/2026-11-30-sonnet.json
python <path>/run_evals.py cases.json --models --model sonnet --compare results/2026-11-30-sonnet.json
```

- Model cases run only with `--models`. Before you run them, run the same command with `--count` (and the same `--only`, if you use one) in place of `--models`. It prints how many `claude -p` calls `--models` would make, and calls nothing. Tell the person that number and wait for a yes. Each call costs usage, so do not run model cases on your own initiative, and do not run them after every small edit.
- A `--compare` list can show `EDITED` beside a case. The case itself changed since the saved run (its note does not count), so a result that moved or stayed put does not say whether the tool changed. Say which cases were edited and what the edit was.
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
- Whether the hook runs at all. A hook case runs the command written in the case file. It does not test the matcher, the settings file, or whether the plugin that carries the hook is enabled. If the command cannot start where Claude Code runs it (the shell that parses it, the interpreter on the path), the guard never runs and every hook case still passes. Check the thing the protection depends on, not only the script.
- Which change did it, if you made two.

None of that is a reason not to have them. Read a pass as "nothing I know about broke."

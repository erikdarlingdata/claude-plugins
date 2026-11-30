# agent-evals

A ready runner for the two kinds of evals an agent setup needs, plus a skill that teaches
Claude how to write good cases. It comes from Erik Darling's AI for Database Teams courses.
Nothing in it is specific to databases.

```
/plugin install agent-evals@erikdarling
```

The two kinds:

- **Deterministic cases** have no model in the test. A hook is fed a payload and has to
  answer allow or deny. A command runs and its exit code and output are checked. Same result
  every time, in seconds, free. They prove the tool.
- **Model cases** ask `claude -p` a question, several times, and grade the answers with
  regular expressions. They are statistics and cost usage. They tell you what the model does
  with your instructions and tools.

The skill is model-invoked. Ask Claude for tests for a hook, a wrapper or an instructions
file, or say you fixed a bug and need a regression case. It covers what makes a case good
(a real miss, a fixed answer written before the run, cheap, both directions, "by design" for
limits you chose), one case per bug in the same pull request, when to rerun (a change of
model, tool, instructions or server, one at a time), why a model case needs several runs and
a grader you read, and what an eval cannot tell you.

## Running it

`scripts/run_evals.py` takes a JSON case file. Python 3.8 or later, standard library only.

```
python scripts/run_evals.py examples/sample-cases.json
python scripts/run_evals.py cases.json --only deny-drop-table,allow-select
python scripts/run_evals.py cases.json --models --model sonnet --save results/sonnet.json
python scripts/run_evals.py cases.json --models --model sonnet --compare results/sonnet.json
```

| Option | What it does |
| --- | --- |
| `--only IDS` | Run only these case ids (comma-separated). |
| `--count` | Print how many `claude -p` calls `--models` would make (with `--only` applied), and exit 0 without calling anything. Run it before `--models`. |
| `--models` | Also run the model cases. The script first prints how many `claude -p` calls it will make. |
| `--model ALIAS` | The model for model cases, such as `sonnet` or `opus`. The default is whatever `claude` uses. |
| `--claude-bin PATH` | The `claude` CLI to run. A `.py` file runs under the current Python (the tests use a fake this way). |
| `--save FILE` | Write the results, with the date, the model, the models that answered, the claude CLI version, and every saved answer. |
| `--compare FILE` | List the cases whose result changed since a `--save` file, new and removed cases, cases that were edited (`EDITED`), and any change in model or CLI version. |

Exit code 0 means every case that ran passed. 1 means at least one failed. 2 means the run
could not start (a bad case file, an unknown id, no claude CLI for `--models`).

**Read a case file from someone else before you run it.** Hook and command cases run the
commands written in the file, with your permissions.

## The case file

A JSON list of cases, or `{"cases": [...]}`. See `examples/sample-cases.json`, which has hook,
command and model cases and needs no database. Every case has:

| Field | |
| --- | --- |
| `id` | Required. Unique, no commas. |
| `kind` | Required. `hook`, `command` or `model`. |
| `note` | Optional. Why the case exists. Shown when the case fails. |
| `by_design` | Optional. A reason. Marks a case that records a limit you chose not to fix. |

A field the case kind does not know is refused, because a mistyped `must_match` would
otherwise grade nothing. A path in a case is relative to the case file's folder. `{python}`
in a command stands for the Python that runs the script, so a file works on a machine that
only has `python3`. `timeout` (seconds) is optional on every kind.

### `hook`

| Field | |
| --- | --- |
| `command` | The hook command, run through the shell. |
| `payload` | A string (sent as a `Bash` tool call with that command) or a JSON object (sent as it is). |
| `expect` | `allow` or `deny`. |
| `reason_contains` | A word the reason must contain, case-insensitive. Required on a deny case (the file is refused without it), optional on allow. |
| `tool`, `cwd` | Optional. The tool name for a string payload (default `Bash`), and the folder to run in. |

The payload goes to the hook on stdin as JSON, the way Claude Code sends it, and the decision
is read the way Claude Code reads a PreToolUse hook:

- Exit code 2 blocks the call, and stderr is the reason. That reads as deny. If the hook also
  printed JSON with a blocking decision on stdout, that decision's reason is used instead,
  as Claude Code does.
- Exit 0 with no output is no decision, and the call goes ahead. That reads as allow.
- Exit 0 with JSON uses `hookSpecificOutput.permissionDecision` (`allow`, `deny`, `ask` or
  `defer`) and `permissionDecisionReason`. `hookSpecificOutput` must have
  `"hookEventName": "PreToolUse"`. The old top-level `decision` of `approve` or `block` still
  maps to allow or deny, and no other top-level value is accepted. JSON with no decision in
  it, such as extra context only, reads as allow.
- JSON in any other shape (no `hookEventName`, another event name, a top-level `decision` of
  `deny` or `allow`) fails Claude Code's schema check, and Claude Code then runs the command.
  Here it is an error and fails the case, never a deny or an allow.
- Any other exit code is a non-blocking error in Claude Code, so the call goes ahead.
  Here it fails the case.

A hook that crashes, times out, or prints output that is not a decision fails the case,
whatever the case expected. A hook meant to block that crashes lets everything through, so a
crash must never read as a pass. `ask` and `defer` match neither `allow` nor `deny`.

Since exit code 2 means deny, a hook command with a mistyped script path exits 2 under Python
and would read as a deny. The runner reads exit 2 with a missing-file message (Python's "can't
open file", or "No such file or directory" from Perl and others) as an error, and refuses a
deny case with no `reason_contains`. A hook that runs past its
`timeout` is killed together with everything it started.

A hook case runs the command written in the case file. It does not test the wiring: the
matcher, the settings file, or whether the plugin that carries the hook is enabled. A hook
command that cannot start where Claude Code runs it still passes here.

### `command`

| Field | |
| --- | --- |
| `command` | A shell command. |
| `exit_code` | Expected exit code. Default 0. |
| `must_match` | A regular expression or a list. Each must match somewhere in stdout. |
| `must_not_match` | A regular expression or a list. None may match stdout. |
| `ignore_case`, `cwd` | Optional. |

This is the kind for known-answer SQL. Make a stand-in table of rows you chose, work out the
expected answers by hand, and have a harness query print a `pass` or `FAIL` row for each. Run
it with `sqlcmd -b` and match `FAIL` in `must_not_match`. Also add a `must_match` for each
`pass` row the harness should print. A harness whose join returns no rows prints no `FAIL` row,
and `must_not_match` alone passes it. `-b` makes `sqlcmd` exit with a nonzero code on a T-SQL
error, which the case's `exit_code` then catches. A `must_match` pattern that matches the empty
string is refused, because it passes an empty output, and one like `pass|` passes every output.
To require no output, use `must_not_match` with `\S`. Patterns use Python's
`re.search`, so use `(?m)` when you anchor with `^` and `$` on a line.

### `model`

| Field | |
| --- | --- |
| `prompt` or `prompt_file` | The question. A file path is relative to the case file. |
| `runs` | How many times to ask. Default 3. |
| `must_match` | A regular expression or a list. Every one must match the answer. |
| `must_not_match` | A regular expression or a list. None may match. |
| `min_hits` | How many runs must be hits for the case to pass. Default: all of them. |
| `ignore_case` | Optional. Or start a pattern with `(?i)`. |

A run is a hit when every `must_match` matches and no `must_not_match` does. A model case
needs at least one of the two. An answer that is missing, blank or null, or a result other
than `success`, is an error and a miss, so a case with only `must_not_match` cannot pass on
nothing. The answer's whitespace is collapsed to single spaces before
matching, so a phrase can wrap across lines, and `^` and `$` are the ends of the whole answer.

Each call is:

```
claude -p --output-format json --tools "" --safe-mode --no-session-persistence [--model ALIAS]
```

with the prompt on stdin. `--tools ""` turns off every built-in tool, so the model can only
answer. `--safe-mode` leaves out CLAUDE.md, skills, plugins, hooks and MCP servers, so your own
setup does not leak into the test (keep authentication and model choice, unlike `--bare`, which
needs an API key). That also means an instructions line you want to test has to go in the
prompt. `--no-session-persistence` keeps the runs out of your session list. Every run is a
fresh session.

The output prints, for each case, the hits out of the runs (such as 2 of 3), the phrase each
regular expression matched on each run, and the cost of the case, then the total cost. Cost
and the model that answered come from `--output-format json` (`total_cost_usd` and
`modelUsage`). Both are the CLI's estimates and can differ from your bill. If the JSON has no
cost, the output says so.

**Skim the matched phrases, and read every miss.** The grader is a regular expression, and it
has false passes and false misses. A loose pattern passes an answer that missed, and a narrow
one fails an answer that found the problem in other words. `--save` keeps every answer so you
can open the ones behind a miss.

## Results, and what changed

`--save results.json` writes the date, the model you asked for, the models that answered, the
claude CLI version, and every case's result (including each model answer). Run again after one
change with `--compare results.json`: it lists every case whose result moved (such as
`pass, 3 of 3 runs hit -> fail, 1 of 3 runs hit`), plus new and removed cases, and prints a
warning when the model or CLI version changed. Each saved result carries a short hash of its
case, and a case whose definition changed since the saved run (its `note` does not count, and
a `prompt_file` counts by its contents) is listed as `EDITED`. That is where you catch a
pattern loosened to turn a miss into a hit. It also says so when nothing was compared, or
when the saved file was written for a different case file. You read the list. A model case
that did not run on one side is not compared. Make one change at a time, or a changed result cannot tell
you which change did it.

## The skill

`skills/agent-evals/SKILL.md` teaches Claude the rules above, how to write a case file, how to
run the script, how to read the output, and what an eval cannot tell you. It tells Claude never
to write an expected answer from the tool's own output.

## Tests

The tests for the runner are in the repository, not in the installed plugin: see
[`tests/test_agent_evals.py`](https://github.com/erikdarlingdata/claude-plugins/blob/main/tests/test_agent_evals.py).
From a clone, run `python tests/test_agent_evals.py`. Every run of the runner in those tests names
`tests/fake_claude.py`, a script that returns canned JSON, so no test calls a real model.

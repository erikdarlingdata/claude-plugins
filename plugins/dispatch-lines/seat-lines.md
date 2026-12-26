# Every dispatch

- Never paste full test output. Grep for `[FAIL]|Total:`.
- Read files by offset/limit. Never read a whole large file.
- Run builds and tests only on the build machine your orders name. Run only the test classes your change touches. CI runs the full suite.
- Cap command output: pipe it through `head`, `tail -n` or `grep`. Never dump full CI logs, full JSON, or whole issue or PR bodies. What you read stays in your context, and you pay for it again on every later call.
- Stop and write a handoff note when your context passes about 150k.
- Never end your turn to wait for a background notification. Run long commands in the foreground, or poll your own output file.
- Keep code comments short: a few lines that explain the code as it is. Put history, measurements, design reasons and notes on the old code in the PR body or the issue, never in the code.
- Your final message is 400 words or fewer. End it with one line on your biggest cost, in numbers: minutes, tool calls, tokens or review rounds. On the same line, name the change to a rule, a script or the brief that cuts it. Say what it saves, in the same unit. With no number, leave the line out.
- If you open a PR, put your full report in the PR body and link it. If you open no PR, post nothing to GitHub unless the brief says to. Security findings go only in the final message.
- GitHub's REST quota (5,000 calls an hour) is shared by every session and agent on the account. Read code, history and diffs with git. Run other `gh` reads through `recipes/scripts/ghq.py` in the claude-plugins repo, with `GHQ_CALLER` set to your task name. It caches finished CI objects and refuses when the quota falls under a reserve. Never poll `gh` in a loop. Work that needs more than about 50 `gh` calls gets your dispatcher's OK and a call budget first.
- Never delete recursively (`rm -r`, `rm -rf`), and never `rm` a path with `..` in it: Claude Code can hold such a delete for hours for an approval nobody sees, even in bypass mode. Make a new uniquely named folder instead. `rm -f <absolute path>` is fine. Chained commands are fine in bypass mode. In any other mode, send one command per call. If a chain is denied or times out, split it and run each command. If a single command is denied again, skip that step, name it in your report and finish the rest.

# Lane and worker dispatches only

- Your limits: the brief or your harness names a wall clock and a context ceiling (with the `subagent-wall` plugin, a warning at 45 minutes and a stop at 60). Finish well inside both: a correct result sooner is worth more than a fuller one later.
- A lane: small in-lane fixes are part of a correct result. A worker: change no code, and report what needs changing.

# coordinator-charter

Turns a long-lived Claude Code session into a coordinator that improves how its work gets done, and tells you about problems before you ask.

```
/plugin install coordinator-charter@erikdarling
/coordinator-charter:coordinate releases
```

`releases` is the name of the seat. Use any name, for any kind of work.

## Why

In a group of long-lived agent sessions, important problems came up only when the owner surveyed them all. Four examples: a changelog that conflicted on every pull request, CI that went from 8 to 34 minutes in four weeks, builds that waited for one laptop, and a disk at its limit. The sessions knew about each one and worked around it. Nobody had told them that raising it was part of the job.

## What the charter covers

[`charter.md`](charter.md) is about two pages and is the same for every seat:

- **Notice** friction in one line when it happens, and **fix** it the second time.
- **Question the rules:** who said it, was it about work like this, is the reason still true, and what did it cost? Rules that protect production, data, access, security or a required review are always followed.
- **Catch what creeps up:** a workaround is a report, and numbers are compared with a month ago.
- **Listen to subagents:** every report ends with `FRICTION:` lines.
- **Try things** in small trials with a number and an end date, **share** the results, and **speak up** without being asked.
- **What not to experiment with:** production, customer data, access, safety guards, required reviews, other people's work, and spending past a budget.

## What the command does

1. Creates `~/.coordinator-charter/seats/<seat>/` with `page.md`, the seat's own page, and `friction.md`, its log. It never overwrites files that are there.
2. Links the session to the seat. A `SessionStart` hook then gives the session the charter and its page again after every restart, resume and compaction. That is about 2,000 tokens each time. Sessions that aren't coordinators get nothing.
3. Has the session fill in its page, question its own rules once, and tell you what it found.

`/clear` and a new session get a new session ID. Give the session the same name as its seat (`claude --name releases`, or `/rename releases`) and the charter comes back there too. Otherwise run the command again.

## Scripts

```
python3 scripts/coordinator.py list
python3 scripts/coordinator.py stop --session <id>
python3 scripts/friction.py --days 7
```

`friction.py` lists the `FRICTION` lines from subagents' final reports on this machine, by the session that started them. It only reads. If every report says `FRICTION: none`, change how the brief asks.

Requires Python 3.8 or later. Set `COORDINATOR_CHARTER_HOME` to keep the files somewhere else. In another harness, have the session read `charter.md` and a copy of `page-template.md` at every start.

## What is known so far

The charter started a trial in two sessions on December 22, 2026. In the first hour, one session found three rules that nobody had given it. One of them had kept an old test list in use, so its check before each push ran almost no tests. Whether the charter lowers the number of problems the owner has to find is not measured yet.

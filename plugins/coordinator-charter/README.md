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
- **Check-ins** bring measurements, so you don't have to ask.
- **Try things** in small trials with a number and an end date, and **speak up** without being asked.
- **Check the work that went smoothly:** once a week, a fresh subagent picks five finished items at random and checks whether they work, are used, and were worth doing.
- **What not to experiment with:** production, customer data, access, safety guards, required reviews, other people's work, and spending past a budget.

## What the command does

1. Creates `~/.coordinator-charter/seats/<seat>/` with `page.md`, the seat's own page, and `friction.md`, its log. It never overwrites files that are there.
2. Links the session to the seat. `SessionStart` hooks then give the session the charter and its page again after every restart, resume and compaction. That is about 2,000 tokens each time. Sessions that aren't coordinators get nothing.
3. Has the session fill in its page, question its own rules once, and tell you what it found.

`/clear` and a new session get a new session ID. Give the session the same name as its seat (`claude --name releases`, or `/rename releases`) and the charter comes back there too. Otherwise run the command again.

## Check-ins

A charter read at the start fades during long work, so a `Stop` hook brings it up again with evidence. At most every 4 hours, when the session finishes a turn, the hook measures what happened since the last time. It speaks up only when something passed a limit:

- tool calls over 10 minutes that add up to 30 minutes, or the same error 5 times
- background jobs over 10 minutes that add up to 2 hours. Watchers and listeners don't count
- two `FRICTION` lines from subagents while the seat wrote nothing down, or a subagent that named none although its own run passed one of the limits above
- two times that you stopped or refused something
- a handoff that another seat left unanswered for 2 days
- an earlier fix whose number is due, or a trial past its end date

The same error, handoff or kind of wait can cause a check-in at most once a day.

Once a week it also asks for the seat's numbers next to those from about a month ago and from the first page, for the friction lines that are still open, and for the audit of finished work.

The session fixes what is worth fixing and writes one line in `improvements.md`, with a date to measure the result. "Nothing worth fixing, because ..." is a good answer when it's true.

Check-ins wait while the session's last message ends with a question to you, for up to 24 hours. Each one costs the session an extra turn plus the work it chooses to do, and the weekly audit costs one subagent. An idle session gets none. Set `COORDINATOR_CHECKIN_HOURS` to change the interval, or to `0` to turn check-ins off.

To see what your seats improved without asking them:

```
python3 scripts/coordinator.py report --days 7
```

## Scripts

```
python3 scripts/coordinator.py list
python3 scripts/coordinator.py stop --session <id>
python3 scripts/friction.py --days 7
```

`friction.py` lists the `FRICTION` lines from subagents' final reports on this machine, by the session that started them. It only reads. If every report says `FRICTION: none`, change how the brief asks.

Requires Python 3.8 or later, and on Windows Git Bash, because the hooks use `sh`. Set `COORDINATOR_CHARTER_HOME` to keep the files somewhere else. In another harness, have the session read `charter.md` and a copy of `page-template.md` at every start.

## What is known so far

The charter started a trial in two sessions on December 22, 2026. In the first hour, one session found three rules that nobody had given it. One of them had kept an old test list in use, so its check before each push ran almost no tests. Whether the charter lowers the number of problems the owner has to find is not measured yet.

Before version 1.2.0, models from five companies reviewed the design. Four of the five said that check-ins that always ask for a fix produce busywork, so now a check-in needs a reason. All five said that everything here starts from friction, so smooth work that is wrong stays invisible. The weekly audit is there for that, and it is untested. Two code reviews and a run on two real sessions led to 1.2.1. The most important find: both seats run builds in the background, so the first version saw none of their waiting.

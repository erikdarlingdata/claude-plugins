# bug-hunt

A skill and a script to hunt for bugs that nobody has reported, in code that you already have.

```
/plugin install bug-hunt@erikdarling
```

Then ask Claude for a bug hunt in a repository or in part of one. The skill tells Claude to give
you a cost estimate and wait for a yes before it starts any agent.

## How it works

1. The script copies the code at one commit, without its git history, and splits it into areas of
   about 4,500 lines.
2. One hunter agent reads each area and writes a report. Each bug has a place, a trigger, the
   evidence and a severity.
3. The script turns the reports into lists of claims, without the hunter's evidence or severity, and
   mixes in false claims that the coordinating session wrote. New agents try to refute every claim. If
   an agent accepts a false claim, its whole list is done again.
4. The coordinating session reads the code for every High and Critical.
5. Fix agents take related bugs in groups. Each bug needs a test that fails on the old code before it
   is fixed.

## What it cost us

We ran it on 20 areas of one of our own products. The hunters made 84 claims that went to checkers, and
80 were real: 7 High, 59 Medium and 14 Low. The checkers rejected every planted claim. Hunting and
checking cost about $1 for each bug of Medium or worse at list price. A fix agent cost about $2 for a
group of related bugs. The coordinating session's own work is not in these numbers.

We chose the model and the effort level with 24 test hunts. Your code will give other numbers, so the
skill hunts 4 areas first and measures.

## The script

`scripts/bug_hunt.py` needs Python 3.8 or later and git. It calls no model.

| Command | What it does |
| --- | --- |
| `areas` | Copies the code at a commit into a new folder and writes one file for each area. |
| `claims` | Makes one checker's list from the reports, with your false claims mixed in, and writes the answer key to a folder outside the hunt. |
| `grade` | Counts the verdicts by severity, and lists rejected and unsure claims. Exits with 1 if a checker accepted a false claim. |
| `costs` | Prints the list-price cost of each subagent of a session from its transcripts. The prices are in a table at the top of the script. |

Run `python scripts/bug_hunt.py <command> --help` for the options.

The rules for the agents are plain Markdown files in `skills/bug-hunt/references`: `hunter.md`,
`checker.md` and `fix-rules.md`. The `areas` command copies them into the hunt folder, so you can change
them for one hunt.

## Keep the reports private

A report describes unfixed bugs in your product. The script refuses a hunt folder or a code copy inside
the repository, so that a commit cannot pick them up. The skill never files a security hole in public.

## Related

- `review-agents` reviews one change. Its `finding-verifier` checks the findings of one review.
- `agent-evals` tests an agent setup against fixed cases.

---
name: bug-hunt
description: Hunt for bugs that nobody has reported in the code a repository already has, and fix the confirmed ones. Splits the code into areas, sends one hunter agent to each, has separate agents try to refute every claim with planted false claims mixed in, and proves serious bugs with a failing test before a fix. Use when someone asks for a bug hunt, a correctness sweep, a review of a whole repository or of a large part of it, or asks what bugs are in this code. Not for one pull request or one diff (use a code reviewer), and not for a security audit.
---

# Bug hunt

You coordinate. Hunters read, checkers refute, fix agents prove and fix. You never let one agent do two of these jobs for the same bug.

`<plugin>` is this plugin's folder, two folders above this skill (`<this-skill-dir>/../..`). The script is `<plugin>/scripts/bug_hunt.py`. It needs Python 3.8 or later and git, and it calls no model.

## Before you start

1. A hunt starts many agents and costs real usage. Tell the person how many areas there are, which model you will use, and your estimate, then wait for a yes. In our own hunt of 20 areas with 4,500 lines each, hunting and checking cost about $3.50 an area at list price. Your code and model can cost more.
2. Agree on two limits: how many agents can run at once, and a cost for each confirmed bug of Medium or worse at which you stop. We stop at $5.
3. Agree on where the notes live. The hunt folder, the code copy and the answer key are three folders outside the repository. Reports are private until the bugs are fixed: never commit them.

## Step 1: make the areas

```
python <plugin>/scripts/bug_hunt.py areas --repo <repo> --ref <branch> --hunt <hunt> --code <code copy> --ext .py,.sql --under src/ --facts <facts file>
```

It copies the code at that commit without its git history, so a hunter cannot look up what was fixed later. It writes one file for each area, and copies the rules for hunters, checkers and fix agents into the hunt folder. Read the list that it prints. It always leaves out tests and vendored code, and prints what it left out. Bring back product code from that list with `--keep`. Leave out generated code and code that is about to be deleted with `--skip`.

The facts file is optional. Use it for what the code does not say: the supported versions and platforms, what is documented as unsupported, how the product is used, and conventions that look like bugs and are not.

Order the areas by how much a wrong result there would hurt.

## Step 2: hunt

- One agent for each area, on a strong model. In our 24 test hunts, Opus at medium effort gave the best price for each bug. Higher effort found a few more bugs at a worse price.
- The whole prompt: "Correctness review of existing code. Read `<hunt>/hunter.md`, then do area file `<hunt>/areas/A01.md`. Write your report to `<hunt>/reports/A01.md`." Add no hints about what you expect.
- Hunt 4 areas first, then do steps 3 and 4 for them before you start the rest. The first 4 tell you what a bug costs in this code.

## Step 3: check every claim of Medium or worse

- Read the titles of all reports. If two hunters report one bug, keep the clearer one and delete the other block from its report. Delete a claim that an open issue already has.
- Write false claims into a file outside the hunt folder, with the tab-separated columns `id`, `place`, `title` and `what goes wrong`. Write each one yourself, in the hunters' style, from code that you read and know is right. Plant 1 for every 8 real claims. A good one is plausible and names a real line. For example: "A retry after a timeout charges the card twice", where the code sends the same idempotency key.
- Make lists of 10 to 15 claims that mix several areas:

```
python <plugin>/scripts/bug_hunt.py claims --hunt <hunt> --keys <key folder> --list A --areas A01,A02 --planted <file> --use P1,P2
```

- The list leaves out the hunter's severity, evidence and percentage, so the checker has to find the path itself. Lows go to `lows.md` and are not checked. In an earlier hunt, about a third of the cost went to checking Lows.
- One new agent for each list, on the same model as the hunters. The prompt: "Verification of bug claims. Read `<hunt>/checker.md`. The claims are in `<hunt>/claims/A.tsv` and the code is in `<code copy>`. Write your verdicts to `<hunt>/checks/A.tsv`." Never tell a checker that some claims are planted, and never name the key.
- Then grade:

```
python <plugin>/scripts/bug_hunt.py grade --hunt <hunt> --keys <key folder>
```

- If a checker calls a planted claim real, delete its verdict file and give the list to a new agent.
- Read the code yourself for every High and Critical. Checkers who only read can agree with a wrong claim. In one of our tests, 3 false claims passed two readers, and only running them showed it.

## Step 4: decide whether to go on

`python <plugin>/scripts/bug_hunt.py costs <subagents folder> --contains <hunt>` prints the list-price cost of each agent. The folder is `subagents`, below the folder with the session's id, in `~/.claude/projects/<project>/`. Divide the cost of hunting and checking by the confirmed bugs of Medium or worse. If that passes the agreed limit, stop hunting, fix what you have, and say why. Do this after every 4 areas.

## Step 5: fix

- Group related bugs that sit in the same files, 3 to 8 for each fix agent. Two agents never edit the same file at once.
- Fill in the places in square brackets in `<hunt>/fix-rules.md` first. The fix agent's prompt names that file, its bugs by report and number, its branch, and every decision that you already made.
- Every bug gets a test that fails on the old code before the fix. If a bug cannot be made to fail, it is not fixed: the claim goes back to you.
- Read each whole diff yourself before it merges. For a fix that keeps state, trace a restart. For a fix that silences something, trace one that starts and ends inside the quiet time.
- If the person tracks work in public issues, file one issue for each group with the trigger, the place and the fix. Never file a security hole in public. Tell the person about it in plain words, and fix it first.

## What to report

After the first 4 areas and at the end: confirmed bugs by severity, bugs fixed, claims rejected, planted claims caught out of planted, the cost for each bug, and what needs the person. Use plain words and no internal ids.

## What a hunt cannot tell you

- That an area is clean. A second hunt in the same area finds other bugs. "No bugs found" means that one reader found none.
- That a bug happens. Reading confirms that the code is wrong. The failing test proves it.
- How good the checkers are, from a few planted claims. Catching all of them is a floor, not a grade.

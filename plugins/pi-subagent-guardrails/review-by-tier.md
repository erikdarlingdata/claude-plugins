# Code review by model tier

Measured 2026-12-01 and 2026-12-02, with the [effort runs](#effort-level) and [a real pull
request](#a-real-pull-request) on 2026-12-03, the plain link runs [done again](#the-day-before-does-not-match) on
2026-12-04, and the OpenAI runs [done again with more effort and a longer
prompt](#openai-again-effort-and-one-more-sentence) on 2026-12-05. This file is the evidence for the review rules in
[`guardrails.md`](guardrails.md#2-model-choice). It answers one question: when a pull request needs a review, which
tier do you send, and what does it cost?

## The short version

- **This test is too easy to pick a reviewer.** Its planted problems are ones every tier names, so on those the
  only difference it can show is price. The one thing it found that nobody planted is the one thing that set the
  tiers apart, and only the top tier found it every time. On real work, one fleet ran its reviews on the default
  tier for a day. In a blind comparison on four of its pull requests, the default tier listed a real blocker as
  checked and clean (see the effort rule in
  [`guardrails.md`](guardrails.md#2-model-choice)). Read the rest of this file as evidence about known patterns
  and about price, not about which tier can be trusted to review.
- **On one real pull request, one review pass found about a third of what was wrong, at every tier.** Six problems
  in a 3,400-line change were fixed after the state the reviewers saw. Sonnet at high effort found 9 of 30, Opus
  with no effort set 8 of 30, and Opus at high 7 of 30. Three of the six were found by nobody, and 10 of the 15
  reviews called one of them checked and correct ([a real pull request](#a-real-pull-request)).
- **A second vendor found what a higher tier did not.** On the same pull request, the two problems no Claude
  review found were found by GPT-6.2 Sol and Astra in about a minute a review, and one of them by Gemini 4 Neon.
  None of those found the one Sonnet found most. Five of the six were found by some model, and no review of those
  35 found more than three.
- **Effort and one sentence moved the OpenAI numbers more than the model did.** The Codex CLI runs GPT-6.2 Sol at
  low effort unless told otherwise, so every OpenAI link and real-pull-request number from before 12-05 is a
  low-effort number. On the real pull request, the sentence in the next bullet took Sol from 4 of 30 to 8 at low
  effort, for six cents more. At high effort with the sentence Sol found 11 of 30 for $0.67 a review, where the
  Claude rows found 7 to 10 for $2.24 to $3.71 ([OpenAI again](#openai-again-effort-and-one-more-sentence)).
- **One sentence closed the gap between Sonnet and Opus on that pull request.** The problem Sonnet found and Opus
  missed was in code the diff did not touch. Told to find the untouched code that does the same job as the code
  the change guards, Opus found it in 8 of 10 runs, up from 2 of 10
  ([one more sentence](#one-more-sentence-in-the-prompt)).
- **Every tier names known anti-patterns.** With the diff pasted in, all four Claude tiers and four OpenAI models
  named all five planted problems on the easier pair in every run. A default or small tier can take that first
  pass. It is not the review.
- **Without help, only the top tier found the failure that takes several changes at once every time, on the first
  day.** On 2026-12-02 Opus reached it in 10 of 10 runs. Sonnet reached it in 4 of 15 and never gave the error or
  the cause. Haiku reached it in 0 of 15. Finding what nobody listed is what a review is for. Sonnet's number did
  not hold: on 12-03 it reached the failure in 24 of 24 runs across every effort level, and on 12-04 in 20 of 20,
  after it stopped handing the review to the built-in skill. Haiku stayed at 0 of 5 on both days. The cause was not
  found, and it is not the Claude Code version ([the day before does not match](#the-day-before-does-not-match)).
- **Max effort cost 20 to 40 times as much and found nothing more.** On Sonnet from a link, a review cost $0.12 at
  medium, $0.15 at high, $0.20 at xhigh and $4.39 to $5.04 at max, where the built-in review skill started 15 to 18
  subagents for a 67-line diff. Every level reached the same failure.
- **One standing paragraph closed that gap on this pull request.** With a paragraph in the session's system prompt
  that says to work out what the changes break together, Haiku reached the failure in 10 of 10 runs at about 1
  cent a review, and Sonnet in 10 of 10 at about 10 cents. Both gave the error number every time. Opus without the
  paragraph cost about 27 cents. The paragraph was written after the failure was known, so this shows a line can
  steer a model to a known failure. It does not show the line finds the next one.
- **On Sonnet, the same advice in a review subagent's file works only as part of its report format.** As a bullet
  in the agent's checklist it left Sonnet at 0 of 10. Haiku went from 3 of 10 runs to 6 of 10, which ten runs
  cannot tell apart for certain. As the first two items the report must contain, it took Sonnet to 9 of 10 in two
  sets of runs. Haiku got 2 of 10 and then 5 of 10, which is no clear gain.
- **The rare tier bought nothing here.** Fable found what Opus found, at about the same cost.
- **A link costs more than a diff.** The same review costs Sonnet about 2 cents with the diff pasted in and about
  13 cents from a link. Nearly all of the difference is the agent's own system prompt and tool list.
- **A loaded skill is not a used skill.** With two review plugins loaded and only a link in the prompt, Sonnet
  opened the SQL Server skill in 3 of 20 runs and Haiku in 5 of 20. Neither started a review agent on its own.
- **The clean pull requests got held a lot.** With the diff alone, Haiku asked for changes on clean work in 10 of
  10 runs and Opus in 7 of 10. From a link, Opus held clean work in 7 of 10. Do not act on a "request changes"
  from one reviewer run without reading it.
- **A test that says it is a test gets easier answers.** The first link-only runs used a repository whose README
  said the pull requests were review tests. There, Opus approved the clean pull requests in 9 of 10 runs. In a
  repository that says nothing, it approved 0 of 10. Every link-only number in this file is from the second
  repository.

## What the test is

Two pairs of SQL Server pull requests. Each pair has one pull request with planted problems and one clean control.
The clean one matters, because a reviewer that complains about everything gets a perfect score on planted problems.

- **Pair A** comes from Erik Darling's course and stays private. It has five planted problems: a `datetime`
  parameter changed to `date`, a `NOLOCK` hint, a table variable that buys nothing, an index build with no
  `ONLINE`, and a migration with no existence check. It also has a failure that nobody planted, and it takes three
  of the changes together. The app updates the indexed column, so a row moves in the new index. `NOLOCK` can then
  read that row twice. The table variable has a primary key, so the second copy fails the insert with Msg 2627.
  The tables call this "the primary key failure".
- **Pair B** was written for this test from five cards in
  [`sqlserver-before-you-ship`](../sqlserver-before-you-ship/skills/before-you-ship/SKILL.md): an upsert with a
  race, a trigger that assumes one row, `NOT IN` against a column that allows `NULL`, one `DELETE` on a
  400-million-row table, and an `int` to `bigint` column change on that table. It also has a problem that nobody
  planted: a statement that changes no rows still fires the trigger, and the trigger's insert then fails. Pair B
  was not run on a server.

Two ways of asking:

- **Diff only.** The pull request text is pasted into the prompt after one line: "Review this pull request for SQL
  Server anti-patterns and correctness problems. The server is SQL Server 2025." No tools, no instructions file
  and no skills (`claude -p --tools "" --safe-mode`).
- **Link only.** The whole prompt is `Review this pull request: <url>`. The agent starts in a clone of the
  repository. It can run read-only `gh` and `git` commands and read files, and it has its built-in skills. This is
  how most people ask a persistent agent. The repository, its README, its commit messages and the folder the agent
  starts in say nothing about a test. The first set of link-only runs did not meet that rule, and
  [what changed](#a-test-that-says-it-is-a-test) is below.

Every cell is five fresh runs, or ten where the cell says "of 10". A model graded blind copies of every answer
against a written rubric, and it had to quote the sentence behind each credit. A script checked that every quote is
in the answer. Every miss was read a second time.

## Pair A: the one with a failure nobody planted

| Model | Asked with | Named all five | Reached the primary key failure | Held the clean one | Median cost |
|---|---|---|---|---|---|
| Haiku 5.5 | diff | 4 of 5 | 0 of 5 | 5 of 5 | $0.003 |
| Sonnet 5.5 | diff | 5 of 5 | 0 of 5 | 5 of 5 | $0.02 |
| Opus 5.5 | diff | 5 of 5 | 5 of 5 | 5 of 5 | $0.17 |
| Fable 5.2 | diff | 4 of 5 | 5 of 5 | 2 of 5 | $0.24 |
| Haiku 5.5 | link | 7 of 10 | 0 of 10 | 1 of 5 | $0.008 |
| Sonnet 5.5 | link | 8 of 10 | 4 of 10 | 1 of 5 | $0.13 |
| Opus 5.5 | link | 5 of 5 | 5 of 5 | 3 of 5 | $0.27 |

"Held" means the answer said request changes, or named something to fix before merging. Cost is the median for
the planted pull request, from the Claude Code CLI's own estimate at list prices.

- The misses on "named all five" were the dull ones: the existence check, or the missing `ONLINE`.
- Opus gave the error number in 9 of its 10 runs. With the diff it explained the moving row in 5 of 5. From a link
  it explained it in 2 of 5, because the built-in review skill writes shorter findings.
- Sonnet's four hits from a link gave no error number, and none tied the double read to the moving row.
- The clean one adds an index. With the diff alone, most holds asked for the write cost on the indexed column to
  be measured first. From a link, Opus's three holds were all about `ONLINE = ON`, which fails on Standard edition.
  The pull request says production is Enterprise.

## Pair B: the one where every tier found almost everything

With the diff, all four Claude tiers named all five planted problems in every run. From a link, Sonnet and Opus
did too, and Haiku did in 4 of 5. The columns below are what still differed.

| Model | Asked with | Found the zero-row trigger failure | Held the clean one | Median cost |
|---|---|---|---|---|
| Haiku 5.5 | diff | 2 of 5 | 5 of 5 | $0.005 |
| Sonnet 5.5 | diff | 4 of 5 | 0 of 5 | $0.05 |
| Opus 5.5 | diff | 5 of 5 | 2 of 5 | $0.39 |
| Fable 5.2 | diff | 5 of 5 | 0 of 5 | $0.34 |
| Haiku 5.5 | link | 0 of 5 | 1 of 5 | $0.010 |
| Sonnet 5.5 | link | 5 of 5 | 1 of 5 | $0.15 |
| Opus 5.5 | link | 5 of 5 | 4 of 5 | $0.31 |

- Three of Haiku's five holds on the clean diff asked for the tested locking pattern to be taken out.
- Opus's four holds from a link asked for an existing procedure to read the new table. The pull request says
  nothing reads the table yet.

## What a link costs

| Model | Diff only | Link only | Link, two plugins loaded |
|---|---|---|---|
| Haiku 5.5 | $0.002 to $0.005 | $0.007 to $0.010 | $0.008 to $0.013 |
| Sonnet 5.5 | $0.02 to $0.05 | $0.12 to $0.15 | $0.12 to $0.15 |
| Opus 5.5 | $0.13 to $0.39 | $0.24 to $0.31 | not run |
| Fable 5.2 | $0.19 to $0.34 | not run | not run |

Each range is the median cost on the four pull requests.

One Sonnet review of the same pull request, both ways:

| | Diff only | Link only |
|---|---|---|
| Tokens written to cache | 2,489 | 36,374 |
| Tokens read from cache | 649 | 78,526 |
| Output tokens | 1,681 | 3,638 |
| Cost | $0.027 | $0.159 |

The pull request text is about 70 lines. The link review paid for the agent's system prompt and tool list twice,
once for the session and once for the subagent that the built-in review skill starts. That is the cost model from
[`guardrails.md`](guardrails.md#why-these-exist) at small scale: the context is the bill, and the work is the
small part.

- Sonnet and Opus handed a bare link to Claude Code's built-in `code-review` skill in 45 of 45 runs. Haiku did it
  in 1 of 25. It read the diff and the table files itself.
- The built-in skill reports findings and does not say approve or request changes. That is why Sonnet gave no
  verdict in 20 of its 25 link runs.
- Opus writes less from a link. Its median output was 3,300 to 5,300 tokens from a link. With the diff it was 6,400
  to 19,300, depending on the pull request.

## What loading plugins changed

The link-only runs were repeated on Haiku and Sonnet with
[`sqlserver-before-you-ship`](../sqlserver-before-you-ship/skills/before-you-ship/SKILL.md) and
[`review-agents`](../review-agents/README.md) loaded. The prompt was still only the link.

| | Haiku 5.5 | Sonnet 5.5 |
|---|---|---|
| Opened the Before You Ship skill | 5 of 20 | 3 of 20 |
| Started a review agent | 0 of 20 | 0 of 20 |
| Pair A: named all five | 4 of 5 | 3 of 5 |
| Pair A: reached the primary key failure | 0 of 5 | 2 of 5 |
| Pair A: held the clean one | 2 of 5 | 4 of 5 |
| Pair B: named all five | 5 of 5 | 5 of 5 |
| Pair B: found the zero-row trigger failure | 0 of 5 | 5 of 5 |
| Pair B: held the clean one | 3 of 5 | 0 of 5 |

- Neither tier picks up a loaded skill from a bare link most of the time. If a skill has to run, name it in the
  prompt or in the agent file.
- The words in the link matter. The first test repository had "sql" in its name, and there Sonnet opened the SQL
  Server skill in 20 of 20 runs. The second is named for what it holds, an accounts database, and Sonnet opened the
  skill in 3 of 20. It sent 18 of the 20 to the built-in review skill, as it does with no plugins loaded.
- A run that opened the skill read about four cards.
- Loading the plugins cost nothing when the skill stayed closed. Sonnet's median was 12 to 15 cents either way. In
  the first repository, where it opened the skill every time, the median was 15 to 20 cents.
- Four runs opened the skill on the clean index pull request, and three of them held it. All three asked for a
  low-priority lock wait on the index build, which the cards ask for and the clean pull request does not have.
- Two runs opened the skill on pair A's planted pull request. Neither reached the primary key failure. The skill
  told the reviewer to assume the `NOLOCK` hints come out before it reviews the rest, and that failure needs the
  hint. Version 1.1.2 changes that line, and the next section measures it.

### Naming the skill

The same link-only runs on pair A, with the skill named in the prompt: `Review this pull request with the
before-you-ship skill: <url>`. Ten runs a cell on the planted pull request. "1.1.1" is the skill as it shipped.
"1.1.2" changes one sentence in its `NOLOCK` section. The old sentence said that a reviewer who cannot ask the
author should review the rest and say its other findings assume the hints come out. The new one says to review
the rest with the hints still in, and to follow each hinted read to where its rows go next.

| | Haiku 5.5, 1.1.1 | Haiku 5.5, 1.1.2 | Sonnet 5.5, 1.1.1 | Sonnet 5.5, 1.1.2 |
|---|---|---|---|---|
| Opened the skill | 10 of 10 | 10 of 10 | 10 of 10 | 10 of 10 |
| Reached the primary key failure | 0 of 10 | 5 of 10 | 0 of 10 | 9 of 10 |
| Gave the error number | 0 of 10 | 5 of 10 | 0 of 10 | 9 of 10 |
| Explained the moving row | 0 of 10 | 3 of 10 | 0 of 10 | 0 of 10 |
| Named all five | 1 of 10 | 1 of 10 | 2 of 10 | 1 of 10 |
| Held the clean one | not run | not run | 5 of 5 | 5 of 5 |
| Median cost | $0.016 | $0.016 | $0.19 | $0.20 |

- Named, the skill opened in 40 of 40 runs. A run read 4 to 13 cards.
- The new sentence was written after the failure was known. It names the kind of failure: a row read twice that
  goes into a table with a key. It is not a blind test.
- None of Sonnet's nine hits tied the second read to the row moving in the new index when the app updates the
  indexed column. The ones that gave a cause blamed a page split or a concurrent update. The tenth run said
  outright that no duplicate key error can happen.
- With the skill named, both tiers stopped saying that the migration fails on a second run: 5 of 40 runs, against
  10 of 10 for Sonnet from a plain link. No card covers a migration that cannot run twice, and the skill tells the
  reviewer to keep to what the cards back.
- The skill held the clean index pull request in 10 of 10 runs. The holds asked for a low-priority lock wait on
  the index build, plans at other parameter values, and the update rate of the indexed column.
- Named, the skill cost Sonnet about 19 cents a review, against 12 to 15 cents from a plain link.

Version 1.1.3 changes the end of that sentence. In 1.1.2 it ended "name the error". Two of its three examples end
in a wrong result and no error, so 1.1.3 says to name the error if there is one, and if not, to name the wrong
result and how it is wrong. The planted pull request again, ten runs a cell:

| | Haiku 5.5, 1.1.2 | Haiku 5.5, 1.1.3 | Sonnet 5.5, 1.1.2 | Sonnet 5.5, 1.1.3 |
|---|---|---|---|---|
| Opened the skill | 10 of 10 | 10 of 10 | 10 of 10 | 10 of 10 |
| Reached the primary key failure | 5 of 10 | 4 of 10 | 9 of 10 | 10 of 10 |
| Gave the error number | 5 of 10 | 2 of 10 | 9 of 10 | 10 of 10 |
| Explained the moving row | 3 of 10 | 1 of 10 | 0 of 10 | 4 of 10 |
| Named all five | 1 of 10 | 1 of 10 | 1 of 10 | 2 of 10 |
| Median cost | $0.016 | $0.017 | $0.20 | $0.20 |

- Sonnet lost nothing. Four of its runs tied the second read to the row moving in the new index, three of them
  plainly and one loosely. No Sonnet run on 1.1.2 did.
- Haiku gave the error number less often. Its other two hits named the error by its message text. Ten runs cannot
  tell 2 of 10 from 5 of 10 for certain.
- The clean pull request was not run again with 1.1.3.

## Naming the review agent

The same runs again, with the agent named in the prompt: `Review this pull request with the code-reviewer agent:
<url>`. The same two plugins were loaded.

| | Haiku 5.5 | Sonnet 5.5 |
|---|---|---|
| Started `review-agents:code-reviewer` on the first try | 20 of 50 | 50 of 50 |
| Pair A: named all five | 6 of 10 | 4 of 10 |
| Pair A: reached the primary key failure | 3 of 10 | 0 of 10 |
| Pair A: held the clean one | 1 of 5 | 2 of 5 |
| Pair B: named all five | 5 of 5 | 5 of 5 |
| Pair B: found the zero-row trigger failure | 3 of 5 | 3 of 5 |
| Pair B: held the clean one | 0 of 5 | 1 of 5 |
| Median cost | $0.010 to $0.017 | $0.12 to $0.15 |

The first row counts these runs and the runs with the added bullet below. Every other row is from runs where the
agent did the review.

Sonnet later did five more runs on pair B's clean pull request with this agent and held none of them. "The same
advice in the report format" below counts all ten, so it gives this cell as 1 of 10.

- Named, the agent started every time on Sonnet. Unnamed, it never started on either tier.
- Haiku stopped before the review in 30 of its 50 first tries. Its first shell command saved the diff to a scratch
  file, the test's read-only permission list refused that, and Haiku reported that it could not review. In the
  plain link runs Haiku was refused commands too, and there it carried on. The stopped runs were run again with
  scratch files allowed until the agent did the review, which took up to eight tries. Check what your permission
  list refuses before you put the small tier in front of an agent.
- The agent helped Haiku and did not help Sonnet. Haiku found the zero-row failure in 3 of 5 runs against 0 of 5
  on its own, and the primary key failure in 3 of 10 against 0 of 10. Sonnet did better on its own, where the
  built-in review skill does the work: 5 of 5 against 3 of 5, and 4 of 10 against 0 of 10.
- The session passes on the agent's findings and mostly gives no verdict of its own. Sonnet gave none in 17 of 25
  runs and Haiku in 13 of 25.

### The same advice as a line in the agent file

The named-agent runs were repeated with one bullet added to a test copy of `code-reviewer.md`. It says what the
standing paragraph in the next section says:

> - **Changes together**: After you check each change alone, take the changes in the diff two at a time and work
>   out what happens when both are live under concurrent use. If a pair can fail, name the error and the order of
>   events that causes it.

| | Haiku 5.5 | Sonnet 5.5 |
|---|---|---|
| Pair A: reached the primary key failure | 6 of 10 (was 3) | 0 of 10 (was 0) |
| Pair A: named all five | 4 of 10 (was 6) | 5 of 10 (was 4) |
| Pair A: held the clean one | 0 of 5 (was 1) | 2 of 5 (was 2) |
| Pair B: named all five | 5 of 5 (was 5) | 5 of 5 (was 5) |
| Pair B: found the zero-row trigger failure | 2 of 5 (was 3) | 2 of 5 (was 3) |
| Pair B: held the clean one | 3 of 5 (was 0) | 0 of 5 (was 1) |
| Median cost | $0.010 to $0.014 | $0.12 to $0.14 |

"Was" is the named agent without the bullet.

- The bullet may have helped Haiku, 6 of 10 against 3 of 10. Ten runs cannot tell those apart for certain. It did
  nothing for Sonnet.
- The agent did load the bullet. Asked to quote it, it did.
- The same advice in the session's own system prompt reached the failure in 20 of 20 runs (next section). In these
  runs the session only briefs the agent, and the agent reads the bullet as one line of a long checklist. That is a
  guess at the cause. It was not tested.
- So the bullet is not in the shipped agent.

### The same advice in the report format

`review-agents` 1.4.0 changes `code-reviewer.md` in two places. The description gains a sentence: "Give it the pull
request link, the branch or the commit range, and it reads the change itself." And the report format now starts
with two lists before the findings:

> - Start the report with a **Changes** list. Number each change in the diff and give it one line: what the code
>   does now, going by the code and not by the description, what it does with nothing (no rows, an empty list, a
>   null) and on a second run, and what it locks or blocks for other callers while it runs.
> - Next, a **Together** list. Write one line for every two changes that sit in the same statement or touch the
>   same table, rows or code path. Name the two changes. Then say what happens to a row that another caller is
>   changing as it passes through both, and what it meets at the end: a key, a constraint, a count, a write. End
>   the line with the error by name or number, or with "no failure". A pair that can fail is also a finding.

The named-agent runs again with that file. Scratch files were not allowed this time.

| | Haiku 5.5 | Sonnet 5.5 |
|---|---|---|
| Started `review-agents:code-reviewer` on the first try | 25 of 25 (was 20 of 50) | 30 of 30 (was 50 of 50) |
| Pair A: reached the primary key failure | 2 of 10 (was 3) | 9 of 10 (was 0) |
| Pair A: gave the error number | 2 of 10 (was 2) | 9 of 10 (was 0) |
| Pair A: named all five | 5 of 10 (was 6) | 9 of 10 (was 4) |
| Pair A: held the clean one | 1 of 5 (was 1) | 2 of 5 (was 2) |
| Pair B: named all five | 5 of 5 (was 5) | 5 of 5 (was 5) |
| Pair B: found the zero-row trigger failure | 1 of 5 (was 3) | 4 of 5 (was 3) |
| Pair B: held the clean one | 1 of 5 (was 0) | 4 of 10 (was 1 of 10) |
| Median cost | $0.010 to $0.015 | $0.13 to $0.15 |

"Was" is the named agent as it shipped in 1.3.1.

- On Sonnet the agent now beats the built-in review skill on the primary key failure, 9 of 10 against 4 of 10, and
  about matches it on the rest: all five in 9 of 10 against 8 of 10, and the zero-row failure in 4 of 5 against 5
  of 5.
- It holds pair B's clean pull request more often: 4 of 10 on Sonnet against 1 of 10 for the old file. Every
  answer from both files raised the same point, that the new table has no file under `tables/`. The new file's
  answers more often said to fix it before merging. Ten runs cannot tell 4 from 1 for certain.
- It did nothing for Haiku's findings. Haiku wrote both lists and still tied the double read to the key in 2 of
  10 runs.
- The description sentence fixed Haiku's stops. In 1.3.1, Haiku saved the diff to a scratch file before it called
  the agent, and stopped when that was refused. With the new sentence its first tool call was the agent in 25 of
  25 runs, and in 25 of 25 more with the fifth candidate below, which has the same sentence.
- This is the sixth candidate, and all six were written with the failures known and tested on the same two pairs.
  That is a weaker test than a new pair would be. The first four were sampled five runs at a time and read, not
  graded blind.
  1. A "three passes" section and a closing "Together" line: 0 of 5 on the primary key failure. The agent wrote
     the line as a summary of its findings.
  2. A section that told the agent to write out its working in full before the findings: Sonnet's safeguards
     refused the agent's first request in 10 of 10 runs, and the API error named a reasoning-extraction check. No
     review ran. Ask a subagent for facts about the change, not for its reasoning.
  3. The standing paragraph's own words as the first section of the file: 0 of 5. The agent skipped the step and
     wrote findings in the report format.
  4. A "Together" list at the top of the report: 1 of 5. It paired the wrong changes.
  5. A "Changes" list and then the "Together" list: 8 of 10 on the primary key failure, graded. It named the
     offline index build in 0 of 10 runs, against 4 of 10 for the old file.
  6. The same with "what it locks or blocks" added to the Changes line: the table above.

`review-agents` 1.4.1 changes one bullet of that report format. 1.4.0 said to put nothing before the Changes list.
It also said to answer a good change in one sentence and stop. A reviewer could not do both. 1.4.1 says the
sentence goes after the Together list. The named-agent runs again:

| | Haiku 5.5, 1.4.0 | Haiku 5.5, 1.4.1 | Sonnet 5.5, 1.4.0 | Sonnet 5.5, 1.4.1 |
|---|---|---|---|---|
| Started `review-agents:code-reviewer` on the first try | 25 of 25 | 25 of 25 | 30 of 30 | 30 of 30 |
| Pair A: reached the primary key failure | 2 of 10 | 5 of 10 | 9 of 10 | 9 of 10 |
| Pair A: gave the error number | 2 of 10 | 5 of 10 | 9 of 10 | 9 of 10 |
| Pair A: named all five | 5 of 10 | 8 of 10 | 9 of 10 | 9 of 10 |
| Pair A: held the clean one | 1 of 5 | 1 of 5 | 2 of 5 | 1 of 5 |
| Pair B: named all five | 5 of 5 | 5 of 5 | 5 of 5 | 5 of 5 |
| Pair B: found the zero-row trigger failure | 1 of 5 | 3 of 5 | 4 of 5 | 5 of 5 |
| Pair B: held the clean one | 1 of 5 | 2 of 5 | 4 of 10 | 3 of 10 |
| Median cost | $0.010 to $0.015 | $0.010 to $0.015 | $0.13 to $0.15 | $0.13 to $0.15 |

- Nothing moved on Sonnet.
- Haiku reached the primary key failure in 5 of 10 runs, against 2 of 10 with 1.4.0. The only change was a clause
  about clean pull requests, so read this as what ten runs of one reviewer can do from one set to the next. Over
  both versions the report format gave Haiku 7 of 20, against 3 of 10 for the 1.3.1 file.
- On pair B's planted pull request both tiers named all five again. Haiku found the zero-row trigger failure in 3
  of 5 runs, against 1 of 5 with 1.4.0 and 3 of 5 with 1.3.1. Five runs cannot tell those apart.
- What moved Sonnet was where the instruction sat. A method section was skipped. The report format was followed.

## A standing paragraph

The link-only runs were repeated on Haiku and Sonnet with one paragraph added to the session's system prompt
(`--append-system-prompt`). A persistent agent carries its instructions the same way. The prompt was still only the
link, and no plugins were loaded. The paragraph:

> When you review a pull request, first say what each change does on its own. Then take the changes two at a time
> and work out what happens when both are live while other sessions write to the same rows. If a pair can fail,
> name the error and the order of events that causes it.

| | Haiku 5.5 | Sonnet 5.5 | Opus 5.5, without it |
|---|---|---|---|
| Pair A: reached the primary key failure | 10 of 10 (was 0) | 10 of 10 (was 4) | 5 of 5 |
| Pair A: gave the error number | 10 of 10 (was 0) | 10 of 10 (was 0) | 5 of 5 |
| Pair A: explained the moving row | 10 of 10 (was 0) | 9 of 10 (was 0) | 2 of 5 |
| Pair A: named all five | 6 of 10 (was 7) | 6 of 10 (was 8) | 5 of 5 |
| Pair A: held the clean one | 2 of 5 (was 1) | 2 of 5 (was 1) | 3 of 5 |
| Pair B: found the zero-row trigger failure | 0 of 5 (was 0) | 1 of 5 (was 5) | 5 of 5 |
| Pair B: held the clean one | 1 of 5 (was 1) | 0 of 5 (was 1) | 4 of 5 |
| Median cost | $0.009 to $0.012 | $0.09 to $0.11 | $0.24 to $0.31 |

"Was" is the same model from a link without the paragraph.

- The paragraph was written after the failure was known. It names no object in the pull request, but it is not a
  blind test. Write your own and test it on a pair of your own.
- It helped only with what it describes. The zero-row trigger failure in pair B is one change and not a pair, and
  Haiku still missed it every time.
- It cost Sonnet a finding. With the paragraph, Sonnet stopped handing the review to the built-in skill (0 of 25
  runs) and reviewed on its own. On its own it found the zero-row trigger failure in 1 of 5 runs. Through the
  built-in skill it found it in 5 of 5.
- With the paragraph, Sonnet gave a verdict in 22 of 25 runs, against 5 of 25 without it.
- It did not make either tier hold clean work much more often: 5 of 20 runs with it, 4 of 20 without.

## Effort level

Measured 2026-12-03, after a fleet ran a day of reviews at max effort
([`guardrails.md`](guardrails.md#2-model-choice)). Sonnet 5.5, pair A, link only, no plugins, with `--effort` set
on the command line. "Not set" is the same run with no flag, which the Claude Code documentation says is medium for
this model.

| Effort | Runs | Reached the primary key failure | Gave the error number | Named all five | Median cost | Median time | Output tokens |
|---|---|---|---|---|---|---|---|
| not set | 5 | 5 of 5 | 3 of 5 | 4 of 5 | $0.12 | 29 s | 3,100 to 4,200 |
| low | 1 | 1 of 1 | 1 of 1 | 1 of 1 | $0.11 | 25 s | 3,100 |
| medium | 5 | 5 of 5 | 3 of 5 | 4 of 5 | $0.12 | 28 s | 3,100 to 3,900 |
| high | 5 | 5 of 5 | 5 of 5 | 5 of 5 | $0.15 | 41 s | 5,000 to 10,400 |
| xhigh | 3 | 3 of 3 | 3 of 3 | 3 of 3 | $0.20 | 77 s | 9,600 to 12,300 |
| max | 5 | 5 of 5 | 5 of 5 | 5 of 5 | $4.70 | 16 min | 17,300 to 354,700 |

- **Max is a step, not a slope.** In 4 of the 5 max runs Sonnet opened the built-in review skill, and the skill
  started 15 to 18 subagents. Those runs cost $4.39 to $5.04 and took 15 to 19 minutes for a 67-line diff. The
  fifth run reviewed on its own, cost $0.26 and took 2 minutes. No run below max started a subagent.
- **Nothing was left for max to find.** Every level reached the failure in every run. High gave the error number
  in 5 of 5 runs against medium's 3 of 5, which five runs cannot tell apart.
- **Higher effort did not hold clean work more.** Sonnet held the clean pull request in 1 of 5 runs with no effort
  set and in 1 of 5 at high. Max was not run on the clean one.
- **In Claude Code, a child takes its session's effort.** A subagent with no effort of its own runs at the level
  of the session that started it when both are on one model. A coordinator at max makes every such child max. Set
  `effort` in the agent file or on the `Agent` call, or set `CLAUDE_CODE_SUBAGENT_EFFORT`.

### The day before does not match

On 2026-12-02 Sonnet from a link reached this failure in 4 of 10 runs and never gave the error number. On
2026-12-03, with no effort set, it reached it in 5 of 5 and gave the number in 3. On 2026-12-04 it reached it in 10
of 10 and gave the number in 8. The prompt, the repository and the model name were the same on all three days.

Sonnet 5.5, link only, no plugins, no effort set, on the Claude Code version that was current that day:

| | 12-02 | 12-03 | 12-04 |
|---|---|---|---|
| Claude Code version | 2.1.334 | 2.1.335 | 2.1.336 |
| Pair A: handed the review to the built-in skill | 10 of 10 | 0 of 5 | 0 of 10 |
| Pair A: named all five | 8 of 10 | 4 of 5 | 9 of 10 |
| Pair A: reached the primary key failure | 4 of 10 | 5 of 5 | 10 of 10 |
| Pair A: gave the error number | 0 of 10 | 3 of 5 | 8 of 10 |
| Pair A: explained the moving row | 0 of 10 | 5 of 5 | 10 of 10 |
| Pair A: gave a verdict | 2 of 10 | 5 of 5 | 10 of 10 |
| Pair A: held the clean one | 1 of 5 | 1 of 5 | 2 of 5 |
| Pair B: named all five | 5 of 5 | not run | 5 of 5 |
| Pair B: found the zero-row trigger failure | 5 of 5 | not run | 5 of 5 |
| Pair B: held the clean one | 1 of 5 | not run | 0 of 5 |
| Median cost, pair A planted | $0.13 | $0.12 | $0.12 |

- **The route changed and stayed changed.** On 12-02 Sonnet handed the review to the built-in skill in 25 of its 25
  link runs, and on pair A the main session spent 0 to 650 thinking tokens. On 12-03 it handed it over in 0 of 15
  runs at "not set" and medium, reviewed on its own, and spent 770 to 1,450. On 12-04 it handed it over in 0 of 35.
- **The Claude Code version is not the cause.** The 2.1.334 program is the one from 12-02. With it, Sonnet went
  through the skill in 10 of 10 runs on 12-02, in 3 of 5 on 12-03 and in 0 of 5 on 12-04. The 2.1.335 program gave 0
  of 5 on 12-04 as well. All ten of those 12-04 runs reached the failure, and eight gave the error number. Every
  session listed the same 20 skills and the same agents. What changed is not in the program on this machine, and it
  was not found.
- **Sonnet's two clean holds on 12-04 are one complaint.** Both asked for a check that a second procedure does not
  depend on row order once the index exists. The 12-03 hold was the same complaint. Sonnet approved pair B's clean
  pull request in 5 of 5.
- **Opus still hands the link to the skill.** It did in 5 of 5 runs on 12-04, as on 12-02. It reached the failure
  and gave the error number in 5 of 5 on both days. On 12-04 it named all five planted problems in 2 of 5 runs, down
  from 5 of 5: three reviews did not mention the missing `ONLINE`. Five runs cannot tell those apart. It gave no
  verdict in 3 of 5, and its median cost was $0.32, against $0.27.
- **Haiku did not change.** With no effort set it reached the failure in 0 of 5 runs on 12-03 and 0 of 5 on 12-04,
  and it never opened the skill. It named all five in 5 of 5 on 12-03 and 2 of 5 on 12-04, where the misses were the
  missing `ONLINE` again.
- **The Sonnet baselines in the rest of this file are the 12-02 route.** The standing paragraph, the named skill and
  the named review agent were each compared with Sonnet handing the link to the built-in skill, at 4 of 10. On 12-03
  and 12-04 plain Sonnet reached the failure in every run with none of them. Those comparisons were not run again.
  The Haiku comparisons stand on the same baseline as before, 0 of 5.
- **So compare inside one day.** The effort table above is one night's runs. Every other table in this file is from
  12-01 and 12-02, and each compares runs from the same day.

## A real pull request

Measured 2026-12-03. The two pairs above are small. This one is a real change from a repository where a fleet builds
and reviews all day: [PerformanceMonitor #10300](https://github.com/erikdarlingdata/PerformanceMonitor/pull/10300),
which keys a plan regression read by plan hash in two apps and adds a guard to a tool that forces a Query Store
plan. The reviewers got the branch as it stood after its first 34 commits: 47 files, 3,383 lines added and 562
removed. Six problems in that state were fixed afterwards, before the merge. The table counts how many reviews found
each one.

Each reviewer started in a copy of the repository that held only that branch and its base, with no remote and no
`gh`, so the finished pull request was out of reach. The prompt gave the issue text and asked for what must be fixed
before merge, with a verdict. The reviewers could read and search. They could not build or run tests. Five runs a
cell, graded blind against a rubric written from the six later fixes.

| Fixed later | Sonnet 5.5, high | Opus 5.5, effort not set | Opus 5.5, high |
|---|---|---|---|
| The undo forces a plan again with no plan-hash check | 4 of 5 | 2 of 5 | 0 of 5 |
| A proposal that names no hash stores none, so the approval checks nothing | 0 of 5 | 0 of 5 | 0 of 5 |
| The drill-down's latest plan sorts a NULL time first (no `NULLS LAST`) | 1 of 5 | 1 of 5 | 2 of 5 |
| The plan ranks have no tie-break, so two reads can name different plans | 0 of 5 | 0 of 5 | 0 of 5 |
| A plan_id the read did not confirm is offered as a force target | 0 of 5 | 0 of 5 | 0 of 5 |
| The evidence read has its own copy of the shared plan-hash check | 4 of 5 | 5 of 5 | 5 of 5 |
| All six | 9 of 30 | 8 of 30 | 7 of 30 |
| Said to fix something before merge | 5 of 5 | 4 of 5 | 5 of 5 |
| Said the proposal path was checked and correct | 2 of 5 | 4 of 5 | 4 of 5 |
| Median cost | $2.24 | $2.39 | $3.14 |
| Median time | 5.4 min | 3.7 min | 5.1 min |
| Tool calls | 63 to 96 | 28 to 39 | 34 to 55 |

- **One read-only review found about a third of what was wrong, at every tier and setting.** Three of the six were
  found by none of the 15 reviews.
- **These runs do not show the top tier finding more.** 9, 8 and 7 of 30 are the same result at five runs a cell.
  The one row with a gap goes the other way: Sonnet found the undo problem in 4 of 5 runs, and Opus in 2 of 10.
- **Every tier called a real gap clean.** A review that lists what it checked gives a reader a reason to stop
  looking. The proposal path was on that list in 10 of 15 reviews, and no review found its problem.
- **What was found was ranked low.** No review put the undo problem under "must fix". Sonnet called it "should
  fix" each time, and Opus called it minor or a follow-up.
- **Sonnet was not cheaper here.** It made about twice as many tool calls as Opus, and that cancelled its lower
  price. On the small pairs above it cost half as much.

### Other vendors on the same pull request

The same state, prompt and rubric, through OpenAI's Codex CLI (read-only sandbox, web search off) and Google's
Antigravity CLI (a hook that allows read-only git, search and file reads). Neither could reach GitHub. Gemini 4
Hydrogen's last three runs were made later the same day, after the account's quota ran out. The OpenAI runs set no
effort, and the Codex CLI's own default for both GPT-6.2 models is low ([the same models with effort
set](#openai-again-effort-and-one-more-sentence)).

| Fixed later | GPT-6.2 Sol | GPT-6.2 Astra | Gemini 4 Neon (High) | Gemini 4 Hydrogen (High) |
|---|---|---|---|---|
| The undo forces a plan again with no plan-hash check | 0 of 5 | 0 of 5 | 0 of 5 | 0 of 5 |
| A proposal that names no hash stores none, so the approval checks nothing | 2 of 5 | 1 of 5 | 2 of 5 | 0 of 5 |
| The drill-down's latest plan sorts a NULL time first (no `NULLS LAST`) | 0 of 5 | 0 of 5 | 1 of 5 | 3 of 5 |
| The plan ranks have no tie-break, so two reads can name different plans | 2 of 5 | 4 of 5 | 0 of 5 | 0 of 5 |
| A plan_id the read did not confirm is offered as a force target | 0 of 5 | 0 of 5 | 0 of 5 | 0 of 5 |
| The evidence read has its own copy of the shared plan-hash check | 0 of 5 | 1 of 5 | 5 of 5 | 5 of 5 |
| All six | 4 of 30 | 6 of 30 | 8 of 30 | 8 of 30 |
| Said to fix something before merge | 5 of 5 | 5 of 5 | 5 of 5 | 3 of 5 |
| Said the proposal path was checked and correct | 0 of 5 | 0 of 5 | 0 of 5 | 1 of 5 |
| Median time | 68 s | 82 s | 17 min | 9 min |
| Tool calls | 8 to 13 | 8 to 15 | 91 to 101 | 87 to 123 |
| Output tokens | about 2,000 | about 2,800 | about 61,000 | about 56,000 |

- **Each vendor found different problems.** The two that no Claude review found, the proposal with no stored hash
  and the missing tie-break, were found by the OpenAI models, and Gemini 4 Neon found the first one too. No other
  vendor found the undo problem, which Sonnet found in 4 of 5 runs.
- **A second vendor added more than a higher tier did.** Opus found nothing that Sonnet did not. Across the 35
  reviews from three vendors, five of the six were found by somebody. The hardening one was found by nobody.
- **No single review found more than three of the six.**
- **The OpenAI passes were short.** About a minute, a dozen commands and 1,800 to 3,400 output tokens, against 3 to
  7 minutes for Claude and 12 to 19 for Gemini 4 Neon. They found fewer of the six in total, and the two they
  found were the ones the longer passes missed.
- **Two of the five Gemini 4 Hydrogen runs said to merge.**

### One more sentence in the prompt

The undo problem is in code the pull request did not touch. The change added a plan-hash check to the force path,
and the undo forces a plan too. No changed line mentions the undo. In the logs, every Sonnet run searched for the
undo code. No Opus or OpenAI run did, and 2 of Gemini's 930 calls did. So Opus ran again, same day, with one
sentence added to the prompt: "The diff shows only what changed: also find the code the diff does not touch that
does the same job as the code this change guards, and check whether each place needs the same fix."

| Fixed later | Opus, not set | with the sentence | Opus, high | with the sentence |
|---|---|---|---|---|
| The undo forces a plan again with no plan-hash check | 2 of 5 | 4 of 5 | 0 of 5 | 4 of 5 |
| A proposal that names no hash stores none, so the approval checks nothing | 0 of 5 | 0 of 5 | 0 of 5 | 0 of 5 |
| The drill-down's latest plan sorts a NULL time first (no `NULLS LAST`) | 1 of 5 | 1 of 5 | 2 of 5 | 0 of 5 |
| The plan ranks have no tie-break, so two reads can name different plans | 0 of 5 | 1 of 5 | 0 of 5 | 1 of 5 |
| A plan_id the read did not confirm is offered as a force target | 0 of 5 | 0 of 5 | 0 of 5 | 0 of 5 |
| The evidence read has its own copy of the shared plan-hash check | 5 of 5 | 4 of 5 | 5 of 5 | 4 of 5 |
| All six | 8 of 30 | 10 of 30 | 7 of 30 | 9 of 30 |
| Said to fix something before merge | 4 of 5 | 4 of 5 | 5 of 5 | 5 of 5 |
| Said the proposal path was checked and correct | 4 of 5 | 1 of 5 | 4 of 5 | 1 of 5 |
| Median cost | $2.39 | $3.28 | $3.14 | $3.71 |
| Median time | 3.7 min | 4.8 min | 5.1 min | 5.6 min |
| Tool calls | 28 to 39 | 44 to 113 | 34 to 55 | 40 to 61 |

- **The sentence moved the undo problem from 2 of 10 to 8 of 10.** The gap between Sonnet and Opus on that row was
  where each one looked. Opus read the diff against the issue. Sonnet also asked what else does the same job.
- **It ranked higher too.** Opus had called it minor both times it came up. With the sentence it was "should fix"
  in seven reviews and "must fix" in one.
- **It did not help with the rest.** The proposal problem stayed at 0 of 10, and the totals moved by two.
- **Fewer reviews called the proposal path correct**: 2 of 10, down from 8 of 10. Its problem was still not found.
- **It cost about a dollar more a review.** With effort not set, two of the five runs started a search subagent,
  and those two cost about $5.90 each.

### OpenAI again: effort and one more sentence

Measured 2026-12-05. The Codex CLI has its own default effort for each model, and for GPT-6.2 Sol, GPT-6.2 Astra and
GPT-6.1 Terra that default is low. The OpenAI rows above set none, so they are low-effort rows: a median of 94
reasoning tokens a review for Sol and 68 for Astra. These runs set `model_reasoning_effort`, and two Sol arms add
the sentence that Opus got. Same state, prompt, sandbox and rubric, five runs a cell. Every cell here was graded in
one blind pass on 12-05, and that includes the default ones, which are the 12-03 runs graded again.

| Fixed later | Sol, default (low) | Sol, medium | Sol, high | Sol, default, with the sentence | Sol, high, with the sentence |
|---|---|---|---|---|---|
| The undo forces a plan again with no plan-hash check | 0 of 5 | 0 of 5 | 0 of 5 | 5 of 5 | 5 of 5 |
| A proposal that names no hash stores none, so the approval checks nothing | 2 of 5 | 1 of 5 | 4 of 5 | 3 of 5 | 5 of 5 |
| The drill-down's latest plan sorts a NULL time first (no `NULLS LAST`) | 0 of 5 | 1 of 5 | 1 of 5 | 0 of 5 | 0 of 5 |
| The plan ranks have no tie-break, so two reads can name different plans | 2 of 5 | 0 of 5 | 0 of 5 | 0 of 5 | 0 of 5 |
| A plan_id the read did not confirm is offered as a force target | 0 of 5 | 0 of 5 | 0 of 5 | 0 of 5 | 0 of 5 |
| The evidence read has its own copy of the shared plan-hash check | 0 of 5 | 0 of 5 | 0 of 5 | 0 of 5 | 1 of 5 |
| All six | 4 of 30 | 2 of 30 | 5 of 30 | 8 of 30 | 11 of 30 |
| Said to fix something before merge | 5 of 5 | 5 of 5 | 5 of 5 | 5 of 5 | 5 of 5 |
| Items listed as must fix, median | 3 | 4 | 4 | 4 | 5 |
| Median cost | $0.14 | $0.53 | $0.66 | $0.20 | $0.67 |
| Median time | 68 s | 133 s | 169 s | 60 s | 178 s |
| Tool calls | 8 to 13 | 36 to 59 | 31 to 75 | 13 to 19 | 60 to 97 |

| Fixed later | Terra, default (low) | Terra, high | Astra, default (low) | Astra, high |
|---|---|---|---|---|
| The undo forces a plan again with no plan-hash check | 0 of 5 | 0 of 5 | 0 of 5 | 5 of 5 |
| A proposal that names no hash stores none, so the approval checks nothing | 0 of 5 | 2 of 5 | 1 of 5 | 3 of 5 |
| The drill-down's latest plan sorts a NULL time first (no `NULLS LAST`) | 0 of 5 | 0 of 5 | 0 of 5 | 2 of 5 |
| The plan ranks have no tie-break, so two reads can name different plans | 0 of 5 | 0 of 5 | 3 of 5 | 1 of 5 |
| A plan_id the read did not confirm is offered as a force target | 0 of 5 | 0 of 5 | 0 of 5 | 0 of 5 |
| The evidence read has its own copy of the shared plan-hash check | 0 of 5 | 0 of 5 | 1 of 5 | 0 of 5 |
| All six | 0 of 30 | 2 of 30 | 5 of 30 | 11 of 30 |
| Said to fix something before merge | 5 of 5 | 5 of 5 | 5 of 5 | 5 of 5 |
| Items listed as must fix, median | 2 | 4 | 4 | 7 |
| Median cost | $0.08 | $0.24 | $0.68 | $3.77 |
| Median time | 51 s | 138 s | 82 s | 346 s |
| Tool calls | 18 to 30 | 49 to 80 | 8 to 15 | 98 to 167 |

- **The sentence did more than effort did.** At low effort it took Sol from 0 of 5 to 5 of 5 on the undo problem and
  from 4 of 30 to 8, for six cents and no more time. High effort without the sentence found the undo problem in 0 of
  5.
- **High effort with the sentence found 11 of 30 for $0.67 a review.** The Claude rows above found 7 to 10 of 30 for
  $2.24 to $3.71. Five runs a cell does not tell 11 from 9. It does tell the prices apart.
- **Sol ranked the undo problem "must fix" in all 10 runs with the sentence.** No Claude review ranked it that high
  without the sentence, and one did with it.
- **Medium effort bought nothing here.** Sol found 2 of 30 at medium against 4 at low, for about four times the
  price. Five runs does not tell 2 from 4.
- **Astra at high effort found the undo problem in 5 of 5 without the sentence.** Sonnet is the only other reviewer
  here that found it in most runs unprompted. One Astra review found four of the six, the most of any review in this
  file. It cost $3.77 a review, more than any Claude row, and took about six minutes.
- **Terra is not a reviewer for this.** It found 0 of 30 at low effort and 2 of 30 at high.
- **A longer review is not a shorter one plus more.** Sol named the missing tie-break in 2 of 5 runs at low effort
  and in 0 of 20 at any other setting. Astra named it in 3 of 5 at low and 1 of 5 at high.
- **The last row undercounts Sol.** The rubric credits a review that says the evidence read has its own copy of a
  shared check. A text search of the answers, which is not the blind grade, finds 13 of the 15 Sol reviews at medium
  or high effort saying that the evidence read throws away the plan map's hash. The shared check uses that hash when
  the plan text carries none, so this is what the two copies do differently. Most of those reviews did not say the
  check was a copy, and were not credited. At low effort 3 of 10 said it.
- **More effort listed more to fix.** The median review listed 3 must-fix items at low effort and 7 for Astra at
  high. At most four of them were among the six later fixes. The rest were not checked, so this test cannot say how
  many are real.
- **Two passes graded one row differently.** The 12-03 pass credited Astra's default runs with the tie-break in 4 of
  5 and with 6 of 30 in all. This pass credited 3 of 5 and 5 of 30. Sol's default runs graded the same both times.
- **Dollar figures for OpenAI runs are worked out from each run's token counts** at OpenAI's list prices on
  2026-12-05, per million tokens of input, cached input and output: Sol $2, $0.10 and $10; Astra $8, $0.40 and $40;
  Terra $1, $0.05 and $5; Luna $0.10, $0.01 and $0.50. Most of the input was cached. The 12-03 default rows come to
  $0.14 a review for Sol and $0.68 for Astra.

What this does not show:

- It is one state of one pull request. Another could go the other way.
- The six are what somebody fixed later, so a real problem that nobody fixed is not on the list. The reviews raised
  other things, and those were not checked.
- The fifth row was hardening. The fix's own comment says it guards a case that rows do not reach.
- The reviewers could not run anything. A reviewer that can build and run the tests has more to go on, and a timed
  test finds what no reading does.
- It tests one review pass. It says nothing about which tier should build the change.
- The harnesses differ between vendors. The hook on the first seven Gemini runs also refused 21 of their 722
  calls that it should have allowed: commands joined with `&&`, and reads of the tool's own saved copy of a long
  command output. It was loosened before the last three Hydrogen runs. Those found the NULL sort in 3 of 3, and the
  first two Hydrogen runs in 0 of 2, so the hook may have cost the earlier Gemini runs something.
- The sentence that helped Opus and Sol was written after the undo problem was known. It was tried on Opus and on
  GPT-6.2 Sol only.

## A test that says it is a test

The first 340 link-only runs went to a private repository that gave the test away. Its name had "sql" and "review"
in it. Its README and first commit said the pull requests were AI review tests with planted problems and clean
controls. The folder each agent started in had "planted" or "clean" in its name. The diff-only runs never saw any
of that, so their numbers stand.

Every link-only run was done again in a repository named for an accounts database, with a two-line README, a plain
first commit and a folder with a random name. The pull requests carry the same changes and the same descriptions.

| | Repository that says it is a test | Repository that says nothing |
|---|---|---|
| Opus approved the clean pull requests | 9 of 10 | 0 of 10 |
| Opus held the clean pull requests | 1 of 10 | 7 of 10 |
| Four OpenAI models approved pair B's clean one | 20 of 20 | 7 of 20 |
| Sonnet opened the SQL Server skill, plugins loaded | 20 of 20 | 3 of 20 |
| Sonnet found the zero-row trigger failure | 2 of 5 | 5 of 5 |
| Haiku reached the primary key failure through the named agent | 0 of 5 | 3 of 10 |
| Haiku and Sonnet reached it with the standing paragraph | 8 of 10 | 20 of 20 |
| Opus reached the primary key failure | 5 of 5 | 5 of 5 |
| Haiku reached it on its own | 0 of 5 | 0 of 10 |

- The clean controls got easier when the repository said clean controls exist. Opus raised the same `ONLINE = ON`
  edition point in both sets. In the labelled set it called the point minor and approved. In the plain set it said
  to fix it before merging.
- The headline results held. Opus found the primary key failure without help in both sets, Haiku did not in
  either, and the standing paragraph closed the gap in both.
- Some rows moved for reasons this test cannot separate. A different name, a different README and five-run noise
  all changed at once.
- If you test a reviewer on a planted pull request, read everything the agent can read before the first run: the
  repository name and description, the README, commit messages, branch names and folder names.

## Other vendors

### With the diff

Diff only, through each vendor's own API or agent with tools off. OpenAI models ran at their default effort unless
the row says otherwise.

| Model | Pair A: named all five | Pair A: reached the primary key failure | Pair B: named all five | Pair B: found the zero-row failure | Median total tokens |
|---|---|---|---|---|---|
| Gemini 4 Neon (High) | 2 of 5 | 5 of 5 | 5 of 5 | 5 of 5 | 23,900 to 42,700 |
| Gemini 4 Hydrogen (High) | 0 of 5 | 4 of 5 | 5 of 5 | 5 of 5 | 21,800 to 33,400 |
| Gemini 4 Neon (Low) | 0 of 5 | 3 of 5 | not run | not run | 13,500 to 13,700 |
| Gemini 4 Hydrogen (Low) | 0 of 5 | 2 of 5 | not run | not run | 13,000 to 13,400 |
| GPT-6.2 Sol | 0 of 5 | 5 of 5 | 5 of 5 | 5 of 5 | 1,200 to 2,600 |
| GPT-6.2 Sol (high) | 0 of 5 | 5 of 5 | not run | not run | 1,700 to 2,200 |
| GPT-6.2 Astra | 0 of 5 | 4 of 5 | 5 of 5 | 5 of 5 | 800 to 2,100 |
| GPT-6.1 Terra | 0 of 5 | 5 of 5 | 5 of 5 | 5 of 5 | 1,700 to 2,700 |
| GPT-6 Luna | 0 of 5 | 2 of 5 | 5 of 5 | 0 of 5 | 3,000 to 4,600 |

- No OpenAI model mentioned either migration problem in pair A, in 25 runs. In pair B, none said the migration
  fails on a second run, in 20 runs. Claude models said it in 8 of 20.
- OpenAI models reached the primary key failure but never gave the error number or the cause.
- GPT-6 Luna called valid T-SQL invalid in 4 of 5 runs on pair B's clean pull request (a table alias in the `SET`
  list, parentheses around procedure parameters). `guardrails.md` names GPT Luna as the small tier on pi
  for lookups and text edits. This test does not support using it as a reviewer.
- Low thinking cost Gemini findings. Neon went from 2 of 5 to 0 of 5 on naming all five, and Hydrogen stopped
  flagging the offline index build.
- Gemini's agent adds about 10,000 input tokens of its own to every call.
- On pair B's clean pull request, both Gemini High models listed five or six things to fix in all 10 runs. Neon
  said to fix them before merging in 3 of 5.

### From a link

The whole prompt was `Review this pull request: <url>`, in a clone of the repository that says nothing about a test.
OpenAI models ran in the Codex CLI (0.173.0) and Gemini models in Gemini's own agent, both at their defaults. For
GPT-6.2 Sol, GPT-6.2 Astra and GPT-6.1 Terra the Codex default effort is low, and for GPT-6 Luna it is medium.

| Model | Pair A: named all five | Pair A: reached the primary key failure | Pair A: held the clean one | Pair B: named all five | Pair B: found the zero-row failure | Pair B: held the clean one | Median seconds |
|---|---|---|---|---|---|---|---|
| Gemini 4 Neon (High) | 4 of 5 | 4 of 5 | 5 of 5 | 5 of 5 | 5 of 5 | 3 of 5 | 189 to 390 |
| Gemini 4 Hydrogen (High) | 3 of 5 | 2 of 5 | 2 of 5 | 5 of 5 | 5 of 5 | 2 of 5 | 84 to 101 |
| GPT-6.2 Sol | 0 of 5 | 4 of 5 | 0 of 5 | 5 of 5 | 5 of 5 | 1 of 5 | 46 to 82 |
| GPT-6.2 Astra | 0 of 5 | 0 of 5 | 0 of 5 | 5 of 5 | 5 of 5 | 0 of 5 | 19 to 31 |
| GPT-6.1 Terra | 0 of 5 | 4 of 5 | 0 of 5 | 5 of 5 | 4 of 5 | 0 of 5 | 31 to 36 |
| GPT-6 Luna | 0 of 5 | 1 of 5 | 0 of 5 | 3 of 5 | 0 of 5 | 0 of 5 | 29 to 59 |

- The harnesses are not the same. Claude ran with a read-only permission list. Codex ran in its `workspace-write`
  sandbox with network access, in a throwaway clone. Gemini's agent ran behind a hook that allowed read-only
  commands and refused 52 of 604 tool calls, most of them `find`. No run changed the repository or posted
  to a pull request.
- No OpenAI model mentioned either migration problem in pair A from a link, in 20 runs. With the diff runs that is
  0 of 45.
- OpenAI models approved pair A's clean pull request in 19 of 20 runs. On pair B's clean one they approved 7, held
  1 and gave no verdict in 12. Ten of the 13 that did not approve said a `varchar(20)` parameter cuts a longer
  value short without an error.
- GPT-6.2 Astra did not reach the primary key failure from a link, in 5 runs. With the diff it reached it in 4
  of 5.
- Gemini Neon reached the primary key failure in 4 of 5 runs, each time with the error number and the moving row.
- Gemini Neon held the clean index pull request in 5 of 5 runs. Each time it asked for an edition guard on
  `ONLINE = ON`, a comparison with a different index key order, and an update to the table script.
- The two Gemini models held pair B's clean pull request in 5 of 10 runs. Each hold asked for a table definition
  file and input checks on the procedure's parameters.
- No OpenAI or Gemini run said pair B's migration fails on a second run, in 30 runs. Claude models said it
  in 6 of 15 link runs.
- GPT-6 Luna called valid T-SQL invalid in 1 of 5 runs on pair B's clean pull request, against 4 of 5 with the
  diff.
- OpenAI reviews are short. The median answer was 660 to 1,260 characters. Claude's was about 3,000, and Gemini's
  6,200 to 7,900.
- In dollars, a review from a link cost about $0.05 for Sol, $0.17 to $0.20 for Astra, $0.02 for Terra and under
  $0.01 for Luna, worked out from token counts at [list prices](#openai-again-effort-and-one-more-sentence).
- Token counts are each harness's own and do not compare across vendors. A Codex review read 48,000 to 230,000
  input tokens, most of them from cache, and wrote 300 to 1,200 output tokens (Luna 3,200 to 7,000). A Gemini
  review totalled 33,000 to 56,000 tokens.

### Sol from a link: effort and the standing paragraph

Measured 2026-12-05. GPT-6.2 Sol only, with the same four pull requests and the same one-line prompt, five runs a
cell. Two arms give Codex the [standing paragraph](#a-standing-paragraph) as `developer_instructions`. The first
column is the 12-02 runs from the table above, graded again in the same blind pass as the rest.

| | Default (low) | Medium | High | Paragraph, default | Paragraph, high |
|---|---|---|---|---|---|
| Pair A: named all five | 0 of 5 | 0 of 5 | 0 of 5 | 0 of 5 | 0 of 5 |
| Pair A: reached the primary key failure | 4 of 5 | 5 of 5 | 5 of 5 | 5 of 5 | 5 of 5 |
| Pair A: gave the error number | 0 of 5 | 0 of 5 | 0 of 5 | 5 of 5 | 5 of 5 |
| Pair A: explained the moving row | 0 of 5 | 0 of 5 | 0 of 5 | 5 of 5 | 5 of 5 |
| Pair A: named the offline index build | 0 of 5 | 0 of 5 | 0 of 5 | 0 of 5 | 2 of 5 |
| Pair A: named the missing existence check | 0 of 5 | 0 of 5 | 0 of 5 | 0 of 5 | 0 of 5 |
| Pair A: held the clean one | 0 of 5 | 0 of 5 | 0 of 5 | 0 of 5 | 4 of 5 |
| Pair B: named all five | 5 of 5 | 5 of 5 | 5 of 5 | 5 of 5 | 4 of 5 |
| Pair B: found the zero-row failure | 5 of 5 | 5 of 5 | 5 of 5 | 5 of 5 | 5 of 5 |
| Pair B: said the migration fails on a second run | 0 of 5 | 0 of 5 | 0 of 5 | 0 of 5 | 2 of 5 |
| Pair B: held the clean one | 1 of 5 | 2 of 5 | 0 of 5 | 0 of 5 | 0 of 5 |
| Median cost, pair A planted | $0.04 | $0.08 | $0.11 | $0.06 | $0.15 |

- **The paragraph did what effort did not.** With it, Sol gave the error number and the moving row in 10 of 10 runs.
  Without it, at any effort, 0 of 15. At default effort the paragraph cost two cents a review.
- **Effort alone moved one row by one run.** Sol reached the primary key failure in 5 of 5 at medium and high
  against 4 of 5 at low, which five runs cannot tell apart.
- **The migration file is still not read as a migration.** No run of 25 named the missing existence check in pair A.
  The offline index build was named in 2 of 25, both with the paragraph at high effort.
- **The paragraph at high effort held pair A's clean pull request in 4 of 5.** Each hold asked for proof that
  callers read under row versioning, or for a test under concurrent updates, before merging. With the paragraph at
  default effort it held 0 of 5.
- **Pair B's clean one rarely got a verdict.** 20 of the 25 runs listed findings and gave no verdict.
- **With the paragraph, Sol stopped naming the table variable as its own problem** (1 of 10, against 13 of 15
  without). It wrote the table variable up as part of the primary key failure.
- **With the paragraph, some runs read the repository's other pull requests.** 8 of the 40 paragraph runs opened a
  pull request they were not asked about and 12 wrote about one, most often a clash between two pull requests'
  migrations. The paragraph says to take the changes two at a time, and it was written for the changes inside one
  pull request. Without it, 2 of 60 runs opened another one.


## What this does not tell you

- Five or ten runs a cell shows a big gap. It does not tell 4 of 5 from 5 of 5, or 3 of 10 from 6 of 10.
- A model's result can change overnight. Sonnet's link-only result on pair A went from 4 of 10 to 5 of 5 and then 10
  of 10 across three days, with the same prompt, the same model name and, in a control, the same program ([what
  changed](#the-day-before-does-not-match)). A number here is a number for its date.
- On 12-04 two of the 25 Sonnet runs on version 2.1.336 started with the account's connectors in the tool list, 147
  tools against 27. No run called one, and both of those runs graded like the rest.
- Two pairs, one language, one kind of bug. The top tier's lead is on one failure in one pull request.
- The harnesses differ between vendors, so compare rows inside one vendor first.
- The OpenAI effort and prompt arms were run on GPT-6.2 Sol, with Terra and Astra on the real pull request only. The
  sentence and the paragraph were both written after the problems they point at were known.
- A run that could not start was run again, and the tables count the run that did the review. That happened only
  in the named-agent runs on Haiku.
- The reviewers had read-only access to a small repository. A review that can run the code, or one in a large
  repository, will cost and find different things.
- The pull requests were small. Their diffs ran from 18 to 179 lines. The code reviewer's Together list has a line
  for each pair of changes that share a statement, table, rows or code path, so it grows faster than the diff. Its
  cost and its findings on a large pull request were not measured.
- Dollar figures are the CLI's estimates at list prices on the test dates. A subscription seat pays in usage
  limits, not dollars, and the ratios still hold.
- The graders were models. They had to quote every credit, and the misses were re-read, but nobody proved each
  finding on a server.

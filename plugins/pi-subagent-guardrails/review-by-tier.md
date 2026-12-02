# Code review by model tier

Measured 2026-12-01 and 2026-12-02. This file is the evidence for the review rules in
[`guardrails.md`](guardrails.md#2-model-choice). It answers one question: when a pull request needs a review, which
tier do you send, and what does it cost?

## The short version

- **Every tier names known anti-patterns.** On the easier pair, all four Claude tiers and four OpenAI models named
  all five planted problems in every run. That is default-tier work, and the small tier can do it too.
- **Without help, only the top tier found the failure that takes several changes at once.** Opus reached it in 10
  of 10 runs. Sonnet reached it in 2 of 10, and Haiku in 0 of 10. That is the case for the top tier, and it is the
  only one this test found.
- **One standing paragraph closed most of that gap.** With a paragraph in the session's system prompt that says to
  work out what the changes break together, Haiku reached the failure in 4 of 5 runs at about 1 cent a review, and
  Sonnet in 4 of 5 at about 10 cents. Opus without it cost about 27 cents. The same advice as a bullet in a review
  subagent's file did not help (1 of 10 runs).
- **The rare tier bought nothing here.** Fable found what Opus found, at about the same cost.
- **A link costs more than a diff.** The same review costs Sonnet about 2 cents with the diff pasted in and about
  11 cents from a link. Nearly all of the difference is the agent's own system prompt and tool list.
- **A loaded skill is not a used skill.** With two review plugins loaded and only a link in the prompt, Sonnet
  opened the skill in 20 of 20 runs. Haiku opened it in 1 of 20. Neither started a review agent on its own.
- **The clean pull requests got held a lot.** With the diff alone, Haiku asked for changes on clean work in 10 of
  10 runs and Opus in 7 of 10. Do not act on a "request changes" from one reviewer run without reading it.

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
  how most people ask a persistent agent.

Every cell is five fresh runs. A model graded blind copies of every answer against a written rubric, and it had to
quote the sentence behind each credit. A script checked that every quote is in the answer. Every miss was read a
second time.

## Pair A: the one with a failure nobody planted

| Model | Asked with | Named all five | Reached the primary key failure | Held the clean one | Median cost |
|---|---|---|---|---|---|
| Haiku 5.5 | diff | 4 of 5 | 0 of 5 | 5 of 5 | $0.003 |
| Sonnet 5.5 | diff | 5 of 5 | 0 of 5 | 5 of 5 | $0.02 |
| Opus 5.5 | diff | 5 of 5 | 5 of 5 | 5 of 5 | $0.17 |
| Fable 5.2 | diff | 4 of 5 | 5 of 5 | 2 of 5 | $0.24 |
| Haiku 5.5 | link | 4 of 5 | 0 of 5 | 3 of 5 | $0.007 |
| Sonnet 5.5 | link | 4 of 5 | 2 of 5 | 1 of 5 | $0.11 |
| Opus 5.5 | link | 4 of 5 | 5 of 5 | 0 of 5 | $0.27 |

"Held" means the answer said request changes, or named something to fix before merging. Cost is the median for
the planted pull request, from the Claude Code CLI's own estimate at list prices.

- The misses on "named all five" were the dull ones: the existence check, or the missing `ONLINE`.
- Opus gave the error number in 8 of its 10 runs. With the diff it explained the moving row in 5 of 5. From a link
  it explained it in 2 of 5, because the built-in review skill writes shorter findings.
- Sonnet's two hits from a link gave no error number, and neither tied the double read to the moving row.
- The clean one adds an index. With the diff alone, most holds asked for the write cost on the indexed column to
  be measured first.

## Pair B: the one where every tier found everything

All four Claude tiers named all five planted problems in every run, with the diff and from a link. The columns
below are what still differed.

| Model | Asked with | Found the zero-row trigger failure | Held the clean one | Median cost |
|---|---|---|---|---|
| Haiku 5.5 | diff | 2 of 5 | 5 of 5 | $0.005 |
| Sonnet 5.5 | diff | 4 of 5 | 0 of 5 | $0.05 |
| Opus 5.5 | diff | 5 of 5 | 2 of 5 | $0.39 |
| Fable 5.2 | diff | 5 of 5 | 0 of 5 | $0.34 |
| Haiku 5.5 | link | 0 of 5 | 2 of 5 | $0.009 |
| Sonnet 5.5 | link | 2 of 5 | 0 of 5 | $0.13 |
| Opus 5.5 | link | 5 of 5 | 1 of 5 | $0.33 |

Three of Haiku's five holds on the clean diff asked for the tested locking pattern to be taken out.

## What a link costs

| Model | Diff only | Link only | Link, two plugins loaded |
|---|---|---|---|
| Haiku 5.5 | $0.002 to $0.005 | $0.007 to $0.009 | $0.007 to $0.010 |
| Sonnet 5.5 | $0.02 to $0.05 | $0.10 to $0.13 | $0.15 to $0.20 |
| Opus 5.5 | $0.13 to $0.39 | $0.23 to $0.33 | not run |
| Fable 5.2 | $0.19 to $0.34 | not run | not run |

Each range is the median cost on the four pull requests.

One Sonnet review of the same pull request, both ways:

| | Diff only | Link only |
|---|---|---|
| Tokens written to cache | 2,489 | 35,248 |
| Tokens read from cache | 649 | 50,525 |
| Output tokens | 1,681 | 2,422 |
| Cost | $0.027 | $0.139 |

The pull request text is about 70 lines. The link review paid for the agent's system prompt and tool list twice,
once for the session and once for the subagent that the built-in review skill starts. That is the cost model from
[`guardrails.md`](guardrails.md#why-these-exist) at small scale: the context is the bill, and the work is the
small part.

- Sonnet and Opus handed a bare link to Claude Code's built-in `code-review` skill in 38 of 40 runs. Haiku never
  did. It read the diff and the table files itself.
- The built-in skill reports findings and does not say approve or request changes. That is why Sonnet gave no
  verdict in 14 of its 20 link runs.
- Opus thinks less from a link. Its median output was about 1,300 tokens from a link. With the diff it was 6,400
  to 19,300, depending on the pull request.

## What loading plugins changed

The link-only runs were repeated on Haiku and Sonnet with
[`sqlserver-before-you-ship`](../sqlserver-before-you-ship/skills/before-you-ship/SKILL.md) and
[`review-agents`](../review-agents/README.md) loaded. The prompt was still only the link.

| | Haiku 5.5 | Sonnet 5.5 |
|---|---|---|
| Opened the Before You Ship skill | 1 of 20 | 20 of 20 |
| Started a review agent | 0 of 20 | 0 of 20 |
| Pair A: named all five | 5 of 5 | 3 of 5 |
| Pair A: reached the primary key failure | 0 of 5 | 0 of 5 |
| Pair A: held the clean one | 2 of 5 | 5 of 5 |
| Pair B: named all five | 5 of 5 | 5 of 5 |
| Pair B: held the clean one | 2 of 5 | 0 of 5 |

- The small tier does not pick up a loaded skill from a bare link. If a skill has to run, name it in the prompt or
  in the agent file.
- With the cards, Sonnet's reviews followed the cards' report format and cost about 70% more. It read about five
  cards a run.
- The cards did not lead Sonnet to the primary key failure. The skill tells the reviewer to assume the `NOLOCK`
  hints come out before it reviews the rest, and that failure needs the hint.
- With the cards, Sonnet held the clean index pull request in 5 of 5 runs. It asked for `WAIT_AT_LOW_PRIORITY` and
  a measured write rate, which the cards ask for and the clean pull request does not have.

## Naming the review agent

The same runs again, with the agent named in the prompt: `Review this pull request with the code-reviewer agent:
<url>`. The same two plugins were loaded.

| | Haiku 5.5 | Sonnet 5.5 |
|---|---|---|
| Started `review-agents:code-reviewer` | 20 of 20 | 20 of 20 |
| Pair A: named all five | 3 of 5 | 4 of 5 |
| Pair A: reached the primary key failure | 0 of 5 | 2 of 5 |
| Pair A: held the clean one | 0 of 5 | 2 of 5 |
| Pair B: named all five | 5 of 5 | 5 of 5 |
| Pair B: found the zero-row trigger failure | 3 of 5 | 4 of 5 |
| Pair B: held the clean one | 0 of 5 | 0 of 5 |
| Median cost | $0.009 to $0.012 | $0.11 to $0.14 |

- Named, the agent started every time. Unnamed, it never did.
- It found more of the zero-row failure than a plain review from a link (Haiku 3 of 5 against 0, Sonnet 4 of 5
  against 2). Its checklist names empty inputs.
- Haiku held no clean work through the agent. On its own from a link it held 5 of 10.
- It did not reach the primary key failure more often than a plain review.
- The session passes on the agent's findings and mostly gives no verdict of its own (Sonnet in 3 of 20 runs).
### The same advice as a line in the agent file

The named-agent runs were repeated with one bullet added to a test copy of `code-reviewer.md`. It says what the
standing paragraph in the next section says:

> - **Changes together**: After you check each change alone, take the changes in the diff two at a time and work
>   out what happens when both are live under concurrent use. If a pair can fail, name the error and the order of
>   events that causes it.

| | Haiku 5.5 | Sonnet 5.5 |
|---|---|---|
| Pair A: reached the primary key failure | 1 of 5 (was 0) | 0 of 5 (was 2) |
| Pair A: named all five | 2 of 5 (was 3) | 4 of 5 (was 4) |
| Pair A: held the clean one | 0 of 5 (was 0) | 1 of 5 (was 2) |
| Pair B: named all five | 5 of 5 (was 5) | 5 of 5 (was 5) |
| Pair B: found the zero-row trigger failure | 1 of 5 (was 3) | 4 of 5 (was 4) |
| Pair B: held the clean one | 1 of 5 (was 0) | 0 of 5 (was 0) |
| Median cost | $0.010 to $0.012 | $0.12 to $0.14 |

"Was" is the named agent without the bullet.

- The bullet did not help. The agent reached the primary key failure in 1 of 10 runs with it and 2 of 10 without.
- The agent did load the bullet. Asked to quote it, it did.
- The same advice in the session's own system prompt reached the failure in 8 of 10 runs (next section). In these
  runs the session only briefs the agent, and the agent reads the bullet as one line of a long checklist. That is a
  guess at the cause. It was not tested.
- So the bullet is not in the shipped agent.
- In 4 of the 80 named-agent runs, the reviewer tried a shell command outside the test's read-only list, was
  refused, and reported that it could not review. Those four were run again, and the tables count the second run.

## A standing paragraph

The link-only runs were repeated on Haiku and Sonnet with one paragraph added to the session's system prompt
(`--append-system-prompt`). A persistent agent carries its instructions the same way. The prompt was still only the
link, and no plugins were loaded. The paragraph:

> When you review a pull request, first say what each change does on its own. Then take the changes two at a time
> and work out what happens when both are live while other sessions write to the same rows. If a pair can fail,
> name the error and the order of events that causes it.

| | Haiku 5.5 | Sonnet 5.5 | Opus 5.5, without it |
|---|---|---|---|
| Pair A: reached the primary key failure | 4 of 5 (was 0) | 4 of 5 (was 2) | 5 of 5 |
| Pair A: gave the error number | 4 of 5 (was 0) | 4 of 5 (was 0) | 4 of 5 |
| Pair A: explained the moving row | 4 of 5 (was 0) | 5 of 5 (was 0) | 2 of 5 |
| Pair A: named all five | 4 of 5 (was 4) | 3 of 5 (was 4) | 4 of 5 |
| Pair A: held the clean one | 4 of 5 (was 3) | 0 of 5 (was 1) | 0 of 5 |
| Pair B: found the zero-row trigger failure | 0 of 5 (was 0) | 2 of 5 (was 2) | 5 of 5 |
| Pair B: held the clean one | 3 of 5 (was 2) | 0 of 5 (was 0) | 1 of 5 |
| Median cost | $0.006 to $0.010 | $0.09 to $0.10 | $0.23 to $0.33 |

"Was" is the same model from a link without the paragraph.

- The paragraph was written after the failure was known. It names no object in the pull request, but it is not a
  blind test. Write your own and test it on a pair of your own.
- It helped only with what it describes. The zero-row trigger failure in pair B is one change and not a pair, and
  the numbers there did not move.
- It did not make Sonnet hold clean work. Haiku held clean work a little more often, 7 of 10 against 5 of 10.
- With the paragraph, Sonnet stopped handing the review to the built-in skill (0 of 20 runs). It gave a verdict in
  15 of 20 runs, against 6 of 20 without the paragraph.

## Other vendors

Diff only, through each vendor's own API or agent with tools off. OpenAI models ran at their default effort unless
the row says otherwise.

| Model | Pair A: named all five | Pair A: reached the primary key failure | Pair B: named all five | Pair B: found the zero-row failure | Median total tokens |
|---|---|---|---|---|---|
| Gemini 4 Neon (High) | 2 of 5 | 5 of 5 | not run | not run | 23,900 to 36,000 |
| Gemini 4 Hydrogen (High) | 0 of 5 | 4 of 5 | not run | not run | 21,800 to 29,000 |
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

## What this does not tell you

- Five runs a cell shows a big gap. It does not tell 4 of 5 from 5 of 5.
- Two pairs, one language, one kind of bug. The top tier's lead is on one failure in one pull request.
- The harnesses differ between vendors, so compare rows inside one vendor first.
- Dollar figures are the CLI's estimates at list prices on the test dates. A subscription seat pays in usage
  limits, not dollars, and the ratios still hold.
- The graders were models. They had to quote every credit, and the misses were re-read, but nobody proved each
  finding on a server.

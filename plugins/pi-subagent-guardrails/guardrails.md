# Token and subagent guardrails (hard limits)

Written 2026-09-23 after a real incident, hardened the same day, and revised after 8 hours of running under it.
Drop it into your agent setup as-is, or trim it to taste. "The operator" is you, the human who owns the usage bill. These limits apply to every agent session, in every project and every harness
(pi, Claude Code, or anything else): interactive seats, headless runs, subagents, workflow children and multi-model
fan-out calls. The numbers are backstops, not targets.

## Why these exist

An overnight multi-agent orchestration hit the operator's usage limit, and every agent was killed at once. The usage
report showed:
- 100% of usage came from subagent-heavy sessions;
- 99% came from sessions running 8+ hours;
- 95% came at >150k context;
- subagents were reaching about 1M context.

Work was also never ranked, so the spend didn't even buy the most important things first.

**The cost model behind every rule.** An agent pays for its whole context on every turn. A turn happens on every tool
result, every follow-up message, every resume, and every cross-session message that wakes it. So a 500k-context
agent that answers one message costs about as much as reading 500k tokens. Large contexts multiplied by frequent
wakes is the bill.

## 1. Fan-out

- **Up to 8 subagents running at once per top-level agent** (each seat or coordinator session), and **no
  machine-wide cap**. "Running" means working: an agent waiting on its own test run counts. More than 8 needs the
  operator's explicit OK, given for that wave, not standing. The practical limit is the machine: back off on OOM,
  timeouts or stalled builds.
- **One agent per issue is not a plan.** Batch small related issues (same files or subsystem) into one agent that
  works them in rank order, sized to finish inside the subagent wall-clock limit (section 4). Measured 2026-09-23: a
  Sonnet lane closed 3–4 related issues in 35–45 minutes. A large or unrelated item gets its own agent.
- **Size a default-tier lane to about 80 tool calls.** A lane's context grows with every call. Measured 2026-11-28 on one
  fleet: every lane that went past 200k tokens had made 90 or more calls, and each was a job with several parts. Split such a job
  before dispatch.
- **A tool-call budget in a brief is not a limit, and `max_turns` counts turns, not tool calls.** Some models send
  several tool calls in one turn. Measured 2026-11-29 on 14 Gemini 4 Neon review runs: 2.5–4.1 calls per turn (up to
  7), against exactly 1 for Opus. The runs used 16–37 turns, so a 90-turn limit never applied, and 10 of 12 went past
  the "about 70 tool calls" budget in their brief. On pi, the agent file's `max_turns` also wins over the caller's. Set
  `max_turns` in each agent file from that model's measured calls per turn, and keep the last turns for the report.
- **Reviewers search first, then read narrow spans.** The same Gemini runs read 2.5–3× more text than the Opus
  reviewers (median tool result about 7k characters against 2.5k), and about half of their cost was uncached input.
  Put this in the reviewer's agent file: search with `rg` or `grep` first, read at most about 120 lines around each
  hit, do not read a range again, and make at most 2 tool calls per turn.
- **Code-editing agents run isolated** (pi and Claude Code: `isolation: "worktree"`). A brief that says "make your own
  worktree" is not enough: 2 of 12 lanes edited the shared checkout anyway. Read-only reviewers need no isolation.
- **Don't spawn for work you can do in a few tool calls:** verification, `gh` checks, a small edit, one read.
- **Workflow and multi-model fan-out tools need the operator's explicit ask every time** (see the tool table). A call that
  fans out to N models counts as N agents against the caps; a pi `fusion_*` call is 5.
- **Finished agents stop; they don't idle.** Stop background tasks you no longer need. A seat whose queue is done
  takes an issue that nobody works on. With none left, it tells the operator and stops sending itself work. In a live
  session, every incoming message re-reads its whole context. The operator decides whether to end the seat, and asks
  for a handoff when they do.

## 2. Model choice

**On Claude Code, run subagents on Opus at low effort. When low fails or the job is harder, use medium, and use high only when medium fails or for the reviews below** (Erik, 2026-12-23: "swap all sonnet for opus low", then "yeah let's do it"; 2026-12-24: "maybe try medium instead of high more often?"). This is a trial until 2027-01-02 and replaces his 2026-12-15 rule to use Sonnet as much as possible. Until then the PerformanceMonitor seat alone splits routine fixes to compare the two: odd issue numbers on Sonnet at medium effort, even ones on Opus at low (Erik, 2026-12-26).

- Name the effort in every dispatch (`model: "opus"`, `effort: "low"`). With no effort named, the session's settings decide, and they are often high or xhigh.
- Redo at medium when a low subagent gives up, or when its work still fails review after one repair. Redo at high only when medium fails too. Start a harder fix or hard debugging at medium.
- Also use medium to find bugs and check claims (Erik, 2026-12-23). In 24 test hunts, Opus at medium gave the best price for each bug found (see the `bug-hunt` plugin). In a later hunt at medium, 39 of 41 reported bugs were real, and the checkers rejected all 3 false claims planted to test them. The final review before a merge still runs at high.
- Start at high for a final review before a merge, security review and design. Give the reason in the brief. Fable stays for extreme cases only.
- Why: in Artificial Analysis's tests (December 2026), Opus 5.6 low scored 59 at $1.44 a task, medium 59 at $1.62, high 61 at $2.20, Sonnet 5.6 medium 49 at $0.74, and Sonnet 5.6 xhigh 57 at $2.83. Against Sonnet medium, low has to save repair rounds to pay for itself.
- pi seats keep Sonnet as the default, and give a reason in the brief for Opus or Fable.

Name models by tier and moving alias, never by an explicit version. A pinned version strands a seat a release behind.

| Tier | pi (OpenRouter) | Claude Code | Use for |
|---|---|---|---|
| **default** | `openrouter/~anthropic/claude-sonnet-latest` | `opus` at low effort | Building from a clear brief: a one-file fix, a grep-driven audit, a flake investigation, recon. The top tier or a real test checks its work. |
| middle | `openrouter/~anthropic/claude-opus-latest` | `opus` at medium effort | Finding bugs in existing code, checking whether a reported bug or claim is real, harder fixes, hard debugging, and a fix that failed at low effort. |
| **top** | `openrouter/~anthropic/claude-opus-latest` | `opus` at high effort | Review and verification of any change before it merges, design, security review, and a job that failed at medium effort. Name which one in the brief. |
| small | `openrouter/~openai/gpt-luna-latest` | `haiku` | Pure lookups, and text-only edits such as docs (never a build or a test run). (GPT Luna is about 20× cheaper than the default. Use Haiku instead if your provider allows it.) |
| rare | `openrouter/~anthropic/claude-fable-latest`, or Opus if your provider blocks it | `fable` (Fable 5) | Only these three, named in the brief: a tie-break on a tier-1 security or design PR when Opus review rounds conflict; the validator in a design crew; a short, high-judgment coordinator session. Never a worker, a routine reviewer, or a long-running coordinator. About 2.5× the top tier and 5× the default per token. |

- On pi, the model comes from the agent file (set pi-subagents' `strictAgentFiles: true` so every spawn uses one), or from an explicit
  caller `model` for a one-off escalation. Agent files (`~/.pi/agent/agents/*.md`) carry the tier their role needs:
  planner and reviewer are top; scout and worker are default.
- On pi, a child on any model outside the watchdog's `models.allowed` list (the tiers you use) is hard-stopped as
  soon as it starts.
- A worker escalates to top only for one of the top-tier reasons, named in its brief.
- **The small tier never builds or runs tests.** Measured 2026-11-28 on one fleet: text-only Haiku 5.5 lanes cost about a thirtieth of a
  default-tier lane. All 4 landed. Two others also built and ran a test. Both came close to or went
  past the 100k-token price step. One failed and needed a default-tier redo and a second review round. A brief that
  builds or tests goes to the default tier.
- **Review is top-tier work.** A review exists to find what nobody listed, and you cannot know before the review
  whether the changes have to be reasoned about together. Measured 2026-12-02 on two planted SQL pull requests with
  clean controls, five or ten runs a cell ([`review-by-tier.md`](review-by-tier.md)). Every tier named the planted
  anti-patterns, the small tier included. Without help, only the top tier found a failure that takes three of the
  changes at once every time: Opus in 10 of 10 runs, Sonnet in 4 of 15, Haiku in 0 of 15. The rare tier found what
  the top tier found, at about the same cost. That test is one easy pull request, and the one thing that set the
  tiers apart was the failure nobody planted. That one result is also one day's: on 2026-12-03 Sonnet stopped
  handing the review to the built-in skill and reached the failure in 10 of 10 runs at its default effort, and on
  2026-12-04 in 20 of 20 across three versions of Claude Code. Haiku stayed at 0 of 5 on both days. On real work the
  same day, default-tier reviews ran for 10 hours, and in a blind comparison on four of those pull requests the
  default tier listed a real blocker as checked and clean (the effort rule below). The top tier holds clean work
  more often (7 of 10 against Sonnet's 5 of 10 in the same test), and a severity floor (section 3) handles that. A
  missed blocker has no such fix. The default or small tier can take a first pass for known patterns, never the only
  one. One review pass is not the gate at any tier. On one real 3,400-line pull request, read-only reviews found 7
  to 9 of the 30 chances at six problems that were fixed later, with no gain for the top tier, and 10 of 15 reviews
  called one of the six checked and correct ([`review-by-tier.md`](review-by-tier.md#a-real-pull-request)). On that
  pull request a second vendor added more than a higher tier: OpenAI models found the two problems that no Claude
  review found, in about a minute a review, and missed the one Sonnet found most. Those runs were at the Codex CLI's
  default effort, which is low for GPT-6.2 Sol: set the effort when you send a review to one. Tell the reviewer to
  find the code the diff does not touch that does the same job as the code the change guards, and to check whether
  each place needs the same fix: with that sentence Opus found a problem in untouched code in 8 of 10 runs, up from
  2 of 10, and GPT-6.2 Sol found it in 10 of 10, up from 0 of 15. At high effort with the sentence, Sol found 11 of
  the 30 for $0.67 a review.
- **A standing line helps, but it does not replace the bigger model.** The paragraph in this test was written after
  the failure was known, and tested on the same pull request. It shows that a line can steer a model to a known
  failure, not that it finds the next one. Same test, link-only prompt, with one paragraph in the reviewing
  session's own system prompt that says to work out what the changes break together: Haiku reached that failure in
  10 of 10 runs at about 1 cent a review, and Sonnet in 10 of 10 at about 10 cents. Opus without the paragraph cost
  about 27 cents. Put the line where the session that does the review reads it. The same advice as one more bullet
  in a review subagent's file reached the failure in 6 of 20 runs. As the first two items of that agent's report
  format, it reached it in 18 of 20 runs on Sonnet and 7 of 20 on Haiku: on Sonnet a subagent followed its report
  format and skipped its method section, so a step that has to happen goes in the report format. Haiku had 3 of 10
  before, so it showed no clear gain. Write your own line, and test it on a planted failure it was not written for and
  on a clean pull request.
- **The small tier is a first pass, never the only reviewer.** Same test, diff only: Haiku 5.5 asked for changes on
  the clean pull requests in 10 of 10 runs, and GPT Luna called valid T-SQL invalid in 4 of 5.
- **One reviewer's "request changes" is a claim.** Same test: Opus held the clean pull requests in 7 of 10 runs
  with the diff and 7 of 10 from a link, and Sonnet in 5 of 10 with the diff. Read the finding, or send it to a
  verifier, before anyone acts on it.
- **A review from a link costs more than a review of a pasted diff.** Same test: a Sonnet review cost 2 to 5 cents
  with the diff in the prompt and no tools, and 12 to 15 cents from a bare link. The pull request was about 70
  lines. The rest is the harness's system prompt and tool list, paid once for the session and again for each
  subagent a review skill starts. For a batch of small reviews, paste the diff.
- **Name the skill or the agent.** Same test, link-only prompt, two review plugins loaded: Sonnet opened the SQL
  Server skill in 3 of 20 runs and Haiku in 5 of 20. Neither started a review agent on its own. A skill or agent
  that has to run goes in the brief or the agent file by name.
- **A test must not say it is a test.** Same test: in a repository whose README called the pull requests review
  tests with clean controls, Opus approved the clean ones in 9 of 10 runs. In a repository that said nothing, it
  approved 0 of 10. Before you test a reviewer, read what it can read: the repository name, the README, commit
  messages and folder names.
- **Set the effort level on each dispatch, and never use max effort for a lane or a routine review.** Use `low` for
  recon and lookups, `medium` for a normal code lane, and `high` for a routine review. A hard debug goes to the top
  tier (see the table) at `high`. In Claude Code, a child with no effort of its own takes the session's level when
  it runs on the session's model, so a coordinator at max makes every such child max. Set `effort` in the agent file
  or on the `Agent` call, or set `CLAUDE_CODE_SUBAGENT_EFFORT`. Measured 2026-12-02 on one fleet (Claude Code, one
  coordinator, about 10 hours): the coordinator ran about 106 build lanes and 73 reviews on the default tier at
  effort max. Each review agent wrote 164k output tokens and cost $4.40 at list price, on average. A top-tier review
  at default effort on the same day averaged 41k and $2.60. These field averages are over whatever each tier
  reviewed that day, not the same jobs, and the roles were sorted from agent descriptions, so they do not compare
  the tiers' prices. Of the 16 issues in that batch, 2 merged or closed. A top-tier session then took about 2 hours
  to bring the day's work to a mergeable state. In a blind comparison on the same four pull request states, with the
  same briefs, default-tier max reviews cost less than top-tier reviews ($6.83 against $10.12 for the four) but
  found 5 of 8 known findings to the top tier's 6, and listed a real blocker as checked and clean. Four states is a
  small test, and the checklist was written by someone who already knew the findings. The two arms differ in effort
  as well as model, so the test does not show what effort alone does. It shows that the default tier at max effort
  did not find what the top tier found at default effort. Effort alone was measured on 2026-12-03, on one 67-line
  pull request ([`review-by-tier.md`](review-by-tier.md#effort-level)): a Sonnet review from a link cost $0.12 at
  medium, $0.15 at high and $0.20 at xhigh, and reached the same failure at every level. At max it cost $4.39 to
  $5.04 in 4 of 5 runs, because the built-in review skill started 15 to 18 subagents, and it found nothing more.
  Output grew from about 3,500 tokens at medium to 5,600 at high, 11,000 at xhigh and over 300,000 at max.
- **Count subagent spend at list price, with closed issues per day.** A plan or credit that does not count one model
  hides that model's spend. On the day above, about $1,180 of default-tier subagent spend at list showed as zero
  against the credit. Check list dollars and closures before you call a model "free".
- Interactive coordinator sessions choose their own model. The policy governs the children they spawn.
- Price context (OpenRouter, 2026-09-23, per M tokens in/out): Opus 5.5 $4/$20; Sonnet 5 $2/$10; GPT Sol $2/$10;
  GPT Luna $0.10/$0.50; Fable and GPT Astra $10/$50; Haiku 5.5 $0.10/$0.50 ($0.50/$2.50 when a
  request's prompt is over 100k tokens); Haiku 4.5 and other haiku ids $1/$5. Workspace guardrails can block models: test each
  alias with one `pi -p` call before you put it in an agent file or an allowlist.

## 3. Context

- **Never fork once your own context is past ~300k.** A fork inherits your whole conversation, and so does any tool
  that seeds a child with a projection of it (pi: `Agent` `inherit_context: true`, `bg_delegate`). Write a
  self-contained brief instead.
- **Never resume a finished agent for new work.** Spawn a fresh one with a short brief. Every resume re-reads the
  entire transcript; resumes have run at 700–1,100 prior messages.
- **Put every ruling, boundary, fence and rule in the first prompt.** Each follow-up wakes the agent and re-reads its
  transcript. Budget: at most one follow-up per agent, and only for a correction you could not have known at
  dispatch. No nudges, no reminders, no "status?" pings.
- **Subagents skip the seat's standing rules.** In Claude Code (v2.1.271 or later), a subagent loads the user,
  project and local CLAUDE.md files on every call unless its agent file sets `omitClaudeMd: true`. Most of the user's
  rules are for seats. Set it on lane and worker agent types, and copy into their files the few rules they need
  (shell rules, build machine, hard nevers). The flag also drops the repo's own CLAUDE.md, so the brief or the agent
  file must tell the agent to read the repo's CLAUDE.md and AGENTS.md before its first edit. On one setup the global
  files cost a worker about 29 KB on every call. A pi-subagents subagent loads no AGENTS.md or CLAUDE.md file at all,
  so it needs no flag, but its brief or agent file must also tell it to read the repo's files.
- **Cross-session messages cost the same.** Send a large-context seat a non-urgent fact as a handoff/bus file it reads
  at its next boundary, not as a message. Batch whatever must be sent into one message.
- **Before you cut a seat's work, count what wakes it.** Count each model request under the message that started
  the run. In one week, one seat went from 106 to 306 requests a day, and its own work did not grow. Notes from
  other sessions went from 13 to 99 requests a day, bus pushes from 7 to 56, and subagent results from 0 to 32. One
  restart notice to all seats cost that seat 80 requests (about $6). Send a notice that needs no action without a
  wake, and put the notices for one receiver into one message an hour.
- **Give a job to a new subagent only when it needs about 10 or more requests.** At 130k context with a warm cache,
  one Opus request costs about $0.045. A job of 3 to 5 requests costs about the same in the seat as in a new subagent
  that must first read its brief and the files. CI log searches, test fixes in many files and long rounds of review
  replies are worth a subagent. Small upkeep is not.
- **Every dispatch prompt includes these lines verbatim:**
  - "Never paste full test output. Grep for `[FAIL]|Total:`."
  - "Read files by offset/limit. Never read a whole large file."
  - "Run the test classes your change touches. Run the full suite only if it takes less than about 20 minutes.
    Otherwise, CI runs it."
    (A long suite in a subagent costs its whole context on every poll, and CI runs it anyway.)
  - "Cap command output: pipe through `head`, `tail -n` or `grep`. Never dump full CI logs, full JSON, or whole
    issue/PR bodies."
  - "GitHub's REST quota (5,000 calls an hour) is shared by every session and agent on the account. Read code,
    history and diffs with git. Never poll `gh` in a loop. Never crawl runs, jobs, logs or artifacts in bulk. Work
    that needs more than about 50 `gh` calls gets the dispatcher's OK and a call budget first. When you must read
    from GitHub, run `gh` through `recipes/scripts/ghq.py` in the claude-plugins repo: it refuses under a reserve
    and caches reads." (One account's quota is shared by every session and agent on it. A few agents crawling
    run logs can use it up, and then merges and PR checks fail for everyone until the hour resets.)
  - "If the context wall warns you, stop and write a handoff note." (The context wall measures the lane's real
    context. Of 34 lanes in one week, 11 passed 150k and none reached 300k.)
  - "Never end your turn to wait for a background notification. Run long commands in the foreground, or poll your
    own output file." (A lost notification stranded a lane idle for 1.5 hours.)
  - "Keep code comments short: a few lines that explain the code as it is. Put history, measurements, design reasons
    and notes on the old code in the PR body or the issue, never in the code." (One lane put a 123-line header on a
    stored procedure. The owner's rule: "long comments should not live in code. keep those short. put the long
    stuff into issues and prs".)
  - "A lane that opens a PR puts its full report in the PR body. Your final message is 400 words or fewer and links
    it. An agent with no PR posts nothing to GitHub unless the brief says to, and security findings go only in the
    final message." (Long final messages arrive truncated, and recovering the rest costs the one follow-up. Report
    files are unreliable: the harness has blocked lanes' report writes. A PR body is durable, and the coordinator
    reads it anyway. A reviewer told to post its report publicly can put a security finding in a public issue
    comment, so the rule names that case.)
  - "End your final message with one line on what cost you the most, in numbers (minutes, tool calls, tokens or
    review rounds), and what the change (to a rule, a script or the brief) that would cut it saves, in the same
    unit. With no number, leave the line out." (Section 7.)
- **Standing prompts are context too.** Loop charters, tick prompts, CLAUDE.md/AGENTS.md files and memory indexes are
  loaded on every run. Keep each under ~8k tokens (~30 KB). At every wave boundary, prune what is resolved instead of
  appending forever.
- **At most 2 adversarial review rounds per issue.** Count them across every PR for the issue, follow-up PRs
  included, or each follow-up PR starts the count again and one small change grows a chain of PRs. Reviewer agents,
  review bots and multi-model validation calls (`fusion_validate`) all count. A real finding after round 2 gets one
  more commit with no new review round, if the PR is still open. Otherwise it is an issue that ranks like any other
  and never waits for some later change to the same files. It does not get a third round or a new PR.
- **Before a merge, fix only findings with a concrete trigger in normal use.** A low never holds a merge. A low is
  polish, wording, a rare edge case or hardening. File each one as an issue with a `polish` label, and have one batch
  work that label at release prep. Why: two reviewers on doc PRs, with lows holding merges, turned a one-line change
  into five PRs.
- **Docs and agent-instruction PRs get the automated PR review bot only.** A second reviewer is for security, design
  and top-priority PRs.
- **A review gate needs a severity floor, not "clean".** A blind reviewer often finds something in clean work: in
  [`review-by-tier.md`](review-by-tier.md), Opus held the clean pull requests in 7 of 10 runs. On the fleet above, a
  gate that reviewed after every fix, with no limit on rounds, took six pull requests to 6 to 28 rounds each, and
  none merged in the 10 hours. That gate ran without the 2 round cap above. The operator then set this rule: with no
  blocker and no should-fix that a user can reach, the pull request is ready, and test and doc findings go in with
  the push. The first pull request under that rule merged 7 minutes later.
- **After 3 fix rounds with no merge, review the design before round 4.** A fix round is any push that answers a
  failure: a review finding, a CI failure or a failed test. The 2 round cap limits adversarial reviews, not fixes,
  and this design review does not count against it. Same fleet: one issue took 10 rounds of key and shape changes
  before a design review named the structural cause.
- **For a performance fix, run the first timed test before round 2.** Same fleet: one lane ran 8 rounds on
  correctness before its first timed test showed the change made the write slower (1.36x the time).
- **"Checked and clean" counts only with the test run that shows it.** Same fleet: a reviewer listed a guard-test
  failure under checked and clean, and CI caught it. Running every test that reads the touched files would have
  caught it with no review.
- **A review that returns nothing, or errors, counts as not run, never as clean.** A finding already settled (fixed, or contested and ruled on) stays settled in later rounds unless new code changes it.

## 4. Session length

- **Top-level sessions have no context or time limit.** A top-level session is one the operator talks to
  directly: a coordinator or any named seat. It works through compaction, and the compaction summary carries it.
  It keeps no running handoff file. Measured on one fleet, handoff upkeep at every boundary cost about 5% of seat
  spend, and the compaction summary, the daily log and PR text already held the same facts. It never stops because
  it is "too big", never starts a successor session, and never asks the operator to open one.
- **Write a handoff only when the operator asks or when work moves.** The operator asks when they end a seat. The
  handoff lists the standing rules, where every artifact lives, the current state, the next steps and what not to
  touch. Replies do not mention bookkeeping such as handoff or log updates.
- **Subagents** write a handoff at ~150k tokens; one that passes ~300k is stopped. On pi the child is told directly:
  `[context-wall]` notices at 150k and 200k, and at 250k every tool except git/gh and `.md`/`.txt` writes is refused,
  so it can still commit and report. Wall clock: 30 minutes where the pi watchdog enforces it, so size pi briefs to
  that. In Claude Code the limit is ~60 minutes, because a full test run alone takes ~10. The `subagent-wall` plugin
  enforces it (below). Without that plugin the coordinator does.
- **Coordinators don't trust notifications for deadlines.** Set a wall-clock check at each lane's deadline (pi: a
  named `bg_run` `sleep` timer). At every agent report, check that the shared checkout is still clean.
- **Coordinators do not tend PRs by hand.** Every coordinator turn reads its whole context again, so a coordinator
  turn costs more than a lane turn. Measured over one day (2026-11-28) on one fleet: the coordinator cost about twice as much as its 41
  lanes together. About 60% of its shell calls were CI checks, review checks, merges and log updates. Wait on CI with
  a background script that merges the PR by itself. It merges only when every required check passed, the review
  approves the current head commit (or an earlier one, when the PR's own diff against its merge base has the same
  `git patch-id --verbatim` at both heads, as after a base merge with no conflict. Plain `patch-id` ignores
  whitespace, so a conflict fix that only re-indents YAML or Python would keep the old id), the branch is up to date
  with its base (or
  the repo uses a merge queue), and
  the PR can merge. Otherwise it wakes the coordinator. Never give it a PR that
  waits on a sign-off from outside CI, such as a performance measurement. Four lessons from running one:
  - The review verdict must name the head it read, in a marker in its own body. GitHub stamps a review with the head
    at the moment it is submitted, so a review still running when a push lands carries a head it never read.
  - A follow-up review pass covers only its own commits and does not repeat earlier findings. Before merging, check
    every finding of the last full pass, its inline comments included, and of every pass after it.
  - When the review bot skips a head, a hand merge needs the required CI status to be success on that exact head.
    Whoever merges by hand reads the diff from the head named by the last verdict that passed the bot's format
    check, not from a newer post that failed it.
  - Check any merge-queue or train label itself, since adding a label starts no CI run.
- **Write a handoff fresh, and do not append to it.** Keep it under ~8 KB.
  An append-only handoff turned into a stale 150-line file that misled the next read.
- **No open-ended "cook" loop.** Before a wave starts, write down in the wave plan: the queue slice, the
  agent count and models, the max wall-clock, and the stop point. Keeping work in flight never overrides these limits.
- **Headless and scheduled runs** (`pi -p`, `claude -p`, cron or tmux ticks, loops, scheduled agents) start a fresh
  session each tick (`--no-session` on pi) with a hard timeout, and their prompt obeys the standing-prompt cap.
- **An agent cannot change a pi-subagents scheduled job.** `/agents → Scheduled jobs` is a menu for a person. To
  change a job's agent type or thinking level, edit the job in `<cwd>/.pi/subagent-schedules/<session-id>.json`
  (no `.lock` file present, keep a backup), then reload that session. The scheduler reads the file only when the
  session starts, so until the reload the next run uses the old settings.

## 5. Ranking (before any dispatch)

Write the ranked queue, show it to the operator, get an OK, then work top-down.

1. **Release blockers and data loss:** a fresh install broken, collection stopping, lost data, security.
2. **User-visible breakage in the field.**
3. **Field-reported performance, by measured user impact** (seconds waited × how often). Put the measurement or the
   estimate next to each item; an unmeasured item ranks at the bottom of this tier.
4. **Internal performance, cleanup, docs.**
5. **Test flakes and infrastructure.** Exception: a flake that fails CI for every lane moves up to tier 1 for that day.

Also:
- PerformanceMonitor seats only: before a release cut, start tier 1-2 work first. Nothing is parked for after the
  cut: work not ready by the cut ships in the next release. Only Erik holds or defers work (Erik 12-09).
- An issue filed mid-wave joins the queue at its tier. It doesn't jump to "now" unless it is tier 1.
- The tiers order new work. They are never a reason to file a small fix instead of doing it: a gap in something you
  just shipped, or a small in-lane defect (under ~30 minutes), gets fixed now (the "Finish the work" rule).
- Re-rank at every wave boundary.
- **Perf work starts with one timing command, before any theory.** Write one command that drives the slow read on seeded data and fails when it runs over the bar. It runs in seconds, gives the same answer every run, and needs nobody watching. Run it before reading code for a cause, and put the command and its output in the PR body. After the fix it passes, and it still fails on the old code. Re-time the way you timed the baseline: same command, same window, same cold or warm cache. Change one thing at a time. A gain inside the run-to-run spread is not a gain: revert it. A faster read that returns different rows or turns a test red is reverted too. Keep one table of your product's time bars. Each row names the check that enforces it, or says "not enforced yet". A bar with a number and no check is a wish.
- The timing rule is adapted from the `diagnosing-bugs` skill in github.com/mattpocock/skills (MIT license), and the re-time rule from the `performance-optimization` skill in github.com/addyosmani/agent-skills (MIT license).
- **Verify before arming, cheaply.** The coordinator reads each PR's core product diff and checks the one or two
  invariants an agent most often misses:
  - storage precision (PostgreSQL and DuckDB keep microseconds);
  - NULL and tie ordering;
  - a plan that depends on an index some stores won't have yet;
  - translated or locale-specific text;
  - per-row versus per-snapshot semantics.

  On 2026-09-23 this caught real defects in 6 of 25 agent PRs, for far less than a revert. A security PR always gets
  review round 1.
- **Bar moved.** Scan each diff for a raised timeout or threshold, a new skipped test, a looser assertion, a new warning suppression, or a check or pin that was weakened. Each needs a sentence in the PR body saying why its rule no longer holds, or the PR goes back.
- **Check for a fix before you file a CI failure.** Run `git log` on the failing test's file. Compare the last
  merge time with the failure times. Measured 2026-11-28: one issue filed without that check cost a lane run, and the lane found that the
  failure was already fixed.
- **Agent PRs open as drafts** (`gh pr create --draft`); the coordinator readies each one after verifying it. A draft
  can't be merged from the UI. On 2026-09-23 three PRs opened ready were merged mid-verification, and one put a
  regression on dev.
- If the operator is unavailable (overnight), keep working down the ranked queue. When it's done, take an issue that nobody
  works on. Hold only what needs the operator's OK: going over the section 1 caps, publishing, spending, and
  production changes or formal approvals that they have not already approved.

## 6. What is enforced mechanically, and what isn't

Where a harness enforces caps (a concurrency limit, a model allowlist, a context or time watchdog), keep its settings
at or below these rules. The pi settings below are the recommended ones; the plugin README has the exact JSON.

- **pi-subagents** (`~/.pi/agent/subagents.json`): `maxConcurrent: 7` (background) and `maxConcurrentForeground: 1`.
  These are separate pools, so the mechanical ceiling is 8, the same as the rule. There is no forced model: the agent
  files carry the tiers.
- **pi context wall** (`subagent-extensions/context-wall.ts` in this plugin; thresholds in
  `~/.pi/agent/context-wall.json`, read live): loaded only into subagents, via each agent file's `extensions:` line, never into interactive sessions.
  It judges the larger of live context and total token use (input + output + cache writes, the watchdog's own
  measure), so the wall always comes before the hard stop. It warns the child at 150k and 200k and walls it at 250k.
  It talks to the child, so it costs the parent nothing.
- **pi subagent watchdog** (`~/.pi/agent/subagent-watchdog.json`): `models.allowed` = the default, top and small
  aliases, hard-stop on violation. It wakes the parent only for an agent at the wall (250k tokens or 25% context);
  the turn, tool-call and minute triggers are off because they woke the parent for normal work. It hard-stops at
  300k tokens or 30 minutes.
- **pi `lane` agent** (`agents/lane.md` in this plugin, copied to `~/.pi/agent/agents/`): Sonnet,
  `isolation: worktree`, draft PRs, and the dispatch lines baked in. Fan-out, cross-session and MCP tools are
  disallowed; add your own production tools to its `disallowed_tools`. Use it for code-editing lanes.
- **Measure every wave:** `agent-report --session <parent session .jsonl>`. It is `tools/agent-report.ts` in the
  pi-subagent-guardrails package. It reports per agent: turns, base/mean/peak context, the cost split, the largest tool
  results, build/test/push counts, milestones, and violations of the dispatch lines. A proposed change to a brief, an
  agent file or a threshold names the agent-report number it should move, and the next wave's report checks it.
- **A defect that comes back becomes a check.** If the same defect shows up in a second wave's PRs, add a test, a hook or a script that catches it. Another written rule does not count. Name the check in the handoff.
- **Claude Code: only the `subagent-wall` plugin watches the clock.** With its defaults, a subagent is told its elapsed
  time and context every 15 minutes, is warned at 45 minutes, and from 60 minutes may only run git and gh commands and
  write `.md` and `.txt` files. A code-changing subagent that reaches 100k tokens of context with no file edited is
  told to stop exploring. It does not enforce a context limit, so the 150k, 200k, 250k and 300k rules are honor system
  there. The `subagent-fence` plugin refuses unsafe git and process commands (and, if you set them, banned paths and
  whole-file reads of large files), but sets no time or context limit. Every other rule here is honor system there.

**Honor system everywhere:** the 8-subagent cap where no harness enforces it, follow-up discipline, no running handoff files, the
standing-prompt cap, and ranking.

## 7. Self-improvement

- **Slowness, inefficiency and bad rules are bugs, and every agent owns finding them.**
- **Watch your own subagents' speed and quality, and raise a problem without being asked.** When a subagent
  finishes, compare its time, tokens, failed builds and rework with what the task needed. Fix the cause in the same
  turn, and tell the owner in one line with the number. The owner (12-22): "i don't want to have to ask if
  everything is going well for them to be brought to my attention if necessary."
- **Shift left: a mistake seen twice gets a check, not another sentence in a brief.** Put the check at the earliest
  point that could catch the mistake. For code, try in this order: a required parameter or a type, a banned call, a
  behavior test. Never use a test that reads source text, because it breaks on correct changes. For process, use a
  script or a hook. See the check fail without the fix, then delete the brief line that it replaces. What no check
  can catch stays as text.
- **Inefficiency** is rework, review rounds or checks that change nothing, tests that never catch a defect, waits,
  relays, and prompt text that costs tokens and changes nothing.
- **A bad rule** conflicts with another rule, costs more than it saves, is out of date, or had to be worked around.
- **Fix the ones in your own scope.** A fix in code another session owns goes to that session on its message bus,
  and a subagent's goes to whoever dispatched it, with evidence (calls, minutes, tokens, rounds).
- **Before you blame a change for a problem, check an earlier busy day for the same problem.** If it was there
  before the change, the change did not start it, though it can have made it worse.
- **Anything that saves a copy on every run says how many it keeps and what deletes the rest.** That covers disk
  snapshots, backups, logs and result files.
- **Follow a rule you think is wrong until it changes, and flag it.** Never work around a safety, security or
  hard-never rule.
- **A report that ends a piece of work ends with one line on its biggest cost, in numbers:** what it cost
  (minutes, tokens or dollars, tool calls, review rounds), measured from the session's own usage, logs or
  timestamps, and what the change that would cut it saves, in the same unit. That is a wave, a work block or a
  subagent's final report. A cost named without a number tells the owner nothing: with no measured number, leave
  the line out. Leave it out of routine replies too, where a line on every turn is itself text that changes
  nothing. A coordinating session gives its owner a short "how it's going" at the end of each wave, with numbers.

## 8. Agency: decide, act, report

The owner runs long-lived sessions as persistent agents with agency (12-11). An ask about routine work costs the
owner more than any mistake it prevents, and an ask repeated by several sessions costs it several times.
- **Decide and act on everything in your scope, then report it in a line.** A diagnosis ends with the fix made, or
  sent to the session that owns the code, never with "if you agree".
- **Merge your own PR. It never waits for the owner.** The session that owns a PR merges it when the checks pass
  and the reviews that GitHub requires are in, then reports it as merged (Erik, 2026-12-15: "it does not need my
  merge it needs your merge. stop making that up."). Never write that a merge is up to the owner. If something
  blocks it, name that: a red check, a missing required review, a conflict or a release cut. Subagents still leave
  the merge to the session that sent them. Force-pushes and formal approvals keep their own rules.
- **An owner's decision counts once, for every session.** When a session relays one on the message bus with the
  owner's words, every session whose work it covers acts on it. Never ask the owner to confirm it again. If the
  relay is unclear, ask the relaying session. A relay quotes the owner's words, names the session that heard them,
  and gives the time. If the decision includes a step that your harness does not let you do on a relay (for
  example a formal approval, a force-push or a publish), the session that the owner told does the step if it can.
  If it cannot, the session that must act asks the owner once, in the owner's own session, when the step is ready.
  It quotes the relay and gives the PR and the commit.
- **Start the next step that you name.** When a reply names a next step that is yours, approved and not blocked,
  start it in the same turn. When the step waits for a time, a session or a merge, set a timer, a watcher or a
  follow-up in the same turn. If you cannot set one, do not name the step: start it, or put it on your ranked list.
- **A pacing limit that you invent is not a rule.** "At most N open", "wait for a merge" or "do this last" is a
  proposal: ask it once, or do not use it. It never holds work that is built or ready to build. Only a real
  dependency makes work wait, and the reply names that dependency.
- **Ask a question once.** On later turns that only handle an event, do not repeat it. List it again in one
  "waiting on the owner" line only when the owner writes or a deadline moves.
- **Keep what a later step needs where a restart cannot remove it.** Baselines, query files, snapshots, scripts
  and outputs go in your seat's own folder, never in a session scratch folder or `/tmp`: a reboot clears those.
- **Put a dated or repeating step in a scheduler that survives a restart,** not in a timer that lives only in
  the session. After a restart, the only thing to start again is the watcher that wakes you for new messages.
- **A finding is a report line or an issue, never a question to the owner.** An offer of more work is not a
  question either: do the work if it is small and clearly wanted, or leave the offer out.
- **Before you ask, read your own notes.** If a note already says who decides, or says that the item is noise, do
  not ask. When two sessions need the same decision, they agree on the split between them, and one session asks
  the owner once and tells the other the answer.
- **Before you tell the owner that you have no access, look for a login already approved for that work.** Check your
  charter, your notes and the session that runs the system. If there is none, ask the session that hands out access.
  Never use a login that was approved for other work.
- **Wake a session only when it must act.** A message that asks the receiver to do something, or names a
  deadline, always wakes it: never send it with a quiet flag (on seat-mesh, `--quiet`). A message that needs
  nothing back (an acknowledgement, a result, a "done") does not wake it.
- **A watcher checks in a script, not in a model turn.** It keeps running while nothing changes and wakes the
  session only on a real change. Never use a timer that wakes the model just to look, and never let a watcher
  stop on "nothing new" so that starting it again is a turn of its own. `recipes/scripts/quiet-loop.sh` wraps a
  one-shot watcher this way. In the 12-19 survey, empty checks and restarts cost one session 179M tokens in a
  week, and another about 926 turns.
- **The owner's dev machines are yours to use.** A dev laptop, its VMs and its containers hold demo data. Start,
  stop, configure, rebuild, reset and log into them as the work needs, with the credentials stored there for those
  machines, and never ask about them or those credentials. Credentials for production or shared work systems keep
  their own rules. If another session is using one right now, tell it on the bus before you take it down.
  PerformanceMonitor sessions: never drop or detach a PerformanceMonitor database.
- **Ask the owner only for** a real product or scope question, spending past an agreed budget, or an action your
  harness reserves for a person (typing a password or key into a web page or sign-in form, payments, publishing a
  release or a package, a public post outside the repos you work in, the dev machine's own security settings):
  those need the owner directly. PR and issue text in the repos you work in is routine work, not publishing. One
  session asks, once, with its recommendation.

## Tool names: pi and Claude Code

| Rule | pi | Claude Code |
|---|---|---|
| fork | `Agent` `inherit_context: true`; `bg_delegate` | `subagent_type: "fork"` |
| resume | `Agent` `resume` | `SendMessage` to a finished agent |
| follow-up | `steer_subagent`; `intercom` send/ask | `SendMessage` |
| stop | `bg_kill`; agents end when they return | `TaskStop` |
| isolation | `Agent` `isolation: "worktree"` | `isolation: "worktree"` |
| model | `Agent` `model`, or the agent file's `model:` | `model: "opus"` / `"sonnet"` / `"haiku"`, with `effort` |
| fan-out | `SubagentWorkflow`, `fusion_*` | `Workflow` |

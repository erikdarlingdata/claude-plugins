# pi-subagent-guardrails

Token-budget guardrails for multi-agent pi setups. The central fact: an agent pays for its whole context on every
turn, and a turn happens on every tool result, follow-up, resume and cross-session message. Large contexts
multiplied by frequent wakes is the bill. One overnight orchestration that ignored this hit its usage limit and lost
every agent at once: 100% of the usage came from subagent-heavy sessions, 99% from sessions running 8+ hours, and
95% at more than 150k context.

This plugin has three pieces. They work without each other, but they're designed together:

| File | What it is |
|---|---|
| [`guardrails.md`](guardrails.md) | The written rules: fan-out caps, model tiers, context discipline, session length, ranking, and which rules a mechanism enforces. Point your agents at it from `AGENTS.md`. |
| [`review-by-tier.md`](review-by-tier.md) | The measurements behind the review rules in `guardrails.md`: what each model tier found on planted pull requests with clean controls, and what a review cost from a pasted diff and from a link. |
| [`subagent-extensions/context-wall.ts`](subagent-extensions/context-wall.ts) | A subagent-only extension that tells the CHILD its own size and walls it off before the watchdog's hard stop. |
| [`tools/agent-report.ts`](tools/agent-report.ts) | A zero-dependency analyzer that reads subagent transcripts and reports, per agent, where the tokens and dollars went and which dispatch rules were broken. |
| [`agents/lane.md`](agents/lane.md) | A pi-subagents agent type for code-editing lanes: Sonnet, its own worktree, draft PRs, the dispatch rules built in, the context wall loaded, and no fan-out tools. |

Requires [pi-subagents](https://github.com/tintinweb/pi-subagents). The wall's hard-stop backstop is
[`pi-subagent-watchdog`](../pi-subagent-watchdog/README.md), from the same package.

## The context wall

A subagent can't see its own context size, so "hand off at 150k" in a prompt is an honor-system rule. In one audit,
0 of 39 subagents honored it. The watchdog can see the size, but it reports to the **parent**, and each report wakes
the parent's whole context. A parent at 400k that handles two check-ins has spent ~800k tokens managing one child.

The wall talks to the child instead:

| Judged size | What happens |
|---|---|
| 100k (`nudge`) | Only for code-writing agent types (`nudgeTypes`, default `["lane"]`, which also matches `lane-*`), and only if the agent has not edited any code yet (write/edit to anything but `.md`/`.txt`): a one-time notice to stop investigating, make the smallest change that meets the brief, and push a draft PR. Added after two lanes spent their whole budget reading and shipped nothing. Read-only types (worker, reviewer, scout, planner) never get it: for them, no code edits is the job. The type comes from the session name pi-subagents gives the child (`<type>#<id>`). |
| 150k (`warn1`) | A one-time `[context-wall]` notice is appended to the tool result the agent is already reading: finish the step, hand off, stop. An agent that edited code is told to commit, push and put its report in the PR body. Any other agent is told to put its report in its final message. |
| 200k (`warn2`) | One last notice. If the agent edited code and has not run `git push` or `gh pr create`, both notices lead with "nothing is pushed yet: push a draft PR first." |
| 250k (`wall`) | Every tool call is refused **except** shell commands made of `git`/`gh` or `docker rm`/`stop`/`kill` (with `cd`/`export` segments and trailing pipes allowed) and writes to `.md`/`.txt` files. The agent can still commit, push and write its report; it just can't keep working. |

The **judged size** is the larger of live context (`ctx.getContextUsage()`) and total token use (input + output +
cache writes summed over the session's assistant messages, the same measure the watchdog's `hardStop.tokens`
uses). Total use outruns context by 1.1–1.5×, so judging context alone would let the watchdog abort the agent,
losing its uncommitted work and its report, before the wall ever fired.

**Elapsed time gets the same treatment.** The watchdog's `hardStop.minutes` kills a child with no warning, so a lane
stopped in the middle of a full test run loses its push and its report. The wall sends one notice at `warnMinutes`
("start no new step and no full test run; commit, push, report") and applies the same git/gh-and-notes-only wall at
`wallMinutes`. When `context-wall.json` doesn't set them, they default to 10 and 5 minutes before the watchdog's
`hardStop.minutes` (read from `~/.pi/agent/subagent-watchdog.json`, only when its hard stop is enabled): 20 and 25
for a 30-minute stop. With no minute limit anywhere, there is no time wall.

**Limits report.** Every `reportEveryMinutes` (default 15, 0 = off) the wall appends one line to a tool result: the
minutes used (against the watchdog's `hardStop.minutes` when its hard stop is enabled, and the wall's own minute limit when it comes first), the context and total token use the wall
judges, and the wall threshold, for example `[context-wall] 16 of 120 minutes used (the watchdog's hard stop; the wall blocks most tools at 115 minutes), context
210k, total token use 230k; the wall is at 250k.` It sends one report per crossed interval and stops at the first minute
notice, where the notices above take over. An agent that sees its real limits from the start can pace itself.

**Protected checkouts.** List directories no subagent may write in `protectedCheckouts`, for example your own main
checkout, which agents otherwise treat as a scratch copy. At any size, a bash command is refused when it names one
(absolute, `~/`, `$HOME/` or `../<name>` form), or runs from inside one, AND runs a git subcommand that writes the
worktree, the index or refs: checkout, switch, restore, reset, stash, clean, pull, merge, the merge plumbing
(merge-file, merge-index, merge-one-file, merge-recursive, merge-resolve, merge-octopus, merge-subtree), rebase, commit,
add, rm, mv, cherry-pick, revert, am, apply, read-tree, update-index, checkout-index, gc or prune. A write or edit to a
path inside one is refused too. Reading still works: `git show`, `log`, `diff`, `status`, `fetch`, `grep`,
`merge-base`, `merge-tree`, `worktree add`, `sed` and `cat`. The refusal points the agent at `git show <ref>:<path>`. Why: a read-only scout once ran
`git checkout <branch> -- .` and then `git checkout dev -- .` in its parent's main checkout to read a branch's files,
and overwrote that checkout's staged work. Self-tests: `node --experimental-strip-types tools/context-wall-selftest.mts` (protected checkouts) and
`node --experimental-strip-types tools/context-wall-notices-selftest.mts` (which agents get which notice).

It fails open: any error is a no-op, so a bug can't block or spam an agent. It's a budget wall, not a security
sandbox (a `$(...)` inside a git command still runs).

### Install

The package ships the file, but deliberately **not** as an auto-loaded extension. If it loaded into your interactive
session, the wall would block *you* at 250k. Subagents load it through their agent file's frontmatter:

```yaml
extensions: ["*", "~/.pi/agent/git/github.com/erikdarlingdata/claude-plugins/plugins/pi-subagent-guardrails/subagent-extensions/context-wall.ts"]
```

`"*"` keeps every normally discovered extension, and the path adds the wall. That path is where
`pi install git:github.com/erikdarlingdata/claude-plugins` puts it. Adjust it for an npm install or your own copy.
Add the line to each agent file in `~/.pi/agent/agents/` whose children should be walled (worker, scout, planner,
reviewer, and so on). `agents/lane.md` already has it.

Thresholds live in `~/.pi/agent/context-wall.json` (copy [`context-wall.example.json`](context-wall.example.json)).
The file is read on every call, so no reload is needed. A missing file or bad values fall back to 100k / 150k / 200k / 250k, `nudgeTypes: ["lane"]`, and no protected checkouts.

**Smoke test:** set `{"warn1": 1, "warn2": 900000000, "wall": 2}`, spawn a cheap subagent that runs `ls` and then
`git --version`, and check that `ls` is refused with a `context-wall:` reason while `git` runs and carries the
warning. Then restore the file right away, because the thresholds are live for every running subagent.

## The lane agent

Copy [`agents/lane.md`](agents/lane.md) to `~/.pi/agent/agents/lane.md` and dispatch with
`subagent_type: "lane"`. What it encodes:

- **Model and isolation:** Sonnet, `isolation: worktree` (2 of 12 lanes told to "make your own worktree" edited the
  shared checkout anyway), and `max_turns: 160`, so the context wall stops a lane before the turn limit does.
- **Git discipline:** draft PRs only, explicit-path staging, merge instead of rebase, and no destructive git (a lane may delete its own pushed branch).
- **Token rules:** the dispatch-prompt lines from `guardrails.md`, a 400-word final message that ends with one line on what cost the most, in numbers, and what the change that would cut it saves, and the
  full report in the PR body.
- **Deletes:** no recursive delete and no `rm` on a path with `..` in it, because such a delete can be held for hours. Chained commands are fine in bypass mode. A denied or timed-out chain is split into single commands, and only a single command that is denied again is skipped and named in the report.
- **Test and review rules:** wait on a condition, never a fixed sleep. Find the measured cause before loosening a bound. Cover every pair of values of the settings a fix depends on. Judge the change against the stated load. End the PR body with a "Not checked:" line.
- **No fan-out:** `disallowed_tools` removes spawning, workflow, fusion, background, messaging and MCP tools, so a
  lane can't fan out or reach production on its own. Add your own production-facing tools to that list. Unknown
  names are harmless. Entries can use `*` patterns. The list blocks `codemode`, `mcp__*` and the three MCP resource
  tools, because `tool_search` can load pi's built-in MCP tools by name.

## Measuring agents: agent-report

`tools/agent-report.ts` reads the transcripts pi-subagents writes (`$TMPDIR/pi-subagents-<uid>/<cwd>/<parent-session-id>/tasks/<agent-id>.output`) and pi session files, and reports for each agent:

- **Turns, tool calls, follow-ups, minutes.**
- **Context:** the first turn (the fixed overhead of the system prompt, tool schemas and brief), the mean per turn, the peak, and the lifetime total the watchdog's hard stop measures.
- **Cost split** (input, output, cache read, cache write) from the provider's own usage records, plus the reasoning share of output tokens.
- **The largest tool results**, with the call that produced each.
- **Build, test (full and targeted), commit, push, PR and docker counts.**
- **Milestones:** first code edit, first commit, first push, crossing 100k/150k/200k/250k, and every context-wall notice or block.
- **Rule violations** against the dispatch lines in `guardrails.md`:
  - `test-output-uncapped` and `output-uncapped`;
  - `read-unbounded`;
  - `full-suite-repeated`;
  - `past-handoff-unpushed` and `unpushed-at-end`;
  - `final-message-long` and `waits-on-notification`;
  - `edit-outside-worktree` and `forbidden-path`;
  - `destructive-git` and `kill-by-name`. `destructive-git` also fires on a lane's own-branch delete after its push: read the detail.

With `--session <parent session .jsonl>` it also reads each agent's type, description and status, and the watchdog's audit entries, and finds that session's task directory by itself.

```sh
node --experimental-strip-types tools/agent-report.ts --session ~/.pi/agent/sessions/<dir>/<stamp>_<id>.jsonl --since 2026-01-01T00:00:00Z
node --experimental-strip-types tools/agent-report.ts --json <task-dir-or-files>   # machine-readable
tools/agent-report.ts --agent <id-prefix> --top 10 --forbid-path 'global\.json$' <files>
```

Use it after every wave. Put the numbers that justify a change to a brief, an agent file or a threshold in the wave's handoff, and name the number that should move when the change works.

## Recommended companion settings

`~/.pi/agent/subagents.json` (pi-subagents):

```json
{ "maxConcurrent": 7, "maxConcurrentForeground": 1, "strictAgentFiles": true }
```

`~/.pi/agent/subagent-watchdog.json`: wake the parent only for an agent at the wall, and hard-stop past it:

```json
{
  "mode": "strict",
  "signals": { "tokens": 250000, "contextPercent": 25, "toolUses": null, "turns": null, "minutes": null, "compactions": 1 },
  "models": {
    "allowed": ["openrouter/~anthropic/claude-opus-latest", "openrouter/~anthropic/claude-sonnet-latest", "openrouter/~openai/gpt-luna-latest"],
    "onViolation": "hard-stop"
  },
  "hardStop": { "enabled": true, "tokens": 300000, "minutes": 30 }
}
```

The activity triggers (turns, tool uses, minutes) are off on purpose. On normal lanes they woke the parent within
minutes, and every wake re-reads the parent's whole context. The wall covers the child, and the watchdog covers the
parent's view and the hard stop. Put the model tiers in the agent files (`model:` per role) rather than forcing one
model for every child. Test each alias with one `pi -p` call first, because workspace guardrails on your provider can
block models.

## Credits

- [Unhobbling agent harnesses](https://claude.dev/blog/unhobbling-agent-harnesses/): its measurements of capitalized emphasis words, of telling an agent its real limits up front, and of hard limits as backstops, behind the wording of these rules.

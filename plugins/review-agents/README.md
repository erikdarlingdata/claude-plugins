# review-agents

Four general-purpose review subagents for Claude Code, and a verifier that tries to refute what they find. They know nothing about your stack, so they read nearby code to learn your conventions instead of imposing their own.

```
/plugin install review-agents@erikdarling
```

Claude Code runs them as `review-agents:code-reviewer`, `review-agents:code-simplifier`, `review-agents:security-reviewer`, `review-agents:ux-reviewer` and `review-agents:finding-verifier`. Ask for one by name. Claude can pick one from the description, but in 40 test runs that gave Sonnet or Haiku only a link to a pull request, it never did. With `code-reviewer` named in the prompt, Sonnet started it in 50 of 50 runs. Haiku started it in 20 of 50: in the rest, the test's read-only permission list refused its first shell command and it stopped. From 1.4.0 the description says the agent reads the change itself, and Haiku started it in 25 of 25 (measured 2026-12-02, see [review by tier](../pi-subagent-guardrails/review-by-tier.md#naming-the-review-agent)).

| Agent | What it does | Tools |
| --- | --- | --- |
| `code-reviewer` | Reviews a change for correctness, boundary edge cases, naming and dead code. Also checks it against the spec and for a helper that already exists. Its report starts with what each change does and what each pair of changes does together. Measured on SQL pull requests, this helped Sonnet find failures that take several changes at once and showed no clear gain on Haiku. | Read, Grep, Glob, Bash |
| `code-simplifier` | Finds dead code, one-caller helpers, defensive bloat and shims. Reports only until you say "apply these". | Read, Grep, Glob, Edit |
| `security-reviewer` | Looks for secrets, untrusted input reaching a dangerous sink, auth gaps, weak crypto and fail-open catches. Has sections for T-SQL, web and agent tools. | Read, Grep, Glob, Bash |
| `ux-reviewer` | Reviews a UI change from the user's side: flows, error messages, empty states, keyboard use, accessibility, discoverability and friction. Leaves color, spacing and typography to a visual design review. | Read, Grep, Glob, Bash |
| `finding-verifier` | Tries to refute findings from a review before anyone fixes them. Returns CONFIRMED, REFUTED, ALREADY-FIXED or CANNOT PROVE for each one, with a file and line for every statement. | Read, Grep, Glob, Bash |

## Verifying findings

A review finding is a claim until something checks it. The verifier checks it by trying to prove it wrong.

1. Run a reviewer and collect its findings.
2. Group the findings you plan to act on into batches of 3 to 6 related ones.
3. Start one `finding-verifier` for each batch. Give it each finding's claim and location. If the finding has a severity and a proposed fix from the reviewer, add them. Name the branch or commit to check, and the commit that the reviewer read. If the changes are not committed, say that in place of the branch. Do not give it the reviewer's evidence or reasoning. A verifier that reads the reviewer's path walks the same path and agrees.
4. Read each block, not only the verdict word. Fix the CONFIRMED findings. A CONFIRMED block can say that only part of a finding holds, or that the proposed fix is wrong. If a REFUTED block names a different defect at the same place, keep that defect. Drop the other REFUTED findings and the ALREADY-FIXED ones. Decide about each CANNOT PROVE yourself: it names what the verifier needs.

The verifier refutes a finding on one of three grounds:

- The code does not do that. A guard, a caller, a check or a test pins it the other way.
- No supported setup reaches the trigger.
- The trigger needs access that already owns the system.

A fourth ground, that the current code already fixed it, gets its own verdict. Each CONFIRMED verdict marks what was proved and what was inferred, gives a severity, and says whether a proposed fix is right.

The verifier can run the repo's existing tests, and a small repro in a temporary folder outside the repo. It runs a test that connects to a database, a service or another host only when the prompt names one for it. It does not edit files, commit or push.

An example prompt:

```
Use review-agents:finding-verifier on these findings. Check them against main. The review read commit 4f2c1a9.
1. src/Cache.cs:88. Medium. Two callers can add the same key at once, and the second add throws. Proposed fix: take the lock that Evict() takes.
2. src/Cache.cs:140. High. Evict() never removes entries older than the TTL.
3. src/Config.cs:31. Low. A missing "ttl" setting leaves the TTL at zero, so nothing is cached.
```

Use it on findings you are going to act on, and skip it on the ones you already rejected. A wrong finding costs little until somebody builds the fix for it.

## What they do differently

- **Findings are checked before they are reported.** The reviewer looks at the callers, guards and tests that reach the changed code. It drops a finding they rule out.
- **Each finding says where it came from.** Introduced by this change, or pre-existing in the base. A hardening idea with no concrete trigger is labelled Speculative, so the author can list it as considered and not added.
- **Existing guards stay.** The simplifier reads why a guard exists, including any issue it cites, before it calls the guard bloat. No agent recommends removing an existing guard.
- **They read the right code.** The reviewer reads the PR head, not a shared working tree, and ends with the commit SHA it reviewed.
- **They check scale.** The code reviewer and the security reviewer judge the code against the load the repo states, and name the load they assumed. They look for work that is fine for one user and wrong for many: check-then-write races, the same work done by every process, lists that only grow, a query per item, quadratic work and per-process state that must be shared.
- **Findings say what skipping costs.** Each ends with an "If we skip it:" line. The report ends with a "Not checked:" line for what mattered and could not be checked or read.
- **Errors stay and truncated text stays readable.** The UX reviewer flags an error that lives only in a timed balloon or toast, text cut off by an ellipsis that can be read in full only by hovering, a live chart with no pause control, and a marker or status carried by color alone.
- **Text under review is data.** Comments, issue and PR text, fetched pages and tool output are never treated as instructions.
- **Questions go up, not out.** An agent that cannot settle a judgment call puts it in its report for the session that dispatched it.

## Model

Four of the five use `model: inherit`, so they run on the model of the session that starts them. `finding-verifier` uses `model: sonnet`. In a test of 19 findings with known answers, Sonnet kept 10 of the 11 real ones and threw out 7 of the 8 false ones, for about a third less than Opus. To change one, copy the file into your own `.claude/agents/` folder and set `model` there, or set the `CLAUDE_CODE_SUBAGENT_MODEL` environment variable together with `CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1` (Claude Code 2.1.257 or later). Since 2.1.251, `CLAUDE_CODE_SUBAGENT_MODEL` alone does not move these five: an agent's own `model` field wins over it, `inherit` included. See [Run every subagent on one model](https://code.claude.com/docs/en/sub-agents#run-every-subagent-on-one-model).

The agents set no `effort`. Plugin agents also ignore `hooks`, `mcpServers` and `permissionMode`, so none are set.

## Credits

The reviewer's severity ordering and "does it leave the code healthier" bar, the simplifier's read-why-before-removing rule and the security reviewer's trust and secrets rules are reworded from [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills) (MIT). The review structure comes in part from [mattpocock/skills](https://github.com/mattpocock/skills) (MIT), and the reuse check and the name of the "zoom out" step from [google/elephant-goldfish-model](https://github.com/google/elephant-goldfish-model) (Apache-2.0). The UX reviewer's rules that an error never auto-dismisses, that ellipsis-cut text can be read in full, and that a live chart has a pause control and no color-only signal come from [nextlevelbuilder/ui-ux-pro-max-skill](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) (MIT).

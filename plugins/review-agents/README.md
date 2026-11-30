# review-agents

Four general-purpose review subagents for Claude Code. They know nothing about your stack, so they read nearby code to learn your conventions instead of imposing their own.

```
/plugin install review-agents@erikdarling
```

Claude Code runs them as `review-agents:code-reviewer`, `review-agents:code-simplifier`, `review-agents:security-reviewer` and `review-agents:ux-reviewer`. Ask for one by name, or let Claude pick one from the description.

| Agent | What it does | Tools |
| --- | --- | --- |
| `code-reviewer` | Reviews a change for correctness, boundary edge cases, naming and dead code. Also checks it against the spec and for a helper that already exists. | Read, Grep, Glob, Bash |
| `code-simplifier` | Finds dead code, one-caller helpers, defensive bloat and shims. Reports only until you say "apply these". | Read, Grep, Glob, Edit |
| `security-reviewer` | Looks for secrets, untrusted input reaching a dangerous sink, auth gaps, weak crypto and fail-open catches. Has sections for T-SQL, web and agent tools. | Read, Grep, Glob, Bash |
| `ux-reviewer` | Reviews a UI change from the user's side: flows, error messages, empty states, keyboard use, accessibility, discoverability and friction. Leaves color, spacing and typography to a visual design review. | Read, Grep, Glob, Bash |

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

All four use `model: inherit`, so they run on the model of the session that starts them. To pin one, copy the file into your own `.claude/agents/` folder and set `model` there, or set the `CLAUDE_CODE_SUBAGENT_MODEL` environment variable together with `CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1` (Claude Code 2.1.257 or later). Since 2.1.251, `CLAUDE_CODE_SUBAGENT_MODEL` alone does not move these four: an agent's own `model` field wins over it, `inherit` included. See [Run every subagent on one model](https://code.claude.com/docs/en/sub-agents#run-every-subagent-on-one-model).

The agents set no `effort`. Plugin agents also ignore `hooks`, `mcpServers` and `permissionMode`, so none are set.

## Credits

The reviewer's severity ordering and "does it leave the code healthier" bar, the simplifier's read-why-before-removing rule and the security reviewer's trust and secrets rules are reworded from [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills) (MIT). The review structure comes in part from [mattpocock/skills](https://github.com/mattpocock/skills) (MIT), and the reuse check and the name of the "zoom out" step from [google/elephant-goldfish-model](https://github.com/google/elephant-goldfish-model) (Apache-2.0). The UX reviewer's rules that an error never auto-dismisses, that ellipsis-cut text can be read in full, and that a live chart has a pause control and no color-only signal come from [nextlevelbuilder/ui-ux-pro-max-skill](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) (MIT).

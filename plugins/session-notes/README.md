# session-notes

Two skills that carry a Claude Code session across context compaction or a restart.

```
/plugin install session-notes@erikdarling
```

| Skill | What it does |
| --- | --- |
| `context-save` | Writes a `CONTEXT.md` with the current task, decisions, work done and left, the files that matter, and the state to re-check in the next session. |
| `continue` | Finds `CONTEXT.md` and any `PLAN.md` or `TODO.md`, reads `git status` and the last five commits, re-checks the saved state, and says where to pick up. |

Run `/session-notes:context-save` before you compact or stop. In the next session, run `/session-notes:continue`. Both skills can also be invoked by Claude when you ask to save or resume.

## The saved file

- **Pointers, not copies.** Files, commits, issues and PRs are named by path, hash or URL. Their contents are not pasted in.
- **No secrets.** The skill never writes a token or password into the file.
- **State to re-check.** The branch, `git status --short` and the HEAD SHA. The last test command, its result and the SHA it ran on. Any approvals given (what, who, when). `continue` re-runs a check when the SHA moves. It treats an approval as carried over only if the file records it.

## Where it saves

`context-save` takes an optional filename. Without one it writes `CONTEXT.md` in the project root. If the project already keeps notes in a folder such as `.internal/`, it saves there. `continue` looks in the working directory, the project root, `.internal/` and `docs/`.

The file can hold branch names and local paths, so add it to `.gitignore` in a public repo.

## Credits

The "State to Re-check" section, and the rules to point at content and not copy it, are adapted from [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills) `context-engineering` (MIT) and [mattpocock/skills](https://github.com/mattpocock/skills) `handoff` (MIT).

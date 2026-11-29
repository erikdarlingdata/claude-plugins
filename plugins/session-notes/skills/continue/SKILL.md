---
name: continue
description: Resume work after context compaction or in a new session by reading CONTEXT.md and any plan or todo files
---

# Continue Previous Work

Pick up where the last session or context compaction left off.

## Steps

1. **Find state files.** Search the current project for `CONTEXT.md` (written by `context-save`), `PLAN.md`, `TODO.md`, `todo.md` and `plan.md` in:
   - The current working directory
   - The project root
   - A `.internal/` subdirectory
   - A `docs/` subdirectory

   Search only these four places, with one Glob each, such as `{CONTEXT,PLAN,TODO,plan,todo}.md` and `.internal/{CONTEXT,PLAN,TODO,plan,todo}.md`. Don't search the whole tree with `**/`: it also finds the TODO files of vendored packages and dependency folders.

   If the user names a file (`context-save` takes a filename), read that file too.

2. **Read all found files** in parallel.

3. **Check git status** to see uncommitted work in progress.

4. **Check the recent git log** (last 5 commits) to see what was recently completed.

5. **Re-check the saved state.** If `CONTEXT.md` has a "State to Re-check" section, compare its branch and HEAD SHA with the repo now. If the SHA has moved, or the section names a test that ran on an older SHA, re-run that check before relying on it. Don't assume an approval carries over unless the file records it.

6. **Present a summary.**

## Output Format

```
## Session Resume

### Last Completed
- [Most recent completed items from todo/git log]

### In Progress
- [Any uncommitted changes or in-progress items]

### Remaining Work
- [Ordered list of remaining items from plan/todo]

### Suggested Next Step
[What to tackle first and why]
```

Keep it concise. The goal is to get oriented quickly and start working, not to produce a lengthy report.

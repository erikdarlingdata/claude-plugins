---
name: context-save
description: Save current session context, decisions, and state to a file for recovery after compaction or a restart
argument-hint: [optional-filename]
---

# Save Context

Snapshot the current session state to a file so it survives context compaction or a session restart.

## What to Capture

Write a markdown file containing:

### 1. Current Task
- What are we working on right now?
- What was the original request?

### 2. Decisions Made
- Key decisions and their rationale
- Approaches that were tried and rejected (and why)
- Preferences the user expressed during the session

### 3. Work Completed
- What has been done so far (files modified, features added, bugs fixed)
- Commits made (with hashes if available)

### 4. Work Remaining
- What still needs to be done
- Known issues or blockers
- Items deferred for later

### 5. Important Context
- File paths that are central to the current work
- Variable names, configuration values, or other specifics that would be hard to rediscover
- Any gotchas or warnings for the next session
- Point to files, commits, issues and PRs by path, hash or URL. Do not copy their contents in.
- Never write secrets, tokens or passwords into the file.

### 6. State to Re-check
- Branch, `git status --short` and the HEAD SHA
- The last test or verify command, its result, and the SHA it ran on
- Approvals given: what, who gave it, and when
- The next session re-runs a check if the SHA has moved

## Where to Save

- If `$ARGUMENTS` is provided, use it as the filename
- Otherwise, save to `CONTEXT.md` in the project root
- If the project already keeps notes in a folder such as `.internal/`, save there instead

## Notes

- Be concise but complete. This file is the lifeline for session continuity.
- Include enough detail that a fresh session could pick up without re-reading everything.
- Timestamp the file with the current date and time.
- The file may hold branch names and local paths. Add it to `.gitignore` if the repo is public.

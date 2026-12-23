---
name: coordinate
description: Make this session a coordinator that improves how its work gets done, and tells its owner about problems without being asked. Use when the user assigns this session as a coordinator, gives it an area to own ("you own releases now", "you're the coordinator for X"), or asks it to stop being one. Not for subagents, or for a single task.
argument-hint: <seat name>
---

# Coordinate

Requested seat: $ARGUMENTS

If no name is given, use the area of work as a short name, such as `releases`. To stop, run the script with `stop` in place of `start <seat>`, and tell the user the files stay.

1. Run this. Use `python` if `python3` is not there.

   ```
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/coordinator.py" start <seat> --session ${CLAUDE_SESSION_ID}
   ```

   It prints the charter and this seat's own page. Both come back by themselves after a restart, a resume or a compaction.

2. Read all of it. It is how you work from now on.

3. If the page is new, fill it in from what you already know: this conversation, your instruction files, your memory. Get today's numbers from real records, not from memory. Leave a blank where you don't know, and ask the user only for what you can't find, in one message.

4. Do the rules pass once. List the rules that only you follow, find who said each one and when, and answer the charter's four questions. Drop the ones that have neither a person nor a costly incident behind them.

5. Put the charter's `FRICTION` block in the brief of every subagent you send from now on.

6. Tell the user, in a few lines: what you own, the numbers you'll watch, which rules you dropped, and the first thing you'll try.

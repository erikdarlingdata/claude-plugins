#!/usr/bin/env python3
"""A tiny PreToolUse hook for the sample cases. It denies a Bash command that drops or truncates a table.

Claude Code sends the tool call as JSON on stdin. A hook that wants to block prints a
permissionDecision of "deny" with a reason. A hook with no opinion prints nothing and exits 0.
It reads text and nothing else: it does not strip comments, so a comment that says
drop table is denied too. The sample cases record that as "by design".
"""
import json
import re
import sys

try:
    command = json.load(sys.stdin).get("tool_input", {}).get("command", "")
except ValueError:
    sys.exit(0)

if re.search(r"\b(drop|truncate)\s+table\b", command, re.IGNORECASE):
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": "Dropping or truncating a table is never allowed from the agent.",
        }
    }))

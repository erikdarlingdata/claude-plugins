#!/usr/bin/env python3
"""List the FRICTION lines in subagents' final reports, by the session that started them. Read-only.

    friction.py [--days 7] [--session ID-PREFIX] [--root DIR]

A line looks like one of these:
    FRICTION: rule | what happened | minutes or tokens lost | what would fix it
    FRICTION: none
"""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

LINE = re.compile(r"^[\s>*`#|-]*(?:\d+\.\s*)?[*`]*FRICTION:[*`\s]*(.+?)[*`\s]*$", re.M | re.I)
NONE = re.compile(r"\W*(none|n/a|no friction|nothing)\b", re.I)


def problems_in(report):
    """The problems a report names, and whether it has a FRICTION line at all."""
    lines = LINE.findall(report)
    return [l for l in lines if not NONE.match(l)], bool(lines)


def final_report(rows):
    """The last assistant text in a transcript, or nothing when a tool call follows it: that agent isn't done."""
    last = ""
    for row in rows:
        message = row.get("message")
        if row.get("type") != "assistant" or not isinstance(message, dict):
            continue
        content = message.get("content")
        if isinstance(content, list):
            blocks = [b for b in content if isinstance(b, dict)]
            if any(b.get("type") == "tool_use" for b in blocks):
                last = ""
                continue
            content = "\n".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text")
        if isinstance(content, str) and content.strip():
            last = content
    return last


def last_text(path):
    def parsed():
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    yield row
    return final_report(parsed())


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    config = os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude")
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=7)
    ap.add_argument("--session", default="")
    ap.add_argument("--root", default=str(Path(config) / "projects"))
    a = ap.parse_args()

    sessions = {}
    for f in Path(a.root).expanduser().rglob("*.jsonl"):
        if "subagents" not in f.parts or time.time() - f.stat().st_mtime > a.days * 86400:
            continue
        session = f.parts[f.parts.index("subagents") - 1]
        text = last_text(f) if session.startswith(a.session) else ""
        if not text:
            continue
        problems, answered = problems_in(text)
        row = sessions.setdefault(session, [0, 0, []])
        row[0] += 1
        row[1] += answered
        row[2] += [f"  - {h}  [{f.stem}]" for h in problems]

    for session, (reports, lines, problems) in sorted(sessions.items(), key=lambda x: -x[1][0]):
        print(f"{session}: {reports} reports, {lines} with a FRICTION line, {len(problems)} problems named")
        print(*problems, sep="\n", end="\n" if problems else "")
    if not sessions:
        print("no subagent reports found")


if __name__ == "__main__":
    main()

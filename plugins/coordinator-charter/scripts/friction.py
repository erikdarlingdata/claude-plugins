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

LINE = re.compile(r"^[\s>*`-]*FRICTION:[*`\s]*(.+?)[*`\s]*$", re.M | re.I)


def last_text(path):
    """The last assistant message with text in a transcript."""
    last = ""
    with open(path, encoding="utf-8", errors="replace") as f:
        for row in f:
            if '"assistant"' not in row:
                continue
            try:
                content = (json.loads(row).get("message") or {}).get("content")
            except (ValueError, AttributeError):
                continue
            if isinstance(content, list):
                content = "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
            if isinstance(content, str) and content.strip():
                last = content
    return last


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
        hits = LINE.findall(text)
        problems = [h for h in hits if not re.match(r"none\b", h, re.I)]
        row = sessions.setdefault(session, [0, 0, []])
        row[0] += 1
        row[1] += bool(hits)
        row[2] += [f"  - {h}  [{f.stem}]" for h in problems]

    for session, (reports, lines, problems) in sorted(sessions.items(), key=lambda x: -x[1][0]):
        print(f"{session}: {reports} reports, {lines} with a FRICTION line, {len(problems)} problems named")
        print(*problems, sep="\n", end="\n" if problems else "")
    if not sessions:
        print("no subagent reports found")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Make a session a coordinator, and give it the charter again at every start.

    coordinator.py start <seat> --session <id>   create the seat's folder if it is new, and link the session
    coordinator.py stop --session <id>           unlink the session; the seat's files stay
    coordinator.py list                          show the seats and their sessions
    coordinator.py hook                          SessionStart hook: reads the hook JSON on stdin

State is in ~/.coordinator-charter (or $COORDINATOR_CHARTER_HOME):
    seats/<seat>/page.md, seats/<seat>/friction.md, sessions/<session id>
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
HOME = Path(os.environ.get("COORDINATOR_CHARTER_HOME") or Path.home() / ".coordinator-charter")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
LIMIT = 9500  # Claude Code moves hook output over 10,000 characters to a file


def read(path):
    return path.read_text(encoding="utf-8")


def seat_of(session, title=""):
    """The seat linked to this session id, or the seat with the session's name."""
    if NAME.fullmatch(session or ""):
        link = HOME / "sessions" / session
        if link.is_file():
            return read(link).strip()
    if NAME.fullmatch(title or "") and (HOME / "seats" / title / "page.md").is_file():
        return title
    return ""


def briefing(seat, session):
    folder = HOME / "seats" / seat
    page = folder / "page.md"
    out = (
        f"You are the coordinator `{seat}`. This is your charter, then your own page.\n"
        f"Your page: {page}\nYour friction log: {folder / 'friction.md'}\n"
        f"What your subagents reported: python3 \"{PLUGIN / 'scripts' / 'friction.py'}\" --days 7 --session {session}\n\n"
        + read(PLUGIN / "charter.md")
    )
    own = "\n---\n\n" + (read(page) if page.is_file() else f"{page} is missing. Write it.\n")
    if len(out) + len(own) > LIMIT:
        own = f"\n---\n\nYour page is too long to show here. Read it now: {page}\n"
    return out + own


def start(seat, session):
    folder = HOME / "seats" / seat
    folder.mkdir(parents=True, exist_ok=True)
    page, log = folder / "page.md", folder / "friction.md"
    if not page.exists():
        page.write_text(read(PLUGIN / "page-template.md").replace("{seat}", seat), encoding="utf-8")
        print(f"New seat. Fill in {page}\n")
    if not log.exists():
        log.write_text("# friction\n\nOne line when it happens: date | what happened | what it cost. Delete it when fixed.\n\n", encoding="utf-8")
    (HOME / "sessions").mkdir(exist_ok=True)
    (HOME / "sessions" / session).write_text(seat + "\n", encoding="utf-8")
    print(briefing(seat, session))


def main():
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("start")
    p.add_argument("seat")
    p.add_argument("--session", required=True)
    p = sub.add_parser("stop")
    p.add_argument("--session", required=True)
    sub.add_parser("list")
    sub.add_parser("hook")
    a = ap.parse_args()

    for value in (getattr(a, "seat", None), getattr(a, "session", None)):
        if value is not None and not NAME.fullmatch(value):
            sys.exit(f"not a usable name: {value!r} (letters, digits, dot, dash and underscore, up to 64)")

    if a.cmd == "start":
        start(a.seat, a.session)
    elif a.cmd == "stop":
        link = HOME / "sessions" / a.session
        print(f"{read(link).strip()} is no longer linked to this session" if link.is_file() else "this session is not linked to a seat")
        link.unlink(missing_ok=True)
    elif a.cmd == "list":
        links = [(f.name, read(f).strip()) for f in (HOME / "sessions").glob("*")]
        for folder in sorted((HOME / "seats").glob("*")):
            print(folder.name, *[s for s, seat in links if seat == folder.name])
    else:
        try:
            event = json.load(sys.stdin)
        except ValueError:
            return
        session = event.get("session_id") or ""
        seat = seat_of(session, event.get("session_title"))
        if seat:
            print(briefing(seat, session))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Make a session a coordinator, and give it the charter again at every start.

    coordinator.py start <seat> --session <id>   create the seat's folder if it is new, and link the session
    coordinator.py stop --session <id>           stop giving the session the charter; the seat's files stay
    coordinator.py list                          show the seats and their sessions
    coordinator.py report [--days 7]             what each seat improved after its check-ins
    coordinator.py hook charter|page             SessionStart hooks: read the hook JSON on stdin

State is in ~/.coordinator-charter (or $COORDINATOR_CHARTER_HOME):
    seats/<seat>/page.md, seats/<seat>/friction.md, sessions/<session id>
    seats/<seat>/improvements.md, state.json and history/ belong to checkin.py
"""
import argparse
import json
import os
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
HOME = Path(os.environ.get("COORDINATOR_CHARTER_HOME") or Path.home() / ".coordinator-charter")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
LIMIT = 9500  # Claude Code moves hook output over 10,000 characters to a file


def read(path):
    return path.read_text(encoding="utf-8", errors="replace")


def write(path, text):
    """Replace a file in one step, so a hook that runs at the same time never reads half of it."""
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    part.write_text(text, encoding="utf-8")
    os.replace(part, path)


def seat_of(session, title=""):
    """The seat linked to this session id, or the seat with the session's name. An empty link means stopped."""
    if NAME.fullmatch(session or ""):
        linked = HOME / "sessions" / session
        if linked.is_file():
            return read(linked).strip()
    if NAME.fullmatch(title or "") and (HOME / "seats" / title / "page.md").is_file():
        return title
    return ""


def charter(seat, session):
    folder = HOME / "seats" / seat
    page = folder / "page.md"
    return (
        f"You are the coordinator `{seat}`. This is your charter. Your own page comes with it.\n"
        f"Your page: {page}\nYour friction log: {folder / 'friction.md'}\nYour improvements: {folder / 'improvements.md'}\n"
        f"What your subagents reported: \"{sys.executable}\" \"{PLUGIN / 'scripts' / 'friction.py'}\" --days 7 --session {session}\n\n"
        + read(PLUGIN / "charter.md")
    )


def own_page(seat):
    page = HOME / "seats" / seat / "page.md"
    if not page.is_file():
        return f"{page} is missing. Write it.\n"
    text = read(page)
    return text if len(text) <= LIMIT else f"Your coordinator page is too long to show here. Read it now, then shorten it: {page}\n"


def link(seat, session):
    (HOME / "sessions").mkdir(parents=True, exist_ok=True)
    write(HOME / "sessions" / session, seat + "\n")


def start(seat, session):
    folder = HOME / "seats" / seat
    folder.mkdir(parents=True, exist_ok=True)
    page, log = folder / "page.md", folder / "friction.md"
    if not page.exists():
        page.write_text(read(PLUGIN / "page-template.md").replace("{seat}", seat), encoding="utf-8")
        print(f"New seat. Fill in {page}\n")
    if not log.exists():
        log.write_text("# friction\n\nOne line when it happens: date | what happened | what it cost.\nSent to another seat: add `sent to <seat> <date>`, then `answered <date>`. Fixed: add `closed <date>: what fixed it`. Never delete a line. Dates are YYYY-MM-DD.\n\n", encoding="utf-8")
    link(seat, session)
    print(charter(seat, session), own_page(seat), sep="\n---\n\n")


def report(days):
    first = (date.today() - timedelta(days=days)).isoformat()
    for folder in sorted((HOME / "seats").glob("*")):
        try:
            asked = json.loads(read(folder / "state.json"))["asked"]
        except (OSError, ValueError, KeyError):
            asked = []
        log = folder / "improvements.md"
        lines = [l.strip(" -|") for l in read(log).splitlines()] if log.is_file() else []
        lines = [l for l in lines if re.match(r"\d{4}-\d{2}-\d{2}", l) and l[:10] >= first]
        nothing = [l for l in lines if re.match(r"[\d-]+\s*\|\s*none\b", l, re.I)]
        audits = [l for l in lines if re.match(r"[\d-]+\s*\|\s*audit\b", l, re.I)]
        recent = sum(t > time.time() - days * 86400 for t in asked)
        print(f"{folder.name}: {recent} check-ins, {len(lines) - len(nothing) - len(audits)} improvements, {len(audits)} audits, {len(nothing)} with nothing to fix")
        for line in lines:
            print(f"  - {line}")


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
    p = sub.add_parser("report")
    p.add_argument("--days", type=int, default=7)
    p = sub.add_parser("hook")
    p.add_argument("part", choices=["charter", "page"])
    a = ap.parse_args()

    for value in (getattr(a, "seat", None), getattr(a, "session", None)):
        if value is not None and not NAME.fullmatch(value):
            sys.exit(f"not a usable name: {value!r} (letters, digits, dot, dash and underscore, up to 64)")

    if a.cmd == "start":
        start(a.seat, a.session)
    elif a.cmd == "stop":
        linked = HOME / "sessions" / a.session
        print(f"{read(linked).strip()} is no longer linked to this session" if linked.is_file() else "this session is not linked to a seat")
        link("", a.session)  # an empty link, so the session's name doesn't bring the seat back
    elif a.cmd == "list":
        links = [(f.name, read(f).strip()) for f in (HOME / "sessions").glob("*")]
        for folder in sorted((HOME / "seats").glob("*")):
            print(folder.name, *[s for s, seat in links if seat == folder.name])
    elif a.cmd == "report":
        report(a.days)
    else:
        try:
            event = json.load(sys.stdin)
        except ValueError:
            return
        if event.get("agent_id"):
            return  # a subagent that was compacted; it has the coordinator's session id
        session = event.get("session_id") or ""
        seat = seat_of(session, event.get("session_title"))
        if seat:
            if NAME.fullmatch(session) and not (HOME / "sessions" / session).is_file():
                link(seat, session)  # the Stop hook gets no session name, so a seat found by name is linked here
            print(charter(seat, session) if a.part == "charter" else own_page(seat))


if __name__ == "__main__":
    main()

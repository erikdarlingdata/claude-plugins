#!/usr/bin/env python3
"""Stop hook: every few hours, hand a coordinator measurements from its own session and ask for one improvement.

Reads the hook JSON on stdin. Silent for other sessions, when it is too soon, and when nothing stands out.
$COORDINATOR_CHECKIN_HOURS sets the interval (default 4, 0 turns check-ins off).
"""
import json
import os
import re
import sys
import time
from collections import Counter
from datetime import date, datetime
from pathlib import Path

from coordinator import HOME, read, seat_of
from friction import LINE, last_text

HOUR = 3600
SLOW = 600                 # seconds before a tool call counts as a wait
MAX_READ = 50_000_000      # transcripts can be gigabytes, so read only the newest part
WAITS_ON_PEOPLE = {"AskUserQuestion", "ExitPlanMode"}
SUBAGENT_TOOLS = {"Agent", "Task"}
REFUSED = ("[Request interrupted by user", "The user doesn't want to proceed")


def seconds(stamp):
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return 0


def rows(path, offset=0):
    """JSON rows of a transcript from a byte offset, at most MAX_READ bytes back from the end."""
    with open(path, "rb") as f:
        skip = path.stat().st_size - MAX_READ
        f.seek(max(offset, skip, 0))
        if skip > offset:
            f.readline()
        for raw in f:
            try:
                row = json.loads(raw)
            except ValueError:
                continue
            if isinstance(row, dict):
                yield row


def session_facts(path, offset, since):
    """What went slowly, failed, was repeated or was stopped in the main session."""
    calls, failed, same, slow, refused = {}, Counter(), Counter(), [], 0
    for row in rows(path, offset):
        when = seconds(row.get("timestamp"))
        if when < since:
            continue
        content = (row.get("message") or {}).get("content")
        blocks = content if isinstance(content, list) else [{"type": "text", "text": content}] if isinstance(content, str) else []
        for b in blocks:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                command = str((b.get("input") or {}).get("command") or "")
                label = f"{b.get('name')} `{' '.join(command.split()[:2])[:50]}`" if command else str(b.get("name"))
                calls[b.get("id")] = (b.get("name"), label, when)
                if command:
                    same[" ".join(command.split())] += 1
            elif b.get("type") == "tool_result":
                name, label, began = calls.get(b.get("tool_use_id"), ("", "", when))
                text = json.dumps(b.get("content"), ensure_ascii=False) if b.get("is_error") else ""
                if any(r in text for r in REFUSED):
                    refused += 1
                elif text:
                    failed[label or "a tool"] += 1
                if when - began >= SLOW and name not in WAITS_ON_PEOPLE | SUBAGENT_TOOLS:
                    slow.append((when - began, label))
            elif row.get("type") == "user" and str(b.get("text")).startswith(REFUSED[0]):
                refused += 1
    out = []
    if slow:
        slow.sort(reverse=True)
        out.append(f"{len(slow)} tool calls took over 10 minutes, {sum(s for s, _ in slow) / 60:.0f} minutes in total. Longest: {slow[0][1]}, {slow[0][0] / 60:.0f} minutes.")
    often = [f"{label} {n} times" for label, n in failed.most_common(3) if n >= 3]
    if often:
        out.append(f"{sum(failed.values())} tool calls failed. Most often: {', '.join(often)}.")
    for command, n in same.most_common(2):
        if n >= 5:
            shown = command if len(command) <= 120 else command[:60] + " ... " + command[-55:]
            out.append(f"You ran the same command {n} times: `{shown}`")
    if refused:
        out.append(f"The owner stopped or refused something {refused} times.")
    return out


def subagent_facts(folder, since):
    """How many reported, how long the slowest took, and what they said slowed them down."""
    took, silent, problems = [], 0, []
    for f in folder.rglob("*.jsonl") if folder.is_dir() else []:
        if f.stat().st_mtime < since:
            continue
        stamps = [s for s in (seconds(r.get("timestamp")) for r in rows(f)) if s]
        text = last_text(f)
        if not stamps or not text:
            continue
        took.append((max(stamps) - min(stamps), f.stem))
        hits = LINE.findall(text)
        silent += not hits
        problems += [h for h in hits if not re.match(r"none\b", h, re.I)]
    if not took:
        return [], False
    took.sort(reverse=True)
    out = [f"{len(took)} subagents worked. The longest took {took[0][0] / 60:.0f} minutes ({took[0][1]}). {silent} gave no FRICTION line."]
    out += [f"A subagent reported: {p[:300]}" for p in problems[:6]]
    if len(problems) > 6:
        out.append(f"{len(problems) - 6} more FRICTION lines are in their reports.")
    return out, bool(problems)


def trial_overdue(page):
    section = re.search(r"^## Trial now\s*\n(.*?)(?=^## |\Z)", page, re.M | re.S)
    dates = re.findall(r"\b\d{4}-\d{2}-\d{2}\b", section.group(1)) if section else []
    return max(dates) if dates and max(dates) < date.today().isoformat() else ""


def checkin(event, now):
    """The text to give the session, or an empty string."""
    every = float(os.environ.get("COORDINATOR_CHECKIN_HOURS") or 4) * HOUR
    seat = seat_of(event.get("session_id") or "")
    if not seat or every <= 0 or event.get("stop_hook_active"):
        return ""
    folder = HOME / "seats" / seat
    page, log, state_file = folder / "page.md", folder / "improvements.md", folder / "state.json"
    transcript = Path(event.get("transcript_path") or "").expanduser()
    size = transcript.stat().st_size if transcript.is_file() else 0

    def save(**new):
        state.update(new, session=event.get("session_id"), offset=size)
        state_file.write_text(json.dumps(state), encoding="utf-8")

    try:
        state = json.loads(read(state_file))
    except (OSError, ValueError):
        state = {}
    if not state:
        save(last=now, asked=[], weekly=now)
        return ""
    if now - state["last"] < every:
        return ""
    # A question to the owner stays the last thing on the screen.
    if (event.get("last_assistant_message") or "").rstrip().rstrip("*_`)").endswith("?"):
        return ""

    since = state["last"]
    offset = state["offset"] if state.get("session") == event.get("session_id") else 0
    facts = session_facts(transcript, offset, since) if size else []
    agents, reported = subagent_facts(transcript.with_suffix(""), since)
    words = read(page) if page.is_file() else ""
    overdue = trial_overdue(words)
    if overdue:
        facts.append(f"Your trial was due to end on {overdue}. Keep it or undo it.")
    weekly = now - state["weekly"] >= 7 * 24 * HOUR
    if not (facts or reported or weekly) and now - since < 24 * HOUR:
        return ""

    hours = (now - since) / HOUR
    out = [f"Check-in for coordinator `{seat}`, sent by a timer and not by the owner. Measured in the last {hours:.0f} hours:"]
    out += [f"- {f}" for f in facts + agents] or ["- Nothing stood out. What did you wait for, work around or do by hand?"]
    asked = state["asked"]
    if asked and (not log.is_file() or log.stat().st_mtime < asked[-1]):
        out.append("- You wrote nothing down after the last check-in.")
    if weekly:
        history = folder / "history"
        history.mkdir(exist_ok=True)
        old = sorted(history.glob("*.md"))[-4:]
        (history / f"{date.today().isoformat()}.md").write_text(words, encoding="utf-8")
        out.append(f"- Weekly: measure the numbers on your page again ({page})."
                   + (f" Compare them with {old[0]}. If one got half again as bad, find out why." if old else ""))
    out.append(f"""
Pick what costs most: in how you work, your subagents, your environment or your processes. "All good" is not an answer.
1. If it is yours, fix it now, inside your charter's limits. If it isn't, send it to whoever owns it, with the cost.
2. Look at your last change in {log}. Did its number move? If not, undo it or try something else.
3. Add one line there: date | self, subagents, environment or process | what was wrong | what you changed | the number before, and after. If nothing is worth fixing, write: date | none | why.
4. Tell the owner only what the charter says to speak up about, in one line with the number. If your last message left something for them, repeat it at the end.""")
    save(last=now, asked=[t for t in asked if now - t < 60 * 24 * HOUR] + [now], weekly=now if weekly else state["weekly"])
    return "\n".join(out)


def main():
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    text = checkin(event, time.time())
    if text:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "Stop", "additionalContext": text}}))


if __name__ == "__main__":
    main()

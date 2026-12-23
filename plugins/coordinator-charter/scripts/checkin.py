#!/usr/bin/env python3
"""Stop hook: every few hours, measure a coordinator's own session, and speak up when something passed a limit.

Reads the hook JSON on stdin. Silent for other sessions, when it is too soon, and when nothing passed a limit.
$COORDINATOR_CHECKIN_HOURS sets how often it measures (default 4, 0 turns check-ins off).
"""
import json
import os
import re
import sys
import time
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from coordinator import HOME, read, seat_of
from friction import LINE, last_text

HOUR = 3600
SLOW = 600                 # seconds before a tool call counts as a wait
WAITED = 1800              # seconds of such waits worth a check-in
FAILED = 5                 # failures with the same error
STOPPED = 2                # times the owner stopped or refused something
PROBLEMS = 2               # FRICTION lines from subagents
UNANSWERED = 2             # days another seat may leave a handoff unanswered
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


def error_line(content):
    """The first line that says what went wrong, or nothing when a command only answered "no", as grep does."""
    text = content if isinstance(content, str) else "\n".join(str(b.get("text", "")) for b in content or [] if isinstance(b, dict))
    lines = [" ".join(l.split()) for l in re.sub(r"</?tool_use_error>", "", text).splitlines() if l.strip()]
    if lines and re.fullmatch(r"Exit code \d+", lines[0]):
        lines = lines[1:] or ([] if lines[0] == "Exit code 1" else lines)
    if lines and lines[0].startswith("Traceback"):
        lines = lines[-1:]
    return re.sub(r"\d+", "#", lines[0])[:100] if lines else ""


def session_facts(path, offset, since):
    """What went slowly, failed or was stopped in one transcript, when it passed a limit."""
    calls, failed, slow, refused = {}, Counter(), [], 0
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
            elif b.get("type") == "tool_result":
                name, label, began = calls.get(b.get("tool_use_id"), ("", "", when))
                error = error_line(b.get("content")) if b.get("is_error") else ""
                if error.startswith(REFUSED):
                    refused += 1
                elif error:
                    failed[f"{name or 'a tool'}: {error}"] += 1
                if when - began >= SLOW and name not in WAITS_ON_PEOPLE | SUBAGENT_TOOLS:
                    slow.append((when - began, label))
            elif row.get("type") == "user" and str(b.get("text")).startswith(REFUSED[0]):
                refused += 1
    out = []
    if sum(s for s, _ in slow) >= WAITED:
        slow.sort(reverse=True)
        out.append(f"{len(slow)} tool calls took over 10 minutes, {sum(s for s, _ in slow) / 60:.0f} minutes in total. Longest: {slow[0][1]}, {slow[0][0] / 60:.0f} minutes.")
    out += [f"The same error {n} times. {error}" for error, n in failed.most_common(3) if n >= FAILED]
    if refused >= STOPPED:
        out.append(f"The owner stopped or refused something {refused} times.")
    return out


def subagent_facts(folder, since):
    """What the subagents said slowed them down, and what they left out. Also whether that passed a limit."""
    took, silent, problems, hidden = [], 0, [], []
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
        named = [h for h in hits if not re.match(r"none\b", h, re.I)]
        problems += named
        if not named:
            hidden += [f"{f.stem} named no friction, but: {fact}" for fact in session_facts(f, 0, 0)]
    if not took:
        return [], False
    took.sort(reverse=True)
    out = [f"{len(took)} subagents worked. The longest took {took[0][0] / 60:.0f} minutes ({took[0][1]}). {silent} gave no FRICTION line."]
    out += [f"A subagent reported: {p[:300]}" for p in problems[:6]]
    if len(problems) > 6:
        out.append(f"{len(problems) - 6} more FRICTION lines are in their reports.")
    out += hidden[:3]
    return out, bool(hidden) or len(problems) >= PROBLEMS


def due(friction, improvements):
    """Handoffs nobody answered, and changes whose number is due."""
    today, limit = date.today().isoformat(), (date.today() - timedelta(days=UNANSWERED)).isoformat()
    out = []
    for line in friction.splitlines():
        sent = re.search(r"\bsent to ([^|]+?),? (\d{4}-\d{2}-\d{2})", line, re.I)
        if sent and sent.group(2) <= limit and not re.search(r"\b(answered|closed)\b", line, re.I):
            out.append(f"No answer from {sent.group(1)} since {sent.group(2)}: {line.strip(' -')[:200]}. Ask once more. If you already did, tell the owner.")
    for line in improvements.splitlines():
        check = re.search(r"\bcheck (\d{4}-\d{2}-\d{2})", line, re.I)
        if check and check.group(1) <= today:
            out.append(f"Measure this now and write the number in place of the date: {line.strip(' -')[:200]}. If it didn't get better, undo it.")
    return out[:6]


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
    friction, history = folder / "friction.md", folder / "history"
    transcript = Path(event.get("transcript_path") or "").expanduser()
    size = transcript.stat().st_size if transcript.is_file() else 0

    def save(**new):
        state.update(new, session=event.get("session_id"), offset=size)
        state_file.write_text(json.dumps(state), encoding="utf-8")

    def keep_page():
        history.mkdir(exist_ok=True)
        (history / f"{date.today().isoformat()}.md").write_text(words, encoding="utf-8")

    try:
        state = json.loads(read(state_file))
    except (OSError, ValueError):
        state = {}
    words, noted, changed = (read(f) if f.is_file() else "" for f in (page, friction, log))
    if not state:
        keep_page()
        save(last=now, asked=[], weekly=now)
        return ""
    if now - state["last"] < every:
        return ""
    # A question to the owner stays the last thing on the screen, for up to a day.
    if now - state["last"] < 24 * HOUR and (event.get("last_assistant_message") or "").rstrip().rstrip("*_`)").endswith("?"):
        return ""

    since = state["last"]
    offset = state["offset"] if state.get("session") == event.get("session_id") else 0
    facts = session_facts(transcript, offset, since) if size else []
    agents, reported = subagent_facts(transcript.with_suffix(""), since)
    facts += due(noted, changed)
    overdue = trial_overdue(words)
    if overdue:
        facts.append(f"Your trial was due to end on {overdue}. Keep it or undo it.")
    weekly = now - state["weekly"] >= 7 * 24 * HOUR
    if not (facts or reported or weekly):
        save(last=now)
        return ""

    hours = (now - since) / HOUR
    out = [f"Check-in for coordinator `{seat}`, sent by a timer and not by the owner. Measured in the last {hours:.0f} hours:"]
    out += [f"- {f}" for f in facts + agents] or ["- Nothing passed a limit."]
    asked = state["asked"]
    if asked and (not log.is_file() or log.stat().st_mtime < asked[-1]):
        out.append("- You wrote nothing down after the last check-in.")
    if weekly:
        old = sorted(history.glob("*.md")) if history.is_dir() else []
        keep_page()
        against = " and ".join(dict.fromkeys(str(f) for f in (old[-4:][:1] + old[:1])))
        out.append(f"- Weekly: measure the numbers on your page again ({page})."
                   + (f" Compare them with {against}, and with the limit you wrote for each. If one got half again as bad or passed its limit, find out why." if old else ""))
        still = sum(bool(re.match(r"[\s-]*\d", l)) and not re.search(r"\bclosed\b", l, re.I) for l in noted.splitlines())
        out.append(f"- Weekly: {still} lines in {friction} are open. Close the ones that are fixed, with the date and what fixed them.")
        out.append("- Weekly: do the audit in your charter under \"Check the work that went smoothly\".")
    out.append(f"""
Look at what costs most: in how you work, your subagents, your environment or your processes.
1. If a fix costs less than the problem will, make it now, inside your charter's limits. If it isn't yours, send it to whoever owns it with the cost, and note in {friction}: sent to <seat> <date>.
2. Add one line to {log}: date | self, subagents, environment or process | what was wrong | what you changed | the number before | check <the date you will measure it again>. Don't guess the number after.
3. If no fix is worth its cost, change nothing and write: date | none | why. That is a good answer when it's true.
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

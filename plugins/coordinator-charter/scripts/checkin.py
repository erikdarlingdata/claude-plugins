#!/usr/bin/env python3
"""Stop hook: every few hours, measure a coordinator's own session, and speak up when something passed a limit.

Reads the hook JSON on stdin. Silent for other sessions, when it is too soon, and when nothing passed a limit.
The same fact can cause a check-in at most once a day.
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

from coordinator import HOME, PLUGIN, read, seat_of, write
from friction import final_report, problems_in

HOUR = 3600
DAY = 24 * HOUR
SLOW = 600                 # seconds before a call or a background job counts as a wait
WAITED = 1800              # seconds of slow calls worth a check-in
BACKGROUND = 7200          # seconds of slow background jobs worth a check-in
FAILED = 5                 # failures with the same error
STOPPED = 2                # times the owner stopped or refused something
PROBLEMS = 2               # FRICTION lines from subagents that the seat logged nothing about
UNANSWERED = 2             # days another seat may leave a handoff unanswered
MAX_READ = 100_000_000     # transcripts can be gigabytes, so read only the newest part
WAITS_ON_PEOPLE = {"AskUserQuestion", "ExitPlanMode"}
SUBAGENT_TOOLS = {"Agent", "Task"}
REFUSED = ("[Request interrupted by user", "The user doesn't want to proceed")
WATCHER = re.compile(r"\b(watch|listen|poll|monitor|inbox|re-?arm|tail\b)", re.I)  # meant to run long
DATE = r"\d{4}-\d{2}-\d{2}"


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


def blocks_of(row):
    message = row.get("message")
    content = message.get("content") if isinstance(message, dict) else row.get("content")
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def error_line(content):
    """The first line that says what went wrong, or nothing when a command only answered "no", as grep does."""
    text = content if isinstance(content, str) else "\n".join(str(b.get("text", "")) for b in content or [] if isinstance(b, dict))
    lines = [" ".join(l.split()) for l in re.sub(r"</?tool_use_error>", "", text).splitlines() if l.strip()]
    if lines and re.fullmatch(r"Exit code \d+", lines[0]):
        lines = lines[1:] or ([] if lines[0] == "Exit code 1" else lines)
    if lines and lines[0].startswith("Traceback"):
        lines = lines[-1:]
    # Long numbers are ids that differ between equal errors. Short ones, such as 404, can be the error.
    return re.sub(r"\d{4,}", "#", lines[0])[:100] if lines and re.search(r"[A-Za-z]", lines[0]) else ""


def total(kind, waits):
    waits.sort(reverse=True)
    return f"{len(waits)} {kind} took over 10 minutes, {sum(s for s, _ in waits) / 60:.0f} minutes added up. Longest: {waits[0][1]}, {waits[0][0] / 60:.0f} minutes."


def session_facts(path, offset, since):
    """(kind, fact) for what went slowly, failed or was stopped since then. Rows before `since` only supply starts."""
    calls, failed, slow, background, refused = {}, Counter(), [], [], []
    for row in rows(path, offset):
        when = seconds(row.get("timestamp"))
        for b in blocks_of(row):
            if b.get("type") == "tool_use":
                given = b.get("input") if isinstance(b.get("input"), dict) else {}
                command = str(given.get("command") or "")
                about = str(given.get("description") or " ".join(command.split()))[:60]
                calls[b.get("id")] = (b.get("name"), f"{b.get('name')} `{about}`" if about else str(b.get("name")), when,
                                      bool(given.get("run_in_background")) and b.get("name") not in SUBAGENT_TOOLS and not WATCHER.search(about))
                continue
            text = str(b.get("text") or "")
            # The first notice ends a job. The same notice can come again later, when the session reads it.
            for call in re.findall(r"<tool-use-id>([^<]+)<", text) if "<task-notification>" in text else []:
                _, label, began, waited = calls.pop(call, ("", "", when, False))
                if waited and began and when >= since and when - began >= SLOW:
                    background.append((when - began, label))
            if when < since:
                continue
            if b.get("type") == "tool_result":
                name, label, began, _ = calls.get(b.get("tool_use_id"), ("", "", when, False))
                error = error_line(b.get("content")) if b.get("is_error") else ""
                if error.startswith(REFUSED):
                    refused.append(when)
                elif error:
                    failed[f"{name or 'A tool'}: {error}"] += 1
                if when - began >= SLOW and name not in WAITS_ON_PEOPLE | SUBAGENT_TOOLS:
                    slow.append((when - began, label))
            elif row.get("type") == "user" and text.startswith(REFUSED[0]):
                refused.append(when)
    out = []
    if sum(s for s, _ in slow) >= WAITED:
        out.append(("slow", total("tool calls", slow)))
    if sum(s for s, _ in background) >= BACKGROUND:
        out.append(("background", total("background jobs", background)))
    out += [(f"failed {error}", f"The same error {n} times. {error}") for error, n in failed.most_common(3) if n >= FAILED]
    # One refusal can leave two rows.
    refused = [t for i, t in enumerate(refused) if not i or t - refused[i - 1] > 5]
    if len(refused) >= STOPPED:
        out.append(("refused", f"The owner stopped or refused something {len(refused)} times."))
    return out


def subagent_facts(folder, since):
    """What finished subagents said slowed them down, and what they left out. Also whether that passed a limit."""
    took, silent, problems, hidden = [], 0, [], []
    for f in folder.rglob("*.jsonl") if folder.is_dir() else []:
        if f.stat().st_mtime < since:
            continue
        read_rows = list(rows(f))
        stamps = [s for s in (seconds(r.get("timestamp")) for r in read_rows) if s]
        text = final_report(read_rows)
        if not stamps or not text:
            continue
        took.append((max(stamps) - min(stamps), f.stem))
        named, answered = problems_in(text)
        silent += not answered
        problems += named
        if not named:
            hidden += [f"{f.stem} named no friction, but: {fact}" for _, fact in session_facts(f, 0, 0)]
    if not took:
        return [], False
    took.sort(reverse=True)
    out = [f"{len(took)} subagents finished. The longest took {took[0][0] / 60:.0f} minutes ({took[0][1]}). {silent} gave no FRICTION line."]
    if problems:
        out.append(f"They reported {len(problems)} problems since you last wrote in your friction log or improvements:")
    out += [f"  {p[:300]}" for p in problems[:6]]
    if len(problems) > 6:
        out.append(f"  and {len(problems) - 6} more, in their reports.")
    out += hidden[:3]
    return out, bool(hidden) or len(problems) >= PROBLEMS


def entries(log):
    """The lines that start with a date. The rest is headings and instructions."""
    return [l for l in log.splitlines() if re.match(rf"[\s*-]*(\d\d-\d\d|{DATE})(?!\d)", l)]


def due(friction, improvements):
    """Two lists: handoffs nobody answered, and changes whose number is due."""
    today, limit = date.today().isoformat(), (date.today() - timedelta(days=UNANSWERED)).isoformat()
    handoffs, checks = [], []
    for line in entries(friction):
        sent = list(re.finditer(r"\bsent\b[^|]{0,15}?\bto\s+(\S+)", line, re.I))
        if not sent:
            continue
        rest, shown = line[sent[-1].start():], line.strip(" -*")[:200]
        if re.search(rf"\b(answered|closed|fixed|replied|owner told)\b\W*{DATE}", rest, re.I):
            continue
        dates = re.findall(DATE, rest)
        if not dates:
            handoffs.append(f"This handoff has no date, so nobody can see how long it waits. Add it as YYYY-MM-DD: {shown}")
            continue
        last = max((d for d in dates if d <= today), default=today)
        if last <= limit:
            handoffs.append(f"No answer from {sent[-1].group(1).strip('(),.:;|')} since {last}: {shown}. Ask again and add `asked again <date>`. If you already asked twice, tell the owner and add `owner told <date>`.")
    for line in entries(improvements):
        checks_here = list(re.finditer(rf"\bcheck\b[\s:*<|(]*(?:on|by|at)?[\s:*<(|]*({DATE})", line, re.I))
        if not checks_here or checks_here[-1].group(1) > today:
            continue
        if not re.search(r"\d|\b(kept|undid|undone|dropped)\b", re.sub(r"#\d+", "", line[checks_here[-1].end():]), re.I):
            checks.append(f"Measure this now and write the number after the date: {line.strip(' -*')[:200]}. If it didn't get better, undo it.")
    return handoffs, checks


def trial_overdue(page):
    section = re.search(r"^##+ [^\n]*\btrial\b[^\n]*\n(.*?)(?=^##|\Z)", page, re.M | re.S | re.I)
    text = section.group(1).strip() if section else ""
    dates = [] if re.match(r"\W*none\b", text, re.I) else re.findall(DATE, text)
    return max(dates) if dates and max(dates) < date.today().isoformat() else ""


def interval():
    try:
        return float(os.environ.get("COORDINATOR_CHECKIN_HOURS") or 4) * HOUR
    except ValueError:
        return 4 * HOUR


def load(path):
    """The seat's state. `seen` is per session: when it was last measured, the size then, and the size the time before."""
    try:
        state = json.loads(read(path))
        assert all(isinstance(state[k], t) for k, t in (("seen", dict), ("told", dict), ("asked", list), ("weekly", (int, float))))
        state["seen"] = {s: v for s, v in state["seen"].items() if isinstance(v, list) and len(v) == 3 and all(isinstance(n, (int, float)) for n in v)}
        return state
    except (OSError, ValueError, KeyError, TypeError, AssertionError):
        return {}


def checkin(event, now):
    """The text to give the session, or an empty string."""
    session = event.get("session_id") or ""
    seat, every = seat_of(session), interval()
    if not seat or not every > 0 or event.get("stop_hook_active"):
        return ""
    folder = HOME / "seats" / seat
    page, log, state_file = folder / "page.md", folder / "improvements.md", folder / "state.json"
    friction, history = folder / "friction.md", folder / "history"
    folder.mkdir(parents=True, exist_ok=True)
    given = event.get("transcript_path")
    transcript = Path(given).expanduser() if given else None
    size = transcript.stat().st_size if transcript and transcript.is_file() else 0
    words = read(page) if page.is_file() else ""

    def keep_page():
        if words and words != read(PLUGIN / "page-template.md").replace("{seat}", seat):
            history.mkdir(exist_ok=True)
            write(history / f"{date.today().isoformat()}.md", words)

    if not history.is_dir():
        keep_page()
    state = load(state_file) or {"seen": {}, "told": {}, "asked": [], "weekly": now}
    since, end, before = state["seen"].get(session) or (now, size, size)
    if session in state["seen"] and 0 <= now - since < every:
        return ""
    # A question to the owner stays the last thing on the screen, for up to a day.
    if session in state["seen"] and now - since < DAY and re.search(r"\?[*_`)\"'”’\s]*$", event.get("last_assistant_message") or ""):
        return ""
    if size < end:
        before = end = 0  # the transcript was rewritten

    def save():
        state["seen"].pop(session, None)
        state["seen"][session] = [now, size, end]
        state["seen"] = dict(list(state["seen"].items())[-5:])
        write(state_file, json.dumps(state))

    if session not in state["seen"] or since > now:
        save()
        return ""

    noted, changed = (read(f) if f.is_file() else "" for f in (friction, log))
    facts = session_facts(transcript, before, since) if size else []
    # Subagents count from the last time the seat wrote something down, or was asked to.
    heard = max([f.stat().st_mtime for f in (friction, log) if f.is_file()] + state["asked"][-1:] + [now - 7 * DAY])
    agents, reported = subagent_facts(transcript.with_suffix(""), heard) if transcript else ([], False)
    told = {k: t for k, t in state["told"].items() if now - t < DAY}
    for items in due(noted, changed):
        # The ones not raised today come first, so a long list can't hide the rest for good.
        facts += [(f, f) for f in sorted(items, key=lambda f: f in told)[:3]]
    overdue = trial_overdue(words)
    if overdue:
        facts.append(("trial", f"Your trial was due to end on {overdue}. Keep it or undo it, and write that on your page."))
    fresh = ({k for k, _ in facts} | ({"subagents"} if reported else set())) - set(told)
    weekly = now - state["weekly"] >= 7 * DAY
    if not (weekly or fresh):
        save()
        return ""

    out = [f"Check-in for coordinator `{seat}`, sent by a timer and not by the owner. Measured in the last {(now - since) / HOUR:.0f} hours:"]
    out += [f"- {f}" for f in [f for _, f in facts] + agents] or ["- Nothing passed a limit."]
    asked = state["asked"]
    if asked and (not log.is_file() or log.stat().st_mtime < asked[-1]):
        out.append("- You wrote nothing down after the last check-in.")
    if weekly:
        old = sorted(history.glob("*.md")) if history.is_dir() else []
        month = (date.today() - timedelta(days=28)).isoformat()
        against = dict.fromkeys(str(f) for f in [f for f in old if f.stem <= month][-1:] + old[:1])
        keep_page()
        out.append(f"- Weekly: measure the numbers on your page again ({page})."
                   + (f" Compare them with {' and '.join(against)}, and with the limit you wrote for each. If one got half again as bad or passed its limit, find out why." if old else ""))
        still = sum(not re.search(rf"\bclosed\b\W*{DATE}", l, re.I) for l in entries(noted))
        out.append(f"- Weekly: {still} lines in {friction} are open. Close the ones that are fixed: `closed <date>: what fixed it`.")
        out.append("- Weekly: do the audit in your charter under \"Check the work that went smoothly\".")
    out.append(f"""
Dates are YYYY-MM-DD. Look at what costs most: in how you work, your subagents, your environment or your processes.
1. If a fix costs less than the problem will, make it now, inside your charter's limits. If it isn't yours, send it to whoever owns it with the cost, and add to its line in {friction}: sent to <seat> <date>.
2. Add one line to {log}: date | self, subagents, environment or process | what was wrong | what you changed | the number before | check <the date you will measure it again>. Don't guess the number after.
3. If no fix is worth its cost, change nothing and write: date | none | why. That is a good answer when it's true.
4. Tell the owner only what the charter says to speak up about, in one line with the number. If your last message left something for them, repeat it at the end.""")
    state["asked"] = [t for t in asked if now - t < 60 * DAY] + [now]
    state["told"] = {**told, **{k: now for k in fresh}}
    if weekly:
        state["weekly"] = now
    save()
    return "\n".join(out)


def main():
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    text = checkin(event, time.time()) if isinstance(event, dict) else ""
    if text:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "Stop", "additionalContext": text}}))


if __name__ == "__main__":
    main()

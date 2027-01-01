"""Results log for agent waves and for changes to how agents work.

  wave-log.py wave SESSION "result text"              adds a WAVE line: this session's agents are logged up to now
  wave-log.py change SESSION "what" UNIT BEFORE       adds a CHANGE line with its before-number, prints its id
  wave-log.py change SESSION "what" none "reason"     a change that no number can judge
  wave-log.py after ID NUMBER ["note"]                adds the after-number
  wave-log.py check                                   one "key|text" line per problem (nothing = all logged)

SESSION is the first 8 characters of the session id. Lines go to the end of ~/.claude/wave-history.md. The first
wave or change line creates the file, and agents that finished before that are never reported. WAVE_LOG_HOME names
another folder than ~/.claude. A change to a rule or agent file counts as logged only when WHAT names the file, and a
pattern such as agents/lane*.md works too. ~/.claude/wave-names.json may map session ids to names.
"""
import datetime as dt, fnmatch, glob, json, os, re, sys

HOME = os.environ.get("WAVE_LOG_HOME") or os.path.expanduser("~/.claude")
LOG = f"{HOME}/wave-history.md"
NAMES = json.load(open(f"{HOME}/wave-names.json", encoding="utf-8")) if os.path.exists(f"{HOME}/wave-names.json") else {}
MIN_AGENTS, WAVE_HOURS, CHANGE_DAYS, EDIT_HOURS = 5, 12, 3, 3
RULES = ["CLAUDE.md", "TOKEN-GUARDRAILS.md", "DISPATCH-LINES.md", "agents/lane*.md", "agents/worker*.md"]
now = dt.datetime.now(dt.timezone.utc)


def stamp(t): return t.strftime("%Y-%m-%dT%H:%M:%SZ")
def parse(s): return dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ" if s.count(":") == 2 else "%Y-%m-%dT%H:%MZ").replace(tzinfo=dt.timezone.utc)
def who(s): return NAMES.get(s, f"session {s}")
def mtime(p): return dt.datetime.fromtimestamp(os.path.getmtime(p), dt.timezone.utc)
def lines(): return open(LOG, encoding="utf-8", errors="replace").read().splitlines() if os.path.exists(LOG) else []


def add(line):
    try:
        with open(LOG, "x", encoding="utf-8", newline="\n") as f: f.write(f"# Results log, started {stamp(now)}\n")
    except FileExistsError: pass
    raw = open(LOG, "rb").read()
    eol = "\r\n" if b"\r\n" in raw[-4000:] else "\n"
    with open(LOG, "ab") as f:
        f.write((("" if raw.endswith(b"\n") or not raw else eol) + " ".join(line.split()) + eol).encode("utf-8"))
    print(line)


def session(s):
    if not re.fullmatch(r"[0-9a-f]{8}", s): sys.exit("SESSION must be the first 8 characters of the session id")
    return s


def names(text, path):
    words = [w.strip("`'\".:") for w in re.split(r"[\s,;()]+", text)]
    return any(fnmatch.fnmatch(x, w) for w in words if w.endswith(".md") for x in (path, os.path.basename(path)))


def check():
    text = lines()
    first = next((m for l in text if (m := re.match(r"(?:# Results log, started |WAVE \[\S+ through |CHANGE \[\S+ \S+ )(\d\S+Z)", l))), None)
    if not first: return print("no-log|no result is logged yet: add a wave or a change line")
    start = parse(first[1])
    waves, changes, afters = {}, [], set()
    for l in text:
        if m := re.match(r"WAVE \[([0-9a-f]{8}) through (\S+?)\]", l): waves[m[1]] = parse(m[2]) + dt.timedelta(seconds=1)  # the stamp drops fractions
        elif m := re.match(r"CHANGE \[(c\S+) ([0-9a-f]{8}) (\S+?)\] (.*)", l):
            changes.append((m[1], m[2], parse(m[3]), m[4]))
        elif m := re.match(r"AFTER \[(c\S+) ", l): afters.add(m[1])
    for d in glob.glob(f"{HOME}/projects/*/*/subagents"):
        s = os.path.basename(os.path.dirname(d))[:8]
        ends = [t for t in map(mtime, glob.glob(d + "/*.jsonl")) if t > max(start, waves.get(s, start))]
        if len(ends) >= MIN_AGENTS and (h := (now - min(ends)).total_seconds() / 3600) >= WAVE_HOURS:
            print(f"wave-{s}|{who(s)} has {len(ends)} finished agents with no result logged, the oldest {h:.0f} h ago")
    for i, s, t, what in changes:
        if i not in afters and "| no number:" not in what and (now - t).days >= CHANGE_DAYS:
            print(f"change-{i}|change {i} by {who(s)} has no after-number since {stamp(t)}: {what[:110]}")
    for p in RULES:
        for f in glob.glob(f"{HOME}/{p}"):
            t = mtime(f)
            n = os.path.relpath(f, HOME).replace(os.sep, "/")
            logged = any(c + dt.timedelta(minutes=30) >= t and names(what, n) for _, _, c, what in changes)
            if t > start and not logged and (now - t).total_seconds() >= EDIT_HOURS * 3600:
                print(f"rule-{n}-{int(t.timestamp())}|{n} was edited at {stamp(t)} and no change that names it is logged")


def main(a):
    if a[:1] == ["check"]: return check()
    if a[:1] == ["wave"] and len(a) == 3: return add(f"WAVE [{session(a[1])} through {stamp(now)}] {a[2]}")
    if a[:1] == ["change"] and len(a) == 5:
        i = f"c{1 + sum(l.startswith('CHANGE [') for l in lines())}-{session(a[1])[:4]}"   # two sessions can log at once
        if a[3] == "none": tail = f"| no number: {a[4]}"
        elif re.search(r"\d", a[4]): tail = f"| unit: {a[3]} | before: {a[4]}"
        else: sys.exit("BEFORE must hold a number")
        return add(f"CHANGE [{i} {session(a[1])} {stamp(now)}] {a[2]} {tail}")
    if a[:1] == ["after"] and len(a) in (3, 4) and re.search(r"\d", a[2]):
        if not any(l.startswith(f"CHANGE [{a[1]} ") for l in lines()): sys.exit(f"no change {a[1]}")
        return add(f"AFTER [{a[1]} {stamp(now)}] {a[2]} {a[3] if len(a) == 4 else ''}")
    sys.exit(__doc__)


main(sys.argv[1:])

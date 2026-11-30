"""lane-audit: measure where subagent tokens went, one line per lane, from Claude Code transcripts.

usage:
  python lane-audit.py <session-dir-or-agent.jsonl> [...] [--since YYYY-MM-DDTHH:MM] [--all-types] [--detail N]

A session dir is <project>/<session-id> (or its subagents/ folder), under ~/.claude/projects. Only lane
transcripts (agentType or customAgentType "lane", "lane-<suffix>" or "<plugin>:lane") are read unless
--all-types. --since keeps transcripts that started at or after that UTC time (one dispatch batch).
--detail N lists each lane's N heaviest tool results. Run it a few minutes after dispatch too: a lane's
wd and iso show by then.

One line per lane, then a BATCH summary line when there is more than one lane. Columns:
  lane   the lane's name or description, cut to 28 characters
  min    minutes from its first to its last record
  calls  API calls (assistant messages)
  base   context on the first API call (system prompt, tools, skills, CLAUDE.md, memory)
  peak   the largest single pass. A call that used the advisor reports its passes summed at the top
         level, so peak reads its message iterations instead.
  g/call context growth per call = (peak - base) / calls, thinking stays in context
  out    output tokens
  think  share of output tokens that were thinking (output minus tool inputs and text)
  postW  calls after the first watchdog warning
  post$  the share of the lane's cost spent after that warning
  whole  characters returned by Read calls that passed no limit
  full   shell commands that ran a test executable or `dotnet test` with no filter (a full-suite run)
  bld    `dotnet build` and `msbuild` commands
  hookTO hook runs cut off by their timeout, a timed-out watchdog check lets that one call through
  wd     watchdog: warned = a warning reached the lane, on = the hook ran (it left a state file)
         and no warning was due, MISSED = the hook ran, but a tool call passed warn and no
         warning came, OFF = no state file, so the hook never ran for this lane. wd and postW need
         a context-watchdog hook that keeps one state file per transcript in <hooks dir>/state and a
         context-watchdog.json with a "warn" token count. The hooks dir is ~/.claude/hooks, or
         the folder in LANE_AUDIT_HOOKS_DIR. Without such a hook every lane reads OFF. To read a
         Windows session's transcripts from WSL (/mnt/c/...), point LANE_AUDIT_HOOKS_DIR at the
         Windows hooks folder, such as /mnt/c/Users/<you>/.claude/hooks.
  iso    wt = the lane started in a linked git worktree: a folder under .claude/worktrees, or one
         whose .git is a file that points into a repository's worktrees folder (git worktree add,
         anywhere, WSL included). NO = it started in a plain checkout or outside any repository,
         usually the shared checkout (an in-process teammate does). ? = the folder no longer exists
         and is not under .claude/worktrees, so its kind cannot be told.
         A transcript read across the WSL boundary has its paths translated: from WSL, C:\\x is read as
         /mnt/c/x; from Windows, a WSL transcript's /home/x is read as \\\\wsl.localhost\\<distro>\\home\\x.
  adv$   the advisor passes, priced at the advisor's model. They are not in the top-level usage.
  est$   estimate at Sonnet-tier $/M: input 2, cache write 4 (1h), cache read 0.2, output 10,
         opus x2, haiku x0.5, fable x5. Haiku 5.5 is x0.05, or x0.25 for a request whose prompt
         (cached tokens included) passes 100k: it bills that whole request at 5x. Includes adv$.
         Compare batches by it, don't quote it as a bill.
  rep    repeated work: the extra calls beyond the first when the same Read (path, offset, limit) or
         Grep/Glob (pattern, path) ran 3+ times, the same Edit (file, old_string) 2+ times, or the same
         Bash/PowerShell command text 2+ times. Status checks and test or build runs (git status/log/diff,
         gh pr view/checks, gh run, pre-push.sh, Tests.exe, dotnet test/build, pytest, npm test, cargo
         test and the like) never count. --detail N also lists each lane's 3 most repeated items
         (tool, 80-char key) when rep is above 0.
  err    tool results flagged is_error (a shell command's nonzero exit does not count), plus undone edits:
         git checkout -- <file>, git checkout ., git restore.
A CHECK line at the end names each lane with wd OFF or MISSED, or iso NO, and any subagent that called the advisor.
"""
import glob
import hashlib
import json
import os
import re
import sys
from datetime import datetime

BASE_PRICE = {"in": 2.0, "cw": 4.0, "cr": 0.2, "out": 10.0}
TIER = {"opus": 2.0, "sonnet": 1.0, "haiku": 0.5, "fable": 5.0}
# Commands that are status checks or test runs by nature: running one twice is not wasted work.
REP_EXEMPT_START = re.compile(r"(?:git\s+status|git\s+log|git\s+diff|gh\s+pr\s+view|gh\s+pr\s+checks|gh\s+run)\b")
REP_EXEMPT_ANY = re.compile(
    r"pre-push\.sh|Tests\.exe|dotnet (?:test|build)|pytest|npm (?:run )?(?:test|build)|cargo (?:test|build|check)"
    r"|go (?:test|build)|ctest|make test|mvn |gradle ")
REP_MIN = {"Read": 3, "Grep": 3, "Glob": 3, "Edit": 2, "Bash": 2, "PowerShell": 2}
# An edit thrown away: git checkout -- <file>, git checkout ., git restore (at the start of a command segment).
# Group 1 holds restore's arguments: restore --staged alone only unstages, see undoes_edit.
UNDO = re.compile(r"(?:^|[;&|\n])\s*git(?:\s+-C\s+\S+)?\s+(?:checkout\s+(?:--\s|\.(?:\s|$))|restore\b([^;&|\n]*))")
# A WSL path seen from Windows: \\wsl.localhost\<distro>\... or \\wsl$\<distro>\...
WSL_UNC = re.compile(r"^(\\\\wsl(?:\.localhost|\$)\\[^\\]+)(\\.*)?$", re.I)
HOOKS_DIR = os.environ.get("LANE_AUDIT_HOOKS_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "hooks")
LANE_TYPE = re.compile(r"^(?:[\w.-]+:)?lane(?:-[\w-]+)?$")
# A command segment that only looks at a test binary or a build log (ls, find, grep, ...) runs nothing.
# Counting those inflated the full-suite column.
LOOKS_ONLY = re.compile(
    r"\s*(?:ls|find|grep|rg|cat|head|tail|stat|file|wc|du|sed|awk|cut|echo|test|\[|"
    r"Test-Path|Get-Item|Get-ChildItem|Get-Content|Select-String)\b", re.I)


def tokens_in(u):
    return u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)


# Haiku 5.5: $0.10/$0.50 per M input/output, cache read $0.01, until a request's prompt
# passes 100k tokens, then the whole request bills at 5x. Older Haiku ids keep the x0.5 tier.
HAIKU_55 = re.compile(r"haiku-5[-.]5")
HAIKU_55_CLIFF = 100000


def tier_price(model, default="sonnet", prompt=0):
    if HAIKU_55.search((model or "").lower()):
        mult = 0.25 if prompt > HAIKU_55_CLIFF else 0.05
        return {k: v * mult for k, v in BASE_PRICE.items()}
    tier = next((k for k in TIER if k in (model or "").lower()), default)
    return {k: v * TIER[tier] for k, v in BASE_PRICE.items()}


def priced(u, price):
    return (u.get("input_tokens", 0) * price["in"] + u.get("cache_creation_input_tokens", 0) * price["cw"]
            + u.get("cache_read_input_tokens", 0) * price["cr"] + u.get("output_tokens", 0) * price["out"]) / 1e6


def watchdog_warn(model=""):
    """The watchdog's first warning for this model: a "by_model" key that is part of the model id wins."""
    try:
        cfg = json.load(open(os.path.join(HOOKS_DIR, "context-watchdog.json"), encoding="utf-8"))
        for key, override in (cfg.get("by_model") or {}).items():
            if key and key.lower() in (model or "").lower() and "warn" in override:
                return int(override["warn"])
        return int(cfg["warn"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return 200000


def has_watchdog_state(path):
    # A context-watchdog hook keeps state/<first 24 hex of sha256(transcript path)>.json, where the path
    # is the Windows form it builds from the hook input: backslashes, upper-case drive. A session under
    # a second config dir hashes ITS path, and that dir's projects folder can be a junction to
    # .claude\\projects, so the project folder's case can differ (c-- vs C--). Try each form.
    # Across the WSL boundary the hook saw the path on its own side: a Windows session's transcript read
    # from WSL (/mnt/c/...) was hashed as C:\..., and a WSL session's read from Windows
    # (\\wsl.localhost\<distro>\home\...) as /home/....
    p = os.path.normpath(os.path.abspath(path))
    bases = {p}
    mnt = re.match(r"/mnt/([a-z])/(.*)", p)
    if mnt:
        bases.add(mnt.group(1) + ":\\" + mnt.group(2).replace("/", "\\"))
    unc = WSL_UNC.match(p)
    if unc:
        bases.add((unc.group(2) or "\\").replace("\\", "/"))
    forms = set()
    for b in bases:
        if len(b) > 1 and b[1] == ":":
            b = b[0].upper() + b[1:]
        forms.add(b)
        m = re.match(r"(.*\\)(\.claude[^\\]*)\\projects\\([^\\]+)(\\.*)", b, re.I)
        if m:
            for root in {".claude", m.group(2)}:
                for proj in (m.group(3), m.group(3)[:1].lower() + m.group(3)[1:], m.group(3)[:1].upper() + m.group(3)[1:]):
                    forms.add(m.group(1) + root + "\\projects\\" + proj + m.group(4))
    return any(os.path.exists(os.path.join(HOOKS_DIR, "state", hashlib.sha256(f.encode("utf-8")).hexdigest()[:24] + ".json"))
               for f in forms)


def local_forms(p, transcript):
    """Path p as recorded in the transcript, plus the form this machine opens it by across the WSL boundary."""
    forms = [p]
    drive = re.match(r"([A-Za-z]):[\\/](.*)", p)
    if drive and os.name != "nt":  # a Windows session's folder, read from WSL
        forms.append("/mnt/" + drive.group(1).lower() + "/" + drive.group(2).replace("\\", "/"))
    elif p.startswith("/") and os.name == "nt":
        mnt = re.match(r"/mnt/([a-z])/(.*)", p)
        unc = WSL_UNC.match(os.path.abspath(transcript))
        if mnt:  # a WSL session's folder on a Windows drive
            forms.append(mnt.group(1).upper() + ":\\" + mnt.group(2).replace("/", "\\"))
        elif unc:  # a WSL session's own folder, through the transcript's \\wsl.localhost\<distro> share
            forms.append(unc.group(1) + p.replace("/", "\\"))
    return forms


def worktree_kind(cwd, transcript):
    """wt for a linked worktree, NO for a plain checkout or no repository, ? when the folder is gone."""
    if not cwd:
        return "NO"
    if re.search(r"[\\/]\.claude[\\/]worktrees[\\/]", cwd):
        return "wt"
    for d in local_forms(cwd, transcript):
        if not os.path.isdir(d):
            continue
        while True:
            git = os.path.join(d, ".git")
            if os.path.isdir(git):
                return "NO"
            if os.path.isfile(git):
                # A linked worktree's .git file says "gitdir: <repo>/.git/worktrees/<name>". A submodule's points
                # into .git/modules, and a submodule is not a worktree.
                try:
                    with open(git, encoding="utf-8", errors="replace") as h:
                        text = h.read(4096)
                except OSError:
                    text = ""
                return "wt" if re.search(r"[\\/]worktrees[\\/]", text) else "NO"
            up = os.path.dirname(d)
            if up == d:
                return "NO"
            d = up
    return "?"


def undoes_edit(cmd):
    """A command that throws away an edit. git restore --staged without --worktree only unstages."""
    for m in UNDO.finditer(cmd):
        args = (m.group(1) or "").split()
        staged = any(a == "--staged" or re.fullmatch(r"-[A-Za-z]*S[A-Za-z]*", a) for a in args)
        worktree = any(a == "--worktree" or re.fullmatch(r"-[A-Za-z]*W[A-Za-z]*", a) for a in args)
        if m.group(1) is not None and staged and not worktree:
            continue
        return True
    return False


def is_lane(m):
    return any(isinstance(t, str) and LANE_TYPE.match(t) for t in (m.get("agentType"), m.get("customAgentType")))


def when(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def result_text(c):
    if isinstance(c, str):
        return c
    return "".join(b.get("text", "") for b in c or [] if isinstance(b, dict))


def collect(args, all_types, since):
    files = []
    for a in args:
        if a.endswith(".jsonl"):
            files.append(a)
            continue
        d = a if os.path.basename(a.rstrip("/\\")) == "subagents" else os.path.join(a, "subagents")
        for meta in glob.glob(os.path.join(d, "*.meta.json")):
            try:
                m = json.load(open(meta, encoding="utf-8"))
            except ValueError:
                continue
            # A lane that ran as an in-process teammate records its name as agentType
            # and keeps "lane" in customAgentType, so check both.
            if all_types or is_lane(m):
                files.append(meta[: -len(".meta.json")] + ".jsonl")
    out = []
    for f in files:
        if not os.path.exists(f):
            continue
        first = None
        with open(f, encoding="utf-8") as h:
            for line in h:
                try:
                    t = json.loads(line).get("timestamp") if line.strip() else None
                except (ValueError, AttributeError):  # a line cut off mid-write, or not an object
                    continue
                if t:
                    first = t
                    break
        if since and first and when(first) < when(since + ("" if since.endswith("Z") else "Z")):
            continue
        out.append((first or "", f))
    return [f for _, f in sorted(out)]


def repeat_key(name, inp, cmd):
    """What makes two calls 'the same work', or None when the call is not counted."""
    if not isinstance(inp, dict) or name not in REP_MIN:
        return None
    if name == "Read":
        return f"{inp.get('file_path')} offset={inp.get('offset')} limit={inp.get('limit')}"
    if name in ("Grep", "Glob"):
        return f"{inp.get('pattern')} in {inp.get('path')}"
    if name == "Edit":
        return f"{inp.get('file_path')} :: {inp.get('old_string')}"
    # Bash / PowerShell: `git -C <dir> status` is still `git status`.
    plain = re.sub(r"^git\s+-C\s+\S+\s+", "git ", cmd.strip())
    if not plain or REP_EXEMPT_START.match(plain) or REP_EXEMPT_ANY.search(cmd):
        return None
    return cmd.strip()


def audit(path, detail):
    meta_path = path[: -len(".jsonl")] + ".meta.json"
    try:
        with open(meta_path, encoding="utf-8") as h:
            meta = json.load(h)
    except (OSError, ValueError):
        meta = {}
    usage, order, uses, results = {}, [], {}, []
    tooled = set()  # assistant messages that made a tool call, the watchdog measures only those
    first = last = cwd = None
    warned_at = None
    model = meta.get("model") or ""
    chars_tool = chars_text = 0
    full = builds = hook_to = errs = 0
    calls = {}  # (tool, key) -> times called, for the rep column
    for line in open(path, encoding="utf-8"):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        t = r.get("timestamp")
        if t:
            first = first or t
            last = t
        cwd = cwd or r.get("cwd")
        at = r.get("attachment") or {}
        if at.get("type") == "model" and not model:
            model = (at.get("identity") or {}).get("modelId", "")
        if at.get("type") == "hook_additional_context" and warned_at is None and "watchdog" in json.dumps(at).lower():
            warned_at = len(order)
        if at.get("timedOut"):  # hook_cancelled at its timeout, the watchdog fails open on that call
            hook_to += 1
        m = r.get("message")
        if not isinstance(m, dict):
            continue
        if r.get("type") == "assistant":
            mid = m.get("id")
            if mid not in usage:
                order.append(mid)
            usage[mid] = m.get("usage") or {}  # last streamed chunk carries the totals
            for b in m.get("content") or []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text":
                    chars_text += len(b.get("text", ""))
                elif b.get("type") == "tool_use":
                    tooled.add(mid)
                    inp = b.get("input") or {}
                    chars_tool += len(json.dumps(inp))
                    uses[b["id"]] = (b["name"], inp)
                    cmd = inp.get("command", "") if isinstance(inp, dict) else ""
                    rk = repeat_key(b["name"], inp, cmd)
                    if rk:
                        calls[(b["name"], rk)] = calls.get((b["name"], rk), 0) + 1
                    if b["name"] in ("Bash", "PowerShell") and undoes_edit(cmd):
                        errs += 1
                    # The whole command minus its look-only segments: a run often names the exe in one segment
                    # ($exe = '...Tests.exe') and passes its filter in the next (& $exe -class ...).
                    runs = " ".join(s for s in re.split(r"[;|&\n]+", cmd) if not LOOKS_ONLY.match(s))
                    if re.search(r"Tests\.exe|dotnet test", runs):
                        # A filtered run, or a call that only lists or describes (--help, --list-tests, --info).
                        full += 0 if re.search(r"-(class|method|trait)\b|--filter|--help|--list-tests|--info", runs) else 1
                    if re.search(r"dotnet build|msbuild", runs):
                        builds += 1
        elif r.get("type") == "user" and isinstance(m.get("content"), list):
            for b in m["content"]:
                if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("is_error"):
                    # A shell command's nonzero exit (grep with no match, a failing test) is normal work, not an
                    # error: only a refused or broken call counts (a denial, a hook block, a bad Edit).
                    c = b.get("content")
                    c = c if isinstance(c, str) else " ".join(x.get("text", "") for x in c or [] if isinstance(x, dict))
                    shell = (uses.get(b.get("tool_use_id")) or ("",))[0] in ("Bash", "PowerShell")
                    if not (shell and c.lstrip().startswith("Exit code")):
                        errs += 1
                if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id") in uses:
                    name, inp = uses[b["tool_use_id"]]
                    n = len(result_text(b.get("content")))
                    whole = name == "Read" and not inp.get("limit")
                    label = inp.get("command") or inp.get("file_path") or inp.get("pattern") or ""
                    results.append((n, name, whole, str(label).replace("\n", " ")[:120]))
    def ctx(u):
        passes = [i for i in u.get("iterations") or [] if i.get("type") == "message"]
        return max(map(tokens_in, passes)) if passes else tokens_in(u)

    def advisor(u):
        return [i for i in u.get("iterations") or [] if i.get("type") == "advisor_message"]

    def adv_cost(u):
        return sum(priced(i, tier_price(i.get("model"), "opus")) for i in advisor(u))

    def cost(u):
        return priced(u, tier_price(model, prompt=ctx(u))) + adv_cost(u)

    us = [usage[i] for i in order]
    if not us:
        return None
    ctxs = [ctx(u) for u in us]
    total = sum(cost(u) for u in us)
    adv_calls = sum(len(advisor(u)) for u in us)
    adv_total = sum(adv_cost(u) for u in us)
    out_tok = sum(u.get("output_tokens", 0) for u in us)
    visible = (chars_tool + chars_text) / 3.0  # ~3 chars per token for code-heavy text
    post_calls = len(us) - warned_at if warned_at is not None else 0
    post_cost = sum(cost(u) for u in us[warned_at:]) if warned_at is not None else 0.0
    seen = [ctx(usage[i]) for i in order if i in tooled]
    if warned_at is not None:
        wd = "warned"
    elif not has_watchdog_state(path):
        wd = "OFF"
    elif seen and max(seen) >= watchdog_warn(model):
        wd = "MISSED"
    else:
        wd = "on"
    repeated = sorted(((n, k) for k, n in calls.items() if n >= REP_MIN[k[0]]), key=lambda x: -x[0])
    rep_extra = sum(n - 1 for n, _ in repeated)
    iso = worktree_kind(cwd, path)
    row = {
        "name": (meta.get("name") or meta.get("description") or os.path.basename(path))[:28],
        "min": (when(last) - when(first)).total_seconds() / 60 if first and last else 0,
        "calls": len(us),
        "base": ctxs[0],
        "peak": max(ctxs),
        "g": (max(ctxs) - ctxs[0]) / max(1, len(us)),
        "cost": total,
        "adv_calls": adv_calls,
        "adv_cost": adv_total,
        "out": out_tok,
        "think": max(0.0, 1 - visible / out_tok) if out_tok else 0.0,
        "post_calls": post_calls,
        "post_share": post_cost / total if total else 0.0,
        "whole": sum(n for n, _, w, _ in results if w),
        "full": full,
        "builds": builds,
        "hook_to": hook_to,
        "rep": rep_extra,
        "err": errs,
        "wd": wd,
        "iso": iso,
        "cwd": cwd,
        "model": model,
        "teammate": meta.get("taskKind") == "in_process_teammate",
        "lane": is_lane(meta),
    }
    print(f"{row['name']:28} {row['min']:4.0f} {row['calls']:5} {row['base'] / 1000:4.0f}k {row['peak'] / 1000:4.0f}k"
          f" {row['g'] / 1000:5.2f}k {row['out'] / 1000:5.0f}k {100 * row['think']:5.0f}% {post_calls:5}"
          f" {100 * row['post_share']:5.0f}% {row['whole'] / 1000:5.0f}k {full:4} {builds:4} {hook_to:6}"
          f" {wd:>6} {iso:>3} {adv_total:5.2f} {total:6.2f} {rep_extra:4} {errs:4}")
    if detail and rep_extra:
        for n, (name, key) in repeated[:3]:
            print(f"      rep x{n} {name}: {key.replace(chr(10), ' ')[:80]}")
    for n, name, w, label in sorted(results, reverse=True)[:detail]:
        print(f"      {n / 1000:5.1f}k {name}{' WHOLE' if w else ''}: {label}")
    return row


def main():
    args = sys.argv[1:]
    detail, since, all_types = 0, None, "--all-types" in args
    args = [a for a in args if a != "--all-types"]
    for flag in ("--detail", "--since"):
        if flag in args:
            i = args.index(flag)
            if i + 1 >= len(args):
                sys.exit(f"{flag} needs a value\n{__doc__.split(chr(10) + chr(10))[1]}")
            if flag == "--detail":
                if not args[i + 1].isdigit():
                    sys.exit(f"--detail needs a whole number, not {args[i + 1]!r}")
                detail = int(args[i + 1])
            else:
                since = args[i + 1]
            del args[i:i + 2]
    files = collect(args, all_types, since)
    if not files:
        sys.exit("no transcripts matched")
    print(f"{'lane':28} {'min':>4} {'calls':>5} {'base':>5} {'peak':>5} {'g/call':>6} {'out':>6} {'think':>6}"
          f" {'postW':>5} {'post$':>6} {'whole':>6} {'full':>4} {'bld':>4} {'hookTO':>6} {'wd':>6} {'iso':>3} {'adv$':>5}"
          f" {'est$':>6} {'rep':>4} {'err':>4}")
    rows = [r for r in (audit(f, detail) for f in files) if r]
    if len(rows) > 1:
        n = len(rows)
        cost = sum(r["cost"] for r in rows)
        post = sum(r["post_share"] * r["cost"] for r in rows)
        print(f"BATCH {n} lanes: est ${cost:.2f} (${cost / n:.2f}/lane) | peak max {max(r['peak'] for r in rows) / 1000:.0f}k"
              f" | lanes past 200k {sum(r['peak'] > 200000 for r in rows)}"
              f"{''.join(f' | haiku-5.5 lanes past 100k {h}' for h in [sum(r['peak'] > HAIKU_55_CLIFF for r in rows if HAIKU_55.search(r['model'].lower()))] if any(HAIKU_55.search(r['model'].lower()) for r in rows))}"
              f" | post-warning {100 * post / cost:.0f}% of cost"
              f" | avg g/call {sum(r['g'] for r in rows) / n / 1000:.2f}k | avg base {sum(r['base'] for r in rows) / n / 1000:.0f}k"
              f" | avg think {100 * sum(r['think'] for r in rows) / n:.0f}% | whole-read {sum(r['whole'] for r in rows) / 1000:.0f}k chars"
              f" | hook timeouts {sum(r['hook_to'] for r in rows)}"
              f" | advisor {sum(r['adv_calls'] for r in rows)} calls ${sum(r['adv_cost'] for r in rows):.2f}"
              f" | watchdog OFF/MISSED {sum(r['wd'] in ('OFF', 'MISSED') for r in rows if r['lane'])}"
              f" | outside a worktree {sum(r['iso'] == 'NO' for r in rows if r['lane'])}")
    for r in rows:
        problems = []
        if r["lane"] and r["wd"] in ("OFF", "MISSED"):
            problems.append("watchdog " + r["wd"])
        if r["lane"] and r["iso"] == "NO":
            problems.append("started outside a worktree, in " + str(r["cwd"]))
        if r["adv_calls"]:
            problems.append(f"called the advisor {r['adv_calls']}x (${r['adv_cost']:.2f}), and a lane is told never to")
        if problems:
            print(f"CHECK {r['name']}: {'; '.join(problems)}{' (in-process teammate)' if r['teammate'] else ''}")


if __name__ == "__main__":
    main()

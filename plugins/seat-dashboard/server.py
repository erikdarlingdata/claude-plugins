#!/usr/bin/env python3
"""Seat dashboard: one local page for every running agent seat.

Python 3.9+, standard library only. Binds 127.0.0.1 only.
Run:  python3 server.py --config seat-dashboard.json
"""
import argparse
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

MAX_TEXT = 4000
MAX_BODY = 65536
UPDATE_CLIP = 600
ASK_CLIP = 160
WAIT_KINDS = ("review", "approval", "ci", "person", "other")
HERE = Path(__file__).resolve().parent

DEFAULTS = {
    "port": 8787,
    "person": "Erik",
    "state_dir": "~/.seat-dashboard",
    "boards_dir": "~/.seat-dashboard/boards",
    "pi_sessions_dir": "~/.pi/agent/sessions",
    "intercom_cmd": ["npx", "--yes", "tsx", "~/.pi/agent/npm/node_modules/pi-intercom/cli.ts"],
    "claude_dirs": ["~/.claude"],
    "claude_delivery": {"mode": "dropfile", "dir": "~/seat-notes",
                        "name_pattern": "{stamp}-seat-dashboard-NOTE-to-{seat}-ask-{askId}.md"},
    "extra_pages": [],
    # Seats whose name matches are not shown: intercom CLI bridges and subagent entries ("type#id").
    "hide_seats": "#|^pi-intercom-cli$",
    # An ask whose text matches needs the person's yes inside the seat's own session (production, write rights,
    # formal PR approvals, force-pushes). The page shows "confirm in session" and offers Reply only.
    "in_session_pattern": "(?i)\\[in session\\]",
    "pr_panel": {"enabled": False, "query": "is:open is:pr author:@me"},
}


# ---------------------------------------------------------------- config
def _x(p):
    return os.path.expanduser(str(p))


def load_config(path=None):
    cfg = json.loads(json.dumps(DEFAULTS))
    if path:
        with open(_x(path), encoding="utf-8") as f:
            user = json.load(f)
        for k, v in user.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    return cfg


# ---------------------------------------------------------------- helpers
def parse_ts(v):
    """Epoch seconds from an ISO string or a number (s or ms). None if unknown."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v / 1000.0 if v > 1e11 else float(v)
    s = str(v).strip()
    try:
        return parse_ts(float(s))
    except ValueError:
        pass
    s = re.sub(r"Z$", "+00:00", s)
    s = re.sub(r"\.(\d+)", lambda m: "." + (m.group(1) + "000000")[:6], s, count=1)
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.timestamp()


def reverse_lines(path, chunk=1 << 20):
    """Yield the lines of a file as bytes, last line first, reading from the end."""
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        pos = f.tell()
        pieces = []  # the start of a line that runs past the chunk just read, newest piece last; joined once
        while pos > 0:
            n = min(chunk, pos)
            pos -= n
            f.seek(pos)
            buf = f.read(n)
            if b"\n" not in buf:
                pieces.append(buf)  # no copy per chunk, so a line of many MB stays linear
                continue
            parts = buf.split(b"\n")
            last = parts[-1] + b"".join(reversed(pieces))
            pieces = [parts[0]]
            for line in [last] + list(reversed(parts[1:-1])):
                if line.strip():
                    yield line
        tail = b"".join(reversed(pieces))
        if tail.strip():
            yield tail


def assistant_text(obj):
    """Text parts of an assistant message (thinking and tool parts skipped), or None."""
    msg = obj.get("message")
    if not isinstance(msg, dict) or msg.get("role") != "assistant":
        return None
    content = msg.get("content")
    if isinstance(content, str):
        return content.strip() or None
    if not isinstance(content, list):
        return None
    texts = [p.get("text", "") for p in content
             if isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text"), str)]
    out = "\n".join(t for t in texts if t.strip()).strip()
    return out or None


_ASK_MARK = re.compile(rb'"customType"\s*:\s*"open-asks"')
_ASST_MARK = re.compile(rb'"role"\s*:\s*"assistant"')


def _apply_line(line, line_type, want_asks, res):
    """Forward pass: a later line replaces what an earlier one set."""
    if _ASST_MARK.search(line):
        try:
            o = json.loads(line)
        except ValueError:
            o = None
        if isinstance(o, dict) and o.get("type") == line_type:
            t = assistant_text(o)
            if t:
                res["update"] = {"text": t, "at": o.get("timestamp") or o["message"].get("timestamp")}
                res["model"] = o["message"].get("model")
    if want_asks and _ASK_MARK.search(line):
        try:
            o = json.loads(line)
        except ValueError:
            o = None
        if isinstance(o, dict) and o.get("type") == "custom" and o.get("customType") == "open-asks":
            data = o.get("data")
            res["asks"] = normalize_asks(data.get("asks") if isinstance(data, dict) else None)


def scan_transcript(path, line_type, want_asks):
    """One backward pass. Returns {asks, update:{text,at}, model}.
    line_type: 'message' for pi files, 'assistant' for Claude Code files."""
    asks = None
    update = None
    model = None
    for line in reverse_lines(path):
        if update is None and _ASST_MARK.search(line):
            try:
                o = json.loads(line)
            except ValueError:
                o = None
            if isinstance(o, dict) and o.get("type") == line_type:
                t = assistant_text(o)
                if t:
                    update = {"text": t, "at": o.get("timestamp") or o["message"].get("timestamp")}
                    model = o["message"].get("model")
        if want_asks and asks is None and _ASK_MARK.search(line):
            try:
                o = json.loads(line)
            except ValueError:
                o = None
            if isinstance(o, dict) and o.get("type") == "custom" and o.get("customType") == "open-asks":
                data = o.get("data")
                asks = normalize_asks(data.get("asks") if isinstance(data, dict) else None)
        if update is not None and (asks is not None or not want_asks):
            break
    return {"asks": asks or [], "update": update, "model": model}


def normalize_asks(raw):
    out = []
    if not isinstance(raw, list):
        return out
    for a in raw:
        if isinstance(a, dict) and "id" in a:
            out.append({"id": a.get("id"), "text": str(a.get("text") or ""),
                        "recommendation": str(a.get("recommendation") or ""),
                        "from": str(a.get("from") or ""), "addedAt": a.get("addedAt")})
    return out


_scan_cache = {}


def cached_scan(path, line_type, want_asks):
    try:
        st = os.stat(path)
    except OSError:
        return None
    kind = (line_type, want_asks)
    hit = _scan_cache.get(path)
    if hit and hit["kind"] == kind and hit["mtime"] == st.st_mtime_ns and hit["size"] == st.st_size:
        return hit["res"]
    try:
        if hit and hit["kind"] == kind and hit["ino"] == st.st_ino and st.st_size >= hit["offset"] >= 0:
            # The file grew (session files are append-only): read only the new complete lines, not the whole file.
            res = dict(hit["res"])
            with open(path, "rb") as f:
                f.seek(hit["offset"])
                new = f.read(st.st_size - hit["offset"])
            end = new.rfind(b"\n") + 1  # a half-written last line waits for the next poll
            for line in new[:end].split(b"\n"):
                if line.strip():
                    _apply_line(line, line_type, want_asks, res)
            offset = hit["offset"] + end
        else:
            res = scan_transcript(path, line_type, want_asks)
            offset = st.st_size
            with open(path, "rb") as f:  # stop before a half-written last line, so the next poll reads it whole
                if st.st_size:
                    f.seek(max(0, st.st_size - 1))
                    if f.read(1) != b"\n":
                        f.seek(max(0, st.st_size - (1 << 20)))
                        chunk = f.read()
                        cut = chunk.rfind(b"\n")
                        offset = st.st_size - len(chunk) + cut + 1 if cut >= 0 else -1  # -1: rescan in full next time
    except OSError:
        return None
    _scan_cache[path] = {"kind": kind, "ino": st.st_ino, "mtime": st.st_mtime_ns, "size": st.st_size, "offset": offset, "res": res}
    return res


def safe_name(s):
    return re.sub(r"[^A-Za-z0-9._-]", "_", str(s)) or "_"


def run_cmd(argv, timeout):
    """The only place a child process starts. argv list, no shell."""
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, shell=False)


# ---------------------------------------------------------------- boards
def parse_board(path):
    """Returns (board, error). Never raises."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        return None, "cannot read board: %s" % str(e)[:120]
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return None, "board must be an object with an items list"
    items = []
    for i, it in enumerate(data["items"]):
        if not isinstance(it, dict) or not isinstance(it.get("title"), str) or not it["title"].strip():
            return None, "item %d has no title" % i
        w = str(it.get("waiting_on") or "other")
        if w not in WAIT_KINDS and not (w.startswith("seat:") and len(w) > 5):
            w = "other"
        items.append({"title": it["title"], "link": it.get("link") if isinstance(it.get("link"), str) else None,
                      "repo": it.get("repo") if isinstance(it.get("repo"), str) else None,
                      "state": str(it.get("state") or ""), "waiting_on": w,
                      "since": it.get("since"), "note": str(it.get("note") or "")})
    return {"seat": str(data.get("seat") or Path(path).stem), "updated": data.get("updated"), "items": items}, None


def load_boards(boards_dir):
    """{file stem: (board, error)}"""
    out = {}
    d = Path(_x(boards_dir))
    if not d.is_dir():
        return out
    for p in sorted(d.glob("*.json")):
        out[p.stem] = parse_board(p)
    return out


# ---------------------------------------------------------------- seats
def pi_seats(cfg, app):
    now = time.time()
    if now - app.intercom_at > 8:
        argv = [_x(a) for a in cfg["intercom_cmd"]] + ["list", "--json"]
        sessions, err = [], None
        try:
            r = run_cmd(argv, 30)
            if r.returncode != 0:
                err = (r.stderr or r.stdout or "intercom list failed").strip()[:200]
            else:
                data = json.loads(r.stdout)
                sessions = data.get("sessions", []) if isinstance(data, dict) else []
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            err = str(e)[:200]
        app.intercom_cache, app.intercom_err, app.intercom_at = sessions, err, now
    root = Path(_x(cfg["pi_sessions_dir"]))
    seats = []
    for s in app.intercom_cache:
        if not isinstance(s, dict) or not s.get("id"):
            continue
        sid = str(s["id"])
        info = None
        if re.fullmatch(r"[A-Za-z0-9_-]+", sid) and root.is_dir():
            # A session's file keeps its path, so find it once: a glob walks every file of every session.
            path = app.session_paths.get(sid)
            if not path or not os.path.exists(path):
                files = sorted(root.glob("*/*%s*.jsonl" % sid), key=lambda p: p.stat().st_mtime, reverse=True)
                path = str(files[0]) if files else None
                app.session_paths[sid] = path
            if path:
                info = cached_scan(path, "message", True)
        seats.append({"runtime": "pi", "name": s.get("name") or sid[:8], "id": sid,
                      "status": s.get("status") or "unknown",
                      "model": s.get("model") or (info or {}).get("model"), "cwd": s.get("cwd"),
                      "update": (info or {}).get("update"), "asks": (info or {}).get("asks", [])})
    return seats


def pid_alive(pid):
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (OSError, ValueError, OverflowError, TypeError):
        return False
    return True


def claude_seats(cfg):
    seats = []
    for d in cfg["claude_dirs"]:
        base = Path(_x(d))
        asks_by_session = {}
        for sp in sorted((base / "plugins" / "store").glob("open-asks_*.json")):
            try:
                data = json.loads(sp.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict):
                for k, v in data.items():
                    if k.startswith("asks:") and isinstance(v, dict):
                        asks_by_session[k[5:]] = normalize_asks(v.get("asks"))
        for f in sorted((base / "sessions").glob("*.json")):
            if not re.fullmatch(r"\d+\.json", f.name):
                continue  # never touch the .key files
            try:
                j = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(j, dict) or not j.get("sessionId") or not pid_alive(j.get("pid")):
                continue
            sid, cwd = str(j["sessionId"]), str(j.get("cwd") or "")
            if not re.fullmatch(r"[A-Za-z0-9_-]+", sid):
                continue
            tp = base / "projects" / cwd.replace("/", "-") / (sid + ".jsonl")
            if not tp.is_file():
                alt = list((base / "projects").glob("*/%s.jsonl" % safe_name(sid)))
                tp = alt[0] if alt else None
            info = cached_scan(str(tp), "assistant", False) if tp else None
            seats.append({"runtime": "claude", "name": j.get("name") or sid[:8], "id": sid,
                          "status": j.get("status") or "unknown", "model": (info or {}).get("model"),
                          "cwd": cwd, "update": (info or {}).get("update"),
                          "asks": asks_by_session.get(sid, [])})
    return seats


# ---------------------------------------------------------------- PR panel
PR_QUERY = ("query($q:String!){search(query:$q,type:ISSUE,first:30){nodes{... on PullRequest{"
            "title url number repository{nameWithOwner} createdAt reviewDecision "
            "reviewRequests(first:10){nodes{requestedReviewer{... on Team{slug name} ... on User{login}}}} "
            "latestOpinionatedReviews(first:50){nodes{state}}}}}}")


def fetch_prs(cfg):
    q = cfg["pr_panel"].get("query") or "is:open is:pr author:@me"
    try:
        r = run_cmd(["gh", "api", "graphql", "-f", "query=" + PR_QUERY, "-f", "q=" + q], 30)
        if r.returncode != 0:
            return {"error": (r.stderr or "gh failed").strip()[:200], "prs": []}
        nodes = json.loads(r.stdout)["data"]["search"]["nodes"]
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as e:
        return {"error": str(e)[:200], "prs": []}
    prs = []
    for n in nodes:
        if not isinstance(n, dict) or "url" not in n:
            continue
        rev = []
        for rq in (n.get("reviewRequests") or {}).get("nodes", []):
            rr = (rq or {}).get("requestedReviewer") or {}
            rev.append(rr.get("slug") or rr.get("login") or rr.get("name"))
        approvals = sum(1 for x in (n.get("latestOpinionatedReviews") or {}).get("nodes", [])
                        if (x or {}).get("state") == "APPROVED")
        prs.append({"title": n.get("title"), "url": n["url"], "number": n.get("number"),
                    "repo": (n.get("repository") or {}).get("nameWithOwner"),
                    "created": n.get("createdAt"), "decision": n.get("reviewDecision"),
                    "requested": [x for x in rev if x], "approvals": approvals})
    return {"error": None, "prs": prs}


_REFRESH = re.compile(r"http-equiv\s*=\s*[\"']?refresh", re.I)
_META = b'<meta http-equiv="refresh" content="60">'


def render_extra_page(raw):
    """Add a 60 s refresh tag when the page has none."""
    if _REFRESH.search(raw.decode("utf-8", "replace")):
        return raw
    m = re.search(rb"<head[^>]*>", raw, re.I)
    if m:
        return raw[:m.end()] + _META + raw[m.end():]
    return _META + raw


# ---------------------------------------------------------------- app
class App:
    def __init__(self, cfg):
        self.cfg = cfg
        self.state_dir = Path(_x(cfg["state_dir"]))
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.token = self._token()
        # The /page/ cookie gets its own value: browsers send cookies to every port on a host, so the API token
        # must not be in one. A restart makes a new value; opening the main page sets it again.
        self.page_secret = secrets.token_urlsafe(32)
        self.answers_path = self.state_dir / "answers.jsonl"
        self.session_paths = {}  # pi session id -> its .jsonl path, see pi_seats()
        self.lock = threading.Lock()
        self.intercom_at, self.intercom_cache, self.intercom_err = 0.0, [], None
        self.pr_at, self.pr_cache = 0.0, None

    def _token(self):
        p = self.state_dir / "token"
        if p.exists():
            return p.read_text(encoding="utf-8").strip()
        tok = secrets.token_hex(32)
        fd = os.open(str(p), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(tok)
        return tok

    def records(self):
        out = []
        try:
            with open(self.answers_path, encoding="utf-8") as f:
                for line in f:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        pass
        except OSError:
            pass
        return out

    def seats(self):
        hide = self.cfg.get("hide_seats") or ""
        pat = self.cfg.get("in_session_pattern") or ""
        out = []
        for s in pi_seats(self.cfg, self) + claude_seats(self.cfg):
            if hide and re.search(hide, s["name"] or ""):
                continue
            for a in s["asks"]:
                a["in_session"] = bool(pat and re.search(pat, a.get("text") or ""))
            out.append(s)
        return out

    def state(self):
        seats = self.seats()
        boards = load_boards(self.cfg["boards_dir"])
        recs = self.records()
        done = {(r.get("seat_id"), str(r.get("ask_id"))): r for r in recs if r.get("delivered")}
        asks, groups, used = [], {}, set()
        for s in seats:
            b = boards.get(s["name"])
            used.add(s["name"])
            s["board"], s["board_error"] = (b if b else (None, None))
            if s["update"]:
                s["update"] = dict(s["update"], text=s["update"]["text"][:UPDATE_CLIP])
            for a in s["asks"]:
                a["answered"] = done.get((s["id"], str(a["id"])))
                asks.append(dict(a, seat=s["name"], seat_id=s["id"], runtime=s["runtime"]))
        board_errors = {}
        for stem, (b, err) in boards.items():
            if err:
                board_errors[stem] = err
            elif b:
                for it in b["items"]:
                    groups.setdefault(it["waiting_on"], []).append(dict(it, seat=stem))
        asks.sort(key=lambda a: (parse_ts(a["addedAt"]) is None, parse_ts(a["addedAt"]) or 0))
        pr = None
        if self.cfg["pr_panel"].get("enabled"):
            ttl = 300 if (self.pr_cache and not self.pr_cache["error"]) else 60
            if self.pr_cache is None or time.time() - self.pr_at > ttl:
                self.pr_cache, self.pr_at = fetch_prs(self.cfg), time.time()
            pr = self.pr_cache
        return {"now": time.time(), "person": self.cfg["person"], "seats": seats, "asks": asks,
                "waiting_on": groups, "board_errors": board_errors, "pr_panel": pr,
                "intercom_error": self.intercom_err,
                "extra_pages": [p["name"] for p in self.cfg.get("extra_pages", []) if p.get("name")], "answered": recs[-50:]}

    # ---- delivery
    def deliver(self, seat, text, ask_id):
        """Returns (delivered, error)."""
        try:
            if seat["runtime"] == "pi":
                argv = [_x(a) for a in self.cfg["intercom_cmd"]] + [
                    "send", "--to", seat["id"], "--text", text, "--name", "seat-dashboard"]
                r = run_cmd(argv, 30)
                if r.returncode != 0:
                    return False, (r.stderr or r.stdout or "send failed").strip()[:300]
                return True, None
            cd = self.cfg["claude_delivery"]
            if cd.get("mode") == "command":
                sub = {"seat": seat["name"], "seat_id": seat["id"], "text": text,
                       "ask_id": str(ask_id), "cwd": seat.get("cwd") or ""}
                if any(str(sub[k]).startswith("-") for k in ("seat", "seat_id", "cwd", "ask_id")):
                    return False, "a seat name, id or cwd that starts with '-' could become an option of the command"
                argv = [str(a).format(**sub) for a in cd.get("argv", [])]
                if not argv:
                    return False, "claude_delivery.argv is empty"
                r = run_cmd(argv, 30)
                if r.returncode != 0:
                    return False, (r.stderr or r.stdout or "command failed").strip()[:300]
                return True, None
            if cd.get("mode") == "dropfile":
                d = Path(_x(cd.get("dir") or "")).resolve()
                for c in self.cfg["claude_dirs"]:
                    cdir = Path(_x(c)).resolve()
                    if d == cdir or cdir in d.parents:
                        return False, "dropfile dir must not be inside a Claude config folder"
                stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                name = cd.get("name_pattern", DEFAULTS["claude_delivery"]["name_pattern"]).format(
                    stamp=stamp, seat=safe_name(seat["name"]), seat_id=safe_name(seat["id"]), askId=safe_name(ask_id))
                name = safe_name(name)
                d.mkdir(parents=True, exist_ok=True)
                stem, dot, ext = name.rpartition(".") if "." in name else (name, "", "")
                for n in range(1, 10):  # two sends to one seat in the same second get -2, -3, ...
                    try_name = name if n == 1 else "%s-%d%s%s" % (stem, n, dot, ext)
                    try:
                        with open(d / try_name, "x", encoding="utf-8") as f:
                            f.write("# Note to %s from the seat dashboard\n\nAsk: %s\n\n%s\n" % (seat["name"], ask_id, text))
                        return True, None
                    except FileExistsError:
                        continue
                return False, "dropfile names for this second are all taken"
            return False, "unknown claude_delivery mode"
        except (OSError, KeyError, IndexError, ValueError, subprocess.SubprocessError) as e:
            return False, "%s: %s" % (type(e).__name__, str(e)[:250])

    def find_seat(self, runtime, seat_id):
        for s in self.seats():
            if s["runtime"] == runtime and s["id"] == seat_id:
                return s
        return None

    def build_answer(self, ask, verdict, text):
        snippet = " ".join(ask["text"].split())[:ASK_CLIP]
        word = {"approve": "APPROVED", "deny": "DENIED", "reply": "REPLY"}[verdict]
        return ('%s, via the seat dashboard, on your ask [%s] "%s": %s. %s'
                % (self.cfg["person"], ask["id"], snippet, word, text)).rstrip()

    def record(self, **r):
        r["at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        fd = os.open(self.answers_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)  # holds reply text
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(json.dumps(r) + "\n")

    def answer(self, body):
        """Returns (http status, json)."""
        runtime, seat_id = body.get("runtime"), body.get("seat_id")
        verdict, text = body.get("verdict"), body.get("text") or ""
        if verdict not in ("approve", "deny", "reply") or not isinstance(text, str):
            return 400, {"error": "verdict must be approve, deny or reply"}
        if len(text) > MAX_TEXT:
            return 400, {"error": "text is over %d characters" % MAX_TEXT}
        if verdict == "reply" and not text.strip():
            return 400, {"error": "a reply needs text"}
        seat = self.find_seat(runtime, seat_id)
        if not seat:
            return 404, {"error": "seat not found"}
        ask = next((a for a in seat["asks"] if str(a["id"]) == str(body.get("ask_id"))), None)
        if not ask:
            return 404, {"error": "ask not found (it may have been closed)"}
        if ask.get("in_session") and verdict != "reply":
            return 400, {"error": "this ask needs a yes in the seat's own session; use Reply here, or answer in the session"}
        msg = self.build_answer(ask, verdict, text.strip())
        with self.lock:
            if not body.get("force") and any(
                    r.get("delivered") and r.get("seat_id") == seat_id and str(r.get("ask_id")) == str(ask["id"])
                    for r in self.records()):
                return 409, {"error": "this ask already has an answer; send with force to answer again"}
            ok, err = self.deliver(seat, msg, ask["id"])
            self.record(seat=seat["name"], seat_id=seat_id, runtime=runtime, ask_id=ask["id"],
                        verdict=verdict, text=text.strip(), delivered=ok, error=err)
        return (200 if ok else 502), {"delivered": ok, "error": err}

    def message(self, body):
        runtime, seat_id, text = body.get("runtime"), body.get("seat_id"), body.get("text")
        if not isinstance(text, str) or not text.strip():
            return 400, {"error": "text is empty"}
        if len(text) > MAX_TEXT:
            return 400, {"error": "text is over %d characters" % MAX_TEXT}
        seat = self.find_seat(runtime, seat_id)
        if not seat:
            return 404, {"error": "seat not found"}
        msg = "%s, via the seat dashboard: %s" % (self.cfg["person"], text.strip())
        ok, err = self.deliver(seat, msg, "msg")
        with self.lock:
            self.record(seat=seat["name"], seat_id=seat_id, runtime=runtime, ask_id=None,
                        verdict="message", text=text.strip(), delivered=ok, error=err)
        return (200 if ok else 502), {"delivered": ok, "error": err}


PAGE_COOKIE = "sd_page=%s; Path=/page/; HttpOnly; SameSite=Strict"


def _cookie(header, name):
    for part in (header or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == name:
            return v
    return ""


def make_handler(app):
    class H(BaseHTTPRequestHandler):
        server_version = "seat-dashboard"

        def log_message(self, fmt, *a):
            pass

        def _send(self, code, body, ctype="application/json", headers=()):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            for k, v in headers:
                self.send_header(k, v)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(data)

        def _guard(self):
            port = self.server.server_address[1]
            ok_hosts = ("127.0.0.1:%d" % port, "localhost:%d" % port)
            if self.headers.get("Host") not in ok_hosts:
                self._send(403, {"error": "bad Host header"})
                return False
            origin = self.headers.get("Origin")
            if origin is not None and origin not in ["http://" + h for h in ok_hosts]:
                self._send(403, {"error": "bad Origin header"})
                return False
            return True

        def _token_ok(self, given):
            return bool(given) and hmac.compare_digest(str(given).encode("utf-8", "replace"), app.token.encode())

        def do_GET(self):
            if not self._guard():
                return
            u = urlparse(self.path)
            if u.path == "/":
                if not self._token_ok((parse_qs(u.query).get("t") or [""])[0]):
                    return self._send(401, {"error": "token required"})
                return self._send(200, (HERE / "static" / "index.html").read_bytes(), "text/html; charset=utf-8",
                                  [("Set-Cookie", PAGE_COOKIE % app.page_secret)])
            if u.path.startswith("/page/"):
                # Extra pages run their own scripts on this origin, so they must never see the token: it travels in
                # an HttpOnly cookie that only /page/ receives. A ?t= link sets the cookie and redirects without it.
                qt = (parse_qs(u.query).get("t") or [""])[0]
                if qt:
                    if not self._token_ok(qt):
                        return self._send(401, {"error": "token required"})
                    return self._send(303, b"", "text/plain", [("Set-Cookie", PAGE_COOKIE % app.page_secret),
                                                                ("Location", u.path)])
                given = _cookie(self.headers.get("Cookie"), "sd_page")
                if not given or not hmac.compare_digest(given.encode("utf-8", "replace"), app.page_secret.encode()):
                    return self._send(401, {"error": "token required"})
                name = unquote(u.path[len("/page/"):])
                # only configured paths are served; nothing from the request becomes a path
                cfgd = next((p for p in app.cfg.get("extra_pages", []) if p.get("name") == name and p.get("path")), None)
                if not cfgd:
                    return self._send(404, {"error": "not found"})
                try:
                    raw = Path(_x(cfgd["path"])).read_bytes()
                except OSError:
                    return self._send(404, {"error": "page file cannot be read"})
                return self._send(200, render_extra_page(raw), "text/html; charset=utf-8")
            if u.path == "/api/state":
                if not self._token_ok(self.headers.get("X-Dashboard-Token")):
                    return self._send(401, {"error": "token required"})
                return self._send(200, app.state())
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._guard():
                return
            if not self._token_ok(self.headers.get("X-Dashboard-Token")):
                return self._send(401, {"error": "token required"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if n < 0 or n > MAX_BODY:
                return self._send(413, {"error": "body too large"})
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
                assert isinstance(body, dict)
            except (ValueError, AssertionError):
                return self._send(400, {"error": "body must be a JSON object"})
            if self.path == "/api/answer":
                code, out = app.answer(body)
            elif self.path == "/api/message":
                code, out = app.message(body)
            else:
                code, out = 404, {"error": "not found"}
            self._send(code, out)

    return H


def make_server(cfg, port=None):
    app = App(cfg)
    srv = ThreadingHTTPServer(("127.0.0.1", cfg["port"] if port is None else port), make_handler(app))
    srv.app = app
    return srv


def main(argv=None):
    ap = argparse.ArgumentParser(description="Seat dashboard")
    ap.add_argument("--config", default=os.environ.get("SEAT_DASHBOARD_CONFIG"))
    ap.add_argument("--port", type=int, default=None)
    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    srv = make_server(cfg, args.port)
    port = srv.server_address[1]
    print("Seat dashboard: http://127.0.0.1:%d/?t=%s" % (port, srv.app.token), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.exit(main())

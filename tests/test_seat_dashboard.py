import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "plugins" / "seat-dashboard"))
import server  # noqa: E402


def jl(path, *objs):
    with open(path, "w") as f:
        for o in objs:
            f.write((o if isinstance(o, str) else json.dumps(o)) + "\n")


def asks_line(asks):
    return {"type": "custom", "customType": "open-asks", "data": {"asks": asks, "nextId": 9}}


def asst(content, ts="2026-01-01T00:00:00Z", t="message"):
    return {"type": t, "timestamp": ts, "message": {"role": "assistant", "model": "m1", "content": content}}


def ask(i, text="Deploy it?", at="2026-01-01T10:00:00Z"):
    return {"id": i, "text": text, "recommendation": "yes", "from": "alpha", "addedAt": at}


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.root = Path(self.td.name)

    def cfg(self, **kw):
        c = server.load_config()
        c.update(state_dir=str(self.root / "state"), boards_dir=str(self.root / "boards"),
                 pi_sessions_dir=str(self.root / "pi"), claude_dirs=[str(self.root / "cl")], port=0)
        c["claude_delivery"] = {"mode": "dropfile", "dir": str(self.root / "notes"),
                                "name_pattern": "{stamp}-seat-dashboard-NOTE-to-{seat}-ask-{askId}.md"}
        c["intercom_cmd"] = ["tsx-cli"]
        c.update(kw)
        return c


class PiParsing(Base):
    def test_last_open_asks_wins_and_text_skips_thinking(self):
        p = self.root / "s.jsonl"
        jl(p, asks_line([ask(1)]), asst([{"type": "thinking", "text": "secret"}, {"type": "text", "text": "first"}]),
           asks_line([ask(2), ask(3)]),
           asst([{"type": "thinking", "text": "hmm"}, {"type": "text", "text": "hello"}, {"type": "text", "text": "world"}]),
           asst([{"type": "thinking", "text": "only thinking"}]), "not json {")
        r = server.scan_transcript(p, "message", True)
        self.assertEqual([a["id"] for a in r["asks"]], [2, 3])
        self.assertEqual(r["update"]["text"], "hello\nworld")
        self.assertEqual(r["model"], "m1")

    def test_entry_far_from_end_in_big_file(self):
        p = self.root / "big.jsonl"
        filler = json.dumps({"type": "message", "message": {"role": "user", "content": "y" * 5000}})
        lines = [asks_line([ask(7)]), asst([{"type": "text", "text": "old"}])] + [filler] * 600  # about 3 MB
        jl(p, *lines)
        self.assertGreater(p.stat().st_size, 3_000_000)
        r = server.scan_transcript(p, "message", True)
        self.assertEqual(r["asks"][0]["id"], 7)
        self.assertEqual(r["update"]["text"], "old")

    def test_no_trailing_newline_and_cache(self):
        p = self.root / "n.jsonl"
        p.write_text(json.dumps(asst([{"type": "text", "text": "x"}])))
        self.assertEqual(server.cached_scan(str(p), "message", True)["update"]["text"], "x")
        with mock.patch.object(server, "scan_transcript") as m:
            server.cached_scan(str(p), "message", True)
            m.assert_not_called()

    def test_pi_seat_lists_via_intercom_and_glob(self):
        d = self.root / "pi" / "--slug--"
        d.mkdir(parents=True)
        jl(d / "2026_abc-123.jsonl", asks_line([ask(1)]), asst([{"type": "text", "text": "hi"}]))
        out = json.dumps({"ok": True, "sessions": [{"name": "alpha", "id": "abc-123", "model": "mm", "status": "idle", "cwd": "/w"}]})
        with mock.patch.object(server, "run_cmd", return_value=mock.Mock(returncode=0, stdout=out, stderr="")) as m:
            seats = server.pi_seats(self.cfg(), server.App(self.cfg()))
        self.assertEqual(m.call_args[0][0], ["tsx-cli", "list", "--json"])
        self.assertEqual(seats[0]["name"], "alpha")
        self.assertEqual(seats[0]["asks"][0]["id"], 1)
        self.assertEqual(seats[0]["update"]["text"], "hi")


class ClaudeParsing(Base):
    def make(self, pid, sid, name="beta", cwd="/w/p"):
        b = self.root / "cl"
        (b / "sessions").mkdir(parents=True, exist_ok=True)
        (b / "sessions" / ("%d.json" % pid)).write_text(json.dumps(
            {"pid": pid, "sessionId": sid, "cwd": cwd, "name": name, "status": "busy", "kind": "interactive"}))
        (b / "sessions" / ("%d.deadbeef.key" % pid)).write_text("SECRET")
        pd = b / "projects" / cwd.replace("/", "-")
        pd.mkdir(parents=True, exist_ok=True)
        jl(pd / (sid + ".jsonl"), asst([{"type": "text", "text": "done"}], t="assistant"), {"type": "user"})

    def test_live_seat_dead_pid_and_store(self):
        self.make(os.getpid(), "sess-1")
        self.make(2 ** 22 + 12345, "sess-dead", name="gone")
        st = self.root / "cl" / "plugins" / "store"
        st.mkdir(parents=True)
        (st / "open-asks_x.json").write_text(json.dumps({"asks:sess-1": {"asks": [ask(4)], "nextId": 5}}))
        with mock.patch.object(server, "pid_alive", side_effect=lambda p: p == os.getpid()):
            seats = server.claude_seats(self.cfg())
        self.assertEqual([s["name"] for s in seats], ["beta"])
        self.assertEqual(seats[0]["asks"][0]["id"], 4)
        self.assertEqual(seats[0]["update"]["text"], "done")
        self.assertEqual(seats[0]["status"], "busy")

    def test_missing_key_means_no_asks(self):
        self.make(os.getpid(), "sess-2")
        st = self.root / "cl" / "plugins" / "store"
        st.mkdir(parents=True)
        (st / "open-asks_x.json").write_text(json.dumps({"asks:other": {"asks": [ask(1)]}}))
        seats = server.claude_seats(self.cfg())
        self.assertEqual(seats[0]["asks"], [])

    def test_key_files_never_read(self):
        self.make(os.getpid(), "sess-3")
        real = Path.read_text
        seen = []
        def spy(self_, *a, **k):
            seen.append(self_.name)
            return real(self_, *a, **k)
        with mock.patch.object(Path, "read_text", spy):
            server.claude_seats(self.cfg())
        self.assertFalse([n for n in seen if n.endswith(".key")])


class Boards(Base):
    def test_good_and_malformed(self):
        b = self.root / "boards"
        b.mkdir()
        (b / "alpha.json").write_text(json.dumps({"seat": "alpha", "updated": "2026-01-01T00:00:00Z", "items": [
            {"title": "PR 1", "state": "open", "waiting_on": "seat:beta", "since": "2026-01-01T00:00:00Z"},
            {"title": "PR 2", "state": "open", "waiting_on": "weird", "since": "2026-01-01T00:00:00Z"}]}))
        (b / "beta.json").write_text("{not json")
        (b / "gamma.json").write_text(json.dumps({"items": [{"state": "x"}]}))
        got = server.load_boards(b)
        self.assertIsNone(got["alpha"][1])
        self.assertEqual([i["waiting_on"] for i in got["alpha"][0]["items"]], ["seat:beta", "other"])
        self.assertIsNotNone(got["beta"][1])
        self.assertIn("no title", got["gamma"][1])

    def test_state_shows_error_and_groups(self):
        b = self.root / "boards"
        b.mkdir()
        (b / "alpha.json").write_text(json.dumps({"items": [{"title": "t", "waiting_on": "review"}]}))
        (b / "beta.json").write_text("[]")
        app = server.App(self.cfg())
        seat = {"runtime": "claude", "name": "beta", "id": "s", "status": "idle", "model": None, "cwd": "", "update": None, "asks": []}
        with mock.patch.object(app, "seats", return_value=[seat]):
            st = app.state()
        self.assertTrue(st["seats"][0]["board_error"])
        self.assertEqual(st["waiting_on"]["review"][0]["seat"], "alpha")
        self.assertIn("beta", st["board_errors"])


class Answers(Base):
    def setUp(self):
        super().setUp()
        self.app = server.App(self.cfg())
        self.pi = {"runtime": "pi", "name": "alpha", "id": "pid-1", "status": "idle", "model": None, "cwd": "/w",
                   "update": None, "asks": [ask(3, text="Deploy\nit? " + "z" * 300)]}
        self.cl = {"runtime": "claude", "name": "beta seat", "id": "cid-1", "status": "idle", "model": None, "cwd": "/w",
                   "update": None, "asks": [ask(5)]}
        p = mock.patch.object(self.app, "seats", return_value=[self.pi, self.cl])
        p.start()
        self.addCleanup(p.stop)

    def body(self, **kw):
        b = {"seat_id": "pid-1", "runtime": "pi", "ask_id": 3, "verdict": "approve", "text": "go"}
        b.update(kw)
        return b

    def test_message_text_and_pi_argv(self):
        with mock.patch.object(server, "run_cmd", return_value=mock.Mock(returncode=0, stdout="", stderr="")) as m:
            code, out = self.app.answer(self.body())
        self.assertEqual(code, 200)
        argv = m.call_args[0][0]
        self.assertEqual(argv[:6], ["tsx-cli", "send", "--to", "pid-1", "--text", argv[5]])
        self.assertEqual(argv[6:], ["--name", "seat-dashboard"])
        want = 'Erik, via the seat dashboard, on your ask [3] "Deploy it? ' + "z" * (160 - len("Deploy it? ")) + '": APPROVED. go'
        self.assertEqual(argv[5], want)
        rec = json.loads(self.app.answers_path.read_text().splitlines()[0])
        self.assertTrue(rec["delivered"])
        self.assertEqual(rec["verdict"], "approve")

    def test_deny_reply_words(self):
        self.assertTrue(self.app.build_answer(self.pi["asks"][0], "deny", "no").endswith("DENIED. no"))
        self.assertTrue(self.app.build_answer(self.pi["asks"][0], "reply", "see").endswith("REPLY. see"))
        self.assertTrue(self.app.build_answer(self.pi["asks"][0], "approve", "").endswith("APPROVED."))

    def test_duplicate_refused_unless_force_and_failure_can_retry(self):
        ok = mock.Mock(returncode=0, stdout="", stderr="")
        bad = mock.Mock(returncode=1, stdout="", stderr="boom")
        with mock.patch.object(server, "run_cmd", return_value=bad):
            code, out = self.app.answer(self.body())
        self.assertEqual((code, out["delivered"]), (502, False))
        with mock.patch.object(server, "run_cmd", return_value=ok):
            self.assertEqual(self.app.answer(self.body())[0], 200)
            self.assertEqual(self.app.answer(self.body())[0], 409)
            self.assertEqual(self.app.answer(self.body(force=True))[0], 200)

    def test_answered_flag_in_state(self):
        with mock.patch.object(server, "run_cmd", return_value=mock.Mock(returncode=0, stdout="", stderr="")):
            self.app.answer(self.body())
        st = self.app.state()
        flags = {a["id"]: bool(a["answered"]) for a in st["asks"]}
        self.assertEqual(flags, {3: True, 5: False})

    def test_validation(self):
        self.assertEqual(self.app.answer(self.body(verdict="maybe"))[0], 400)
        self.assertEqual(self.app.answer(self.body(verdict="reply", text=" "))[0], 400)
        self.assertEqual(self.app.answer(self.body(text="a" * 4001))[0], 400)
        self.assertEqual(self.app.answer(self.body(ask_id=99))[0], 404)
        self.assertEqual(self.app.answer(self.body(seat_id="nope"))[0], 404)

    def test_dropfile_name_and_content(self):
        code, out = self.app.answer(self.body(seat_id="cid-1", runtime="claude", ask_id=5, verdict="deny", text="not now"))
        self.assertEqual(code, 200)
        files = list((self.root / "notes").iterdir())
        self.assertEqual(len(files), 1)
        self.assertRegex(files[0].name, r"^\d{8}T\d{6}Z-seat-dashboard-NOTE-to-beta_seat-ask-5\.md$")
        self.assertIn("DENIED. not now", files[0].read_text())

    def test_dropfile_inside_claude_dir_refused(self):
        self.app.cfg["claude_delivery"]["dir"] = str(self.root / "cl" / "inbox")
        code, out = self.app.answer(self.body(seat_id="cid-1", runtime="claude", ask_id=5))
        self.assertEqual(code, 502)
        self.assertFalse((self.root / "cl" / "inbox").exists())

    def test_command_mode_argv(self):
        self.app.cfg["claude_delivery"] = {"mode": "command", "argv": ["notify", "--to", "{seat}", "--msg", "{text}"]}
        with mock.patch.object(server, "run_cmd", return_value=mock.Mock(returncode=0, stdout="", stderr="")) as m:
            self.app.message({"seat_id": "cid-1", "runtime": "claude", "text": "hi"})
        self.assertEqual(m.call_args[0][0], ["notify", "--to", "beta seat", "--msg", "Erik, via the seat dashboard: hi"])


class SeatFilters(Base):
    def setUp(self):
        super().setUp()
        self.app = server.App(self.cfg())
        seat = lambda name, sid, asks: {"runtime": "pi", "name": name, "id": sid, "status": "idle", "model": None,
                                         "cwd": "/w", "update": None, "asks": asks}
        self.seats = [seat("alpha", "p1", [ask(1, text="[in session] force-push main?"), ask(2, text="Rename it?")]),
                      seat("lane#abc123", "p2", []), seat("pi-intercom-cli", "p3", [])]
        for name, val in (("pi_seats", self.seats), ("claude_seats", [])):
            p = mock.patch.object(server, name, return_value=val)
            p.start()
            self.addCleanup(p.stop)

    def test_hidden_seats_and_in_session_flag(self):
        got = self.app.seats()
        self.assertEqual([s["name"] for s in got], ["alpha"])
        self.assertEqual({a["id"]: a["in_session"] for a in got[0]["asks"]}, {1: True, 2: False})

    def test_in_session_ask_takes_reply_only(self):
        body = {"seat_id": "p1", "runtime": "pi", "ask_id": 1, "verdict": "approve", "text": ""}
        self.assertEqual(self.app.answer(body)[0], 400)
        with mock.patch.object(server, "run_cmd", return_value=mock.Mock(returncode=0, stdout="", stderr="")):
            self.assertEqual(self.app.answer(dict(body, verdict="reply", text="yes, go"))[0], 200)
            self.assertEqual(self.app.answer(dict(body, ask_id=2, verdict="approve"))[0], 200)


class Review(Base):
    def test_incremental_scan_reads_only_new_lines(self):
        p = self.root / "s.jsonl"
        def asst(t):
            return json.dumps({"type": "message", "timestamp": "2026-01-01T00:00:00Z",
                               "message": {"role": "assistant", "content": [{"type": "text", "text": t}]}}) + "\n"
        def asks(n):
            return json.dumps({"type": "custom", "customType": "open-asks",
                               "data": {"asks": [ask(i) for i in range(1, n + 1)], "nextId": n + 1}}) + "\n"
        p.write_text(asks(1) + asst("one"))
        r = server.cached_scan(str(p), "message", True)
        self.assertEqual((len(r["asks"]), r["update"]["text"]), (1, "one"))
        with open(p, "a") as f:
            f.write(asks(2) + asst("two") + asst("half")[:20])  # a half-written last line
        with mock.patch.object(server, "scan_transcript", side_effect=AssertionError("full rescan")):
            r = server.cached_scan(str(p), "message", True)
        self.assertEqual((len(r["asks"]), r["update"]["text"]), (2, "two"))
        with open(p, "a") as f:
            f.write(asst("half")[20:])
        with mock.patch.object(server, "scan_transcript", side_effect=AssertionError("full rescan")):
            r = server.cached_scan(str(p), "message", True)
        self.assertEqual(r["update"]["text"], "half")

    def test_replaced_file_is_rescanned(self):
        p = self.root / "r.jsonl"
        line = lambda t: json.dumps({"type": "message", "message": {"role": "assistant",
                                     "content": [{"type": "text", "text": t}]}}) + "\n"
        p.write_text(line("old"))
        self.assertEqual(server.cached_scan(str(p), "message", False)["update"]["text"], "old")
        q = self.root / "r2.jsonl"
        q.write_text(line("new one") + line("newest"))
        os.replace(q, p)  # same path, new inode, larger file
        self.assertEqual(server.cached_scan(str(p), "message", False)["update"]["text"], "newest")

    def test_long_line_across_chunks(self):
        p = self.root / "l.jsonl"
        p.write_bytes(b"a\n" + b"x" * 5000 + b"\nb\n")
        self.assertEqual([len(l) for l in server.reverse_lines(str(p), chunk=64)], [1, 5000, 1])

    def test_pid_none_is_dead(self):
        self.assertFalse(server.pid_alive(None))

    def test_dropfile_same_second_and_dash_command(self):
        app = server.App(self.cfg())
        drop = self.root / "drop"
        app.cfg["claude_delivery"] = {"mode": "dropfile", "dir": str(drop), "name_pattern": "fixed-{seat}.md"}
        seat = {"runtime": "claude", "name": "beta", "id": "c1", "cwd": "/w"}
        self.assertEqual(app.deliver(seat, "one", 1), (True, None))
        self.assertEqual(app.deliver(seat, "two", 2), (True, None))
        self.assertEqual(sorted(x.name for x in drop.iterdir()), ["fixed-beta-2.md", "fixed-beta.md"])
        app.cfg["claude_delivery"] = {"mode": "command", "argv": ["notify", "{seat}"]}
        ok, err = app.deliver(dict(seat, name="-rf"), "x", 1)
        self.assertFalse(ok)


class Http(Base):
    def setUp(self):
        super().setUp()
        self.srv = server.make_server(self.cfg(), 0)
        self.port = self.srv.server_address[1]
        t = threading.Thread(target=self.srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(lambda: (self.srv.shutdown(), self.srv.server_close()))
        self.tok = self.srv.app.token
        p = mock.patch.object(self.srv.app, "seats", return_value=[])
        p.start()
        self.addCleanup(p.stop)

    def req(self, method, path, headers=None, body=None, host=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        h = {"Host": host or "127.0.0.1:%d" % self.port}
        h.update(headers or {})
        c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        for k, v in h.items():
            c.putheader(k, v)
        data = json.dumps(body).encode() if body is not None else None
        if data is not None:
            c.putheader("Content-Length", str(len(data)))
        c.endheaders(data)
        r = c.getresponse()
        r.read()
        return r.status, dict(r.getheaders())

    @unittest.skipIf(os.name == "nt", "Windows has no POSIX mode bits, so os.open's 0o600 sets only the read-only flag. "
                     "There the token is protected only by the ACL the default ~/.seat-dashboard folder inherits "
                     "from the user profile. server.py sets no ACL of its own.")
    def test_token_file_mode(self):
        p = Path(self.srv.app.state_dir) / "token"
        self.assertEqual(p.stat().st_mode & 0o777, 0o600)
        self.assertEqual(len(p.read_text()), 64)

    def test_page_needs_token(self):
        self.assertEqual(self.req("GET", "/")[0], 401)
        self.assertEqual(self.req("GET", "/?t=wrong")[0], 401)
        self.assertEqual(self.req("GET", "/?t=" + self.tok)[0], 200)

    def test_api_needs_header(self):
        self.assertEqual(self.req("GET", "/api/state")[0], 401)
        self.assertEqual(self.req("GET", "/api/state?t=" + self.tok)[0], 401)
        s, h = self.req("GET", "/api/state", {"X-Dashboard-Token": self.tok})
        self.assertEqual(s, 200)
        self.assertFalse([k for k in h if k.lower().startswith("access-control")])
        self.assertEqual(self.req("POST", "/api/message", body={})[0], 401)

    def test_foreign_origin_and_host_refused(self):
        t = {"X-Dashboard-Token": self.tok}
        self.assertEqual(self.req("GET", "/api/state", dict(t, Origin="http://evil.example"))[0], 403)
        self.assertEqual(self.req("POST", "/api/message", dict(t, Origin="http://evil.example"), body={})[0], 403)
        self.assertEqual(self.req("GET", "/api/state", dict(t, Origin="http://127.0.0.1:1"))[0], 403)
        self.assertEqual(self.req("GET", "/api/state", t, host="evil.example:%d" % self.port)[0], 403)
        self.assertEqual(self.req("GET", "/api/state", t, host="127.0.0.1")[0], 403)
        self.assertEqual(self.req("GET", "/api/state", dict(t, Origin="http://localhost:%d" % self.port),
                                  host="localhost:%d" % self.port)[0], 200)

    def test_extra_pages(self):
        f = self.root / "w.html"
        f.write_text("<html><head><title>w</title></head><body>hi</body></html>")
        g = self.root / "r.html"
        g.write_text('<meta http-equiv="refresh" content="5">x')
        self.srv.app.cfg["extra_pages"] = [{"name": "Work", "path": str(f)}, {"name": "R", "path": str(g)}]
        t = self.tok

        def get(path, cookie=None):
            c = http.client.HTTPConnection("127.0.0.1", self.port)
            c.request("GET", path, headers={"Cookie": cookie} if cookie else {})
            r = c.getresponse()
            return r.status, r.read().decode(), r.getheader("Set-Cookie"), r.getheader("Location")
        self.assertEqual(get("/page/Work")[0], 401)
        self.assertEqual(get("/page/Work?t=bad")[0], 401)
        self.assertEqual(get("/page/Work", "sd_page=bad")[0], 401)
        # a ?t= link sets an HttpOnly cookie for /page/ and redirects to a URL without the token
        st, _, ck, loc = get("/page/Work?t=" + t)
        self.assertEqual((st, loc), (303, "/page/Work"))
        self.assertIn("HttpOnly", ck)
        self.assertIn("Path=/page/", ck)
        cookie = ck.split(";")[0]
        self.assertEqual(get("/page/Nope", cookie)[0], 404)
        self.assertEqual(get("/page/..%2Fetc%2Fpasswd", cookie)[0], 404)
        st, html, _, _ = get("/page/Work", cookie)
        self.assertEqual(st, 200)
        self.assertNotIn(t, html)
        self.assertNotIn(t, cookie)
        self.assertIn('<head><meta http-equiv="refresh" content="60">', html)
        self.assertIn('content="5">x', get("/page/R", cookie)[1])
        self.assertNotIn('content="60"', get("/page/R", cookie)[1])
        # the main page also sets the cookie
        self.assertIn("sd_page=", get("/?t=" + t)[2])
        self.assertEqual(self.srv.app.state()["extra_pages"], ["Work", "R"])

    def test_non_ascii_token_is_refused_not_crashed(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        c.request("GET", "/?t=%C3%A9")
        self.assertEqual(c.getresponse().status, 401)

    def test_post_validates(self):
        t = {"X-Dashboard-Token": self.tok}
        self.assertEqual(self.req("POST", "/api/message", t, body={"seat_id": "x", "runtime": "pi", "text": "hi"})[0], 404)
        self.assertEqual(self.req("POST", "/api/answer", t, body={"verdict": "x"})[0], 400)


if __name__ == "__main__":
    unittest.main()

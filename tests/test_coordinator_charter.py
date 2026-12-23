#!/usr/bin/env python3
"""
Tests for coordinator-charter: the seat script, its SessionStart hook and the
FRICTION report. Standard library only, no model calls.

    python tests/test_coordinator_charter.py
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent / "plugins/coordinator-charter"


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)

    def run_script(self, name, *args, stdin=""):
        env = dict(os.environ, COORDINATOR_CHARTER_HOME=str(self.home))
        return subprocess.run([sys.executable, str(PLUGIN / "scripts" / name), *args],
                              input=stdin, capture_output=True, text=True, encoding="utf-8", env=env)

    def hook(self, part="charter", **event):
        p = self.run_script("coordinator.py", "hook", part, stdin=json.dumps(event))
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout


class Coordinator(Base):
    def start(self, seat="releases", session="abc-123"):
        return self.run_script("coordinator.py", "start", seat, "--session", session)

    def test_start_prints_charter_and_creates_files(self):
        p = self.start()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("# Coordinator charter", p.stdout)
        self.assertIn("# releases: my own page", p.stdout)
        self.assertTrue((self.home / "seats/releases/friction.md").is_file())

    def test_start_again_keeps_the_page(self):
        self.start()
        page = self.home / "seats/releases/page.md"
        page.write_text("my own words é", encoding="utf-8")
        self.assertIn("my own words é", self.start(session="other").stdout)
        self.assertEqual(page.read_text(encoding="utf-8"), "my own words é")

    def test_hook_is_silent_for_other_sessions(self):
        self.start()
        self.assertEqual(self.hook(session_id="someone-else", source="startup"), "")
        self.assertEqual(self.hook(session_id="../seats/releases/page.md"), "")
        self.assertEqual(self.hook(), "")

    def test_hook_finds_the_seat_by_session_or_by_name(self):
        self.start()
        self.assertIn("# Coordinator charter", self.hook(session_id="abc-123", source="compact"))
        self.assertIn("# Coordinator charter", self.hook(session_id="new", session_title="releases", source="clear"))

    def test_a_seat_found_by_name_is_linked(self):
        self.start()
        self.hook(session_id="new", session_title="releases", source="clear")
        self.assertIn("# Coordinator charter", self.hook(session_id="new"))

    def test_bad_hook_input_does_not_fail(self):
        p = self.run_script("coordinator.py", "hook", "page", stdin="not json")
        self.assertEqual((p.returncode, p.stdout), (0, ""))

    def test_charter_and_page_each_fit_one_hook(self):
        self.start()
        page = self.home / "seats/releases/page.md"
        page.write_text("x" * 9000, encoding="utf-8")
        self.assertLess(len(self.hook(session_id="abc-123")), 9500)
        self.assertIn("x" * 9000, self.hook("page", session_id="abc-123"))
        page.write_text("x" * 9600, encoding="utf-8")
        self.assertIn("Read it now", self.hook("page", session_id="abc-123"))

    def test_stop_unlinks_and_keeps_files(self):
        self.start()
        self.run_script("coordinator.py", "stop", "--session", "abc-123")
        self.assertEqual(self.hook(session_id="abc-123"), "")
        self.assertTrue((self.home / "seats/releases/page.md").is_file())

    def test_bad_names_are_refused(self):
        for seat in ("../x", "a/b", "a b", ""):
            with self.subTest(seat=seat):
                self.assertNotEqual(self.start(seat=seat).returncode, 0)


class Friction(Base):
    def report(self, session, agent, *texts):
        f = self.home / "projects/p" / session / "subagents" / f"{agent}.jsonl"
        f.parent.mkdir(parents=True, exist_ok=True)
        rows = [{"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": t}]}} for t in texts]
        f.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")

    def test_only_the_final_report_counts(self):
        self.report("s1", "agent-a", "FRICTION: tool | early", "done\n- **FRICTION:** rule | waited | 9 min | drop it")
        self.report("s1", "agent-b", "done\nFRICTION: none")
        self.report("s2", "agent-c", "done")
        out = self.run_script("friction.py", "--root", str(self.home / "projects")).stdout
        self.assertIn("s1: 2 reports, 2 with a FRICTION line, 1 problems named", out)
        self.assertIn("rule | waited | 9 min | drop it  [agent-a]", out)
        self.assertNotIn("early", out)
        self.assertIn("s2: 1 reports, 0 with a FRICTION line", out)


class Checkin(Base):
    """A linked seat whose last check-in was some hours ago, with a transcript to measure."""

    def setUp(self):
        super().setUp()
        self.run_script("coordinator.py", "start", "releases", "--session", "s1")
        self.seat = self.home / "seats/releases"
        self.transcript = self.home / "projects/p/s1.jsonl"
        self.transcript.parent.mkdir(parents=True)
        self.transcript.write_text("", encoding="utf-8")

    def state(self, hours, **more):
        t = time.time()
        base = {"last": t - hours * 3600, "asked": [], "weekly": t, "session": "s1", "offset": 0}
        (self.seat / "state.json").write_text(json.dumps({**base, **more}), encoding="utf-8")

    def call(self, command, minutes=0, error="", tool="Bash"):
        t = time.time() - 3600
        stamp = lambda s: time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(s))
        n = os.urandom(4).hex()
        use = {"type": "tool_use", "id": n, "name": tool, "input": {"command": command}}
        result = {"type": "tool_result", "tool_use_id": n, "content": error or "ok", "is_error": bool(error)}
        with open(self.transcript, "a", encoding="utf-8") as f:
            f.write(json.dumps({"type": "assistant", "timestamp": stamp(t), "message": {"content": [use]}}) + "\n")
            f.write(json.dumps({"type": "user", "timestamp": stamp(t + minutes * 60), "message": {"content": [result]}}) + "\n")

    def stop(self, **event):
        base = {"session_id": "s1", "transcript_path": str(self.transcript), "last_assistant_message": "Done."}
        p = self.run_script("checkin.py", stdin=json.dumps({**base, **event}))
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        return json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"] if p.stdout else ""

    def test_first_stop_only_starts_the_clock(self):
        self.assertEqual(self.stop(), "")
        self.assertTrue((self.seat / "state.json").is_file())
        self.assertEqual(len(list((self.seat / "history").glob("*.md"))), 1, "the first page is the baseline")

    def test_measures_slow_failed_and_refused(self):
        self.state(5)
        self.call("make gate", minutes=31)
        for _ in range(5):
            self.call("gh pr checks 1", error="Exit code 1\nHTTP 502")
        for _ in range(2):
            self.call("rm x", error="The user doesn't want to proceed with this tool use.")
        out = self.stop()
        self.assertIn("Longest: Bash `make gate`, 31 minutes", out)
        self.assertIn("The same error 5 times. Bash: HTTP #", out)
        self.assertIn("stopped or refused something 2 times", out)
        self.assertEqual(self.stop(), "", "a second check-in must wait for the interval")

    def test_small_things_and_polling_stay_quiet(self):
        self.state(5)
        self.call("make gate", minutes=12)
        for _ in range(20):
            self.call("bus.py inbox")
            self.call("pgrep -fl gate", error="Exit code 1")
        for error in "abcdefg":
            self.call("bash -c x", error=f"Exit code 1\n{error} is missing")
        self.assertEqual(self.stop(), "")
        self.assertGreater(json.loads((self.seat / "state.json").read_text())["last"], time.time() - 60)

    def test_waiting_for_the_owner_is_not_a_slow_call(self):
        self.state(5)
        self.call("", minutes=50, tool="AskUserQuestion")
        self.assertEqual(self.stop(), "")

    def test_silent_when_too_soon_continuing_asking_or_not_a_seat(self):
        self.call("make gate", minutes=31)
        self.state(1)
        self.assertEqual(self.stop(), "")
        self.state(5)
        self.assertEqual(self.stop(stop_hook_active=True), "")
        self.assertEqual(self.stop(session_id="other"), "")
        self.assertEqual(self.stop(last_assistant_message="Shall I merge it?"), "")
        self.assertNotEqual(self.stop(), "", "the question only delays it")

    def test_quiet_when_nothing_passed_a_limit(self):
        self.state(30)
        self.assertEqual(self.stop(), "")

    def test_a_question_delays_a_checkin_for_a_day_at_most(self):
        self.call("make gate", minutes=31)
        self.state(25)
        self.assertNotEqual(self.stop(last_assistant_message="Shall I merge it?"), "")

    def agent(self, name, text, failures=0):
        f = self.home / f"projects/p/s1/subagents/{name}.jsonl"
        f.parent.mkdir(parents=True, exist_ok=True)
        rows = []
        for n in range(failures):
            rows.append({"type": "assistant", "timestamp": "2026-01-01T00:00:00Z", "message": {"content": [
                {"type": "tool_use", "id": str(n), "name": "Bash", "input": {"command": "npm test"}}]}})
            rows.append({"type": "user", "timestamp": "2026-01-01T00:00:01Z", "message": {"content": [
                {"type": "tool_result", "tool_use_id": str(n), "content": "bad", "is_error": True}]}})
        rows.append({"type": "assistant", "timestamp": "2026-01-01T00:00:02Z", "message": {"content": text}})
        f.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")

    def test_two_friction_lines_are_quoted_and_one_waits(self):
        self.state(5)
        self.agent("agent-a", "done\nFRICTION: rule | waited | 9 min | drop it")
        self.assertEqual(self.stop(), "")
        self.state(5)
        self.agent("agent-b", "done\nFRICTION: tool | no jq | 2 min | install it")
        out = self.stop()
        self.assertIn("A subagent reported: rule | waited | 9 min | drop it", out)
        self.assertIn("no jq", out)

    def test_a_claim_of_no_friction_is_checked(self):
        self.state(5)
        self.agent("agent-a", "done\nFRICTION: none", failures=6)
        self.assertIn("agent-a named no friction, but: The same error 6 times", self.stop())

    def test_unanswered_handoffs_and_due_numbers(self):
        self.state(5)
        old, soon = "2026-01-02", "2099-01-01"
        (self.seat / "friction.md").write_text(
            f"- {old} | CI is slow | 20 min | sent to infra {old}\n"
            f"- {old} | disk full | 5 min | sent to boxes {old}, answered {old}\n"
            f"- {old} | new one | 5 min | sent to later {soon}\n", encoding="utf-8")
        (self.seat / "improvements.md").write_text(
            f"{old} | process | slow gate | one run | before 27 min | check {old}\n"
            f"{old} | process | other | thing | before 3 | check {soon}\n", encoding="utf-8")
        out = self.stop()
        self.assertIn(f"No answer from infra since {old}", out)
        self.assertIn("Measure this now", out)
        self.assertIn("slow gate", out)
        for quiet in ("boxes", "later", "other"):
            self.assertNotIn(quiet, out)

    def test_overdue_trial_and_an_unanswered_checkin(self):
        self.state(5, asked=[time.time() - 5 * 3600])
        (self.seat / "page.md").write_text("## Trial now\nEnds 2026-01-02.\n## Rules\n2099-01-01\n", encoding="utf-8")
        out = self.stop()
        self.assertIn("due to end on 2026-01-02", out)
        self.assertIn("You wrote nothing down after the last check-in", out)

    def test_weekly_compares_with_an_older_page(self):
        (self.seat / "history").mkdir()
        for day in range(1, 7):
            (self.seat / f"history/2026-01-0{day}.md").write_text("old", encoding="utf-8")
        (self.seat / "friction.md").write_text("- 2026-01-01 | a | b\n- 2026-01-01 | c | d | closed 2026-01-02: e\n", encoding="utf-8")
        self.state(5, weekly=time.time() - 8 * 86400)
        out = self.stop()
        self.assertIn("2026-01-03.md and ", out)
        self.assertIn("2026-01-01.md", out)
        self.assertIn("1 lines in ", out)
        self.assertIn("Check the work that went smoothly", out)
        self.assertEqual(len(list((self.seat / "history").glob("*.md"))), 7)

    def test_report_counts_rows(self):
        today = time.strftime("%Y-%m-%d")
        self.state(5, asked=[time.time()])
        (self.seat / "improvements.md").write_text(f"{today} | process | slow gate | one run | 27 min, 9 min\n- {today} | none | quiet day\n2020-01-01 | self | old | x | y\n", encoding="utf-8")
        out = self.run_script("coordinator.py", "report").stdout
        self.assertIn("releases: 1 check-ins, 1 improvements, 1 with nothing to fix", out)
        self.assertNotIn("2020-01-01", out)


if __name__ == "__main__":
    unittest.main()

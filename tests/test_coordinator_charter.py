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

    def test_a_compacted_subagent_gets_nothing(self):
        self.start()
        for part in ("charter", "page"):
            self.assertEqual(self.hook(part, session_id="abc-123", source="compact", agent_id="a1", agent_type="lane"), "")
            self.assertNotEqual(self.hook(part, session_id="abc-123", source="compact", agent_type="main"), "")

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
        self.assertEqual(self.hook(session_id="abc-123", session_title="releases"), "", "the name must not bring it back")
        self.assertTrue((self.home / "seats/releases/page.md").is_file())
        self.start()
        self.assertIn("# Coordinator charter", self.hook(session_id="abc-123"))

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

    def test_formats_of_the_line_and_of_none(self):
        self.report("s1", "agent-a", "1. FRICTION: tool | a\n## FRICTION: brief | b\nFRICTION: N/A\nFRICTION: \"none\"")
        self.assertIn("1 with a FRICTION line, 2 problems named", self.run_script("friction.py", "--root", str(self.home / "projects")).stdout)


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
        base = {"seen": {"s1": [t - hours * 3600, 0, 0]}, "told": {}, "asked": [], "weekly": t}
        (self.seat / "state.json").write_text(json.dumps({**base, **more}), encoding="utf-8")
        for f in self.seat.glob("*.md"):  # the seat wrote nothing since then
            os.utime(f, (t - 90000, t - 90000))

    def measured(self):
        return json.loads((self.seat / "state.json").read_text())["seen"]["s1"][0] > time.time() - 60

    def job(self, about, minutes, ago=300, tool="Bash"):
        """A background job that finished `ago` minutes ago."""
        n, end = os.urandom(4).hex(), time.time() - ago * 60
        stamp = lambda s: time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(s))
        use = {"type": "tool_use", "id": n, "name": tool, "input": {"command": "x", "description": about, "run_in_background": True}}
        with open(self.transcript, "a", encoding="utf-8") as f:
            f.write(json.dumps({"type": "assistant", "timestamp": stamp(end - minutes * 60), "message": {"content": [use]}}) + "\n")
            f.write(json.dumps({"type": "queue-operation", "timestamp": stamp(end), "content": f"<task-notification>\n<tool-use-id>{n}</tool-use-id>"}) + "\n")

    def call(self, command, minutes=0, error="", tool="Bash", ago=60):
        t = time.time() - ago * 60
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
        self.assertFalse((self.seat / "history").exists(), "an empty page is no baseline")
        (self.seat / "page.md").write_text("my numbers", encoding="utf-8")
        self.assertEqual(self.stop(), "")
        self.assertTrue((self.seat / "state.json").is_file())
        self.assertEqual(len(list((self.seat / "history").glob("*.md"))), 1, "the first page is the baseline")

    def test_measures_slow_failed_and_refused(self):
        self.state(5)
        self.call("make gate", minutes=31)
        for _ in range(5):
            self.call("gh pr checks 1", error="Exit code 1\nHTTP 502")
        for ago in (50, 40):
            self.call("rm x", error="The user doesn't want to proceed with this tool use.", ago=ago)
        out = self.stop()
        self.assertIn("Longest: Bash `make gate`, 31 minutes", out)
        self.assertFalse(list(self.seat.glob("*.part")))
        self.assertIn("The same error 5 times. Bash: HTTP 502", out)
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
        for status in (401, 403, 404, 500, 502):
            self.call("curl x", error=f"HTTP {status}")
        self.call("rm x", error="The user doesn't want to proceed with this tool use.")
        t = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - 3599))
        with open(self.transcript, "a", encoding="utf-8") as f:
            f.write(json.dumps({"type": "user", "timestamp": t, "message": {"content": "[Request interrupted by user for tool use]"}}) + "\n")
        self.assertEqual(self.stop(), "")
        self.assertTrue(self.measured())

    def test_a_call_that_crosses_two_windows_counts_once(self):
        self.state(5)
        self.call("make gate", minutes=60, ago=330)
        self.assertIn("60 minutes", self.stop())
        size = self.transcript.stat().st_size
        self.state(1, seen={"s1": [time.time() - 5 * 3600, size, 0]})
        self.assertIn("60 minutes", self.stop(), "the start is found before the last cursor")
        self.state(1, seen={"s1": [time.time() - 4.1 * 3600, size, 0]})
        self.assertEqual(self.stop(), "", "it ended before this window")

    def test_background_jobs_count_and_watchers_do_not(self):
        self.state(8)
        self.job("Re-arm the PR watcher", 400)
        self.job("Queue the gate", 53)
        self.job("Review it", 200, tool="Agent")
        self.assertEqual(self.stop(), "")
        self.state(8)
        self.job("Build PerformanceMonitor", 80)
        self.assertIn("2 background jobs took over 10 minutes, 133 minutes added up. Longest: Bash `Build PerformanceMonitor`, 80", self.stop())

    def test_a_notice_that_comes_again_does_not_stretch_the_job(self):
        self.job("Build it", 45, ago=310)
        notice = json.loads(self.transcript.read_text().splitlines()[-1])["content"]
        t = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - 60))
        with open(self.transcript, "a", encoding="utf-8") as f:
            f.write(json.dumps({"type": "user", "timestamp": t, "message": {"content": notice}}) + "\n")
        self.state(5)
        self.assertEqual(self.stop(), "")

    def test_one_kind_speaks_once_a_day(self):
        self.call("make gate", minutes=31)
        self.state(5, told={"slow": time.time() - 6 * 3600})
        self.assertEqual(self.stop(), "")
        self.state(5, told={"slow": time.time() - 25 * 3600})
        self.assertIn("31 minutes", self.stop())

    def test_a_new_error_speaks_while_an_old_one_is_quiet(self):
        for _ in range(5):
            self.call("a", error="HTTP 502")
        old = time.time() - 6 * 3600
        self.state(5, told={"failed Bash: HTTP 502": old})
        self.assertEqual(self.stop(), "")
        for _ in range(5):
            self.call("b", error="permission denied")
        self.state(5, told={"failed Bash: HTTP 502": old})
        self.assertIn("permission denied", self.stop())
        told = json.loads((self.seat / "state.json").read_text())["told"]
        self.assertEqual(told["failed Bash: HTTP 502"], old, "being shown along does not renew it")

    def test_each_session_has_its_own_clock(self):
        self.run_script("coordinator.py", "start", "releases", "--session", "s2")
        self.state(5)
        self.call("make gate", minutes=31)
        self.assertEqual(self.stop(session_id="s2"), "", "a new session starts its clock")
        self.assertIn("31 minutes", self.stop())

    def test_bad_files_and_settings_do_not_stop_it(self):
        self.call("make gate", minutes=31)
        for bad in ("[]", "null", "{", '{"last": 0}', '"x"',
                    '{"seen": {"s1": [1, 2]}, "told": {}, "asked": [], "weekly": 9999999999}'):
            with self.subTest(state=bad):
                (self.seat / "state.json").write_text(bad, encoding="utf-8")
                self.assertEqual(self.stop(), "")
                self.assertTrue(self.measured())
        self.state(5)
        (self.seat / "friction.md").write_bytes(b"caf\xe9\n")
        (self.seat / "page.md").write_bytes(b"caf\xe9\n")
        os.environ["COORDINATOR_CHECKIN_HOURS"] = "4h"
        self.addCleanup(os.environ.pop, "COORDINATOR_CHECKIN_HOURS")
        self.assertIn("31 minutes", self.stop())
        self.state(5)
        self.assertEqual(self.stop(transcript_path=""), "")

    def test_waiting_for_the_owner_is_not_a_slow_call(self):
        self.state(5)
        self.call("", minutes=50, tool="AskUserQuestion")
        self.assertEqual(self.stop(), "")

    def test_silent_when_too_soon_continuing_asking_or_not_a_seat(self):
        self.call("make gate", minutes=31)
        self.state(3)
        self.assertEqual(self.stop(), "")
        self.assertFalse(self.measured(), "it must not even look before the interval")
        self.state(5)
        self.assertEqual(self.stop(stop_hook_active=True), "")
        self.assertEqual(self.stop(session_id="other"), "")
        self.assertEqual(self.stop(last_assistant_message="Shall I merge it?"), "")
        self.assertEqual(self.stop(last_assistant_message="**“Shall I merge it?”**"), "")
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
        seen = json.loads((self.seat / "state.json").read_text())["seen"]["s1"]
        self.state(5, seen={"s1": [seen[0] - 5 * 3600, *seen[1:]]})
        self.agent("agent-b", "done\nFRICTION: tool | no jq | 2 min | install it")
        out = self.stop()
        self.assertIn("reported 2 problems", out)
        self.assertIn("rule | waited | 9 min | drop it", out)
        self.assertIn("no jq", out)

    def test_friction_the_seat_wrote_about_is_not_raised_again(self):
        for name in "ab":
            self.agent(f"agent-{name}", "done\nFRICTION: rule | waited | 9 min | drop it")
        self.state(5)
        later = time.time() + 5
        os.utime(self.seat / "friction.md", (later, later))
        self.assertEqual(self.stop(), "")

    def test_a_running_subagent_is_not_a_report(self):
        self.state(5)
        f = self.home / "projects/p/s1/subagents/agent-a.jsonl"
        f.parent.mkdir(parents=True)
        t = "2026-01-01T00:00:00Z"
        f.write_text("\n".join(json.dumps({"type": "assistant", "timestamp": t, "message": {"content": c}}) for c in (
            "FRICTION: a | b\nFRICTION: c | d", [{"type": "tool_use", "id": "1", "name": "Bash", "input": {}}])), encoding="utf-8")
        self.assertEqual(self.stop(), "")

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

    def test_ways_to_write_handoffs_and_checks(self):
        old, soon, today = "2026-01-02", "2099-01-01", time.strftime("%Y-%m-%d")
        cases = [("friction.md", line, fires) for line, fires in (
            (f"- {old} | x | sent to infra ({old})", True), (f"- {old} | x | Sent it to infra on {old}", True), (f"- {old} | x | sent {old} to infra", True),
            (f"- {old} | x | sent to infra | {old}", True), (f"- {old} | x | sent to infra {old}, not answered yet", True),
            (f"{old} | PR closed without merge | sent to infra {old}", True), ("- 12-08 | x | sent to infra 12-10", True),
            (f"- {old} | x | sent to a {old}, answered {old}. Then sent to b {old}", True),
            (f"- {old} | x | sent to infra {old}, asked again {today}", False), (f"- {old} | x | sent to infra {old}, owner told {old}", False),
            (f"- {old} | x | sent to infra {old} | closed {old}: new disk", False), (f"{old} | a slow gate", False),
            (f"- {old} | x | sent to infra {old} | rollout {soon}", True), (f"{old}T09:00:00Z | x | sent to infra {old}", True))]
        cases += [("improvements.md", line, fires) for line, fires in (
            (f"- {old} | x | check {old}", True), (f"- {old} | x | **check** on <{old}>", True), (f"- {old} | x | check: {old} (next gate)", True), (f"- {old} | x | re-check | {old}", True),
            (f"- {old} | x | check {old} (PR #123 is open)", True), (f"- {old} | x | check {old}: 8 min, kept", False), (f"- {old} | x | check {old} kept", False), (f"- {old} | x | check {old}: no change, check {soon}", False))]
        for name, line, fires in cases:
            with self.subTest(line=line):
                for f in ("friction.md", "improvements.md"):
                    (self.seat / f).write_text(line if f == name else "", encoding="utf-8")
                self.state(5)
                self.assertEqual(bool(self.stop()), fires)

    def test_many_handoffs_do_not_hide_a_due_check(self):
        (self.seat / "friction.md").write_text("".join(f"2026-01-01 | x{n} | sent to infra 2026-01-02\n" for n in range(5)), encoding="utf-8")
        (self.seat / "improvements.md").write_text("2026-01-01 | x | check 2026-01-02\n", encoding="utf-8")
        self.state(5)
        out = self.stop()
        self.assertIn("Measure this now", out)
        self.assertNotIn("x4", out)
        self.state(5, told=json.loads((self.seat / "state.json").read_text())["told"])
        self.assertIn("x4", self.stop(), "the rest comes at the next check")
        self.state(5, told=json.loads((self.seat / "state.json").read_text())["told"])
        self.assertEqual(self.stop(), "")

    def test_overdue_trial_and_an_unanswered_checkin(self):
        self.state(5, asked=[time.time() - 5 * 3600])
        (self.seat / "page.md").write_text("## Trial now\nNone. The last one ended 2026-01-02.\n", encoding="utf-8")
        self.assertEqual(self.stop(), "")
        (self.seat / "page.md").write_text("## Current trial\nEnds 2026-01-02.\n## Rules\n2099-01-01\n", encoding="utf-8")
        self.state(5, asked=[time.time() - 5 * 3600])
        out = self.stop()
        self.assertIn("due to end on 2026-01-02", out)
        self.assertIn("You wrote nothing down after the last check-in", out)

    def test_weekly_compares_with_an_older_page(self):
        (self.seat / "history").mkdir()
        week_ago = time.strftime("%Y-%m-%d", time.localtime(time.time() - 7 * 86400))
        for day in ("2026-01-01", "2026-01-02", "2026-01-03", week_ago):
            (self.seat / f"history/{day}.md").write_text("old", encoding="utf-8")
        (self.seat / "page.md").write_text("my numbers", encoding="utf-8")
        (self.seat / "friction.md").write_text("- 2026-01-01 | a | b\n- 2026-01-01 | c | d | closed 2026-01-02: e\n", encoding="utf-8")
        self.state(5, weekly=time.time() - 8 * 86400)
        out = self.stop()
        self.assertIn("2026-01-03.md and ", out)
        self.assertIn("2026-01-01.md", out)
        self.assertIn("1 lines in ", out)
        self.assertIn("Check the work that went smoothly", out)
        self.assertEqual(len(list((self.seat / "history").glob("*.md"))), 5)

    def test_report_counts_rows(self):
        today = time.strftime("%Y-%m-%d")
        self.state(5, asked=[time.time()])
        (self.seat / "improvements.md").write_text(f"{today} | process | slow gate | one run | 27 min, 9 min\n- {today} | none | quiet day\n{today} | audit | 4 of 5 | unused\n2020-01-01 | self | old | x | y\n", encoding="utf-8")
        out = self.run_script("coordinator.py", "report").stdout
        self.assertIn("releases: 1 check-ins, 1 improvements, 1 audits, 1 with nothing to fix", out)
        self.assertNotIn("2020-01-01", out)


if __name__ == "__main__":
    unittest.main()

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

    def hook(self, **event):
        p = self.run_script("coordinator.py", "hook", stdin=json.dumps(event))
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

    def test_bad_hook_input_does_not_fail(self):
        p = self.run_script("coordinator.py", "hook", stdin="not json")
        self.assertEqual((p.returncode, p.stdout), (0, ""))

    def test_long_page_is_named_not_shown(self):
        self.start()
        (self.home / "seats/releases/page.md").write_text("x" * 9000, encoding="utf-8")
        out = self.hook(session_id="abc-123")
        self.assertLess(len(out), 10000)
        self.assertIn("Read it now", out)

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


if __name__ == "__main__":
    unittest.main()

"""Tests for recipes/scripts/quiet-loop.sh."""
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "recipes" / "scripts" / "quiet-loop.sh"


def run(args, env_extra=None, timeout=20):
    env = dict(os.environ, MIN_ROUND_SECONDS="0")
    env.update(env_extra or {})
    return subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True,
                          env=env, timeout=timeout)


class QuietLoopTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.count = self.dir / "count"

    def tearDown(self):
        self.tmp.cleanup()

    def watcher(self, body):
        path = self.dir / "w.sh"
        path.write_text("#!/bin/bash\n" + textwrap.dedent(body))
        path.chmod(0o755)
        return str(path)

    def test_rc3_quiet_rounds_then_event(self):
        w = self.watcher(f"""
            n=$(( $(cat {self.count} 2>/dev/null || echo 0) + 1 )); echo $n > {self.count}
            [ $n -lt 3 ] && {{ echo quiet $n; exit 3; }}
            echo "EVENT pr 42"; exit 0
        """)
        r = run(["rc3", "--", w])
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "EVENT pr 42")
        self.assertEqual(self.count.read_text().strip(), "3")

    def test_error_exit_passes_through(self):
        w = self.watcher('echo "boom" >&2; exit 7\n')
        r = run(["rc3", "--", w])
        self.assertEqual(r.returncode, 7)
        self.assertIn("boom", r.stdout)

    def test_timeout_rule(self):
        w = self.watcher(f"""
            n=$(( $(cat {self.count} 2>/dev/null || echo 0) + 1 )); echo $n > {self.count}
            [ $n -lt 2 ] && {{ echo waiting; echo TIMEOUT; exit 0; }}
            echo "new message"; exit 0
        """)
        r = run(["timeout", "--", w])
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "new message")

    def test_cap_exits_3(self):
        w = self.watcher("sleep 0.2; exit 3\n")
        r = run(["rc3", "--", w], {"MAX_SECONDS": "1"})
        self.assertEqual(r.returncode, 3)
        self.assertIn("LOOP_CAP", r.stdout)

    def test_since_substituted(self):
        w = self.watcher(f"""
            n=$(( $(cat {self.count} 2>/dev/null || echo 0) + 1 )); echo $n > {self.count}
            [ $n -lt 2 ] && exit 3
            echo "since=$1"; exit 0
        """)
        r = run(["rc3", "--", w, "{SINCE}"])
        self.assertEqual(r.returncode, 0)
        self.assertRegex(r.stdout.strip(), r"^since=\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

    def test_bad_rule(self):
        r = run(["sometimes", "--", "true"])
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()

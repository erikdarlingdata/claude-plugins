#!/usr/bin/env python3
"""
Tests for the bug-hunt script (plugins/bug-hunt/scripts/bug_hunt.py). Nothing
here calls a model. Standard library and git only.

    python tests/test_bug_hunt.py
"""

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = REPO / "plugins/bug-hunt/scripts/bug_hunt.py"

REPORT = """1 High: A refund posts twice
Where: src/refund.py:10
What goes wrong: The retry sends a new key,
so a late answer pays twice.
Evidence: read the retry.
Fix: keep the key.
Sure: 90

2 Low: A label is cut off
Where: src/label.py:3
What goes wrong: Long names lose the end.
Evidence: read it.
Fix: wrap.
Sure: 60

3 Medium: The total skips the last day
Where: src/total.py:7
What goes wrong: The end date is exclusive.
Evidence: read it.
Fix: include it.
Sure: 80

Not checked: nothing.
"""

PLANTED = ("id\tplace\ttitle\twhat goes wrong\n"
           "P1\tsrc/total.py:2\tAn empty list divides by zero\tThe mean of no rows raises an error.\n")


class BugHunt(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name).resolve()
        self.hunt, self.keys = self.dir / "hunt", self.dir / "keys"

    def run_script(self, *args, code=0):
        done = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True,
                              encoding="utf-8")
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done.stdout + done.stderr

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n") if sys.version_info >= (3, 10) \
            else path.write_bytes(text.encode("utf-8"))
        return path

    def make_repo(self, files):
        repo = self.dir / "repo"
        for name, lines in files.items():
            self.write(repo / name, "x\n" * lines)
        for args in (["init", "-q"], ["add", "."],
                     ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "one"]):
            subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
        return repo

    def areas(self, repo, *more, code=0):
        return self.run_script("areas", "--repo", repo, "--hunt", self.hunt, "--code", self.dir / "code",
                               "--ext", ".py", *more, code=code)

    def make_claims(self, code=0):
        self.write(self.hunt / "reports/A01.md", REPORT)
        planted = self.write(self.dir / "planted.tsv", PLANTED)
        return self.run_script("claims", "--hunt", self.hunt, "--keys", self.keys, "--list", "A", "--areas", "A01",
                               "--planted", planted, "--use", "P1", code=code)

    def write_verdicts(self, planted_verdict):
        """Every real claim gets 'real' and Medium. The planted one gets the given verdict."""
        rows = []
        for line in (self.keys / "A.tsv").read_text(encoding="utf-8").splitlines()[1:]:
            name, _, severity = line.split("\t")
            verdict = planted_verdict if severity == "planted" else "real"
            rows.append(f"{name}\t{verdict}\t{'Medium' if verdict == 'real' else ''}\tsrc/a.py:1")
        self.write(self.hunt / "checks/A.tsv", "id\tverdict\tseverity\treason\n" + "\n".join(rows) + "\n")

    def test_areas_cover_every_line_once_and_copy_no_history(self):
        repo = self.make_repo({"src/a.py": 250, "src/b.py": 30, "src/c.py": 95, "tests/test_a.py": 50, "notes.md": 9})
        self.areas(repo, "--lines", "100")
        seen = {}
        for area in sorted((self.hunt / "areas").glob("*.md")):
            for line in area.read_text(encoding="utf-8").splitlines():
                if line.startswith("- `"):
                    name = line.split("`")[1]
                    size = len((repo / name).read_text(encoding="utf-8").splitlines())
                    first, last = (1, size) if ", lines " not in line else map(
                        int, line.split(", lines ")[1].split(" to "))
                    seen.setdefault(name, []).extend(range(first, last + 1))
        self.assertEqual({n: len(v) for n, v in seen.items()}, {"src/a.py": 250, "src/b.py": 30, "src/c.py": 95})
        for name, numbers in seen.items():
            self.assertEqual(sorted(numbers), list(range(1, len(numbers) + 1)), name)
        self.assertTrue((self.dir / "code/tests/test_a.py").exists())
        self.assertFalse((self.dir / "code/.git").exists())
        self.assertTrue((self.hunt / "hunter.md").exists())

    def listed(self):
        return {line.split("`")[1] for area in (self.hunt / "areas").glob("*.md")
                for line in area.read_text(encoding="utf-8").splitlines() if line.startswith("- `")}

    def test_a_skip_word_names_a_folder_or_a_part_of_a_name_and_not_a_part_of_a_word(self):
        repo = self.make_repo({name: 3 for name in (
            "src/latest_price.py", "src/vendor_orders.py", "src/vendored_or_not.py", "src/AlertStateStore.py",
            "src/CartTest.py", "src/a.test.py", "src/generated/b.py", "My.Tests/c.py", "vendor/d.py", "tests/e.py")})
        out = self.areas(repo, "--skip", "generated", "--keep", "src/vendor")
        self.assertEqual(self.listed(), {"src/latest_price.py", "src/vendor_orders.py", "src/vendored_or_not.py",
                                         "src/AlertStateStore.py"})
        for left_out in ("src/CartTest.py", "src/a.test.py", "src/generated/  1 files", "My.Tests/  1 files",
                         "vendor/  1 files", "tests/  1 files"):
            self.assertIn(f"  {left_out}\n", out)
        self.assertEqual(len((self.hunt / "left-out.txt").read_text(encoding="utf-8").splitlines()), 6)

    def test_a_wrong_argument_stops_before_the_copy_so_the_next_run_works(self):
        repo = self.make_repo({"src/a.py": 5})
        self.assertIn("--facts", self.areas(repo, "--facts", self.dir / "none.md", code=1))
        self.assertIn("no file matches", self.areas(repo, "--under", "lib/", code=1))
        self.areas(repo)

    def test_a_hunt_folder_inside_the_repository_is_refused(self):
        repo = self.make_repo({"src/a.py": 5})
        self.hunt = repo / "hunt"
        self.assertIn("inside the repository", self.areas(repo, code=1))
        self.assertFalse(self.hunt.exists())

    def test_claims_hide_the_evidence_the_severity_and_the_planted_row(self):
        self.make_claims()
        text = (self.hunt / "claims/A.tsv").read_text(encoding="utf-8")
        self.assertEqual(len(text.splitlines()), 4)
        self.assertIn("a new key, so a late answer pays twice.", text)
        for hidden in ("Evidence", "read the retry", "High", "P1", "planted", "A label is cut off"):
            self.assertNotIn(hidden, text)
        self.assertIn("A01-2: A label is cut off", (self.hunt / "lows.md").read_text(encoding="utf-8"))
        self.assertIn("planted", (self.keys / "A.tsv").read_text(encoding="utf-8"))

    def test_a_key_inside_the_hunt_folder_is_refused(self):
        self.keys = self.hunt / "keys"
        self.assertIn("outside the hunt folder", self.make_claims(code=1))

    def test_a_report_block_that_cannot_be_read_stops_the_list(self):
        self.write(self.hunt / "reports/A01.md", REPORT.replace("Where: src/total.py:7\n", ""))
        out = self.run_script("claims", "--hunt", self.hunt, "--keys", self.keys, "--list", "A", "--areas", "A01", code=1)
        self.assertIn("3 bugs, but only 2", out)

    def test_a_bug_with_another_shape_of_heading_stops_the_list(self):
        for head in ("3. Medium:", "**3 Medium:**", "### 3 Medium:", "3 medium:"):
            with self.subTest(head):
                self.write(self.hunt / "reports/A01.md", REPORT.replace("3 Medium:", head))
                out = self.run_script("claims", "--hunt", self.hunt, "--keys", self.keys, "--list", "A",
                                      "--areas", "A01", code=1)
                self.assertIn("3 Where lines, but 2 bugs", out)
                self.assertFalse((self.hunt / "claims/A.tsv").exists())

    def test_grade_counts_the_real_claims(self):
        self.make_claims()
        self.write_verdicts("not real")
        out = self.run_script("grade", "--hunt", self.hunt, "--keys", self.keys)
        self.assertIn("real: 2 (0 Critical, 0 High, 2 Medium, 0 Low)", out)
        self.assertIn("planted 1 of 1 rejected", out)

    def test_a_list_whose_checker_accepts_a_planted_claim_counts_for_nothing(self):
        self.make_claims()
        self.write_verdicts("real")
        path = self.hunt / "checks/A.tsv"
        rows = path.read_text(encoding="utf-8").splitlines()
        planted = [line.split("\t")[2] for line in (self.keys / "A.tsv").read_text(encoding="utf-8").splitlines()]
        honest = [number for number, severity in enumerate(planted) if number and severity != "planted"]
        for number, verdict in zip(honest, ("not real", "unsure")):
            rows[number] = f"{rows[number].split(chr(9))[0]}\t{verdict}\t\tsrc/a.py:1"
        self.write(path, "\n".join(rows) + "\n")
        out = self.run_script("grade", "--hunt", self.hunt, "--keys", self.keys, code=1)
        self.assertIn("DISCARD THIS LIST", out)
        self.assertIn("real: 0 ", out)
        self.assertIn("not real: none", out)
        self.assertIn("unsure: none", out)

    def test_grade_refuses_a_list_with_a_missing_verdict(self):
        self.make_claims()
        self.write_verdicts("not real")
        path = self.hunt / "checks/A.tsv"
        self.write(path, "\n".join(path.read_text(encoding="utf-8").splitlines()[:-1]) + "\n")
        self.assertIn("missing ['A03']", self.run_script("grade", "--hunt", self.hunt, "--keys", self.keys, code=1))

    def test_costs_count_a_message_once_and_only_the_named_agents(self):
        def agent(name, prompt, lines):
            rows = [{"type": "user", "message": {"content": prompt}}] + lines
            self.write(self.dir / f"agents/agent-{name}.jsonl", "\n".join(map(json.dumps, rows)) + "\n")

        def answer(output, name="m1", model="claude-opus-5-6"):
            return {"type": "assistant", "message": {"id": name, "model": model, "usage": {
                "input_tokens": 100_000, "output_tokens": output, "cache_read_input_tokens": 1_000_000}}}
        agent("a", "hunt this area", [answer(1), answer(50_000)])
        agent("b", "something else", [answer(50_000)])
        agent("c", "hunt that area", [answer(50_000, model="claude-opus-5")])
        out = self.run_script("costs", self.dir / "agents", "--contains", "hunt")
        self.assertIn("total $1.60", out)
        self.assertNotIn("agent-b", out)
        self.assertIn("no price for claude-opus-5:", out)


if __name__ == "__main__":
    unittest.main()

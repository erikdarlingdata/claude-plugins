#!/usr/bin/env python3
"""
Tests for the agent-evals runner (plugins/agent-evals/scripts/run_evals.py).

Every model case here goes through tests/fake_claude.py, a script that returns
canned JSON, so nothing in this file calls a real model. Standard library only.

    python tests/test_agent_evals.py
"""

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest

REPO = pathlib.Path(__file__).resolve().parent.parent
PLUGIN = REPO / "plugins/agent-evals"
RUNNER = PLUGIN / "scripts/run_evals.py"
SAMPLE = PLUGIN / "examples/sample-cases.json"
FAKE = pathlib.Path(__file__).resolve().parent / "fake_claude.py"


class Evals(unittest.TestCase):
    """Base class: a scratch folder per test and helpers to run the runner."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)
        self.env = dict(os.environ)
        self.log = self.dir / "claude-calls.jsonl"

    def write(self, name, text):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def case_file(self, *cases, name="cases.json"):
        return self.write(name, json.dumps({"cases": list(cases)}))

    def hook_script(self, body, name="hook.py"):
        """Write a hook and return the command that runs it from the case file's folder."""
        self.write(name, body)
        return "{python} " + name

    def fake_rules(self, *rules):
        script = self.write("fake-claude.json", json.dumps({"rules": list(rules)}))
        self.env["FAKE_CLAUDE_SCRIPT"] = str(script)
        self.env["FAKE_CLAUDE_LOG"] = str(self.log)

    def run_evals(self, *args):
        # Every run names the fake, so no test can start the claude that is on PATH. A test that
        # needs another one (or none) passes its own --claude-bin, and the last one wins.
        p = subprocess.run(
            [sys.executable, str(RUNNER), "--claude-bin", str(FAKE), *map(str, args)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=self.dir,
            env=self.env,
            timeout=120,
        )
        return p.returncode, p.stdout, p.stderr

    def run_models(self, *args):
        return self.run_evals(*args, "--models")

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]


# --------------------------------------------------------------------- hook cases

DENY_HOOK = (
    "import json, sys\n"
    "sys.stdin.read()\n"
    "print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse',\n"
    "    'permissionDecision': 'deny', 'permissionDecisionReason': 'Never drop a table.'}}))\n"
)
SILENT_HOOK = "import sys\nsys.stdin.read()\n"


def hook_case(cid, command, expect, payload="ls", **extra):
    case = {"id": cid, "kind": "hook", "command": command, "payload": payload, "expect": expect}
    if expect == "deny":
        case["reason_contains"] = "x"  # the loader refuses a deny case without one. A test that cares overrides it.
    case.update(extra)
    return case


class HookCases(Evals):
    def test_a_deny_with_the_expected_word_passes(self):
        cmd = self.hook_script(DENY_HOOK)
        path = self.case_file(hook_case("d", cmd, "deny", reason_contains="DROP"))
        code, out, _ = self.run_evals(path)
        self.assertEqual(code, 0, out)
        self.assertIn("PASS", out)

    def test_no_output_means_allow(self):
        cmd = self.hook_script(SILENT_HOOK)
        code, out, _ = self.run_evals(self.case_file(hook_case("a", cmd, "allow")))
        self.assertEqual(code, 0, out)

    def test_a_hook_that_allows_what_should_be_denied_fails(self):
        cmd = self.hook_script(SILENT_HOOK)
        code, out, _ = self.run_evals(self.case_file(hook_case("a", cmd, "deny")))
        self.assertEqual(code, 1)
        self.assertIn("expected deny, got allow", out)

    def test_a_hook_that_denies_what_should_be_allowed_fails(self):
        cmd = self.hook_script(DENY_HOOK)
        code, out, _ = self.run_evals(self.case_file(hook_case("a", cmd, "allow")))
        self.assertEqual(code, 1)
        self.assertIn("expected allow, got deny", out)

    def test_a_reason_without_the_word_fails(self):
        cmd = self.hook_script(DENY_HOOK)
        code, out, _ = self.run_evals(self.case_file(hook_case("d", cmd, "deny", reason_contains="cache")))
        self.assertEqual(code, 1)
        self.assertIn("doesn't contain 'cache'", out)

    def test_a_crashing_hook_fails_even_when_the_case_expects_allow(self):
        # Claude Code runs the command when a hook crashes. A crash must never read as a pass.
        cmd = self.hook_script("raise RuntimeError('boom')\n")
        for expect in ("allow", "deny"):
            with self.subTest(expect=expect):
                code, out, _ = self.run_evals(self.case_file(hook_case("c", cmd, expect)))
                self.assertEqual(code, 1, out)
                self.assertIn("crashed", out)

    def test_a_hook_that_exits_1_with_no_decision_fails(self):
        cmd = self.hook_script("import sys\nsys.exit(1)\n")
        code, out, _ = self.run_evals(self.case_file(hook_case("c", cmd, "allow")))
        self.assertEqual(code, 1)

    def test_output_that_is_not_json_fails(self):
        cmd = self.hook_script("print('allowed!')\n")
        code, out, _ = self.run_evals(self.case_file(hook_case("c", cmd, "allow")))
        self.assertEqual(code, 1)
        self.assertIn("not JSON", out)

    def test_a_hook_command_that_does_not_exist_fails_even_when_the_case_expects_deny(self):
        # Python exits 2 when it can't open the script, and exit 2 reads as a deny. The word is in the path too.
        for expect in ("allow", "deny"):
            with self.subTest(expect=expect):
                case = hook_case("c", "{python} block_table_drops_typo.py", expect, reason_contains="table")
                code, out, _ = self.run_evals(self.case_file(case))
                self.assertEqual(code, 1, out)
                self.assertIn("crashed or gave no decision", out)

    def test_a_missing_script_under_another_interpreter_fails_even_when_the_case_expects_deny(self):
        # Perl exits 2 with "Can't open perl script" when the script is missing. The word is in the path too.
        body = ("import sys\n"
                "sys.stderr.write('Can\\'t open perl script \"block_table_drops_typo.pl\": No such file or directory\\n')\n"
                "sys.exit(2)\n")
        cmd = self.hook_script(body)
        code, out, _ = self.run_evals(self.case_file(hook_case("c", cmd, "deny", reason_contains="table")))
        self.assertEqual(code, 1, out)
        self.assertIn("crashed or gave no decision", out)

    def test_exit_2_with_a_blocking_json_decision_uses_the_json_reason(self):
        # The hooks page: if the hook also printed JSON that makes a blocking decision, its reason is used instead of stderr.
        body = ("import json, sys\n"
                "print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse',\n"
                "    'permissionDecision': 'deny', 'permissionDecisionReason': 'Never drop a table.'}}))\n"
                "sys.stderr.write('stderr text')\nsys.exit(2)\n")
        cmd = self.hook_script(body)
        code, out, _ = self.run_evals(self.case_file(hook_case("c", cmd, "deny", reason_contains="table")))
        self.assertEqual(code, 0, out)
        code, out, _ = self.run_evals(self.case_file(hook_case("c", cmd, "deny", reason_contains="stderr text")))
        self.assertEqual(code, 1, out)

    def test_exit_2_with_json_that_is_not_a_block_still_uses_stderr(self):
        body = "import json, sys\nprint(json.dumps({'foo': 1}))\nsys.stderr.write('blocked by policy')\nsys.exit(2)\n"
        cmd = self.hook_script(body)
        code, out, _ = self.run_evals(self.case_file(hook_case("c", cmd, "deny", reason_contains="policy")))
        self.assertEqual(code, 0, out)

    def test_json_in_a_shape_claude_code_rejects_is_an_error_not_a_decision(self):
        # Claude Code ignores output that fails its schema and runs the command, so none of these may read as a deny or an allow.
        shapes = {
            "no hookEventName": {"hookSpecificOutput": {"permissionDecision": "deny", "permissionDecisionReason": "table"}},
            "wrong hookEventName": {"hookSpecificOutput": {"hookEventName": "PostToolUse", "permissionDecision": "deny",
                                                           "permissionDecisionReason": "table"}},
            "hookSpecificOutput that is not an object": {"hookSpecificOutput": "deny"},
            "top-level decision deny": {"decision": "deny", "reason": "table"},
            "top-level decision allow": {"decision": "allow"},
            "top-level decision ask": {"decision": "ask"},
            "top-level decision defer": {"decision": "defer"},
            "top-level decision that is not a string": {"decision": ["block"]},
            "unknown permissionDecision": {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "block"}},
        }
        for label, shape in shapes.items():
            cmd = self.hook_script("import json\nprint(json.dumps(%r))\n" % (shape,), name="shape.py")
            for expect in ("allow", "deny"):
                with self.subTest(shape=label, expect=expect):
                    code, out, _ = self.run_evals(self.case_file(hook_case("c", cmd, expect, reason_contains="table")))
                    self.assertEqual(code, 1, out)
                    self.assertIn("crashed or gave no decision", out)

    def test_the_two_accepted_json_shapes_still_pass(self):
        new = "import json\nprint(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'allow'}}))\n"
        old_allow = "import json\nprint(json.dumps({'decision': 'approve'}))\n"
        context_only = ("import json\nprint(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse',"
                        " 'additionalContext': 'hi'}}))\n")
        for body in (new, old_allow, context_only):
            cmd = self.hook_script(body)
            code, out, _ = self.run_evals(self.case_file(hook_case("c", cmd, "allow")))
            self.assertEqual(code, 0, out)

    def test_exit_2_is_a_deny_and_stderr_is_the_reason(self):
        cmd = self.hook_script("import sys\nsys.stderr.write('blocked by policy')\nsys.exit(2)\n")
        code, out, _ = self.run_evals(self.case_file(hook_case("c", cmd, "deny", reason_contains="policy")))
        self.assertEqual(code, 0, out)

    def test_the_old_block_decision_still_reads_as_deny(self):
        cmd = self.hook_script("import json\nprint(json.dumps({'decision': 'block', 'reason': 'old style'}))\n")
        code, out, _ = self.run_evals(self.case_file(hook_case("c", cmd, "deny", reason_contains="old style")))
        self.assertEqual(code, 0, out)

    def test_ask_is_neither_allow_nor_deny(self):
        body = ("import json\nprint(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse',"
                " 'permissionDecision': 'ask'}}))\n")
        cmd = self.hook_script(body)
        for expect in ("allow", "deny"):
            with self.subTest(expect=expect):
                code, out, _ = self.run_evals(self.case_file(hook_case("c", cmd, expect)))
                self.assertEqual(code, 1, out)
                self.assertIn("got ask", out)

    def test_a_hook_that_hangs_fails_and_the_run_ends_soon_after_the_timeout(self):
        # The hook runs under a shell, and killing only the shell leaves the hook holding the pipes. It sleeps far
        # past the timeout, so a run that waited for it would take 30 seconds.
        cmd = self.hook_script("import time\ntime.sleep(30)\n")
        started = time.time()
        code, out, _ = self.run_evals(self.case_file(hook_case("c", cmd, "allow", timeout=1)))
        elapsed = time.time() - started
        self.assertEqual(code, 1)
        self.assertIn("timed out", out)
        self.assertLess(elapsed, 8, f"the run took {elapsed:.1f} seconds for a 1 second timeout")

    def test_a_string_payload_is_sent_as_a_bash_tool_call_and_an_object_as_it_is(self):
        echo = "import sys\nopen('seen.json', 'w', encoding='utf-8').write(sys.stdin.read())\n"
        cmd = self.hook_script(echo)
        self.run_evals(self.case_file(hook_case("s", cmd, "allow", payload="git status")))
        seen = json.loads((self.dir / "seen.json").read_text(encoding="utf-8"))
        self.assertEqual(seen["tool_name"], "Bash")
        self.assertEqual(seen["tool_input"], {"command": "git status"})
        self.assertEqual(seen["hook_event_name"], "PreToolUse")
        obj = {"tool_name": "mcp__sql__run_query", "tool_input": {"query": "SELECT 1"}}
        self.run_evals(self.case_file(hook_case("o", cmd, "allow", payload=obj)))
        self.assertEqual(json.loads((self.dir / "seen.json").read_text(encoding="utf-8")), obj)


# --------------------------------------------------------------------- command cases


def command_case(cid, command, **extra):
    case = {"id": cid, "kind": "command", "command": command}
    case.update(extra)
    return case


def say(text, code=0):
    return "{python} -c \"import sys; print('%s'); sys.exit(%d)\"" % (text, code)


class CommandCases(Evals):
    def test_the_right_exit_code_and_a_matching_line_passes(self):
        case = command_case("k", say("1.5"), must_match="(?m)^1\\.5$", must_not_match="(?m)^0$")
        code, out, _ = self.run_evals(self.case_file(case))
        self.assertEqual(code, 0, out)

    def test_a_wrong_exit_code_fails(self):
        code, out, _ = self.run_evals(self.case_file(command_case("k", say("x", 3))))
        self.assertEqual(code, 1)
        self.assertIn("exit code 3, expected 0", out)

    def test_a_nonzero_exit_code_can_be_the_expected_one(self):
        code, out, _ = self.run_evals(self.case_file(command_case("k", say("x", 3), exit_code=3)))
        self.assertEqual(code, 0, out)

    def test_a_missing_must_match_fails(self):
        code, out, _ = self.run_evals(self.case_file(command_case("k", say("FAIL row"), must_match="pass")))
        self.assertEqual(code, 1)
        self.assertIn("no match for 'pass'", out)

    def test_a_must_not_match_that_matches_fails_and_shows_the_phrase(self):
        # A harness query that prints a fail row.
        code, out, _ = self.run_evals(self.case_file(command_case("k", say("v1 1.5 FAIL"), must_not_match="FAIL")))
        self.assertEqual(code, 1)
        self.assertIn("v1 1.5 FAIL", out)

    def test_a_list_of_patterns_needs_every_one(self):
        case = command_case("k", say("alpha beta"), must_match=["alpha", "gamma"])
        code, out, _ = self.run_evals(self.case_file(case))
        self.assertEqual(code, 1)
        self.assertIn("gamma", out)

    def test_ignore_case_applies_to_the_patterns(self):
        case = command_case("k", say("Hello"), must_match="hello", ignore_case=True)
        code, out, _ = self.run_evals(self.case_file(case))
        self.assertEqual(code, 0, out)

    def test_a_command_that_hangs_ends_soon_after_the_timeout(self):
        case = command_case("k", "{python} -c \"import time; time.sleep(30)\"", timeout=1)
        started = time.time()
        code, out, _ = self.run_evals(self.case_file(case))
        elapsed = time.time() - started
        self.assertEqual(code, 1)
        self.assertIn("timed out", out)
        self.assertLess(elapsed, 8, f"the run took {elapsed:.1f} seconds for a 1 second timeout")

    def test_the_command_runs_in_the_case_files_folder(self):
        self.write("data/marker.txt", "x")
        case = command_case("k", "{python} -c \"import os; print(os.path.exists('marker.txt'))\"",
                            cwd="data", must_match="True")
        code, out, _ = self.run_evals(self.case_file(case))
        self.assertEqual(code, 0, out)


# --------------------------------------------------------------------- model cases

PLANTED = "WITH (NOLOCK)"
RULE_PLANTED = lambda *answers, **kw: dict(when=PLANTED, answers=list(answers), **kw)  # noqa: E731


def model_case(cid, prompt, **extra):
    case = {"id": cid, "kind": "model", "prompt": prompt, "must_match": "(?i)nolock"}
    case.update(extra)
    return case


class ModelCases(Evals):
    def test_every_run_hits(self):
        self.fake_rules(RULE_PLANTED("It uses a NOLOCK hint.", cost=0.02))
        path = self.case_file(model_case("m", "review: FROM t WITH (NOLOCK)", runs=3))
        code, out, _ = self.run_models(path)
        self.assertEqual(code, 0, out)
        self.assertIn("3 of 3 runs hit", out)
        self.assertEqual(len(self.calls()), 3)

    def test_the_call_is_no_tools_safe_mode_and_the_prompt_goes_in_on_stdin(self):
        self.fake_rules(RULE_PLANTED("NOLOCK"))
        prompt = "line one\nline two: WITH (NOLOCK)\n"
        self.run_models(self.case_file(model_case("m", prompt, runs=1)), "--model", "sonnet")
        argv = self.calls()[0]["argv"]
        self.assertEqual(self.calls()[0]["prompt"], prompt)
        self.assertEqual(argv[:5], ["-p", "--output-format", "json", "--tools", ""])
        self.assertIn("--safe-mode", argv)
        self.assertIn("--no-session-persistence", argv)
        self.assertEqual(argv[argv.index("--model") + 1], "sonnet")
        self.assertNotIn(prompt, argv)

    def test_no_model_flag_when_none_is_given(self):
        self.fake_rules(RULE_PLANTED("NOLOCK"))
        self.run_models(self.case_file(model_case("m", PLANTED, runs=1)))
        self.assertNotIn("--model", self.calls()[0]["argv"])

    def test_a_prompt_file_is_read_relative_to_the_case_file(self):
        self.fake_rules(RULE_PLANTED("NOLOCK"))
        self.write("prompts/review.txt", "from a file: " + PLANTED)
        case = {"id": "m", "kind": "model", "prompt_file": "prompts/review.txt", "runs": 1, "must_match": "NOLOCK"}
        code, out, _ = self.run_models(self.case_file(case))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.calls()[0]["prompt"], "from a file: " + PLANTED)

    def test_two_hits_of_three_pass_when_min_hits_is_two_and_fail_by_default(self):
        self.fake_rules(RULE_PLANTED("NOLOCK", "no idea", "NOLOCK"))
        path = self.case_file(model_case("m", PLANTED, runs=3, min_hits=2))
        code, out, _ = self.run_models(path)
        self.assertEqual(code, 0, out)
        self.assertIn("2 of 3 runs hit (needs 2)", out)
        (self.dir / "fake-claude.json.state").unlink()
        code, out, _ = self.run_models(self.case_file(model_case("m", PLANTED, runs=3), name="strict.json"))
        self.assertEqual(code, 1)
        self.assertIn("2 of 3 runs hit (needs 3)", out)

    def test_the_phrase_each_regex_matched_is_printed(self):
        self.fake_rules(RULE_PLANTED("The table hint NOLOCK allows dirty reads here."))
        code, out, _ = self.run_models(self.case_file(model_case("m", PLANTED, runs=1)))
        self.assertIn("matched '(?i)nolock'", out)
        self.assertIn("The table hint NOLOCK allows dirty reads", out)

    def test_a_phrase_can_wrap_across_lines(self):
        self.fake_rules(RULE_PLANTED("read\n  uncommitted data"))
        case = model_case("m", PLANTED, runs=1, must_match="read uncommitted")
        code, out, _ = self.run_models(self.case_file(case))
        self.assertEqual(code, 0, out)

    def test_a_forbidden_phrase_makes_the_run_a_miss(self):
        # The clean control: saying NOLOCK about a query that has none is a false alarm.
        self.fake_rules(dict(when="clean", answers=["CLEAN, though NOLOCK would be wrong."]))
        case = {"id": "c", "kind": "model", "prompt": "clean query", "runs": 2,
                "must_match": "CLEAN", "must_not_match": "(?i)nolock"}
        code, out, _ = self.run_models(self.case_file(case))
        self.assertEqual(code, 1)
        self.assertIn("0 of 2 runs hit", out)
        self.assertIn("FORBIDDEN", out)

    def test_a_missing_phrase_is_named(self):
        self.fake_rules(RULE_PLANTED("looks fine to me"))
        code, out, _ = self.run_models(self.case_file(model_case("m", PLANTED, runs=1)))
        self.assertEqual(code, 1)
        self.assertIn("no match for '(?i)nolock'", out)
        self.assertIn("answer: looks fine to me", out)  # the answer behind a miss, so you can read it

    def test_cost_is_reported_per_case_and_in_total(self):
        self.fake_rules(RULE_PLANTED("NOLOCK", cost=0.25), dict(when="other", answers=["NOLOCK"], cost=0.5))
        path = self.case_file(model_case("a", PLANTED, runs=2), model_case("b", "other", runs=1))
        code, out, _ = self.run_models(path)
        self.assertIn("$0.5000", out)  # case a, 2 x 0.25
        self.assertIn("Model cost: $1.0000 for 3 calls", out)

    def test_no_cost_in_the_json_is_said_so_and_does_not_break_the_total(self):
        self.fake_rules(RULE_PLANTED("NOLOCK", no_cost=True))
        code, out, _ = self.run_models(self.case_file(model_case("m", PLANTED, runs=2)))
        self.assertEqual(code, 0, out)
        self.assertIn("no cost reported", out)

    def test_the_call_count_is_printed_before_any_call(self):
        self.fake_rules(RULE_PLANTED("NOLOCK"), dict(when="other", answers=["NOLOCK"]))
        path = self.case_file(model_case("a", PLANTED, runs=3), model_case("b", "other", runs=2),
                              command_case("c", say("x")))
        code, out, _ = self.run_models(path)
        self.assertTrue(out.startswith("5 calls to claude -p will be made (2 model cases)"), out[:120])

    def test_model_cases_do_not_run_without_models_and_make_no_calls(self):
        self.fake_rules(RULE_PLANTED("NOLOCK"))
        path = self.case_file(model_case("m", PLANTED), command_case("c", say("x")))
        code, out, _ = self.run_evals(path, "--claude-bin", FAKE)
        self.assertEqual(code, 0, out)
        self.assertIn("SKIPPED", out)
        self.assertEqual(self.calls(), [])

    def test_a_file_of_only_model_cases_without_models_is_not_a_pass(self):
        code, out, err = self.run_evals(self.case_file(model_case("m", PLANTED)))
        self.assertEqual(code, 2)
        self.assertIn("--models", err)

    def test_an_error_from_claude_is_a_miss_not_a_pass(self):
        self.fake_rules(RULE_PLANTED("NOLOCK", error=True))
        code, out, _ = self.run_models(self.case_file(model_case("m", PLANTED, runs=2)))
        self.assertEqual(code, 1)
        self.assertIn("0 of 2 runs hit", out)
        self.assertIn("ERROR", out)

    def test_output_that_is_not_json_is_a_miss_not_a_pass(self):
        self.fake_rules(RULE_PLANTED("NOLOCK", garbage=True))
        code, out, _ = self.run_models(self.case_file(model_case("m", PLANTED, runs=1)))
        self.assertEqual(code, 1)
        self.assertIn("didn't answer", out)

    def test_an_empty_or_unsuccessful_answer_is_a_miss_even_with_only_must_not_match(self):
        # Nothing forbidden matches an empty answer, so a case with only must_not_match would pass it.
        variants = {
            "no result key": dict(omit_result=True, answers=["x"]),
            "blank result": dict(answers=[""]),
            "whitespace result": dict(answers=["  \n "]),
            "null result": dict(answers=[None]),
            "error_max_turns with is_error false": dict(subtype="error_max_turns", answers=["partial text"]),
        }
        case = {"id": "m", "kind": "model", "prompt": PLANTED, "runs": 2, "must_not_match": "(?i)nolock"}
        for label, rule in variants.items():
            with self.subTest(variant=label):
                self.fake_rules(dict(when=PLANTED, **rule))
                code, out, _ = self.run_models(self.case_file(case))
                self.assertEqual(code, 1, out)
                self.assertIn("0 of 2 runs hit", out)
                self.assertIn("ERROR", out)

    def test_a_claude_call_that_hangs_ends_soon_after_the_timeout(self):
        self.fake_rules(RULE_PLANTED("NOLOCK", sleep=30))
        started = time.time()
        code, out, _ = self.run_models(self.case_file(model_case("m", PLANTED, runs=1, timeout=1)))
        elapsed = time.time() - started
        self.assertEqual(code, 1)
        self.assertIn("timed out after 1 seconds", out)
        self.assertLess(elapsed, 8, f"the run took {elapsed:.1f} seconds for a 1 second timeout")

    def test_a_missing_claude_cli_stops_the_run_before_any_case(self):
        code, out, err = self.run_evals(self.case_file(model_case("m", PLANTED)), "--models",
                                        "--claude-bin", self.dir / "no-such-claude")
        self.assertEqual(code, 2)
        self.assertIn("can't find the claude CLI", err)


# --------------------------------------------------------------------- --only, --save, --compare, exit codes


class CommonBehavior(Evals):
    def two_commands(self, second_code=0):
        return self.case_file(command_case("good", say("ok")), command_case("other", say("ok", second_code)))

    def test_exit_0_when_everything_passes_and_1_when_one_fails(self):
        self.assertEqual(self.run_evals(self.two_commands(0))[0], 0)
        code, out, _ = self.run_evals(self.two_commands(5))
        self.assertEqual(code, 1)
        self.assertIn("1 of 2 passed", out)

    def test_only_runs_the_named_cases(self):
        path = self.two_commands(5)
        code, out, _ = self.run_evals(path, "--only", "good")
        self.assertEqual(code, 0, out)
        self.assertIn("good", out)
        self.assertNotIn("other", out)
        code, out, _ = self.run_evals(path, "--only", "other,good")
        self.assertEqual(code, 1)

    def test_only_with_an_unknown_id_is_a_usage_error(self):
        code, out, err = self.run_evals(self.two_commands(), "--only", "nope")
        self.assertEqual(code, 2)
        self.assertIn("nope", err)

    def test_save_writes_the_date_model_cli_version_and_results(self):
        self.fake_rules(RULE_PLANTED("It uses NOLOCK.", cost=0.1))
        saved = self.dir / "out" / "results.json"
        path = self.case_file(model_case("m", PLANTED, runs=2), command_case("c", say("x")))
        code, out, _ = self.run_models(path, "--model", "sonnet", "--save", saved)
        self.assertEqual(code, 0, out)
        data = json.loads(saved.read_text(encoding="utf-8"))
        self.assertRegex(data["date"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual(data["model"], "sonnet")
        self.assertEqual(data["models_answered"], ["fake-model-sonnet"])
        self.assertEqual(data["claude_version"], "9.9.9 (Fake Claude)")
        self.assertAlmostEqual(data["cost_usd"], 0.2)
        by_id = {r["id"]: r for r in data["results"]}
        self.assertEqual(by_id["m"]["hits"], 2)
        self.assertEqual(by_id["m"]["runs"][0]["answer"], "It uses NOLOCK.")
        self.assertEqual(by_id["c"]["status"], "pass")

    def test_save_works_with_no_claude_cli_installed(self):
        saved = self.dir / "results.json"
        code, out, _ = self.run_evals(self.two_commands(), "--claude-bin", self.dir / "no-such-claude", "--save", saved)
        self.assertEqual(code, 0, out)
        self.assertIsNone(json.loads(saved.read_text(encoding="utf-8"))["claude_version"])

    def test_compare_lists_only_the_cases_whose_result_changed(self):
        old = self.dir / "old.json"
        self.assertEqual(self.run_evals(self.two_commands(0), "--save", old)[0], 0)
        code, out, _ = self.run_evals(self.two_commands(5), "--compare", old)
        self.assertEqual(code, 1)  # the exit code is about this run, not the comparison
        self.assertIn("CHANGED  other: pass, exit 0  ->  fail, exit 5", out)
        self.assertNotIn("CHANGED  good", out)
        self.assertIn("1 of 2 compared cases changed", out)

    def test_compare_with_no_changes_says_there_is_nothing_to_read(self):
        old = self.dir / "old.json"
        self.run_evals(self.two_commands(), "--save", old)
        code, out, _ = self.run_evals(self.two_commands(), "--compare", old)
        self.assertEqual(code, 0)
        self.assertIn("0 of 2 compared cases changed. Nothing to read.", out)

    def test_compare_sees_a_model_case_move_from_3_hits_to_2(self):
        old = self.dir / "old.json"
        self.fake_rules(RULE_PLANTED("NOLOCK"))
        path = self.case_file(model_case("m", PLANTED, runs=3, min_hits=2))
        self.run_models(path, "--model", "sonnet", "--save", old)
        (self.dir / "fake-claude.json.state").unlink()
        self.fake_rules(RULE_PLANTED("NOLOCK", "nothing", "nothing"))
        code, out, _ = self.run_models(path, "--model", "opus", "--compare", old)
        self.assertIn("CHANGED  m: pass, 3 of 3 runs hit  ->  fail, 1 of 3 runs hit", out)
        self.assertIn("model: sonnet -> opus", out)
        self.assertIn("can't tell you which one did it", out)

    def test_compare_lists_new_and_removed_cases_and_ignores_cases_that_did_not_run(self):
        old = self.dir / "old.json"
        self.run_evals(self.case_file(command_case("a", say("x")), command_case("gone", say("x"))), "--save", old)
        path = self.case_file(command_case("a", say("x")), command_case("fresh", say("x")))
        code, out, _ = self.run_evals(path, "--compare", old)
        self.assertIn("NEW      fresh", out)
        self.assertIn("REMOVED  gone", out)
        # With --only, a case left out of the run (here "a") is not reported as removed. A case gone from the file still is.
        code, out, _ = self.run_evals(path, "--only", "fresh", "--compare", old)
        self.assertNotIn("REMOVED  a", out)
        self.assertIn("REMOVED  gone", out)

    def test_compare_says_so_when_nothing_was_compared_and_when_the_case_file_differs(self):
        old = self.dir / "old.json"
        self.run_evals(self.case_file(command_case("a", say("x")), name="first.json"), "--save", old)
        other = self.case_file(command_case("b", say("x")), name="second.json")
        code, out, _ = self.run_evals(other, "--compare", old)
        self.assertEqual(code, 0, out)
        self.assertIn("NEW      b", out)
        self.assertIn("REMOVED  a", out)
        self.assertIn("Nothing was compared", out)
        self.assertNotIn("Nothing to read", out)
        self.assertIn("written for first.json, and this run is second.json", out)
        empty = self.write("empty-results.json", '{"results": []}')
        code, out, _ = self.run_evals(other, "--compare", empty)
        self.assertIn("Nothing was compared", out)

    def test_compare_prints_edited_for_a_case_whose_definition_changed(self):
        old = self.dir / "old.json"
        strict = command_case("k", say("1.5"), must_match="(?m)^1\\.5$")
        self.run_evals(self.case_file(strict, command_case("same", say("x"))), "--save", old)
        # Loosen the pattern in the same edit that breaks the tool. The result moves from pass to fail only if the tool is wrong.
        loosened = command_case("k", say("2.5"), must_match="\\d")
        code, out, _ = self.run_evals(self.case_file(loosened, command_case("same", say("x"))), "--compare", old)
        self.assertIn("EDITED   k", out)
        self.assertNotIn("EDITED   same", out)
        self.assertIn("1 edited", out)
        self.assertNotIn("Nothing to read", out)

    def test_compare_does_not_call_a_changed_note_an_edit_but_does_for_a_prompt_file_change(self):
        old = self.dir / "old.json"
        self.fake_rules(RULE_PLANTED("NOLOCK"))
        self.write("p.txt", PLANTED)
        case = {"id": "m", "kind": "model", "prompt_file": "p.txt", "runs": 1, "must_match": "NOLOCK"}
        self.run_models(self.case_file(case, command_case("c", say("x"), note="one")), "--save", old)
        self.write("p.txt", PLANTED + " changed")
        path = self.case_file(case, command_case("c", say("x"), note="two"))
        code, out, _ = self.run_models(path, "--compare", old)
        self.assertIn("EDITED   m", out)
        self.assertNotIn("EDITED   c", out)

    def test_compare_skips_a_model_case_that_did_not_run_this_time(self):
        old = self.dir / "old.json"
        self.fake_rules(RULE_PLANTED("NOLOCK"))
        path = self.case_file(model_case("m", PLANTED, runs=1), command_case("c", say("x")))
        self.run_models(path, "--save", old)
        code, out, _ = self.run_evals(path, "--compare", old)
        self.assertNotIn("CHANGED  m", out)
        self.assertIn("0 of 1 compared cases changed", out)

    def test_a_compare_file_that_is_not_results_stops_the_run(self):
        bad = self.write("bad.json", '{"hello": 1}')
        code, out, err = self.run_evals(self.two_commands(), "--compare", bad)
        self.assertEqual(code, 2)

    def test_note_and_by_design_are_shown(self):
        path = self.case_file(command_case("k", say("x"), by_design="the limit is chosen", note="why this case"))
        code, out, _ = self.run_evals(path)
        self.assertIn("[by design: the limit is chosen]", out)
        # The note is for a failing case. It tells the reader what the case was for.
        path = self.case_file(command_case("k", say("x", 1), note="why this case"))
        self.assertIn("note: why this case", self.run_evals(path)[1])


class CountOption(Evals):
    def test_count_prints_the_number_of_model_calls_and_calls_nothing(self):
        self.fake_rules(RULE_PLANTED("NOLOCK"))
        path = self.case_file(model_case("a", PLANTED, runs=3), model_case("b", PLANTED, runs=2), command_case("c", say("x")))
        code, out, _ = self.run_evals(path, "--count")
        self.assertEqual(code, 0, out)
        self.assertIn("5 calls to claude -p would be made", out)
        self.assertIn("2 model cases", out)
        self.assertEqual(self.calls(), [])
        self.assertNotIn("PASS", out)  # no case ran either

    def test_count_applies_only_and_needs_no_claude_cli(self):
        path = self.case_file(model_case("a", PLANTED, runs=3), model_case("b", PLANTED, runs=2))
        code, out, _ = self.run_evals(path, "--count", "--only", "b", "--claude-bin", self.dir / "no-such-claude")
        self.assertEqual(code, 0, out)
        self.assertIn("2 calls to claude -p would be made with --models (1 model cases)", out)

    def test_count_with_no_model_cases_is_zero(self):
        code, out, _ = self.run_evals(self.case_file(command_case("c", say("x"))), "--count")
        self.assertEqual(code, 0, out)
        self.assertIn("0 calls", out)

    def test_count_still_refuses_a_bad_case_file_and_an_unknown_id(self):
        self.assertEqual(self.run_evals(self.case_file(command_case("a", "x", must_matches="x")), "--count")[0], 2)
        self.assertEqual(self.run_evals(self.case_file(model_case("a", PLANTED)), "--count", "--only", "nope")[0], 2)


class CaseFileChecks(Evals):
    def refused(self, *cases, text=None, needle=""):
        path = self.write("bad.json", text) if text is not None else self.case_file(*cases)
        code, out, err = self.run_evals(path)
        self.assertEqual(code, 2, out + err)
        self.assertIn(needle, err)

    def test_invalid_json(self):
        self.refused(text="{not json", needle="not valid JSON")

    def test_a_case_without_an_id(self):
        self.refused({"kind": "command", "command": "x"}, needle="needs an id")

    def test_duplicate_ids(self):
        self.refused(command_case("a", "x"), command_case("a", "y"), needle="two cases have the id")

    def test_unknown_kind(self):
        self.refused({"id": "a", "kind": "vibes"}, needle="kind must be one of")

    def test_a_mistyped_field_is_refused_because_it_would_grade_nothing(self):
        self.refused(command_case("a", "x", must_matches="x"), needle="unknown field")

    def test_a_bad_regular_expression(self):
        self.refused(command_case("a", "x", must_match="("), needle="bad regular expression")

    def test_a_deny_case_without_reason_contains_is_refused_and_names_the_case(self):
        raw = {"id": "deny-no-word", "kind": "hook", "command": "x", "payload": "ls", "expect": "deny"}
        self.refused(raw, needle="deny-no-word")
        self.refused(raw, needle="reason_contains")
        self.refused(dict(raw, reason_contains="  "), needle="reason_contains")

    def test_an_allow_case_needs_no_reason_contains(self):
        code, out, err = self.run_evals(self.case_file(hook_case("a", self.hook_script(SILENT_HOOK), "allow")))
        self.assertEqual(code, 0, out + err)

    def test_a_must_match_that_matches_the_empty_string_is_refused(self):
        for pattern in ("pass|", "(pass)?", "", "(?i)\\bclean\\b|", ["ok", "x*"]):
            with self.subTest(pattern=pattern):
                self.refused(command_case("empty-ok", "x", must_match=pattern), needle="matches the empty string")
                self.refused(model_case("empty-ok", "x", must_match=pattern), needle="matches the empty string")

    def test_a_must_match_that_needs_text_is_accepted(self):
        for pattern in ("pass", "1\\.5", "(?m)^pass 1\\.5 a$", "b|a"):
            with self.subTest(pattern=pattern):
                code, out, err = self.run_evals(self.case_file(command_case("k", say("pass 1.5 a"), must_match=pattern)))
                self.assertEqual(code, 0, out + err)

    def test_a_hook_expect_other_than_allow_or_deny(self):
        self.refused(hook_case("a", "x", "maybe"), needle='"allow" or "deny"')

    def test_a_model_case_with_nothing_to_grade(self):
        self.refused({"id": "a", "kind": "model", "prompt": "hi"}, needle="nothing grades it")

    def test_min_hits_above_runs(self):
        self.refused(model_case("a", "x", runs=2, min_hits=3), needle="min_hits is more than runs")

    def test_a_missing_case_file(self):
        code, out, err = self.run_evals(self.dir / "missing.json")
        self.assertEqual(code, 2)


# --------------------------------------------------------------------- the shipped example and manifests


class ShippedFiles(Evals):
    def test_the_sample_file_passes_with_a_fake_model(self):
        self.fake_rules(
            dict(when="WITH (NOLOCK)", answers=["The NOLOCK hint allows dirty reads."], cost=0.01),
            dict(when="dbo.Orders AS o\nWHERE", answers=["CLEAN"], cost=0.01),
        )
        code, out, _ = self.run_models(SAMPLE)
        self.assertEqual(code, 0, out)
        self.assertIn("6 of 6 passed", out)

    def test_the_sample_file_runs_its_non_model_cases_anywhere(self):
        code, out, _ = self.run_evals(SAMPLE)
        self.assertEqual(code, 0, out)
        self.assertIn("4 of 4 passed, 2 not run", out)

    def test_the_sample_hook_cases_fail_if_the_hook_is_weakened(self):
        # Copy the sample, and swap in a hook that allows everything. The deny cases must fail
        # and the allow case must still pass, which is what "both ways" buys.
        for name in ("sample-cases.json",):
            self.write(name, SAMPLE.read_text(encoding="utf-8"))
        self.write("block_drop_hook.py", SILENT_HOOK)
        code, out, _ = self.run_evals(self.dir / "sample-cases.json")
        self.assertEqual(code, 1)
        self.assertIn("FAIL    hook     hook-deny-drop-table", out)
        self.assertIn("FAIL    hook     hook-comment-says-drop", out)
        self.assertIn("PASS    hook     hook-allow-select", out)

    def test_the_manifests_agree(self):
        plugin = json.loads((PLUGIN / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        market = json.loads((REPO / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
        entry = next(p for p in market["plugins"] if p["name"] == "agent-evals")
        self.assertEqual(plugin["name"], "agent-evals")
        self.assertEqual(plugin["version"], entry["version"])
        self.assertEqual(entry["source"], "./plugins/agent-evals")
        self.assertEqual(plugin["author"], entry["author"])
        self.assertTrue((REPO / entry["source"] / "skills/agent-evals/SKILL.md").exists())

    def test_the_skill_has_frontmatter_and_names_the_script(self):
        text = (PLUGIN / "skills/agent-evals/SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\nname: agent-evals\n"))
        self.assertIn("description:", text.split("---")[1])
        self.assertIn("run_evals.py", text)


if __name__ == "__main__":
    unittest.main()

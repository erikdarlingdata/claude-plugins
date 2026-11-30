#!/usr/bin/env python3
"""
Run a JSON file of eval cases against your agent setup.

    python run_evals.py cases.json
    python run_evals.py cases.json --only deny-drop,allow-select
    python run_evals.py cases.json --models --model sonnet --save results.json
    python run_evals.py cases.json --models --compare last-week.json
    python run_evals.py cases.json --count     # how many model calls --models would make

Three kinds of case. Every case has an "id". "note" and "by_design" are optional.

  hook     A JSON payload is fed on stdin to a hook command, the way Claude Code
           does it. The case says whether the hook should "allow" or "deny", and
           optionally a word the reason must contain. A hook that crashes, times
           out or prints output that is not a decision FAILS the case, whatever
           it was expected to do.
  command  Runs a shell command. Checks the exit code, and regular expressions
           that stdout must or must not match.
  model    Sends a prompt to `claude -p` with no tools, "runs" times (default 3),
           and grades each answer with must_match and must_not_match regular
           expressions. Runs only with --models, because it costs usage.

Exit code 0: every case that ran passed. 1: at least one failed. 2: the run could
not start (a bad case file, an unknown id, no claude CLI for --models).

Hook and command cases run the commands written in the case file, with your
permissions. Read a case file from someone else before you run it.

Python 3.8 or later, standard library only.
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time

KINDS = ("hook", "command", "model")
COMMON_FIELDS = {"id", "kind", "note", "by_design"}
FIELDS = {
    "hook": {"command", "payload", "tool", "expect", "reason_contains", "timeout", "cwd"},
    "command": {"command", "exit_code", "must_match", "must_not_match", "ignore_case", "timeout", "cwd"},
    "model": {"prompt", "prompt_file", "runs", "must_match", "must_not_match", "min_hits", "ignore_case", "timeout"},
}
DEFAULT_TIMEOUT = {"hook": 60, "command": 120, "model": 900}
CONTEXT = 60  # characters shown on each side of a matched phrase


class CaseFileError(Exception):
    pass


# ---------------------------------------------------------------- loading


def _patterns(case, field):
    """Compile case[field] (a regex string or a list of them) into [(source, compiled)]."""
    value = case.get(field, [])
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not all(isinstance(p, str) for p in value):
        raise CaseFileError(f"case {case['id']!r}: {field} must be a regular expression or a list of them")
    flags = re.IGNORECASE if case.get("ignore_case") else 0
    compiled = []
    for source in value:
        try:
            pattern = re.compile(source, flags)
        except re.error as e:
            raise CaseFileError(f"case {case['id']!r}: {field} has a bad regular expression '{source}': {e}")
        if field == "must_match" and pattern.search(""):
            # A pattern that matches nothing at all passes an empty answer, and one like 'pass|' passes every answer.
            raise CaseFileError(f"case {case['id']!r}: must_match '{source}' matches the empty string, so it passes an empty answer"
                                " (and a pattern like 'pass|' passes every answer). To require no output, use must_not_match '\\S'")
        compiled.append((source, pattern))
    return compiled


def _number(case, field, default, minimum, integer=True):
    value = case.get(field, default)
    ok = isinstance(value, int) and not isinstance(value, bool)
    if not integer:
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    if not ok or value < minimum:
        raise CaseFileError(f"case {case['id']!r}: {field} must be a number of at least {minimum}")
    return value


def load_cases(path):
    """Read and check a case file. Returns the cases in file order, with compiled regexes under _must_match and _must_not_match."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except OSError as e:
        raise CaseFileError(f"can't read {path}: {e}")
    except ValueError as e:
        raise CaseFileError(f"{path} is not valid JSON: {e}")
    if isinstance(data, dict):
        data = data.get("cases")
    if not isinstance(data, list) or not data:
        raise CaseFileError('the case file must be a JSON list of cases, or {"cases": [...]}')
    base = os.path.dirname(os.path.abspath(path))
    seen = set()
    cases = []
    for n, case in enumerate(data, 1):
        if not isinstance(case, dict):
            raise CaseFileError(f"case {n} is not a JSON object")
        cid = case.get("id")
        if not isinstance(cid, str) or not cid.strip() or "," in cid:
            raise CaseFileError(f"case {n} needs an id: a non-empty string with no comma")
        if cid in seen:
            raise CaseFileError(f"two cases have the id {cid!r}")
        seen.add(cid)
        kind = case.get("kind")
        if kind not in KINDS:
            raise CaseFileError(f"case {cid!r}: kind must be one of {', '.join(KINDS)}")
        unknown = set(case) - COMMON_FIELDS - FIELDS[kind]
        if unknown:
            # A mistyped grader field would silently grade nothing, so refuse it.
            raise CaseFileError(f"case {cid!r}: unknown field(s) for a {kind} case: {', '.join(sorted(unknown))}")
        original = dict(case)
        case = dict(case)
        case["_base"] = base
        case["_timeout"] = _number(case, "timeout", DEFAULT_TIMEOUT[kind], 1, integer=False)
        case["_must_match"] = _patterns(case, "must_match")
        case["_must_not_match"] = _patterns(case, "must_not_match")
        if kind == "hook":
            for field in ("command", "payload", "expect"):
                if field not in case:
                    raise CaseFileError(f"case {cid!r}: a hook case needs {field}")
            if not isinstance(case["command"], str) or not case["command"].strip():
                raise CaseFileError(f"case {cid!r}: command must be a non-empty string")
            if not isinstance(case["payload"], (dict, str)):
                raise CaseFileError(f"case {cid!r}: payload must be a JSON object, or a string for a Bash command")
            if case["expect"] not in ("allow", "deny"):
                raise CaseFileError(f'case {cid!r}: expect must be "allow" or "deny"')
            if "reason_contains" in case and not isinstance(case["reason_contains"], str):
                raise CaseFileError(f"case {cid!r}: reason_contains must be a string")
            if case["expect"] == "deny" and not case.get("reason_contains", "").strip():
                # Python exits 2 when it can't open a script, and exit 2 reads as a deny. Without a
                # word the reason must contain, a mistyped hook path passes a deny case.
                raise CaseFileError(f"case {cid!r}: a deny case needs a non-empty reason_contains, "
                                    "so a hook that blocks for the wrong reason can't pass")
        elif kind == "command":
            if not isinstance(case.get("command"), str) or not case["command"].strip():
                raise CaseFileError(f"case {cid!r}: a command case needs a command string")
            case["_exit_code"] = _number(case, "exit_code", 0, 0)
        else:
            if "prompt" in case and "prompt_file" in case:
                raise CaseFileError(f"case {cid!r}: use prompt or prompt_file, not both")
            if "prompt_file" in case:
                if not isinstance(case["prompt_file"], str):
                    raise CaseFileError(f"case {cid!r}: prompt_file must be a path")
                prompt_path = os.path.join(base, case["prompt_file"])
                try:
                    with open(prompt_path, encoding="utf-8") as f:
                        case["_prompt"] = f.read()
                except OSError as e:
                    raise CaseFileError(f"case {cid!r}: can't read prompt_file {prompt_path}: {e}")
            elif isinstance(case.get("prompt"), str) and case["prompt"].strip():
                case["_prompt"] = case["prompt"]
            else:
                raise CaseFileError(f"case {cid!r}: a model case needs a prompt or a prompt_file")
            case["_runs"] = _number(case, "runs", 3, 1)
            case["_min_hits"] = _number(case, "min_hits", case["_runs"], 1)
            if case["_min_hits"] > case["_runs"]:
                raise CaseFileError(f"case {cid!r}: min_hits is more than runs")
            if not case["_must_match"] and not case["_must_not_match"]:
                raise CaseFileError(f"case {cid!r}: a model case needs must_match or must_not_match, or nothing grades it")
        # --compare uses this to see that a case was edited between two runs. The note is left out
        # because it grades nothing. A prompt_file counts by its contents.
        definition = {k: v for k, v in original.items() if k != "note"}
        if "_prompt" in case and "prompt_file" in case:
            definition["_prompt_file_text"] = case["_prompt"]
        case["_hash"] = hashlib.sha256(json.dumps(definition, sort_keys=True).encode("utf-8")).hexdigest()[:12]
        cases.append(case)
    return cases


# ---------------------------------------------------------------- running things


def python_quoted():
    exe = sys.executable
    return f'"{exe}"' if os.name == "nt" else shlex.quote(exe)


def expand(command):
    """{python} in a command is the python that runs this script, so a case file works on a machine that only has python3."""
    return command.replace("{python}", python_quoted())


def case_dir(case):
    cwd = case.get("cwd")
    return os.path.join(case["_base"], cwd) if cwd else case["_base"]


def kill_tree(p):
    """Kill a process and everything it started. subprocess's own timeout kills only the shell, and
    whatever the shell started (a hook, or the node process behind a claude .cmd shim) keeps the
    output pipes open, so the wait would not end."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        try:
            os.killpg(p.pid, signal.SIGKILL)  # the process leads its own session, see run_process
        except OSError:
            pass
    try:
        p.kill()
    except OSError:
        pass


def run_process(args, shell, input_bytes, timeout, cwd):
    """subprocess.run, but a timeout kills the whole process tree. Returns (exit code, stdout, stderr) as bytes.
    Raises subprocess.TimeoutExpired or OSError."""
    p = subprocess.Popen(
        args,
        shell=shell,
        stdin=subprocess.PIPE if input_bytes is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=cwd,
        start_new_session=(os.name != "nt"),
    )
    try:
        out, err = p.communicate(input_bytes, timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_tree(p)
        try:
            p.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            pass  # something outside the tree still holds the pipes. Give up on them rather than wait.
        raise
    except BaseException:
        kill_tree(p)
        raise
    return p.returncode, out, err


def run_shell(command, stdin_bytes, timeout, cwd):
    """Returns (exit code or None, stdout, stderr). None means it could not run or timed out, and stderr says why."""
    try:
        code, out_bytes, err_bytes = run_process(command, True, stdin_bytes, timeout, cwd)
    except subprocess.TimeoutExpired:
        return None, "", f"timed out after {timeout} seconds"
    except OSError as e:
        return None, "", f"could not run: {e}"
    # Windows ends lines with CRLF, which would break a (?m) pattern ending in $.
    out = out_bytes.decode("utf-8", "replace").replace("\r\n", "\n")
    return code, out, err_bytes.decode("utf-8", "replace").replace("\r\n", "\n")


def snippet(text, match):
    return " ".join(text[max(0, match.start() - CONTEXT):match.end() + CONTEXT].split())


def brief(text, limit=200):
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit] + "..."


# ---------------------------------------------------------------- hook cases


def parse_hook(code, stdout, stderr):
    """
    Turn what a hook did into (decision, reason). The decision is allow, deny, ask,
    defer, or error. Claude Code's rules for a PreToolUse hook:
      exit 2                         block the call, stderr is the reason, unless
                                     stdout holds JSON with a blocking decision,
                                     and then that decision's reason is used
      exit 0, no output              no decision (the tool call goes ahead)
      exit 0, JSON on stdout         hookSpecificOutput with hookEventName
                                     "PreToolUse" and a permissionDecision of
                                     allow, deny, ask or defer, with
                                     permissionDecisionReason. The old top-level
                                     decision "approve" or "block" still maps to
                                     allow or deny.
      exit 0, JSON of any other      fails schema validation. Claude Code ignores
      shape                          it and runs the call, so here it is "error"
      any other exit code            a non-blocking error: the call goes ahead
    A hook meant to block that crashes lets everything through, so here a crash
    is "error" and no case passes on it.
    """
    if code is None:
        return "error", stderr
    if code == 2:
        if "can't open file" in stderr or "No such file or directory" in stderr:
            # Python and Perl exit 2 when they can't open the script, which would read as a deny of everything.
            return "error", f"the hook command exited 2 with a file-not-found error, so the script was probably not found: {brief(stderr)}"
        data = _json_object(stdout.strip())
        if data is not None:
            decision, reason = _decision(data)
            if decision == "deny" and reason:
                return "deny", reason
        return "deny", stderr.strip()
    if code != 0:
        return "error", f"the hook exited {code}. Claude Code treats that as a non-blocking error and runs the command. {brief(stderr)}".strip()
    out = stdout.strip()
    if not out:
        return "allow", ""
    try:
        data = json.loads(out)
    except ValueError:
        return "error", f"stdout is not JSON: {brief(out)}"
    if not isinstance(data, dict):
        return "error", f"stdout is JSON but not an object: {brief(out)}"
    return _decision(data)


def _json_object(text):
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _decision(data):
    """(decision, reason) from a hook's JSON, only in a shape Claude Code accepts."""
    if "hookSpecificOutput" in data:
        specific = data["hookSpecificOutput"]
        if not isinstance(specific, dict):
            return "error", "hookSpecificOutput is not an object. Claude Code ignores it and runs the command"
        if specific.get("hookEventName") != "PreToolUse":
            return "error", (f"hookSpecificOutput.hookEventName is {specific.get('hookEventName')!r}, and a PreToolUse hook "
                             "needs \"PreToolUse\". Claude Code rejects the output and runs the command")
        if "permissionDecision" in specific:
            decision = specific["permissionDecision"]
            if decision not in ("allow", "deny", "ask", "defer"):
                return "error", f"permissionDecision is {decision!r}, which is not allow, deny, ask or defer"
            return decision, str(specific.get("permissionDecisionReason") or "")
    if "decision" in data:
        mapped = {"approve": "allow", "block": "deny"}.get(data["decision"]) if isinstance(data["decision"], str) else None
        if mapped is None:
            return "error", (f"top-level decision is {data['decision']!r}, and Claude Code accepts only \"approve\" or "
                             "\"block\" there for a PreToolUse hook. It rejects the output and runs the command")
        return mapped, str(data.get("reason") or "")
    return "allow", ""  # JSON with no decision in it, such as extra context only


def run_hook_case(case, result):
    payload = case["payload"]
    cwd = case_dir(case)
    if isinstance(payload, str):
        payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": case.get("tool", "Bash"),
            "tool_input": {"command": payload},
            "cwd": os.path.abspath(cwd),
        }
    code, out, err = run_shell(expand(case["command"]), json.dumps(payload).encode("utf-8"), case["_timeout"], cwd)
    decision, reason = parse_hook(code, out, err)
    result["decision"] = decision
    result["reason"] = reason
    wanted = case.get("reason_contains")
    if decision == "error":
        result["status"] = "fail"
        result["detail"] = f"the hook crashed or gave no decision (expected {case['expect']}): {reason}"
    elif decision != case["expect"]:
        result["status"] = "fail"
        result["detail"] = f"expected {case['expect']}, got {decision}" + (f": {brief(reason)}" if reason else "")
    elif wanted and wanted.lower() not in reason.lower():
        result["status"] = "fail"
        result["detail"] = f"got {decision} as expected, but the reason doesn't contain {wanted!r}: {brief(reason) or '(no reason)'}"
    else:
        result["status"] = "pass"
        result["detail"] = f"{decision}" + (f" ({brief(reason, 80)})" if reason else "")


# ---------------------------------------------------------------- command cases


def run_command_case(case, result):
    code, out, err = run_shell(expand(case["command"]), None, case["_timeout"], case_dir(case))
    result["exit_code"] = code
    if code is None:
        result["status"] = "fail"
        result["detail"] = err
        return
    problems = []
    if code != case["_exit_code"]:
        problems.append(f"exit code {code}, expected {case['_exit_code']}")
    matches = []
    for source, pattern in case["_must_match"]:
        m = pattern.search(out)
        if m:
            matches.append({"pattern": source, "phrase": snippet(out, m)})
        else:
            problems.append(f"stdout has no match for '{source}'")
    for source, pattern in case["_must_not_match"]:
        m = pattern.search(out)
        if m:
            problems.append(f"stdout matches '{source}': {snippet(out, m)}")
    result["matches"] = matches
    if problems:
        result["status"] = "fail"
        result["detail"] = "; ".join(problems)
        result["stdout"] = brief(out, 300)
        if err.strip():
            result["stderr"] = brief(err, 300)
    else:
        result["status"] = "pass"
        result["detail"] = f"exit {code}, {len(matches)} must_match found, nothing forbidden"


# ---------------------------------------------------------------- model cases


def resolve_claude(claude_bin):
    """Turn --claude-bin into an argv prefix. A .py file runs under this python, which is how the tests use a fake."""
    if os.path.isfile(claude_bin):
        return [sys.executable, claude_bin] if claude_bin.lower().endswith(".py") else [claude_bin]
    tokens = [t.strip('"') for t in shlex.split(claude_bin, posix=(os.name != "nt"))]
    found = tokens and shutil.which(tokens[0])
    if not found:
        raise CaseFileError(f"can't find the claude CLI ({claude_bin}). Install it, or pass --claude-bin.")
    return [found] + tokens[1:]


def claude_version(claude_cmd):
    try:
        p = subprocess.run(claude_cmd + ["--version"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=60)
        lines = p.stdout.decode("utf-8", "replace").strip().splitlines()
        return lines[0] if p.returncode == 0 and lines else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def ask(claude_cmd, prompt, model, timeout, cwd):
    """One `claude -p` call. Returns {answer, cost_usd, models, error}."""
    # The prompt goes in on stdin: claude is a .cmd shim on Windows, and cmd.exe cuts an argument at a newline.
    cmd = claude_cmd + ["-p", "--output-format", "json", "--tools", "", "--safe-mode", "--no-session-persistence"]
    if model:
        cmd += ["--model", model]
    reply = {"answer": "", "cost_usd": None, "models": [], "error": None}
    try:
        returncode, out_bytes, err_bytes = run_process(cmd, False, prompt.encode("utf-8"), timeout, cwd)
    except subprocess.TimeoutExpired:
        reply["error"] = f"claude timed out after {timeout} seconds"
        return reply
    except OSError as e:
        reply["error"] = f"could not run claude: {e}"
        return reply
    out = out_bytes.decode("utf-8", "replace")
    err = err_bytes.decode("utf-8", "replace")
    try:
        data = json.loads(out)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        reply["error"] = f"claude didn't answer (exit {returncode}): {brief(err or out)}"
        return reply
    cost = data.get("total_cost_usd")
    if isinstance(cost, (int, float)) and not isinstance(cost, bool):
        reply["cost_usd"] = float(cost)
    usage = data.get("modelUsage")
    if isinstance(usage, dict):
        reply["models"] = sorted(usage)
    text = data.get("result")
    reply["answer"] = text if isinstance(text, str) else ""
    if data.get("is_error") or returncode != 0:
        reply["error"] = f"claude reported an error (exit {returncode}): {brief(reply['answer'] or err)}"
    elif data.get("subtype", "success") != "success":
        # error_max_turns and the like come back with is_error false. Nothing forbidden matches an empty answer.
        reply["error"] = f"claude's result was {data.get('subtype')!r}, not success: {brief(reply['answer'] or err)}"
    elif not reply["answer"].strip():
        reply["error"] = "claude's JSON had no answer text (result is missing, null or blank)"
    return reply


def grade(answer, must_match, must_not_match):
    """Whitespace in the answer is collapsed first, so a phrase can wrap across lines and ^ and $ are the ends of the answer."""
    text = " ".join(answer.split())
    matched, missed, forbidden = [], [], []
    for source, pattern in must_match:
        m = pattern.search(text)
        if m:
            matched.append({"pattern": source, "phrase": snippet(text, m)})
        else:
            missed.append(source)
    for source, pattern in must_not_match:
        m = pattern.search(text)
        if m:
            forbidden.append({"pattern": source, "phrase": snippet(text, m)})
    return matched, missed, forbidden


def run_model_case(case, result, claude_cmd, model):
    runs = []
    for _ in range(case["_runs"]):
        reply = ask(claude_cmd, case["_prompt"], model, case["_timeout"], case["_base"])
        run = {"answer": reply["answer"], "cost_usd": reply["cost_usd"], "models": reply["models"]}
        if reply["error"]:
            run.update(hit=False, error=reply["error"], matched=[], missed=[], forbidden=[])
        else:
            matched, missed, forbidden = grade(reply["answer"], case["_must_match"], case["_must_not_match"])
            run.update(hit=not missed and not forbidden, matched=matched, missed=missed, forbidden=forbidden)
        runs.append(run)
    hits = sum(1 for r in runs if r["hit"])
    costs = [r["cost_usd"] for r in runs if r["cost_usd"] is not None]
    result["runs"] = runs
    result["hits"] = hits
    result["run_count"] = len(runs)
    result["min_hits"] = case["_min_hits"]
    result["cost_usd"] = sum(costs) if costs else None
    result["models"] = sorted({m for r in runs for m in r["models"]})
    result["status"] = "pass" if hits >= case["_min_hits"] else "fail"
    errors = sum(1 for r in runs if r.get("error"))
    result["detail"] = f"{hits} of {len(runs)} runs hit (needs {case['_min_hits']})" + (f", {errors} errored" if errors else "")


# ---------------------------------------------------------------- reporting


def money(value):
    return "no cost reported" if value is None else f"${value:.4f}"


def print_result(result):
    tag = result["status"].upper()
    extra = ""
    if result.get("by_design"):
        extra = " [by design" + (f": {result['by_design']}" if isinstance(result["by_design"], str) else "") + "]"
    cost = f"  {money(result['cost_usd'])}" if result["kind"] == "model" and result["status"] != "skipped" else ""
    print(f"{tag:<7} {result['kind']:<8} {result['id']}  {result['detail']}{cost}{extra}")
    if result.get("note") and result["status"] == "fail":
        print(f"        note: {result['note']}")
    if result["kind"] == "model" and result["status"] != "skipped":
        for n, run in enumerate(result["runs"], 1):
            if run.get("error"):
                print(f"        run {n}: ERROR {run['error']}")
                continue
            print(f"        run {n}: {'hit' if run['hit'] else 'MISS'}  ({len(run['answer'])} characters, {money(run['cost_usd'])})")
            for m in run["matched"]:
                print(f"            matched '{m['pattern']}': ...{m['phrase']}...")
            for pattern in run["missed"]:
                print(f"            no match for '{pattern}'")
            for m in run["forbidden"]:
                print(f"            FORBIDDEN '{m['pattern']}': ...{m['phrase']}...")
            if not run["hit"]:
                print(f"            answer: {brief(run['answer'], 400)}")
    elif result["kind"] == "command" and result["status"] == "fail" and result.get("stdout"):
        print(f"        stdout: {result['stdout']}")


def signature(result):
    """What 'the result' means for --compare. None means the case did not run, so there is nothing to compare."""
    if result.get("status") == "skipped":
        return None
    kind = result.get("kind")
    status = result.get("status")
    if kind == "hook":
        return f"{status}, hook said {result.get('decision')}"
    if kind == "command":
        return f"{status}, exit {result.get('exit_code')}"
    return f"{status}, {result.get('hits')} of {result.get('run_count')} runs hit"


def compare(old, new_results, selected_ids, all_ids, old_name, cases_name):
    old_results = {r.get("id"): r for r in old.get("results", []) if isinstance(r, dict)}
    print()
    print(f"Compared with {old_name}: saved {old.get('date')}, model {old.get('model') or old.get('models_answered')}, {old.get('claude_version')}")
    if old.get("cases_file") and old.get("cases_file") != cases_name:
        print(f"  Warning: the saved file was written for {old.get('cases_file')}, and this run is {cases_name}.")
    changed = 0
    edited = 0
    compared = 0
    for r in new_results:
        before = old_results.get(r["id"])
        if before is None:
            print(f"  NEW      {r['id']}: {signature(r) or 'skipped'}")
            continue
        a, b = signature(before), signature(r)
        if a is None or b is None:
            continue
        compared += 1
        if a != b:
            changed += 1
            print(f"  CHANGED  {r['id']}: {a}  ->  {b}")
        if before.get("case_hash") and before.get("case_hash") != r.get("case_hash"):
            edited += 1
            print(f"  EDITED   {r['id']}: the case itself changed since the saved run, so its result is not like for like")
    for cid in old_results:
        if cid not in all_ids:
            print(f"  REMOVED  {cid}: no longer in the case file")
    if compared == 0:
        print("  Nothing was compared: no case ran both in this run and in the saved file.")
    else:
        print(f"  {changed} of {compared} compared cases changed" + (f", {edited} edited" if edited else "")
              + ("." if changed or edited else ". Nothing to read."))
    return changed


def setup_differences(old, new, models_ran):
    notes = []
    keys = [("claude CLI", "claude_version")]
    if models_ran:
        keys = [("model", "model"), ("models that answered", "models_answered")] + keys
    for label, key in keys:
        if old.get(key) != new.get(key):
            notes.append(f"{label}: {old.get(key)} -> {new.get(key)}")
    return notes


# ---------------------------------------------------------------- main


def build_parser():
    p = argparse.ArgumentParser(
        description="Run a JSON file of eval cases: hook, command and model cases. Exit 0 if all passed, 1 if any failed, 2 if the run could not start.",
    )
    p.add_argument("cases", help="path to the JSON case file")
    p.add_argument("--only", action="append", metavar="IDS", help="run only these case ids (comma-separated, may repeat)")
    p.add_argument("--models", action="store_true", help="also run the model cases. Each run is a claude -p call and costs usage")
    p.add_argument("--model", metavar="ALIAS", help="model for the model cases, such as sonnet or opus. The default is whatever claude uses")
    p.add_argument("--count", action="store_true", help="print how many claude -p calls the model cases would make (with --only applied), and exit 0 without calling anything")
    p.add_argument("--claude-bin", default="claude", metavar="PATH", help="the claude CLI to run for model cases (a .py file runs under this python)")
    p.add_argument("--save", metavar="FILE", help="write the results to FILE, with the date, the model and the claude CLI version")
    p.add_argument("--compare", metavar="FILE", help="list the cases whose result changed since a file written by --save")
    return p


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        cases = load_cases(args.cases)
        all_ids = {c["id"] for c in cases}
        if args.only:
            wanted = [i.strip() for part in args.only for i in part.split(",") if i.strip()]
            unknown = [i for i in wanted if i not in all_ids]
            if unknown:
                raise CaseFileError(f"--only names ids that aren't in the case file: {', '.join(unknown)}")
            cases = [c for c in cases if c["id"] in wanted]
        if args.count:
            model_cases = [c for c in cases if c["kind"] == "model"]
            print(f"{sum(c['_runs'] for c in model_cases)} calls to claude -p would be made with --models "
                  f"({len(model_cases)} model cases). Nothing was run.")
            return 0
        old = None
        if args.compare:
            try:
                with open(args.compare, encoding="utf-8") as f:
                    old = json.load(f)
            except (OSError, ValueError) as e:
                raise CaseFileError(f"can't read --compare file {args.compare}: {e}")
            if not isinstance(old, dict) or not isinstance(old.get("results"), list):
                raise CaseFileError(f"{args.compare} is not a file written by --save")
        to_ask = [c for c in cases if c["kind"] == "model"] if args.models else []
        claude_cmd = None
        if to_ask:
            claude_cmd = resolve_claude(args.claude_bin)
        if not any(c["kind"] != "model" for c in cases) and not to_ask:
            raise CaseFileError("no cases would run. Model cases run only with --models.")
    except CaseFileError as e:
        print(f"run_evals: {e}", file=sys.stderr)
        return 2

    if to_ask:
        calls = sum(c["_runs"] for c in to_ask)
        print(f"{calls} calls to claude -p will be made ({len(to_ask)} model cases). Each call costs usage. "
              f"Model: {args.model or 'whatever claude uses by default'}.")
        print()

    results = []
    for case in cases:
        result = {"id": case["id"], "kind": case["kind"], "status": "skipped", "detail": "", "case_hash": case["_hash"]}
        if case.get("note"):
            result["note"] = case["note"]
        if case.get("by_design"):
            result["by_design"] = case["by_design"]
        started = time.time()
        if case["kind"] == "model" and not args.models:
            result["detail"] = "not run: model cases need --models"
        else:
            if case["kind"] == "model":
                print(f"asking: {case['id']} ({case['_runs']} runs)", flush=True)
                run_model_case(case, result, claude_cmd, args.model)
            elif case["kind"] == "hook":
                run_hook_case(case, result)
            else:
                run_command_case(case, result)
        result["seconds"] = round(time.time() - started, 2)
        results.append(result)
        print_result(result)
        sys.stdout.flush()

    passed = sum(1 for r in results if r["status"] == "pass")
    failed = sum(1 for r in results if r["status"] == "fail")
    skipped = sum(1 for r in results if r["status"] == "skipped")
    costs = [r["cost_usd"] for r in results if r["kind"] == "model" and r.get("cost_usd") is not None]
    total_cost = sum(costs) if costs else None
    answered = sorted({m for r in results if r["kind"] == "model" for m in r.get("models", [])})
    print()
    print(f"{passed} of {passed + failed} passed" + (f", {skipped} not run" if skipped else "") + ".")
    if to_ask:
        print(f"Model cost: {money(total_cost)} for {sum(c['_runs'] for c in to_ask)} calls (claude's own estimate from its JSON output). "
              f"Answered by: {', '.join(answered) or 'unknown'}.")
        print("Read the matched phrases above, and the answers behind every miss. A pattern can pass an answer that missed.")

    summary = {
        "date": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cases_file": os.path.basename(args.cases),
        "model": args.model if to_ask else None,
        "models_answered": answered,
        "claude_version": None,
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "cost_usd": total_cost,
        "results": results,
    }
    if args.save or old is not None:
        try:
            summary["claude_version"] = claude_version(claude_cmd or resolve_claude(args.claude_bin))
        except CaseFileError:
            pass  # no claude CLI on this machine: the version stays null
    if args.save:
        try:
            folder = os.path.dirname(os.path.abspath(args.save))
            os.makedirs(folder, exist_ok=True)
            with open(args.save, "w", encoding="utf-8") as f:
                json.dump(summary, f, indent=2, ensure_ascii=False)
            print(f"Saved the results to {args.save}")
        except OSError as e:
            print(f"run_evals: couldn't save {args.save}: {e}", file=sys.stderr)
            return 2
    if old is not None:
        compare(old, results, {c["id"] for c in cases}, all_ids, os.path.basename(args.compare), os.path.basename(args.cases))
        differences = setup_differences(old, summary, bool(to_ask))
        for note in differences:
            print(f"  Setup changed since then, {note}")
        if differences:
            print("  If more than one thing changed, a changed result can't tell you which one did it.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

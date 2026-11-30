#!/usr/bin/env python3
"""
A stand-in for the claude CLI, for tests/test_agent_evals.py. It never calls a model.

It reads the prompt on stdin and prints canned JSON in the shape of
`claude -p --output-format json`. FAKE_CLAUDE_SCRIPT names a JSON file:

    {"rules": [{"when": "text in the prompt", "answers": ["first", "second"], "cost": 0.01}]}

The first rule whose "when" text is in the prompt answers. Its answers are used in
order, one per call, and the last repeats. A rule can also set "error": true (is_error
and exit 1), "garbage": true (output that is not JSON), "no_cost": true, "omit_result": true
(no result key), "subtype": "error_max_turns" (with is_error false) or "sleep": seconds
(wait before answering). An answer of "" or null gives a blank or null result.

FAKE_CLAUDE_LOG, if set, gets one JSON line per call with the arguments and the prompt.
"""
import json
import os
import sys
import time

args = sys.argv[1:]
if args == ["--version"]:
    print("9.9.9 (Fake Claude)")
    sys.exit(0)

prompt = sys.stdin.buffer.read().decode("utf-8")
log = os.environ.get("FAKE_CLAUDE_LOG")
if log:
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps({"argv": args, "prompt": prompt}) + "\n")

script_path = os.environ["FAKE_CLAUDE_SCRIPT"]
with open(script_path, encoding="utf-8") as f:
    rules = json.load(f)["rules"]
state_path = script_path + ".state"
try:
    with open(state_path, encoding="utf-8") as f:
        state = json.load(f)
except (OSError, ValueError):
    state = {}

rule = next((r for r in rules if r["when"] in prompt), None)
if rule is None:
    print("fake claude has no rule for this prompt", file=sys.stderr)
    sys.exit(3)

used = state.get(rule["when"], 0)
state[rule["when"]] = used + 1
with open(state_path, "w", encoding="utf-8") as f:
    json.dump(state, f)

if rule.get("garbage"):
    print("this is not json")
    sys.exit(0)

if rule.get("sleep"):
    time.sleep(rule["sleep"])

answers = rule["answers"]
answer = answers[min(used, len(answers) - 1)]
alias = args[args.index("--model") + 1] if "--model" in args else "default"
reply = {
    "type": "result",
    "subtype": rule.get("subtype") or ("error_during_execution" if rule.get("error") else "success"),
    "is_error": bool(rule.get("error")),
    "result": answer,
    "session_id": "fake",
    "modelUsage": {"fake-model-" + alias: {"costUSD": rule.get("cost", 0.0)}},
}
if rule.get("omit_result"):
    del reply["result"]
if not rule.get("no_cost"):
    reply["total_cost_usd"] = rule.get("cost", 0.0)
print(json.dumps(reply))
sys.exit(1 if rule.get("error") else 0)

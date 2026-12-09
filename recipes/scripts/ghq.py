"""ghq: a quota-aware wrapper for `gh`, so agents can get GitHub data without using up the shared quota.

Usage:  python recipes/scripts/ghq.py <any gh arguments>
        python recipes/scripts/ghq.py api repos/OWNER/REPO/actions/runs/123/jobs --jq ...
        python recipes/scripts/ghq.py --top

What it does, in order:
1. Refuses (exit 4) when the account's REST quota is under the reserve (GHQ_RESERVE, default 1500), so bulk
   readers stop before merges and PR checks for every session start failing. The reading of the quota comes
   from `gh api rate_limit`, which costs no quota, and is cached for 60 s with a local decrement per call.
2. Adds `--cache 24h` to `gh api` reads of CI objects that never change once they exist (a run's logs,
   a job's logs, an artifact). Those never change, so a repeat read costs nothing. Other `gh api` GET reads
   get `--cache 5m` unless the caller passed --cache. Writes (-X/--method other than GET, -f/-F fields) are
   never cached.
3. Logs one line per call to calls.log in the state folder (GHQ_STATE, default ~/.claude/ghq): UTC time, GHQ_CALLER (or "-"), the quota left, and
   the first arguments. `python ghq.py --top` prints the callers by call count.

A caller that waits for PR, check or run state to change must use plain `gh`: the 5-minute cache can return
the old state.

Tips that cost nothing: read code, history and diffs with git, not `gh pr diff` or `gh api .../contents`.
`gh pr view` and `gh pr list` use GraphQL, which has its own quota.
"""
import collections
import json
import os
import pathlib
import re
import subprocess
import sys
import time

STATE = pathlib.Path(os.environ["GHQ_STATE"]).expanduser() if os.environ.get("GHQ_STATE") \
    else pathlib.Path.home() / ".claude" / "ghq"
RATE = STATE / "rate.json"
LOG = STATE / "calls.log"
RESERVE = int(os.environ.get("GHQ_RESERVE", "1500"))
FINISHED = re.compile(r"actions/(runs/\d+/logs|jobs/\d+/logs|artifacts/\d+)")
WRITE_FLAGS = {"-f", "-F", "--field", "--raw-field", "--input"}


def quota():
    """(remaining, reset_epoch) from a 60 s local cache, else from `gh api rate_limit` (free)."""
    try:
        data = json.loads(RATE.read_text(encoding="utf-8"))
        if time.time() - data["at"] < 60:
            return data["remaining"], data["reset"]
    except (OSError, ValueError, KeyError):
        pass
    out = subprocess.run(["gh", "api", "rate_limit", "--jq", ".resources.core | \"\\(.remaining) \\(.reset)\""],
                         capture_output=True, text=True)
    if out.returncode != 0:
        return None, None
    remaining, reset = (int(x) for x in out.stdout.split())
    save(remaining, reset)
    return remaining, reset


def save(remaining, reset):
    STATE.mkdir(parents=True, exist_ok=True)
    RATE.write_text(json.dumps({"at": time.time(), "remaining": remaining, "reset": reset}), encoding="utf-8")


def with_cache(args):
    """Adds --cache to a `gh api` GET read that has none."""
    if not args or args[0] != "api" or "--cache" in args:
        return args
    # gh api turns a call with fields into a POST unless -X GET is given, so fields alone mean a write.
    method, has_fields = None, False
    for i, a in enumerate(args):
        if a in ("-X", "--method") and i + 1 < len(args):
            method = args[i + 1].upper()
        if a in WRITE_FLAGS:
            has_fields = True
    if (method or ("POST" if has_fields else "GET")) != "GET":
        return args
    path = next((a for a in args[1:] if not a.startswith("-")), "")
    return args + ["--cache", "24h" if FINISHED.search(path) else "5m"]


def top():
    counts = collections.Counter()
    try:
        for line in LOG.read_text(encoding="utf-8").splitlines():
            parts = line.split("\t")
            if len(parts) > 1:
                counts[parts[1]] += 1
    except OSError:
        pass
    for caller, n in counts.most_common(20):
        print(f"{n}\t{caller}")


def main(argv):
    if argv == ["--top"]:
        top()
        return 0
    remaining, reset = quota()
    if remaining is not None and remaining < RESERVE:
        when = time.strftime("%H:%MZ", time.gmtime(reset))
        print(f"ghq: refused. The GitHub REST quota has {remaining} calls left, under the reserve of {RESERVE} "
              f"kept for merges and PR checks. It resets at {when}. Use git, or wait.", file=sys.stderr)
        return 4
    args = with_cache(list(argv))
    STATE.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as log:
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        log.write(f"{stamp}\t{os.environ.get('GHQ_CALLER', '-')}\t{remaining}\t{' '.join(args[:4])[:200]}\n")
    if remaining is not None:
        save(remaining - 1, reset)
    return subprocess.run(["gh"] + args).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

#!/usr/bin/env python3
"""
The bookkeeping for a bug hunt. Nothing here calls a model.

    bug_hunt.py areas  --repo R --ref main --hunt H --code C --ext .py,.sql
    bug_hunt.py claims --hunt H --keys K --list A --areas A01,A02 [--planted planted.tsv --use P1,P2]
    bug_hunt.py grade  --hunt H --keys K
    bug_hunt.py costs  SUBAGENTS_FOLDER [--contains TEXT]

H is the private folder of the hunt. K is a folder outside H for the answer
key, because the checkers work in H. Python 3.8 or later, standard library
only.
"""

import argparse
import csv
import io
import json
import pathlib
import re
import shutil
import subprocess
import sys
import zipfile

SEVERITIES = ("Critical", "High", "Medium", "Low")
VERDICTS = ("real", "not real", "unsure")
CLAIM_FIELDS = ["id", "place", "title", "what goes wrong"]
REFERENCES = pathlib.Path(__file__).resolve().parent.parent / "skills/bug-hunt/references"

# US dollars per million tokens: input, output, cache read. Writing the cache
# costs 1.25 times input for 5 minutes and twice input for an hour. These are
# the list prices of December 2026. Haiku costs more above 100,000 tokens of
# context, which this table leaves out.
PRICES = {
    "opus": (4, 20, 0.20),
    "sonnet": (2, 10, 0.10),
    "haiku": (0.1, 0.5, 0.01),
    "fable": (8, 40, 0.20),
}


def fail(message):
    raise SystemExit(f"error: {message}")


def git(repo, *args):
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True)
    if done.returncode:
        fail(done.stderr.decode("utf-8", "replace").strip())
    return done.stdout


def words(text):
    return [w for w in (text or "").split(",") if w]


def read_tsv(path, fields):
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))
    for number, row in enumerate(rows, 2):
        if None in row or any(row.get(name) is None for name in fields):
            fail(f"{path} line {number}: expected the columns {', '.join(fields)}, separated by tabs")
    return rows


def write_tsv(path, fields, rows):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\t".join(fields) + "\n")
        for row in rows:
            f.write("\t".join(re.sub(r"\s+", " ", str(row[name])).strip() for name in fields) + "\n")


def split_areas(files, lines, small_tail):
    """[(path, line count)] -> areas of about `lines` lines, each a list of (path, first, last, size)."""
    areas, current, used = [], [], 0
    for path, size in files:
        first = 1
        while first <= size:
            take = min(size - first + 1, lines - used)
            if 0 < size - (first + take - 1) < small_tail:
                take = size - first + 1
            current.append((path, first, first + take - 1, size))
            used += take
            first += take
            if used >= lines:
                areas.append(current)
                current, used = [], 0
    if current:
        areas.append(current)
    return areas


def cmd_areas(args):
    hunt, code = pathlib.Path(args.hunt).resolve(), pathlib.Path(args.code).resolve()
    root = pathlib.Path(git(args.repo, "rev-parse", "--show-toplevel").decode("utf-8").strip()).resolve()
    for folder in (hunt, code):
        if folder == root or root in folder.parents:
            fail(f"{folder} is inside the repository, where a commit can pick it up")
    if code.exists() and any(code.iterdir()):
        fail(f"{code} is not empty: the code copy needs a new folder")
    if (hunt / "areas").exists():
        fail(f"{hunt} already holds a hunt")
    commit = git(args.repo, "rev-parse", "--verify", args.ref + "^{commit}").decode().strip()
    code.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(git(args.repo, "archive", "--format=zip", commit))) as archive:
        archive.extractall(code)

    ends, under, skip = tuple(words(args.ext)), tuple(words(args.under)), [w.lower() for w in words(args.skip)]
    files = []
    for name in git(args.repo, "ls-tree", "-r", "-z", "--name-only", commit).decode("utf-8").split("\0"):
        low = name.lower()
        if not low.endswith(ends) or (under and not name.startswith(under)) or any(w in low for w in skip):
            continue
        path = code / name
        if path.is_file():
            size = len(path.read_bytes().splitlines())
            if size:
                files.append((name, size))
    if not files:
        fail("no file matches --ext, --under and --skip")
    files.sort()

    facts = pathlib.Path(args.facts).read_text(encoding="utf-8") if args.facts else ""
    for folder in ("areas", "reports", "claims", "checks"):
        (hunt / folder).mkdir(parents=True, exist_ok=True)
    for name in ("hunter.md", "checker.md", "fix-rules.md"):
        shutil.copyfile(REFERENCES / name, hunt / name)
    areas = split_areas(files, args.lines, args.lines // 6)
    for number, area in enumerate(areas, 1):
        name = f"A{number:02}"
        listing = "\n".join(
            f"- `{p}`" + ("" if (a, b) == (1, size) else f", lines {a} to {b}") for p, a, b, size in area)
        text = (
            f"# Area {name}\n\n"
            f"Code folder: `{code.as_posix()}` (a copy of {commit[:10]})\n\n"
            f"Read in full:\n{listing}\n\n"
            "Read other files in the code folder where they call this code, feed it or show its results. "
            "A bug counts when its cause is in the files above. "
            "You can read tests to see what behaviour is intended.\n")
        if facts:
            text += f"\n## Facts\n{facts.strip()}\n"
        (hunt / "areas" / f"{name}.md").write_text(text, encoding="utf-8")
        print(f"{name}  {sum(b - a + 1 for _, a, b, _ in area)} lines  {len(area)} files  {area[0][0]}")
    print(f"{len(areas)} areas, {sum(size for _, size in files)} lines, code copy of {commit[:10]} in {code}")


BLOCK = re.compile(
    r"^(\d+) (Critical|High|Medium|Low): (.+?)\nWhere: (.+?)\nWhat goes wrong: (.+?)\nEvidence:", re.S | re.M)


def read_report(path):
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    text = re.sub(r"(?m)^ {4}(?=\d+ (?:Critical|High|Medium|Low): |Where:|What goes wrong:|Evidence:)", "", text)
    text = re.split(r"(?m)^Not checked:", text)[0]
    found = [dict(number=m[1], severity=m[2], title=m[3], place=m[4], wrong=m[5]) for m in BLOCK.finditer(text)]
    heads = re.findall(r"(?m)^(\d+) (?:Critical|High|Medium|Low): ", text)
    if [f["number"] for f in found] != heads:
        fail(f"{path}: {len(heads)} bugs, but only {len(found)} have the Where, What goes wrong and Evidence lines")
    return found


def cmd_claims(args):
    hunt, keys = pathlib.Path(args.hunt).resolve(), pathlib.Path(args.keys).resolve()
    if keys == hunt or hunt in keys.parents:
        fail("--keys must be outside the hunt folder, because the checkers work there")
    claims = hunt / "claims" / f"{args.list}.tsv"
    if claims.exists():
        fail(f"{claims} already exists")
    items, lows = [], []
    for area in words(args.areas):
        for bug in read_report(hunt / "reports" / f"{area}.md"):
            row = {"source": f"{area}-{bug['number']}", "hunter severity": bug["severity"], "place": bug["place"],
                   "title": bug["title"], "what goes wrong": bug["wrong"]}
            (lows if bug["severity"] == "Low" else items).append(row)
    if not items:
        fail("no claim of Medium or worse in these reports")
    real = len(items)
    use = words(args.use)
    if use:
        if not args.planted:
            fail("--use needs --planted")
        planted = {row["id"]: row for row in read_tsv(args.planted, CLAIM_FIELDS)}
        for number, name in enumerate(use):
            if name not in planted:
                fail(f"{args.planted} has no row {name}")
            at = (number + 1) * len(items) // (len(use) + 1) + number % 2
            items.insert(at, {**planted[name], "source": name, "hunter severity": "planted"})
    for number, row in enumerate(items, 1):
        row["id"] = f"{args.list}{number:02}"
    keys.mkdir(parents=True, exist_ok=True)
    (hunt / "claims").mkdir(exist_ok=True)
    write_tsv(claims, CLAIM_FIELDS, items)
    write_tsv(keys / f"{args.list}.tsv", ["id", "source", "hunter severity"], items)
    with open(hunt / "lows.md", "a", encoding="utf-8", newline="\n") as f:
        for row in lows:
            title, place = (re.sub(r"\s+", " ", row[name]) for name in ("title", "place"))
            f.write(f"- {row['source']}: {title} ({place})\n")
    print(f"list {args.list}: {real} claims and {len(use)} planted, {len(lows)} lows set aside in lows.md")
    if real >= 8 and len(use) < real // 8:
        print(f"note: plant {real // 8} false claims in a list of this size")


def cmd_grade(args):
    hunt, keys = pathlib.Path(args.hunt), pathlib.Path(args.keys)
    total, rejected, unsure, bad = dict.fromkeys(SEVERITIES, 0), [], [], []
    lists = sorted((hunt / "checks").glob("*.tsv"))
    if not lists:
        fail(f"no verdict list in {hunt / 'checks'}")
    for path in lists:
        key = {row["id"]: row for row in read_tsv(keys / path.name, ["id", "source", "hunter severity"])}
        verdicts = {row["id"]: row for row in read_tsv(path, ["id", "verdict", "severity", "reason"])}
        if set(key) != set(verdicts):
            fail(f"{path}: missing {sorted(set(key) - set(verdicts))}, unknown {sorted(set(verdicts) - set(key))}")
        counts = dict.fromkeys(SEVERITIES, 0)
        caught = accepted = 0
        for name, row in verdicts.items():
            verdict, severity = row["verdict"].strip(), row["severity"].strip()
            if verdict not in VERDICTS or (verdict == "real" and severity not in SEVERITIES):
                fail(f"{path} {name}: verdict '{verdict}' with severity '{severity}'")
            if key[name]["hunter severity"] == "planted":
                caught += verdict == "not real"
                accepted += verdict == "real"
            elif verdict == "real":
                counts[severity] += 1
            else:
                (unsure if verdict == "unsure" else rejected).append(f"{name} ({key[name]['source']})")
        planted = sum(row["hunter severity"] == "planted" for row in key.values())
        print(f"list {path.stem}: " + ", ".join(f"{n} {s}" for s, n in counts.items() if n)
              + f"; planted {caught} of {planted} rejected" + ("  DISCARD THIS LIST" if accepted else ""))
        if accepted:
            bad.append(path.stem)
        else:
            for severity, number in counts.items():
                total[severity] += number
    print(f"real: {sum(total.values())} (" + ", ".join(f"{n} {s}" for s, n in total.items()) + ")")
    print(f"not real: {', '.join(rejected) or 'none'}")
    print(f"unsure: {', '.join(unsure) or 'none'}")
    if bad:
        print(f"A checker accepted a planted claim in {', '.join(bad)}. The totals leave those lists out. "
              "Have a new checker do them again.")
    return 1 if bad else 0


def cmd_costs(args):
    total, unknown = 0.0, set()
    paths = sorted(pathlib.Path(args.folder).glob("agent-*.jsonl"), key=lambda p: p.stat().st_mtime)
    for path in paths:
        usage, prompt = {}, None
        with open(path, encoding="utf-8") as f:
            for line in f:
                row = json.loads(line)
                message = row.get("message") or {}
                if prompt is None and row.get("type") == "user":
                    content = message.get("content") or ""
                    prompt = content if isinstance(content, str) else " ".join(
                        block.get("text", "") for block in content if isinstance(block, dict))
                    if args.contains not in prompt:
                        break  # a session's folder can hold gigabytes of other agents
                if row.get("type") == "assistant" and message.get("usage"):
                    # One message is written on several lines, and the last one has its final count.
                    usage[message["id"]] = (message.get("model", ""), message["usage"])
        if args.contains not in (prompt or ""):
            continue
        cost, models = 0.0, set()
        for model, u in usage.values():
            price = next((p for name, p in PRICES.items() if name in model), None)
            if price is None:
                unknown.add(model)
                continue
            models.add(model)
            hour = (u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens", 0)
            five = u.get("cache_creation_input_tokens", 0) - hour
            cost += (u.get("input_tokens", 0) * price[0] + five * price[0] * 1.25 + hour * price[0] * 2
                     + u.get("cache_read_input_tokens", 0) * price[2] + u.get("output_tokens", 0) * price[1]) / 1e6
        total += cost
        print(f"{path.stem}  ${cost:.2f}  {', '.join(sorted(models))}  {(prompt or '')[:90]!r}")
    print(f"total ${total:.2f}")
    unknown.discard("<synthetic>")
    if unknown:
        print(f"no price for {', '.join(sorted(unknown))}: its cost is not in the total")


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="The bookkeeping for a bug hunt. Nothing here calls a model.")
    commands = parser.add_subparsers(dest="command", required=True)

    p = commands.add_parser("areas", help="copy the code without its history and split it into areas")
    p.add_argument("--repo", required=True, help="the git repository")
    p.add_argument("--ref", default="HEAD", help="the commit or branch to hunt in (default HEAD)")
    p.add_argument("--hunt", required=True, help="a new private folder for the hunt, outside the repository")
    p.add_argument("--code", required=True, help="a new folder for the copy of the code, outside the repository")
    p.add_argument("--ext", required=True, help="file endings to hunt in, such as .py,.sql")
    p.add_argument("--under", default="", help="only paths that start with one of these, such as src/,server/")
    p.add_argument("--skip", default="test,vendor,node_modules,fixtures,.min.js",
                   help="leave out paths that contain one of these words (default %(default)s)")
    p.add_argument("--lines", type=int, default=4500, help="lines in one area (default 4500)")
    p.add_argument("--facts", help="a file of facts that every hunter needs, such as supported versions")
    p.set_defaults(run=cmd_areas)

    p = commands.add_parser("claims", help="make one checker's list from the hunters' reports")
    p.add_argument("--hunt", required=True)
    p.add_argument("--keys", required=True, help="a folder outside the hunt for the answer key")
    p.add_argument("--list", required=True, help="the name of the list, such as A")
    p.add_argument("--areas", required=True, help="the areas whose reports go in, such as A01,A02")
    p.add_argument("--planted", help="your false claims: a file with the columns " + ", ".join(CLAIM_FIELDS))
    p.add_argument("--use", default="", help="the ids of the false claims to mix in")
    p.set_defaults(run=cmd_claims)

    p = commands.add_parser("grade", help="count the verdicts and test each checker on its planted claims")
    p.add_argument("--hunt", required=True)
    p.add_argument("--keys", required=True)
    p.set_defaults(run=cmd_grade)

    p = commands.add_parser("costs", help="the list-price cost of each subagent of a session")
    p.add_argument("folder", help="the session's subagents folder, with agent-*.jsonl files")
    p.add_argument("--contains", default="", help="only agents whose first prompt has this text")
    p.set_defaults(run=cmd_costs)

    args = parser.parse_args()
    return args.run(args) or 0


if __name__ == "__main__":
    sys.exit(main())

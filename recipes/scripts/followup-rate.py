#!/usr/bin/env python3
"""Follow-up rate: how many merged pull requests needed a follow-up issue soon after they merged.

A revert rate says little in a repo that fixes forward. This counts the issues filed within
--days of a pull request's merge whose title or body names that pull request, or an issue the
pull request closed. A pull request with one or more such issues "needed a follow-up". The share
of merged pull requests that needed one is the follow-up rate: when it climbs, the checks before
merge are letting more through.

Reads GitHub through the `gh` CLI (GraphQL, paginated, newest first, so a window of thousands of
items costs a few dozen calls and never hits the search API's 1000-result cap).

Usage:
  python followup-rate.py --repo OWNER/NAME --since YYYY-MM-DD [--until YYYY-MM-DD]
                          [--days 7] [--base BRANCH] [--top 15] [--max-refs 3]
                          [--split-title REGEX] [--json]

--max-refs drops an issue that names more than that many recent merged pull requests: such an
issue is usually a roundup or a list of examples, not a follow-up. 0 keeps every issue.
"""
import argparse
import datetime as dt
import json
import re
import subprocess
import sys
from collections import defaultdict

PR_QUERY = """
query($owner:String!, $name:String!, $cursor:String) {
  repository(owner:$owner, name:$name) {
    pullRequests(states:MERGED, first:100, after:$cursor, orderBy:{field:CREATED_AT, direction:DESC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number title createdAt mergedAt baseRefName
        closingIssuesReferences(first:20) { nodes { number } }
      }
    }
  }
}"""

ISSUE_QUERY = """
query($owner:String!, $name:String!, $cursor:String) {
  repository(owner:$owner, name:$name) {
    issues(first:50, after:$cursor, orderBy:{field:CREATED_AT, direction:DESC}) {
      pageInfo { hasNextPage endCursor }
      nodes { number title body createdAt }
    }
  }
}"""

REF = re.compile(r"(?:(?<![\w/#])#|/(?:pull|issues)/)(\d+)\b")


def ts(text):
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))


def day(text):
    return dt.datetime.fromisoformat(text).replace(tzinfo=dt.timezone.utc)


def graphql(query, owner, name, cursor):
    cmd = ["gh", "api", "graphql", "-f", "query=" + query, "-F", "owner=" + owner, "-F", "name=" + name]
    if cursor:
        cmd += ["-F", "cursor=" + cursor]
    out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    if out.returncode != 0:
        sys.exit("gh api graphql failed: " + out.stderr.strip()[:400])
    return json.loads(out.stdout)["data"]["repository"]


def fetch(query, key, owner, name, stop_before):
    """Pages newest first until an item was created before stop_before."""
    cursor, items = None, []
    while True:
        page = graphql(query, owner, name, cursor)[key]
        for node in page["nodes"]:
            if ts(node["createdAt"]) < stop_before:
                return items
            items.append(node)
        if not page["pageInfo"]["hasNextPage"]:
            return items
        cursor = page["pageInfo"]["endCursor"]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", required=True, help="OWNER/NAME")
    ap.add_argument("--since", required=True, help="first merge day counted, YYYY-MM-DD (UTC)")
    ap.add_argument("--until", help="day after the last merge day counted (default: now)")
    ap.add_argument("--days", type=int, default=7, help="follow-up window after a merge (default 7)")
    ap.add_argument("--base", help="count only pull requests merged into this branch")
    ap.add_argument("--top", type=int, default=15, help="pull requests listed by follow-up count")
    ap.add_argument("--max-refs", type=int, default=3, help="drop issues naming more recent PRs (0 = keep)")
    ap.add_argument("--pr-lookback-days", type=int, default=30,
                    help="also read PRs opened this long before --since, in case they merged inside it")
    ap.add_argument("--split-title", help="regex: issues whose title matches (an automated red-build report, "
                                          "say) are counted apart, as suspects, and left out of the rate")
    ap.add_argument("--json", action="store_true", help="print JSON instead of text")
    args = ap.parse_args()

    owner, name = args.repo.split("/", 1)
    since = day(args.since)
    until = day(args.until) if args.until else dt.datetime.now(dt.timezone.utc)
    window = dt.timedelta(days=args.days)

    prs = fetch(PR_QUERY, "pullRequests", owner, name, since - dt.timedelta(days=args.pr_lookback_days))
    merged = {}
    for pr in prs:
        when = ts(pr["mergedAt"])
        if since <= when < until and (not args.base or pr["baseRefName"] == args.base):
            merged[pr["number"]] = {
                "number": pr["number"], "title": pr["title"], "merged": when,
                "closes": {n["number"] for n in pr["closingIssuesReferences"]["nodes"]},
            }
    closed_by = defaultdict(set)
    for pr in merged.values():
        for n in pr["closes"]:
            closed_by[n].add(pr["number"])

    issues = [i for i in fetch(ISSUE_QUERY, "issues", owner, name, since) if ts(i["createdAt"]) < until + window]

    split = re.compile(args.split_title, re.I) if args.split_title else None
    followups = defaultdict(set)
    suspects = defaultdict(set)
    dropped = 0
    for issue in issues:
        filed = ts(issue["createdAt"])
        refs = {int(n) for n in REF.findall((issue["title"] or "") + "\n" + (issue["body"] or ""))}
        refs.discard(issue["number"])
        hits = set()
        for n in refs:
            for pr_number in ({n} if n in merged else set()) | closed_by.get(n, set()):
                pr = merged[pr_number]
                if issue["number"] in pr["closes"]:
                    continue
                if dt.timedelta(0) <= filed - pr["merged"] <= window:
                    hits.add(pr_number)
        if args.max_refs and len(hits) > args.max_refs:
            dropped += 1
            continue
        target = suspects if split and split.search(issue["title"] or "") else followups
        for pr_number in hits:
            target[pr_number].add(issue["number"])

    weeks = defaultdict(lambda: [0, 0])
    for pr in merged.values():
        monday = (pr["merged"] - dt.timedelta(days=pr["merged"].weekday())).date().isoformat()
        weeks[monday][0] += 1
        weeks[monday][1] += 1 if followups.get(pr["number"]) else 0

    with_followup = sum(1 for n in merged if followups.get(n))
    followup_issues = set().union(*followups.values()) if followups else set()
    rate = (100.0 * with_followup / len(merged)) if merged else 0.0
    top = sorted(followups.items(), key=lambda kv: (-len(kv[1]), -kv[0]))[: args.top]
    open_weeks = [k for k in sorted(weeks) if until - day(k) < dt.timedelta(days=7) + window]
    suspect_prs = sum(1 for n in merged if suspects.get(n))
    suspect_issues = set().union(*suspects.values()) if suspects else set()

    if args.json:
        print(json.dumps({
            "repo": args.repo, "since": args.since, "until": until.date().isoformat(), "days": args.days,
            "base": args.base, "merged_prs": len(merged), "prs_with_followup": with_followup,
            "followup_rate_pct": round(rate, 1), "followup_issues": len(followup_issues),
            "issues_dropped_as_roundups": dropped,
            "prs_named_by_split_title_issues": suspect_prs, "split_title_issues": len(suspect_issues),
            "weeks": [{"week": k, "merged": v[0], "with_followup": v[1], "still_open": k in open_weeks}
                      for k, v in sorted(weeks.items())],
            "top": [{"pr": n, "title": merged[n]["title"], "followups": sorted(s)} for n, s in top],
        }, indent=2))
        return

    print(f"{args.repo}  merged {args.since} .. {until.date().isoformat()}"
          f"{'  into ' + args.base if args.base else ''}  window {args.days} days")
    print(f"merged PRs {len(merged)}  with a follow-up {with_followup}  rate {rate:.1f}%"
          f"  follow-up issues {len(followup_issues)}  roundups dropped {dropped}")
    if split:
        print(f"apart (title matches {args.split_title!r}): {len(suspect_issues)} issues name {suspect_prs} merged PRs")
    print("week of      merged  with follow-up  rate")
    for k, v in sorted(weeks.items()):
        note = "  (window still open)" if k in open_weeks else ""
        print(f"{k}  {v[0]:6d}  {v[1]:14d}  {100.0 * v[1] / v[0]:5.1f}%{note}")
    if top:
        print("most follow-ups:")
        for n, s in top:
            nums = " ".join("#" + str(x) for x in sorted(s))
            print(f"  #{n} ({len(s)}): {merged[n]['title'][:70]}  <- {nums}")


if __name__ == "__main__":
    main()

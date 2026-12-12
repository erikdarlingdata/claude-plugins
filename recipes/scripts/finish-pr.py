"""finish-pr: runs the fixed steps after an agent's pull request is done, in one call instead of one model round each.

Usage:  python recipes/scripts/finish-pr.py PR [--repo PATH] [--agent-id ID] [--worktree PATH] [--branch-also NAME ...]
                                            [--banned-file FILE] [--require REGEX ...] [--merge-cmd CMD] [--after-merge] [--dry-run]
        python recipes/scripts/finish-pr.py 123 --agent-id a1b2c3 --banned-file banned.txt --require "^Fixes #[0-9]+" --dry-run
        python recipes/scripts/finish-pr.py 123 --agent-id a1b2c3 --merge-cmd "python wait-and-merge.py {pr}"

What it does, in order:
1. Runs `git fetch -q origin` in --repo (default: the current directory). The GitHub owner and name come from
   `git remote get-url origin` (https and ssh forms). A failed fetch exits 5.
2. Reads the pull request with `gh pr view`. A pull request that is not OPEN is printed and exits 5. With
   --after-merge, for cleanup once the pull request has merged, MERGED is accepted instead of OPEN, and OPEN and CLOSED
   still exit 5 naming the state.
3. When the worktree folder exists, checks that `git status --porcelain` lists nothing (changes to tracked files and
   untracked files both count, ignored files do not, so build output is fine) and that its HEAD is the pull request's
   head commit. Step 7 removes the worktree with --force, so an untracked file would be lost. A listing prints
   `STOP: <worktree> has uncommitted or untracked files, commit or remove them first`, then up to 5 of the lines, and
   exits 5. The worktree is --worktree, or with --agent-id the folder Claude Code's `isolation: worktree` makes,
   `<repo>/.claude/worktrees/agent-<ID>`. A HEAD mismatch also exits 5. When a worktree path was given but the folder
   does not exist, the script prints `note: no worktree at <path>, the worktree checks are skipped` and goes on.
4. Checks the pull request title and body. Each line of --banned-file that is not empty and does not start with # is a
   case-insensitive regex, and a body line or the title that matches one is a hit: the script prints
   `STOP: PR title or body fails the banned-pattern check`, then each hit as `title: <first 120 characters>` or as a
   body line number and its first 120 characters, and exits 5.
   Banned patterns match one body line at a time, so `^` means the start of a line. Each --require regex searches the
   whole body with MULTILINE and must match somewhere, or the script names it and exits 5. With --after-merge the text
   is already public, so this step prints `after-merge: body checks skipped` and checks nothing.
5. Prints the last line of `git diff --stat origin/<base>...<head commit>`. With --after-merge it prints
   `after-merge: diff stat skipped` instead, since after a merge the stat is empty or repeats the whole pull request.
6. With --dry-run, prints `DRY: checks passed, nothing changed` and exits 0.
7. When the worktree exists, runs `git worktree unlock` (a failure is ignored), then `git worktree remove --force`
   (a failure exits 5). Then deletes each local branch, the pull request's head branch, the branch
   `worktree-agent-<ID>` with --agent-id, and each --branch-also, but only when `refs/heads/<name>` exists and
   `git rev-list --count refs/heads/<name> --not <PR head commit> --remotes=origin` is 0, so a branch is deleted only
   when every commit on it is in the pull request or on an origin branch. Otherwise it prints
   `kept branch <name>: <N> commits are only in this local branch`, or on a git failure
   `kept branch <name>: cannot compare it with the PR head`. Each deletion is printed. A branch that cannot be deleted
   is reported and skipped.
8. When the pull request is a draft, runs `gh pr ready`. A failure exits 5. With --after-merge, steps 8 and 9 are
   skipped, the script prints `after-merge: cleanup done` and exits 0.
9. With --merge-cmd, replaces `{pr}` with the number, splits the text like a POSIX shell would (no shell runs it), runs it and
   exits with its code. Without it, prints that the pull request is ready and no merge step is set, and exits 0.
   On Windows, give the merge program's full path: a bare `bash` finds `C:/Windows/System32/bash.exe` (WSL) before
   the PATH, because Windows searches System32 first. Use forward slashes in the path, since the POSIX split drops backslashes.

Exit codes: 0 done, 2 usage (--merge-cmd with --after-merge is a usage error), 5 a check or step failed. An exit 5 before step 7 changes nothing: the pull request stays
as it was and the worktree and branches stay in place. Standard library only. Needs `git` and the `gh` CLI, signed in.
"""
import argparse
import json
import pathlib
import re
import shlex
import subprocess
import sys

FAIL = 5


def run(args):
    """Runs a command with no shell and returns (exit code, stdout, stderr). A missing program is code 127."""
    try:
        p = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError as e:
        return 127, "", str(e)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def stop(message):
    print(message)
    sys.exit(FAIL)


def repo_slug(repo):
    code, url, err = run(["git", "-C", repo, "remote", "get-url", "origin"])
    if code != 0:
        stop("STOP: git remote get-url origin failed: " + err[:200])
    m = re.search(r"[:/]([^/:]+)/([^/]+?)(?:\.git)?/?$", url)
    if not m:
        stop("STOP: cannot read an owner and name from the origin URL: " + url[:120])
    return m.group(1) + "/" + m.group(2)


def load_patterns(path):
    patterns = []
    try:
        lines = pathlib.Path(path).read_text(encoding="utf-8").splitlines()
    except OSError as e:
        print("usage: cannot read --banned-file: " + str(e))
        sys.exit(2)
    for n, line in enumerate(lines, 1):
        line = line.strip()
        if line and not line.startswith("#"):
            try:
                patterns.append(re.compile(line, re.IGNORECASE))
            except re.error as e:
                print("usage: --banned-file line %d is not a regex: %s" % (n, e))
                sys.exit(2)
    return patterns


def main():
    sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description="Run the fixed steps after an agent's pull request is done.")
    ap.add_argument("pr", type=int, help="pull request number")
    ap.add_argument("--repo", default=".", help="the local checkout (default: the current directory)")
    ap.add_argument("--agent-id", help="Claude Code worktree id: worktree <repo>/.claude/worktrees/agent-<ID>, branch worktree-agent-<ID>")
    ap.add_argument("--worktree", help="worktree path, overrides the one --agent-id gives")
    ap.add_argument("--branch-also", action="append", default=[], metavar="NAME", help="another local branch to delete (repeatable)")
    ap.add_argument("--banned-file", help="file of case-insensitive regexes, one per line, # starts a comment")
    ap.add_argument("--require", action="append", default=[], metavar="REGEX", help="regex the body must match on some line (repeatable)")
    ap.add_argument("--merge-cmd", help="command to run last, {pr} becomes the number")
    ap.add_argument("--after-merge", action="store_true", help="cleanup after the pull request merged: accept MERGED, skip the body checks, the ready step and --merge-cmd")
    ap.add_argument("--dry-run", action="store_true", help="run the checks and change nothing")
    a = ap.parse_args()

    # Usage problems are found before anything runs, so they change nothing either.
    if a.after_merge and a.merge_cmd:
        print("usage: --merge-cmd cannot be used with --after-merge")
        sys.exit(2)
    banned = load_patterns(a.banned_file) if a.banned_file else []
    required = []
    for r in a.require:
        try:
            required.append((r, re.compile(r, re.MULTILINE)))
        except re.error as e:
            print("usage: --require %r is not a regex: %s" % (r, e))
            sys.exit(2)
    merge_args = None
    if a.merge_cmd:
        try:
            merge_args = shlex.split(a.merge_cmd.replace("{pr}", str(a.pr)), posix=True)
        except ValueError as e:
            print("usage: --merge-cmd cannot be split: " + str(e))
            sys.exit(2)
        if not merge_args:
            print("usage: --merge-cmd is empty")
            sys.exit(2)

    repo = str(pathlib.Path(a.repo).resolve())
    worktree = None
    if a.worktree:
        worktree = pathlib.Path(repo) / a.worktree  # an absolute --worktree wins over the repo path
    elif a.agent_id:
        worktree = pathlib.Path(repo) / ".claude" / "worktrees" / ("agent-" + a.agent_id)
    branches = []
    if a.agent_id:
        branches.append("worktree-agent-" + a.agent_id)
    branches.extend(a.branch_also)
    n = str(a.pr)

    slug = repo_slug(repo)

    # 1
    code, _, err = run(["git", "-C", repo, "fetch", "-q", "origin"])
    if code != 0:
        stop("STOP: git fetch failed: " + err[:200])

    # 2
    code, out, err = run(["gh", "pr", "view", n, "-R", slug, "--json", "headRefName,headRefOid,baseRefName,isDraft,state,body,title"])
    if code != 0:
        stop("#%s: gh pr view failed: %s" % (n, err[:200]))
    try:
        pr = json.loads(out)
    except ValueError:
        stop("#%s: gh pr view returned text that is not JSON" % n)
    head_branch, sha, base, draft, state, body, title = (pr["headRefName"], pr["headRefOid"], pr["baseRefName"],
                                                         pr["isDraft"], pr["state"], pr.get("body") or "",
                                                         pr.get("title") or "")
    if state != ("MERGED" if a.after_merge else "OPEN"):
        stop("#%s is %s, nothing done" % (n, state))
    print("#%s %s %s draft=%s" % (n, head_branch, sha[:10], str(draft).lower()))

    # 3
    wt_exists = worktree is not None and worktree.is_dir()
    if wt_exists:
        code, out, err = run(["git", "-C", str(worktree), "status", "--porcelain"])
        if code != 0:
            stop("STOP: git status failed in %s: %s" % (worktree, err[:200]))
        if out:
            print("STOP: %s has uncommitted or untracked files, commit or remove them first" % worktree)
            for line in out.splitlines()[:5]:
                print(line)
            sys.exit(FAIL)
        code, local, err = run(["git", "-C", str(worktree), "rev-parse", "HEAD"])
        if code != 0:
            stop("STOP: git rev-parse failed in %s: %s" % (worktree, err[:200]))
        if local != sha:
            stop("STOP: worktree HEAD %s is not the PR head %s" % (local[:10], sha[:10]))
    elif worktree is not None:
        print("note: no worktree at %s, the worktree checks are skipped" % worktree)

    # 4
    if a.after_merge:
        print("after-merge: body checks skipped")
    else:
        lines = body.splitlines()
        hits = [(i, line) for i, line in enumerate(lines, 1) if any(p.search(line) for p in banned)]
        title_hit = any(p.search(title) for p in banned)
        if hits or title_hit:
            print("STOP: PR title or body fails the banned-pattern check")
            if title_hit:
                print("title: %s" % title[:120])
            for i, line in hits:
                print("%d: %s" % (i, line[:120]))
            sys.exit(FAIL)
        for text, rx in required:
            if not rx.search(body):
                stop("STOP: PR body has no line matching --require %s" % text)

    # 5: after a merge the stat is empty (a merge commit puts the head in base) or repeats the whole PR (a squash), so it is skipped
    if a.after_merge:
        print("after-merge: diff stat skipped")
    else:
        code, out, err = run(["git", "-C", repo, "diff", "--stat", "origin/%s...%s" % (base, sha)])
        if code != 0:
            stop("STOP: git diff failed: " + err[:200])
        print(out.splitlines()[-1] if out else "(no diff)")

    # 6
    if a.dry_run:
        print("DRY: checks passed, nothing changed")
        sys.exit(0)

    # 7
    if wt_exists:
        run(["git", "-C", repo, "worktree", "unlock", str(worktree)])
        code, _, err = run(["git", "-C", repo, "worktree", "remove", "--force", str(worktree)])
        if code != 0:
            stop("STOP: worktree remove failed: " + err[:200])
        print("removed worktree %s" % worktree)
    for b in [head_branch] + branches:
        code, _, _ = run(["git", "-C", repo, "show-ref", "-q", "--verify", "refs/heads/" + b])
        if code != 0:
            continue
        # Commits only this local branch holds: not in the PR head and not on any origin branch. An ancestor test alone
        # would keep Claude Code's worktree-agent-<ID> branch whenever it starts from the default branch and the PR
        # targets another one, since a release commit on the default branch is not in the PR head.
        code, count, _ = run(["git", "-C", repo, "rev-list", "--count", "refs/heads/" + b, "--not", sha, "--remotes=origin"])
        if code != 0 or not count.isdigit():
            print("kept branch %s: cannot compare it with the PR head" % b)
            continue
        if count != "0":
            print("kept branch %s: %s commits are only in this local branch" % (b, count))
            continue
        code, _, err = run(["git", "-C", repo, "branch", "-D", b])
        if code == 0:
            print("deleted branch " + b)
        else:
            print("could not delete branch %s: %s" % (b, err[:200]))

    if a.after_merge:
        print("after-merge: cleanup done")
        sys.exit(0)

    # 8
    if draft:
        code, _, err = run(["gh", "pr", "ready", n, "-R", slug])
        if code != 0:
            stop("STOP: gh pr ready failed: " + err[:200])
        print("#%s is ready for review" % n)

    # 9
    if merge_args is None:
        print("#%s is ready and no merge step is set (--merge-cmd)" % n)
        sys.exit(0)
    try:
        sys.exit(subprocess.run(merge_args).returncode)
    except OSError as e:
        stop("STOP: merge command failed to start: " + str(e))


if __name__ == "__main__":
    main()

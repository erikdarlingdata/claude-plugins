#!/usr/bin/env python
# Mechanical lint of a Claude Code memory folder: an index file (MEMORY.md) plus one markdown file per memory, each
# with `name:` and `type:` frontmatter. The folder is usually ~/.claude/projects/<encoded project folder>/memory.
#
# Usage: python memory-lint.py <memory-folder> [--index NAME ...] [--limit BYTES] [--no-wikilinks]
#   --index NAME      an index file in the folder, repeatable (default: MEMORY.md)
#   --limit BYTES     your own cap on each index file's size (default: 8000)
#   --no-wikilinks    skip check 3, for folders that do not use [[name]] links
#
# Prints counts and at most 30 file names per check. Never prints file contents (memory files can hold credentials).
# Checks:
#   1. files linked from no index file
#   2. index links to a missing file
#   3. [[name]] links naming no file's `name:` (the file stem counts too, and - and _ count as the same character)
#   4. files with no frontmatter, or frontmatter without name or type
#   5. duplicate `name:` values
#   6. byte size of each index file against the limit
import argparse, os, re, sys

CAP = 30


def show(title, items):
    items = sorted(set(items))
    print("%s: %d" % (title, len(items)))
    for x in items[:CAP]:
        print("  " + x)
    if len(items) > CAP:
        print("  ... %d more" % (len(items) - CAP))


def read(path):
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        return f.read()


def frontmatter(text):
    """The text between the leading --- lines, or None."""
    m = re.match(r"\A---\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", text, re.S)
    return m.group(1) if m else None


def link_key(name):
    """A link name in the form it is compared in: - and _ are the same character."""
    return name.replace("-", "_")


def main():
    ap = argparse.ArgumentParser(description="Lint a Claude Code memory folder. Never prints file contents.")
    ap.add_argument("folder", help="the memory folder")
    ap.add_argument("--index", action="append", metavar="NAME", help="an index file in the folder, repeatable (default: MEMORY.md)")
    ap.add_argument("--limit", type=int, default=8000, metavar="BYTES", help="your own cap on each index file's size (default: 8000)")
    ap.add_argument("--no-wikilinks", action="store_true", help="skip check 3, the [[name]] links")
    args = ap.parse_args()
    if not os.path.isdir(args.folder):
        ap.error("not a folder: %s" % args.folder)
    root = args.folder
    indexes = args.index or ["MEMORY.md"]
    limit = args.limit

    files = sorted(f for f in os.listdir(root) if f.lower().endswith(".md") and os.path.isfile(os.path.join(root, f)))
    fileset = set(files)
    print("folder: %s" % root)
    print("markdown files: %d" % len(files))

    linked = set()
    missing = []
    for idx in indexes:
        if idx not in fileset:
            continue
        for target in re.findall(r"\]\(([^)\s]+)\)", read(os.path.join(root, idx))):
            target = target.split("#")[0]
            if re.match(r"^[a-z]+://", target, re.I) or not target:
                continue
            linked.add(target)
            if target not in fileset:
                missing.append("%s -> %s" % (idx, target))

    unlinked = [f for f in files if f not in indexes and f not in linked]

    names = {}
    nofm = []
    for f in files:
        if f in indexes:
            continue
        fm = frontmatter(read(os.path.join(root, f)))
        if fm is None:
            nofm.append(f + " (no frontmatter)")
            continue
        nm = re.search(r"^\s*name:\s*(.+?)\s*$", fm, re.M)
        ty = re.search(r"^\s*type:\s*(\S.*?)\s*$", fm, re.M)
        if not nm or not ty:
            nofm.append("%s (missing %s)" % (f, " and ".join(k for k, v in (("name", nm), ("type", ty)) if not v)))
        if nm:
            names.setdefault(nm.group(1).strip("\"'"), []).append(f)

    bad_links = []
    if not args.no_wikilinks:
        valid = {link_key(n) for n in names} | {link_key(f[:-3]) for f in files}
        for f in files:
            for target in set(re.findall(r"\[\[(?!:)([^\]\n]+)\]\]", read(os.path.join(root, f)))):
                t = target.split("|")[0].strip()
                if link_key(t) not in valid:
                    bad_links.append("%s -> [[%s]]" % (f, t))

    dups = ["%s (%d files)" % (n, len(v)) for n, v in names.items() if len(v) > 1]

    show("1. files linked from no index", unlinked)
    show("2. index links to a missing file", missing)
    if not args.no_wikilinks:
        show("3. [[name]] links naming no file", bad_links)
    show("4. no frontmatter, or no name/type", nofm)
    show("5. duplicate name: values", dups)
    print("6. index sizes (limit %d bytes):" % limit)
    for idx in indexes:
        p = os.path.join(root, idx)
        if os.path.isfile(p):
            size = os.path.getsize(p)
            print("  %s: %d bytes, %s" % (idx, size, "OVER by %d" % (size - limit) if size > limit else "ok"))
        else:
            print("  %s: not found" % idx)
    return 0


sys.exit(main())

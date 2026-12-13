#!/usr/bin/env python3
"""tests/gate_map.txt: which parts of tests/gate.sh a changed file can affect.

    tests/gate_map.py MAP < FILES          the parts the files (one a line, from the top folder) can affect
    tests/gate_map.py MAP --why FILE...    each file's parts and the lines that gave them
    tests/gate_map.py MAP --check          the map against what the last builds were made of (their make
                                           dependency files): every source a part's programs were built from
                                           must give that part

A line of the map: a pattern (fnmatch from the top folder, * crosses folders) and the parts, or "-" for none.
The first line a file matches gives its parts; a file no line matches takes every part."""

import fnmatch
import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PARTS = ["host", "ui", "drive", "audio", "arm", "calc"]
# make's dependency files of each part's programs (the last builds'), for --check
DEPS = {
    "host": ["tests/host/build/*.d"],
    "ui": ["tests/host/build/*.d"],
    "drive": ["tests/host/build/*.d"],
    "audio": ["tests/host/build/*.d"],
    "arm": ["tests/arm/build/*.d", "tests/arm/build/*/*.d"],
    "calc": ["*.d", "nspire/*.d"],
}


def read_map(path):
    rules = []
    for n, line in enumerate(open(path, encoding="utf-8"), 1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        words = line.split()
        parts = [] if words[1:] == ["-"] else words[1:]
        bad = [p for p in parts if p not in PARTS and p != "libs"]
        if not parts and words[1:] != ["-"] or bad:
            sys.exit("%s:%d: a pattern and parts (%s) or -: %s" % (path, n, " ".join(PARTS), line))
        rules.append((n, words[0], parts))
    return rules


def parts_of(rules, name):
    """The parts the first line matching the file gives (every part when none does), and that line."""
    for n, pat, parts in rules:
        if fnmatch.fnmatchcase(name, pat):
            return set(parts), [(n, pat, parts)]
    return set(PARTS), []


def check(rules):
    """Sources the builds used that the map doesn't route to the part that built them."""
    missing = 0
    for part, globs in DEPS.items():
        seen = set()
        for g in globs:
            for d in glob.glob(os.path.join(ROOT, g)):
                text = open(d, errors="replace").read().replace("\\\n", " ")
                for word in text.split():
                    if word.endswith(":") or not re.search(r"\.(c|cc|h|S|s|inc|ld|mk)$", word):
                        continue
                    full = os.path.normpath(os.path.join(os.path.dirname(d) if not word.startswith("/") else "/",
                                                         word))
                    if not os.path.exists(full):
                        full = os.path.normpath(os.path.join(ROOT, "tests", part == "arm" and "arm" or "host", word))
                    if not os.path.exists(full):
                        full = os.path.normpath(os.path.join(ROOT, word))
                    rel = os.path.relpath(os.path.realpath(full), os.path.realpath(ROOT))
                    if rel.startswith("..") or rel in seen:
                        continue
                    seen.add(rel)
                    # (tests/host/build has the PC unit tests' programs too, which the host part alone runs; the
                    # drive part runs drive_tests)
                    if part in ("ui", "drive", "audio") and fnmatch.fnmatchcase(rel, "tests/host/*_tests.c") and \
                            not (part == "drive" and rel == "tests/host/drive_tests.c"):
                        continue
                    if part not in parts_of(rules, rel)[0]:
                        print("%s: built from %s, which the map doesn't give it" % (part, rel))
                        missing += 1
        if not seen:
            print("%s: no dependency files (build it first)" % part)
    print("gate_map check: %d source(s) not routed to the part built from them" % missing)
    return 1 if missing else 0


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    rules = read_map(sys.argv[1])
    if sys.argv[2:3] == ["--check"]:
        return check(rules)
    if sys.argv[2:3] == ["--why"]:
        for name in sys.argv[3:]:
            parts, hit = parts_of(rules, name)
            print("%s: %s (%s)" % (name, " ".join(p for p in PARTS + ["libs"] if p in parts) or "-",
                                   "; ".join("line %d %s" % (n, pat) for n, pat, _ in hit) or "no line: every part"))
        return 0
    out = set()
    for name in sys.stdin.read().split("\n"):
        if name.strip():
            out |= parts_of(rules, name.strip())[0]
    print(" ".join(p for p in PARTS + ["libs"] if p in out))
    return 0


if __name__ == "__main__":
    sys.exit(main())

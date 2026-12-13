#!/usr/bin/env python3
"""Where a tests/gate.sh run's time went, from its logs:

    tests/gate_times.py LOGS [PART...]

Each part's wall time and CPU time (all its processes'), its steps (the builds, the suites), and the jobs that
took longest (par.py's jobs, LOGS/PART.jobs; tests/arm's runs, tests/arm/build/jobs): the wall time each took,
the CPU it used, and the rest of its wall time, not on a CPU (waiting: for a CPU when the machine is busy, for
the other gpsp-host of a link, for a child)."""

import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def status(logs, part):
    try:
        rc, wall, cpu = (open(os.path.join(logs, part + ".status")).read().split() + ["0", "0", "0"])[:3]
        return int(rc), float(wall), float(cpu)
    except (OSError, ValueError):
        return None, 0.0, 0.0


def steps(path):
    """The '=== step NAME: exit RC, N s' lines of a log (and the PC build's)."""
    out = []
    try:
        for line in open(path, errors="replace"):
            m = re.match(r"^=== (?:step )?(.+?): exit (\d+), (\d+) s$", line.rstrip())
            if m:
                out.append((m.group(1), int(m.group(3))))
    except OSError:
        pass
    return out


def jobs(logs, part):
    rows = []
    try:
        for line in open(os.path.join(logs, part + ".jobs")):
            r = json.loads(line)
            rows.append((part, r["key"], r["wall"], r["cpu"] if r["cpu"] is not None else 0.0, r.get("retried")))
    except (OSError, ValueError):
        pass
    return rows


def arm_runs():
    rows = []
    for f in glob.glob(os.path.join(ROOT, "tests", "arm", "build", "jobs", "*.secs")):
        key = os.path.basename(f)[:-5]
        try:
            wall = float(open(f).read())
            cpu = float(open(f[:-5] + ".cpu").read()) if os.path.exists(f[:-5] + ".cpu") else 0.0
        except ValueError:
            continue
        rows.append(("arm", key, wall, cpu, False))
    for f in glob.glob(os.path.join(ROOT, "tests", "arm", "build", "built-*.secs")):
        key = "build " + os.path.basename(f)[6:-5]
        try:
            wall = float(open(f).read())
        except ValueError:
            continue
        rows.append(("arm", key, wall, 0.0, False))
    return rows


def main():
    logs = sys.argv[1]
    parts = sys.argv[2:] or ["host", "ui", "drive", "audio", "arm", "calc"]
    print("Where the time went (%s)" % logs)
    print()
    print("%-6s %7s %7s %6s  %s" % ("part", "wall s", "CPU s", "CPUs", "steps (wall s)"))
    for s in steps(os.path.join(logs, "pc-build.log")):
        print("%-6s %7d %7s %6s  %s" % ("build", s[1], "-", "-", s[0]))
    every = []
    for part in parts:
        rc, wall, cpu = status(logs, part)
        st = steps(os.path.join(logs, part + ".log"))
        print("%-6s %7.0f %7.0f %6.1f  %s" % (part, wall, cpu, cpu / wall if wall else 0,
                                             ", ".join("%s %d" % s for s in st)))
        every += jobs(logs, part)
    if "arm" in parts:
        every += arm_runs()
    if not every:
        return 0
    print()
    wall = sum(r[2] for r in every)
    cpu = sum(r[3] for r in every if r[3])
    timed = [r for r in every if r[3]]
    print("%d jobs: %.0f s of wall time between them, %.0f s of CPU (the ones with their CPU known: %.0f%% of "
          "their wall time not on a CPU)" % (len(every), wall, cpu,
                                             100 - 100 * cpu / max(1e-9, sum(r[2] for r in timed))))
    print()
    print("The slowest 20 jobs (wall s, CPU s, not on a CPU):")
    for part, key, w, c, retried in sorted(every, key=lambda r: -r[2])[:20]:
        print("  %7.1f %7.1f %5.0f%%  %-5s %s%s" % (w, c, 100 - 100 * c / w if c and w else 0, part, key[:100],
                                                   " (retried)" if retried else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())

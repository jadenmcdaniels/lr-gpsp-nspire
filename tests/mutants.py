#!/usr/bin/env python3
"""Mutation testing of the frontend against the PC suites, in a copy of the tree (never in the tree itself):

    tests/mutants.py LIST WORK [ID...]

LIST: the mutations, one a line: "ID FILE KIND" then the text to find (unique in FILE) and the text that
replaces it, on the next two lines after "- " and "+ " (\\n for a line break); # comments. WORK: an empty
folder (a copy of the tree is made in it, with the libraries beside it as links).

First a coverage pass: the PC programs built with --coverage, every PC suite run once (host's run.sh, the
drive plan, ui_wired's scenes but the court's real games, the sound page's), each test with its own coverage
(par.py's GPSP_PAR_GCOV_DIR). Then each mutation: put in the copy, the PC programs rebuilt, and the tests that
ran its line run again, the shortest first, until one fails (caught) or none does (not caught; a line no test
runs is not caught either). The copy's file is put back after each. A table at the end, and WORK/results.txt. MUTANTS_EXTRA (see main) adds tests to a
mutation's set: tests written since the coverage pass."""

import concurrent.futures
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

TREE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
JOBS = int(os.environ.get("GPSP_TEST_JOBS", str(len(os.sched_getaffinity(0)))))


def read_list(path):
    out, cur = [], None
    for line in open(path, encoding="utf-8"):
        line = line.rstrip("\n")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.startswith("- ") and cur is not None:
            cur["old"] = line[2:].replace("\\n", "\n")
        elif line.startswith("+ ") and cur is not None:
            cur["new"] = line[2:].replace("\\n", "\n")
        elif line.startswith("+") and line.strip() == "+" and cur is not None:
            cur["new"] = ""
        else:
            ident, path_, kind = line.split(None, 2)
            cur = {"id": ident, "file": path_, "kind": kind, "old": None, "new": None}
            out.append(cur)
    return out


def sh(cmd, cwd, env=None, log=None):
    with open(log, "a") if log else open(os.devnull, "w") as f:
        return subprocess.run(cmd, cwd=cwd, env=env, stdout=f, stderr=subprocess.STDOUT, shell=isinstance(cmd, str)).returncode


def copy_tree(work):
    dst = os.path.join(work, "gpsp")
    os.makedirs(dst)
    tar = subprocess.Popen(["tar", "-C", TREE, "--exclude=./.git", "--exclude=./tests/host/build*",
                            "--exclude=./tests/arm/build", "--exclude=*.o", "--exclude=*.d", "-cf", "-", "."],
                           stdout=subprocess.PIPE)
    subprocess.run(["tar", "-x", "-C", dst], stdin=tar.stdout, check=True)
    tar.wait()
    for lib in glob.glob(os.path.join(TREE, "..", "*")):
        if os.path.islink(lib):
            os.symlink(os.path.realpath(lib), os.path.join(work, os.path.basename(lib)))
    return dst


def scenes(tree):
    src = open(os.path.join(tree, "tests", "host", "ui_wired.py")).read()
    m = re.search(r"^SCENES = \[(.*?)\]", src, re.M | re.S)
    return [s[6:] for s in re.findall(r"scene_\w+", m.group(1)) if s != "scene_court"]


def run_suites(tree, work, build, env, log, cov=None):
    """Every PC suite once; with cov, each test's coverage in cov/. The par.py report: WORK/<tag>.jobs."""
    host = os.path.join(tree, "tests", "host")
    tag = "cov" if cov else "plain"
    e = dict(env, GPSP_TEST_BUILD=build, GPSP_PAR_REPORT=os.path.join(work, tag + ".jobs"))
    if cov:
        e["GPSP_PAR_GCOV_DIR"] = cov
    rc = {}
    rc["host"] = sh(["sh", "run.sh"], host, dict(e, GPSP_TEST_WORK=os.path.join(work, "w", "host")), log)
    plan = os.path.join(work, "plan.txt")
    with open(plan, "w") as f:
        for cmd in ("sh drive_tests.sh --run 16", "sh drive_tests.sh --run 32",
                    "python3 -I drive_ui_tests.py %s/drive-work/fat16.img" % build,
                    "python3 -I drive_ui_tests.py %s/drive-work/fat32.img" % build,
                    "python3 -I drive_save_tests.py %s/drive-work/fat16.img" % build,
                    "python3 -I drive_save_tests.py %s/drive-work/fat32.img" % build,
                    "python3 -I audio_ui_tests.py"):
            f.write("".join(w + "\t" for w in cmd.split()) + "\n")
    rc["drive+audio"] = sh(["python3", "-I", "par.py", "--jobs", str(JOBS), "--plan", plan], host,
                           dict(e, GPSP_TEST_WORK=os.path.join(work, "w", "drive")), log)
    rc["ui"] = sh(["python3", "-I", "par.py", "--jobs", str(JOBS), "ui_wired.py", os.path.join(work, "shots")] +
                  scenes(tree), host, dict(e, GPSP_TEST_WORK=os.path.join(work, "w", "ui")), log)
    return rc


def gcov_lines(gcda, cwd):
    """{(source basename, line): count} of one .gcda (its .gcno beside it, linked); cwd: where it was compiled
    (the sources' paths are relative to it)."""
    out = {}
    r = subprocess.run(["gcov", "-t", gcda], capture_output=True, text=True, cwd=cwd)
    src = None
    for line in r.stdout.splitlines():
        m = re.match(r"\s*-:\s*0:Source:(.*)$", line)
        if m:
            src = os.path.basename(m.group(1))
            continue
        m = re.match(r"\s*([0-9]+|#####|=====)\*?:\s*([0-9]+):", line)
        if m and src:
            out[(src, int(m.group(2)))] = int(m.group(1)) if m.group(1)[0].isdigit() else 0
    return out


SPREAD = {}


def coverage(work, tree, build, wanted):
    """{(file basename, line): set of job keys that ran it}, for the lines in wanted."""
    objdir = os.path.realpath(os.path.join(tree, "tests", "host", build))
    keys = json.load(open(os.path.join(work, "cov.keys"))) if os.path.exists(os.path.join(work, "cov.keys")) else {}
    tasks = []
    for jobdir in glob.glob(os.path.join(work, "cov", "*")):
        key = keys.get(os.path.basename(jobdir), os.path.basename(jobdir))
        gdir = jobdir + objdir
        for gcda in glob.glob(os.path.join(gdir, "*.gcda")):
            stem = os.path.basename(gcda)[:-5]
            # (the PC build's object names: front_X.o, and host_main.o for nspire_host_main.c, host_gui.o for gui.c)
            if not any(stem.endswith(base) or stem.endswith(base.replace("nspire_", "", 1)) for base in wanted["stems"]):
                continue
            gcno = os.path.join(objdir, stem + ".gcno")
            if os.path.exists(gcno) and not os.path.exists(gcda[:-5] + ".gcno"):
                os.symlink(gcno, gcda[:-5] + ".gcno")
            tasks.append((key, gcda))
    ran, code = {}, set()
    with concurrent.futures.ThreadPoolExecutor(JOBS) as pool:
        for (key, _), lines in zip(tasks, pool.map(lambda t: gcov_lines(t[1], os.path.join(tree, "tests", "host")), tasks)):
            for where, count in lines.items():
                code.add(where)
                if count > 0:
                    ran.setdefault(where, set()).add(key)
                    # (how much of each file each test ran: the tests most about a file are tried first)
                    SPREAD[(where[0], key)] = SPREAD.get((where[0], key), 0) + 1
    # a line that is no code of its own (a string continued from the line before, a #define): the code line before it
    out = {}
    for src, n in wanted["lines"]:
        k = n
        while k > 0 and (src, k) not in code:
            k -= 1
        out[(src, n)] = ran.get((src, k), set())
    return out


def job_command(key, plan_lines, build, shots):
    """How to run one job of the coverage pass again (in tests/host)."""
    if ":" in key and key.split(":")[0].endswith(".py") and " " not in key:
        suite, test = key.split(":", 1)
        # (the arguments the suite ran with: ui_wired's pictures' folder, the drive suites' image; a drive test ran
        # on both images, its key is one: the FAT16 one)
        extra = {"ui_wired.py": [shots], "drive_save_tests.py": ["%s/drive-work/fat16.img" % build]}.get(suite, [])
        return ["python3", "-I", "par.py", "--jobs", "1", suite] + extra + [test]
    return key.replace("./build/", "./%s/" % build).replace("build/drive-work", "%s/drive-work" % build)


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    muts = read_list(sys.argv[1])
    only = set(sys.argv[3:])
    if only:
        muts = [m for m in muts if m["id"] in only]
    work = os.path.realpath(sys.argv[2])
    log = os.path.join(work, "log.txt")
    env = dict(os.environ)
    tree = os.path.join(work, "gpsp")
    if not os.path.isdir(tree):
        tree = copy_tree(work)
    host = os.path.join(tree, "tests", "host")
    t0 = time.time()
    for m in muts:
        text = open(os.path.join(tree, m["file"])).read()
        if m["old"] is None or m["new"] is None or text.count(m["old"]) != 1:
            sys.exit("%s: its text is in %s %d times (must be once)" % (m["id"], m["file"], text.count(m["old"] or "\0")))
        m["line"] = text[:text.index(m["old"])].count("\n") + 1
        line = text.split("\n")[m["line"] - 1]
        if line.lstrip().startswith("#define"):   # (a constant, or a string kept in a #define)
            name = line.split()[1]
            m["uses"] = [i + 1 for i, l in enumerate(text.split("\n"))
                         if re.search(r"\b%s\b" % re.escape(name), l) and not l.lstrip().startswith("#define")]
    # ---- the coverage pass ----
    if not os.path.exists(os.path.join(work, "cov.done")):
        print("coverage pass: building with --coverage ...", flush=True)
        cenv = dict(env, SANFLAGS="--coverage")   # (every make of the pass: the drive images' make links drive_tests too)
        if sh("make -s -j%d BUILD=build" % JOBS, host, cenv, log) or \
                sh(["sh", "drive_tests.sh", "--images"], host, dict(cenv, GPSP_TEST_BUILD="build"), log):
            sys.exit("the coverage build failed (%s)" % log)
        rc = run_suites(tree, work, "build", cenv, log, cov=os.path.join(work, "cov"))
        print("coverage pass: %s (%.0f s)" % (rc, time.time() - t0), flush=True)
        keys = {}
        for line in open(os.path.join(work, "cov.jobs")):
            k = json.loads(line)["key"]
            keys[re.sub(r"[^A-Za-z0-9_.-]+", "_", k)[:120]] = k
        json.dump(keys, open(os.path.join(work, "cov.keys"), "w"))
        open(os.path.join(work, "cov.done"), "w").close()
    wanted = {"stems": set(os.path.splitext(os.path.basename(m["file"]))[0] for m in muts),
              "lines": set((os.path.basename(m["file"]), n) for m in muts for n in [m["line"]] + m.get("uses", []))}
    ran = coverage(work, tree, "build", wanted)
    seconds = {}
    for line in open(os.path.join(work, "cov.jobs")):
        r = json.loads(line)
        seconds[r["key"]] = r["wall"]
    # ---- the mutations, one at a time, in a build of their own ----
    shots = os.path.join(work, "mshots")
    # (the drive tests' program too, and the coverage pass's drive images: the same data)
    if sh("make -s -j%d BUILD=build-mut all build-mut/drive_tests" % JOBS, host, env, log):
        sys.exit("the plain build failed (%s)" % log)
    if not os.path.exists(os.path.join(host, "build-mut", "drive-work")):
        os.symlink(os.path.join(host, "build", "drive-work"), os.path.join(host, "build-mut", "drive-work"))
    results = []
    # MUTANTS_EXTRA="ID=SUITE.py:TEST,...;ID=...": tests to run for a mutation besides the ones the coverage pass
    # found (tests added since that pass: what catches a mutation now that nothing caught before)
    extra = {}
    for part in os.environ.get("MUTANTS_EXTRA", "").split(";"):
        if "=" in part:
            ident, keys = part.split("=", 1)
            extra.setdefault(ident.strip(), set()).update(k.strip() for k in keys.split(",") if k.strip())

    def covering(m):
        src = os.path.basename(m["file"])
        if m["id"] in extra:
            return set(extra[m["id"]]) | covering_found(m, src)
        return covering_found(m, src)

    def covering_found(m, src):
        if "uses" not in m:
            return ran.get((src, m["line"]), set())
        # (a #define runs nowhere itself: the tests that ran a line using its name)
        out = set()
        for n in m["uses"]:
            out |= ran.get((src, n), set())
        return out

    # the control: each test that will be run again passes on the plain build (one that doesn't can't judge)
    e = dict(env, GPSP_TEST_BUILD="build-mut", GPSP_TEST_WORK=os.path.join(work, "w", "mut"))
    keys = sorted(set(k for m in muts for k in covering(m)))
    kept = os.path.join(work, "control.json")
    control = json.load(open(kept)) if os.path.exists(kept) else {}
    todo = [k for k in keys if k not in control]
    with concurrent.futures.ThreadPoolExecutor(JOBS) as pool:
        control.update(zip(todo, pool.map(lambda k: sh(job_command(k, None, "build-mut", shots), host, e, None), todo)))
    json.dump(control, open(kept, "w"))
    control = {k: control[k] for k in keys}
    bad = sorted(k for k, rc in control.items() if rc)
    print("control: %d tests run again, %d fail without a mutation (left out): %s" % (len(keys), len(bad), bad), flush=True)
    for m in muts:
        path = os.path.join(tree, m["file"])
        original = open(path).read()
        src = os.path.basename(m["file"])
        jobs = sorted((k for k in covering(m) if k not in bad),
                      key=lambda k: (k not in extra.get(m["id"], ()), -SPREAD.get((src, k), 0), seconds.get(k, 1e9)))
        # MUTANTS_MAX (default 60): that many of them, MUTANTS_EXTRA's and the ones that ran the most of the file first (a constant
        # every run uses is run by every test: a sample; the table says how many ran of how many)
        ran_of = len(jobs)
        jobs = jobs[:int(os.environ.get("MUTANTS_MAX", "60"))]
        verdict, by = "not caught", ""
        t = time.time()
        try:
            open(path, "w").write(original.replace(m["old"], m["new"], 1))
            if sh("make -s -j%d BUILD=build-mut all build-mut/drive_tests" % JOBS, host, env, log):
                verdict, by = "caught", "the build"
            elif not jobs:
                by = "no test runs its line"
            else:
                with concurrent.futures.ThreadPoolExecutor(JOBS) as pool:
                    futures = {pool.submit(sh, job_command(k, None, "build-mut", shots), host, e, None): k for k in jobs}
                    for f in concurrent.futures.as_completed(futures):
                        if f.result() != 0:
                            verdict, by = "caught", futures[f]
                            for g in futures:
                                g.cancel()
                            break
                if verdict != "caught":
                    by = "%d test(s) ran its line, none failed%s" % (len(jobs), " (the %d most about its file of %d)" % (len(jobs), ran_of)
                                                                     if ran_of > len(jobs) else "")
        finally:
            open(path, "w").write(original)
            os.utime(path)
        results.append((m, verdict, by, len(jobs), time.time() - t))
        print("%-4s %-10s %-26s line %-5d %-10s %s (%.0f s)" % (m["id"], m["kind"], m["file"], m["line"], verdict, by,
                                                               time.time() - t), flush=True)
    caught = sum(1 for r in results if r[1] == "caught")
    with open(os.path.join(work, "results.txt"), "w") as f:
        for m, verdict, by, n, s in results:
            f.write("%s\t%s\t%s\t%d\t%s\t%d\t%s\n" % (m["id"], m["kind"], m["file"], m["line"], verdict, n, by))
    print("%d mutations, %d caught, %d not caught (%.0f s)" % (len(results), caught, len(results) - caught,
                                                              time.time() - t0))
    return 0


if __name__ == "__main__":
    sys.exit(main())

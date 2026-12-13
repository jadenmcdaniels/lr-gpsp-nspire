#!/usr/bin/env python3
"""Controllers' input latency on the simulated calculator (r19-lat,
nspire_latency.h): the controllers' stand-ins stamp each report when the
controller sends it (host_usbpad.c "pad reports hc MS PHASE": a USB
controller's interrupt IN endpoint as the OS serves it, one repeating
transfer; host_bt.c "bt reports MS PHASE": a Bluetooth pad's reports through
the dongle's queued transfers), nspire_input.c's mark beside each game
frame's key read records the first read that had each one
(host_latency.c: out/latency.txt). Each case runs twice:
GPSP_HOST_LATENCY=before (the paths as they were: no window at the
emulation's end for a USB controller, no read-ahead of the Bluetooth
port) and as built.

 - bluetooth, bluetooth_ff: a report that came at least 1 ms before a read is
   in that read (before: in the next one's); the read-ahead once a game
   frame at most, normal play and fast forward;
 - usb, usb_ff: a report fetched during the emulation is taken at its end
   (before: left behind the read's poll, for the next read): the longest
   wait a frame in normal play (the glue's poll gap and a game frame in fast
   forward), the driver's ring dropping no more than before;
 - sound: with a pad connected and headphones streaming, the same sound
   handed to the headphones at the same times both ways (each frame's
   write: when, how many frames), nothing late.

    latency_tests.py [NAME...]   all tests, or the ones named
    latency_tests.py --table     the measured table only"""

import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import host_tests as H  # noqa: E402
import pad_tests as P  # noqa: E402

BT_H = os.path.join(os.environ.get("BT_DIR", os.path.join(HERE, "..", "..", "..", "nspire-bt")), "include",
                    "nspire_bt.h")
TESTS = []
FRAME_MS = 1000.0 / 60
TABLE = []


def load(run):
    """(reads [(frame, t)], reports {src: [(stamp, frame, t)]}) from out/latency.txt"""
    reads, reps = [], {"usb": [], "bt": []}
    path = os.path.join(run.out, "latency.txt")
    if not os.path.exists(path):
        return reads, reps
    for line in open(path):
        w = line.split()
        if w[0] == "read":
            reads.append((int(w[1]), float(w[2])))
        elif w[0] == "rep":
            reps[w[1]].append((float(w[3]), int(w[4]), float(w[5])))
    return reads, reps


def measure(run, src, settle=1.5):
    """The reports sent from settle s after the first until 0.5 s before the
    last: their delays to the read that had them (ms), the reports no read
    had, and the least X for which every report sent at least X ms before a
    read was in that read (the read before the one that had it, less its stamp)."""
    reads, reps = load(run)
    rs = reps[src]
    if not rs or len(reads) < 2:
        return None
    t0, t1 = rs[0][0] + settle, rs[-1][0] - 0.5
    times = [t for _, t in reads]
    delays, lost, need, frames = [], 0, 0.0, []
    for stamp, frame, at in rs:
        if not t0 <= stamp <= t1:
            continue
        if not frame:
            lost += 1
            continue
        delays.append((at - stamp) * 1000)
        # the reads after the stamp, before the one that had it
        first_after = next((i for i, t in enumerate(times) if t >= stamp), None)
        if first_after is None:
            continue
        used = next(i for i, (f, _) in enumerate(reads) if f == frame)
        frames.append(used - first_after)
        if used > first_after:
            need = max(need, (times[used - 1] - stamp) * 1000)
    gaps = [(b - a) * 1000 for a, b in zip(times, times[1:]) if t0 <= a <= t1]
    delays.sort()
    return {"n": len(delays), "lost": lost, "median": statistics.median(delays), "mean": statistics.mean(delays),
            "p90": delays[int(len(delays) * 0.9)], "worst": delays[-1], "best": delays[0], "need": need,
            "late_reads": max(frames), "reads_per_s": 1000.0 / statistics.mean(gaps) if gaps else 0}


def both(name, script, src, files=None, env=None):
    out = {}
    for mode in ("before", "after"):
        e = dict(env or {})
        e["GPSP_HOST_LATENCY"] = mode
        r = H.Run("lat_%s_%s" % (name, mode), files=files).run(script, env=e)
        out[mode] = (r, measure(r, src))
    for mode in ("before", "after"):
        m = out[mode][1]
        if m:
            if "--table" in sys.argv:
                TABLE.append((name, mode, m))   # (only then: par.py runs each test apart and merges no globals)
            print("  %-12s %-6s %4d reports: delay median %5.1f ms, mean %5.1f, p90 %5.1f, worst %5.1f; every report "
                  "%4.1f ms before a read in it; %.1f reads a second" % (name, mode, m["n"], m["median"], m["mean"],
                                                                        m["p90"], m["worst"], m["need"], m["reads_per_s"]))
    return out


FF_ON = "press F\nwait 1\n"
# a game frame's emulation: 6 ms (a CX II's lighter games; normal play waits the rest of the 16.7 ms)
COST = "cost frame 6\n"


def bt_script(ff=False, extra=""):
    return (COST + P.START_GAME + "bt dongle in\nwait 2\n" + extra + "bt reports 7.5 0.9\n"
            "bt pad in dualsense DualSense Wireless Controller\nwait 1\n" + (FF_ON if ff else "") + "wait 5\nquit\n")


def usb_script(ms="4", ff=False):
    return (COST + P.START_GAME + "pad port 1\nwait 1\npad reports hc %s 1.3\npad in xinput\nwait 1\n" % ms +
            (FF_ON if ff else "") + "wait 5\npad stat\nquit\n")


def hc_line(run):
    lines = [s for t, s in P.pad_log(run) if s.startswith("hc: ")]
    return lines[-1] if lines else ""


def ahead_line(run):
    lines = [s for t, s in P.pad_log(run) if s.startswith("bt read ahead")]
    return lines[-1] if lines else ""


def check_bt(name, out, ff):
    b, a = out["before"][1], out["after"][1]
    if not H.check(b is not None and a is not None, "%s: reports measured both ways" % name):
        return
    H.check(a["lost"] == 0 and b["lost"] == 0, "%s: every report reached a read (lost: %d before, %d after)" %
            (name, b["lost"], a["lost"]))
    # the read-ahead: a report that came at least 1 ms before a read is in that read
    H.check(a["need"] <= 1.0, "%s: a report 1 ms before a read is in it: %.1f ms needed" % (name, a["need"]))
    H.check(b["need"] > 1.0, "%s, before: a report 1 ms before a read was not always in it (%.1f ms needed)" %
            (name, b["need"]))
    H.check(a["worst"] <= FRAME_MS + 1.0, "%s: the longest wait a frame at the most: %.1f ms" % (name, a["worst"]))
    H.check(a["median"] <= b["median"] - (FRAME_MS - 2 if not ff else 3),
            "%s: typical delay %.1f -> %.1f ms" % (name, b["median"], a["median"]))
    # once a game frame at the most (the reads counted by the mark)
    reads, _ = load(out["after"][0])
    # (2026-12-12) the glue's own count of its read-ahead at the keys (host_bt.c counts every read of the port: the
    # latch at the vertical blank and the frame's wait about once a ms read it too)
    g = glue_counts(out["after"][0])
    calls = g.get("ahead", -1)
    H.check(0 < calls <= len(reads), "%s: read ahead at the keys %d times in %d game frames' reads (once a frame at "
            "most)" % (name, calls, len(reads)))


def test_bluetooth():
    """A Bluetooth pad's reports, normal play: read ahead at each frame's
    keys (a frame sooner), once a frame."""
    check_bt("bluetooth", both("bt", bt_script(), "bt"), False)


def test_bluetooth_ff():
    """The same in fast forward (3x: once a game frame, not more)."""
    out = both("bt_ff", bt_script(ff=True), "bt", files={"gpsp_qol.cfg.tns": H.owner_config()})
    check_bt("bluetooth, fast forward", out, True)
    a = out["after"][1]
    H.check(a is not None and a["reads_per_s"] > 80, "fast forward: %.1f game frames a second" %
            (a["reads_per_s"] if a else 0))


def glue_counts(run):
    """(2026-12-12) the Bluetooth glue's exit line: {"ahead", "vbl", "wait"}: its port reads at the keys, at the
    vertical blank and in the frames' waits"""
    import re
    pat = re.compile(r"read ahead at the keys (\d+) times, \d+ reports; at the vertical blank (\d+) times, \d+ "
                     r"reports; in the frames' waits (\d+) times")
    for root, _, files in os.walk(run.dir):
        for f in files:
            try:
                m = pat.search(open(os.path.join(root, f), errors="replace").read())
            except OSError:
                m = None
            if m:
                return {"ahead": int(m.group(1)), "vbl": int(m.group(2)), "wait": int(m.group(3))}
    return {}


def press_delay(run, n=4000):
    """(2026-12-05) A button pressed at an even spread of times: (median, worst) ms to the first game read whose
    report shows it (the first report fetched at or after the press, and the read that had it)"""
    _, reps = load(run)
    rs = sorted((stamp, at) for stamp, frame, at in reps["usb"] if frame)
    if len(rs) < 10:
        return None
    t0, t1 = rs[0][0] + 1.5, rs[-1][0] - 0.5
    stamps = [r[0] for r in rs]
    import bisect
    d = []
    for k in range(n):
        t = t0 + (t1 - t0) * (k + 0.5) / n
        i = bisect.bisect_left(stamps, t)
        if i >= len(rs):
            continue
        d.append((min(r[1] for r in rs[i:i + 6]) - t) * 1000)
    d.sort()
    return statistics.median(d), d[-1]


def drops(run):
    """the driver's ring's drops (host_usbpad.c "pad stat": more than two reports between two polls)"""
    words = hc_line(run).split()
    return int(words[words.index("dropped") - 1]) if "dropped" in words else -1


def check_usb(name, out, ff):
    b, a = out["before"][1], out["after"][1]
    if not H.check(b is not None and a is not None, "%s: reports measured both ways" % name):
        return
    H.check(a["lost"] == 0, "%s: every report reached a read (%d lost)" % (name, a["lost"]))
    # normal play: a frame at the most; fast forward: the glue's poll gap (1/80 s) and a game frame (6 ms)
    bound = FRAME_MS + 0.5 if not ff else 1000.0 / 80 + 6 + 3
    H.check(a["worst"] <= bound, "%s: the longest wait %.1f ms (%.1f at the most; before %.1f)" %
            (name, a["worst"], bound, b["worst"]))
    H.check(b["worst"] > bound + 2, "%s, before: a report waited longer: %.1f ms" % (name, b["worst"]))
    if not ff:
        H.check(a["late_reads"] <= 1, "%s: a report is in the first or the second read after it (%d)" %
                (name, a["late_reads"]))
    H.check(a["median"] < b["median"] - (3 if not ff else 12), "%s: typical delay %.1f -> %.1f ms" %
            (name, b["median"], a["median"]))
    d0, d1 = drops(out["before"][0]), drops(out["after"][0])
    # (2026-12-05) the frame's wait opens a window an endpoint interval or so before the read (nspire_latency.c
    # tail window): the report fetched after the last read and the one fetched for this read both come before
    # the poll, so the ring (two) lets an older one go about once a poll; the newest is always the one taken, and
    # the two kept are under ~5 ms apart (no press is that short)
    reads, _ = load(out["after"][0])
    secs = (reads[-1][1] - reads[0][1]) if len(reads) > 1 else 1.0
    polls = secs * min(80.0, len(reads) / secs)
    H.check(0 <= d1 <= max(d0 * 1.05 + 2, polls * 1.05),
            "%s: the driver's ring lets at most one older report go a poll (%d, before %d, %.0f polls)" %
            (name, d1, d0, polls))
    p0, p1 = press_delay(out["before"][0]), press_delay(out["after"][0])
    if p0 and p1:
        print("  %-12s a press to the game's read: median %.1f -> %.1f ms, worst %.1f -> %.1f" %
              (name, p0[0], p1[0], p0[1], p1[1]))
        if not ff:
            H.check(p1[0] <= 13.0 and p1[1] <= FRAME_MS + 7,
                    "%s: a press reaches the game's read in %.1f ms typically, %.1f at worst" % (name, p1[0], p1[1]))


def test_usb():
    """A USB controller (interval 4 ms), normal play: the report fetched
    during the emulation taken at its end, not left behind the read's poll."""
    check_usb("usb", both("usb", usb_script(), "usb"), False)


def test_usb_ff():
    """Fast forward with 6 ms game frames and a 4 ms USB endpoint."""
    out = both("usb_ff", usb_script(ff=True), "usb", files={"gpsp_qol.cfg.tns": H.owner_config()})
    check_usb("usb, fast forward", out, True)
    with open(P.USBPAD_H) as header:
        samples_between_ticks = "usbpad_poll_input(" in header.read()
    if samples_between_ticks:
        m = out["after"][1]
        H.check(m and m["need"] <= 1.0 and m["p90"] <= 7.0 and m["worst"] <= 11.0,
                "a queued USB report reaches the next game frame even between driver ticks: %s" % m)


def audio_writes(run):
    return [s for t, s in P.pad_log(run) if s.startswith("bt audio write") or s.startswith("bt audio frame at")]


def same_writes(w0, w1, slack_ms=0.2):
    """(2026-12-11) the same writes, each at the same time give or take slack_ms (the late latch's moment of
    interrupts at the vertical blank moves the next frame's sound by microseconds): the first differing pair, or None"""
    import re
    if len(w0) != len(w1):
        return ("count", len(w0), len(w1))
    num = re.compile(r"at (\d+\.\d+)")
    for a, b in zip(w0, w1):
        ta, tb = num.search(a), num.search(b)
        if num.sub("at T", a) != num.sub("at T", b):
            return (a, b)
        if ta and tb and abs(float(ta.group(1)) - float(tb.group(1))) * 1000 > slack_ms:
            return (a, b)
    return None


def test_sound():
    """A Bluetooth pad and headphones streaming: the read-ahead leaves the
    sound alone: the same writes to the headphones at the same times both
    ways (the library's own test, nspire-bt test_glue poll_input, has the
    media packets themselves the same on the real BTstack, no underrun)."""
    out = both("sound", bt_script(extra="bt headphones in WH-1000XM4\nwait 1\n"), "bt",
               env={"GPSP_HOST_BT_AUDIO_LOG": "1"})
    w0, w1 = audio_writes(out["before"][0]), audio_writes(out["after"][0])
    H.check(len(w0) > 200, "sound: the headphones' frames handed over (%d)" % len(w0))
    H.check(same_writes(w0, w1) is None, "sound: the same writes at the same times both ways, within 0.2 ms (%d "
            "and %d; first differing: %s)" % (len(w0), len(w1), same_writes(w0, w1)))
    a = out["after"][1]
    H.check(a is not None and a["need"] <= 1.0, "sound: the pad's reports read ahead meanwhile (%.1f ms needed)" %
            (a["need"] if a else -1))
    H.check(not any("underrun" in s or "late" in s for s in w1), "sound: nothing late")


def load_vbl(run):
    """{frame: t} of each game frame's vertical blank (host_latency.c "vbl")"""
    v = {}
    path = os.path.join(run.out, "latency.txt")
    if os.path.exists(path):
        for line in open(path):
            w = line.split()
            if w[0] == "vbl":
                v[int(w[1])] = float(w[2])
    return v


def game_sees(run, src, n=4000):
    """(2026-12-11) A button pressed at an even spread of times: (median, p90, worst) ms to the vertical blank
    whose KEYINPUT shows it (the first report sent at or after the press; the frame that first had it, its
    vertical blank: where a game reads the buttons)"""
    import bisect
    _, reps = load(run)
    vbl = load_vbl(run)
    rs = sorted((stamp, vbl[frame]) for stamp, frame, at in reps[src] if frame and frame in vbl)
    if len(rs) < 10:
        return None
    t0, t1 = rs[0][0] + 1.5, rs[-1][0] - 0.5
    stamps = [r[0] for r in rs]
    d = []
    for k in range(n):
        t = t0 + (t1 - t0) * (k + 0.5) / n
        i = bisect.bisect_left(stamps, t)
        if i >= len(rs):
            continue
        d.append((min(r[1] for r in rs[i:i + 6]) - t) * 1000)
    d.sort()
    return statistics.median(d), d[int(len(d) * 0.9)], d[-1]


def check_vblank(name, script, src, bound_median, bound_worst):
    env = {"GPSP_HOST_VBLANK": "1"}
    out = both(name, script, src, env=env)
    e = dict(env, GPSP_HOST_LATENCY="after", GPSP_HOST_LATCH="0", GPSP_HOST_WAIT_LOOK="0")
    rel = H.Run("lat_%s_release" % name).run(script, env=e)
    p0, pr, p1 = game_sees(out["before"][0], src), game_sees(rel, src), game_sees(out["after"][0], src)
    if not H.check(p0 is not None and pr is not None and p1 is not None, "%s: presses measured three ways" % name):
        return
    print("  %-12s a press to the game seeing it (r19-lat before / 8ccdf7c / latch): median %.1f / %.1f / %.1f ms, "
          "p90 %.1f / %.1f / %.1f, worst %.1f / %.1f / %.1f" %
          (name, p0[0], pr[0], p1[0], p0[1], pr[1], p1[1], p0[2], pr[2], p1[2]))
    H.check(p1[0] <= pr[0] - 4, "%s: the latch at the vertical blank: typical %.1f -> %.1f ms" % (name, pr[0], p1[0]))
    H.check(p1[2] <= pr[2], "%s: never later than without it: worst %.1f -> %.1f ms" % (name, pr[2], p1[2]))
    H.check(p1[0] <= bound_median and p1[2] <= bound_worst,
            "%s: a press seen in %.1f ms typically (%.1f at most), %.1f at worst (%.1f at most)" %
            (name, p1[0], bound_median, p1[2], bound_worst))
    a = out["after"][1]
    H.check(a is not None and a["lost"] == 0, "%s: every report reached a read" % name)
    return out


def test_vblank_usb():
    """(2026-12-11) A USB controller (interval 4 ms), the emulation's time up to line 160 before the vertical
    blank: the buttons latched again there, where the game reads them."""
    check_vblank("vbl_usb", usb_script(), "usb", 12.0, FRAME_MS + 6)


def test_vblank_usb_8ms():
    """The same with an 8 ms endpoint (8BitDo pads in their wired mode)."""
    check_vblank("vbl_usb8", usb_script("8"), "usb", 14.5, FRAME_MS + 16)


def test_vblank_bt():
    """A Bluetooth pad polled every 7.5 ms: its reports read again at the vertical blank."""
    out = check_vblank("vbl_bt", bt_script(), "bt", 13.5, FRAME_MS + 10)
    if out:
        import re
        reads, _ = load(out["after"][0])
        m = None
        for root, _, files in os.walk(out["after"][0].dir):
            for f in files:
                try:
                    m = m or re.search(r"at the vertical blank (\d+) times, (\d+) reports", open(os.path.join(root, f),
                                                                                              errors="replace").read())
                except OSError:
                    pass
        n = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
        H.check(0 < n[0] <= len(reads) and n[1] > 0, "vbl_bt: the latch read the dongle's port once a frame at most, "
                "with reports: %d times in %d frames, %d reports" % (n[0], len(reads), n[1]))


def test_vblank_bt_sound():
    """A Bluetooth pad and headphones streaming, the emulation split at the vertical blank: the same writes to the
    headphones at the same times both ways."""
    out = both("vbl_sound", bt_script(extra="bt headphones in WH-1000XM4\nwait 1\n"), "bt",
               env={"GPSP_HOST_BT_AUDIO_LOG": "1", "GPSP_HOST_VBLANK": "1"})
    w0, w1 = audio_writes(out["before"][0]), audio_writes(out["after"][0])
    H.check(len(w0) > 200 and same_writes(w0, w1) is None, "vbl_sound: the same writes at the same times both "
            "ways, within 0.2 ms (%d and %d; first differing: %s)" % (len(w0), len(w1), same_writes(w0, w1)))


TAPS = "".join("tap Pad_Up\nwait 0.%d\n" % (17 + k % 7) for k in range(40))


def meter_lines(run, src):
    """(2026-12-12) the pad log's "latency P1 (SRC): ..." lines (nspire_input.c's meter), as dicts"""
    import re
    pat = re.compile(r"latency P1 \(%s\): (\d+) reports/s, every ([\d.]+) ms \(longest gap ([\d.]+)\); gpSP looks "
                     r"every ([\d.]+) ms \(longest ([\d.]+)\); (?:no presses|(\d+) presses: the game had each "
                     r"([\d.]+) ms after gpSP \(longest ([\d.]+)\); a press to the game ~([\d.]+) ms)" % src)
    out = []
    text = []
    for root, _, files in os.walk(run.dir):
        if "gpsp_pad.txt.tns" in files:
            text += open(os.path.join(root, "gpsp_pad.txt.tns"), errors="replace").read().splitlines()
    for line in text:
        m = pat.search(line)
        if m:
            g = m.groups()
            out.append({"rate": int(g[0]), "gap": float(g[1]), "look": float(g[3]), "look_max": float(g[4]),
                        "presses": int(g[5] or 0), "took": float(g[6] or 0), "took_max": float(g[7] or 0),
                        "est": float(g[8] or 0), "line": line})
    return out


def check_meter(name, script, src, rate_lo, rate_hi):
    r = H.Run("lat_%s" % name).run(script, env={"GPSP_HOST_VBLANK": "1"})
    lines = meter_lines(r, src)
    for m in lines:
        print("  %s" % m["line"].strip()[:330])
    if not H.check(lines, "%s: a latency line for the controller in the pad log" % name):
        return
    m = lines[0]
    H.check(rate_lo <= m["rate"] <= rate_hi, "%s: %d reports a second (%d-%d sent)" % (name, m["rate"], rate_lo, rate_hi))
    H.check(m["presses"] >= 15, "%s: the presses counted: %d" % (name, m["presses"]))
    H.check(0 < m["look"] <= 2.5, "%s: gpSP looks every %.1f ms in play (the frame's wait about once a ms)" %
            (name, m["look"]))
    H.check(m["took_max"] <= FRAME_MS + 1, "%s: the game had each press within a frame of gpSP: longest %.1f ms" %
            (name, m["took_max"]))
    H.check(0 < m["est"] <= 20, "%s: a press to the game estimated at %.1f ms" % (name, m["est"]))


def test_meter_bt():
    """(2026-12-12) The latency meter's line for a Bluetooth pad (7.5 ms reports), 12 s of presses."""
    check_meter("meter_bt", COST + P.START_GAME + "bt dongle in\nwait 2\nbt reports 7.5 0.9\n"
                "bt pad in dualsense DualSense Wireless Controller\nwait 1\n" + TAPS + "wait 1\nquit\n", "Bluetooth",
                120, 140)


def test_meter_usb():
    """(2026-12-12) The same for a USB controller (4 ms endpoint)."""
    check_meter("meter_usb", COST + P.START_GAME + "pad port 1\nwait 1\npad reports hc 4 1.3\npad in xinput\n"
                "wait 1\n" + TAPS + "wait 1\nquit\n", "USB", 200, 260)


TESTS += [test_bluetooth, test_bluetooth_ff, test_usb, test_usb_ff, test_sound, test_vblank_usb, test_vblank_usb_8ms,
          test_vblank_bt, test_vblank_bt_sound, test_meter_bt, test_meter_usb]


def main():
    args = sys.argv[1:]
    table = "--table" in args
    wanted = [a for a in args if a != "--table"]
    have_bt = os.path.exists(BT_H)
    for t in TESTS:
        if wanted and t.__name__[5:] not in wanted:
            continue
        if not have_bt and ("bluetooth" in t.__name__ or "sound" in t.__name__):
            print("%s: skipped (no %s)" % (t.__name__, os.path.normpath(BT_H)))
            continue
        print(t.__name__[5:])
        t()
    if table:
        print("case          mode    reports  median  mean   p90  worst  (ms from the report's stamp to the read that had it)")
        for name, mode, m in TABLE:
            print("%-13s %-7s %7d %7.1f %5.1f %5.1f %6.1f" % (name, mode, m["n"], m["median"], m["mean"], m["p90"],
                                                              m["worst"]))
    print("latency tests: %d checks, %d failed" % (H.checks, len(H.failures)))
    return 1 if H.failures else 0


if __name__ == "__main__":
    sys.exit(main())

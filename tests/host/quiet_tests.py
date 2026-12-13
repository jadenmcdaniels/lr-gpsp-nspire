#!/usr/bin/env python3
"""r19-quiet: storage writes kept away from the moments the OS's USB stack is
setting a device up (nspire_usbquiet.h), on the simulated calculator. gpsp-host's
report counts every storage call while gpSP runs (writes and appends, removes,
renames, opens to write) and those made while the USB tree was busy
(busy_file_calls, busy_file_call_list; the legacy marker is counted separately
as busy_marker_writes):

 - a hub whose port is in transition (a device on it the OS takes a while to
   set up): no storage call meanwhile;
 - a Bluetooth dongle between its attach and WORKING, and 2 s after: none;
 - a device offered and not judged yet (the pad glue's try in flight): none;
 - what waited is written once the tree is quiet, none of it lost: the pad
   log's try, the link log's lines, the Bluetooth live log's bring-up;
 - a save state asked for in the busy time waits (a word on the message line),
   then is written whole (it loads); one asked for while the tree stays busy
   goes ahead after 10 s, and the link log says so;
 - no marker writes during a transition; old markers remain readable at startup.

    quiet_tests.py [NAME...]      all tests, or the ones named

The runs are host_tests.py's, in build/host_tests/quiet_*."""

import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import host_tests as H  # noqa: E402
import pad_tests as P  # noqa: E402

MARK = "gpsp_usb_busy.txt.tns"
MARK_PREV = "gpsp_usb_busy_prev.txt.tns"
WAIT_TEXT = "Waiting for USB to settle..."
LAST_RUN = "the last run stopped while the USB tree was busy"
TESTS = []


def busy_calls(run):
    return int(run.report.get("busy_file_calls", "-1")), run.report.get("busy_file_call_list", "?")


def quiet_counts(run):
    m = re.match(r"busy (\d+) marks (\d+) busy_writes (\d+) forced (\d+)", run.report.get("usb_quiet", ""))
    H.check(m is not None, "the report has the rule's counts: %s" % run.report.get("usb_quiet"))
    return [int(x) for x in m.groups()] if m else [0, 0, 0, 0]


def quiet_lines(run):
    return [l for l in P.link_log(run) if l.startswith("usb quiet:")]


def osd(run):
    return [(t, text[4:]) for t, text in P.pad_log(run) if text.startswith("osd ")]


def ended(run, script):
    """A run that stops where the script says crash (no exit, no report): its files as it left them."""
    proc = run.start(script)
    proc.communicate(timeout=H.HANG)
    return run


BEFORE = {"GPSP_HOST_QUIET_OFF": "1"}   # (gpsp-host: writes as before the rule; its busy times still counted)


def before(name, script, what):
    """The same run as before the rule: it writes in the busy time (what the test above guards against)."""
    b = H.Run(name + "_before").run(script, env=BEFORE)
    n, calls = busy_calls(b)
    H.check(n > 0, "%s, as before the rule: storage calls in the busy time: %d (%s)" % (what, n, calls[:300]))


def read(path):
    return open(path, errors="replace").read() if os.path.exists(path) else ""


def test_hub_port_in_transition():
    """A drive plugged into a hub the OS takes ~60 of its task runs to set up (its port connected, no device made of
    it yet, the OS's "a hub port changed" flag up), then offered and judged not a controller: not one storage call
    from the first sign until the tree has been quiet again; what waited (the
    pad log's try, the link log's lines) written after."""
    script = P.START_GAME + """pad hub in
wait 5
pad hubslow 60
pad in drive
wait 10
quit
"""
    r = H.Run("quiet_hub").run(script)
    before("quiet_hub", script, "hub port in transition")
    n, calls = busy_calls(r)
    busy, marks, writes, forced = quiet_counts(r)
    H.check(n == 0, "hub port in transition: no storage call while the tree is busy: %d (%s)" % (n, calls))
    H.check(busy >= 2 and marks == 0 and int(r.report.get("busy_marker_writes", 0)) == 0,
            "hub: no marker writes during the transitions: busy %d marks %d" % (busy, marks))
    lines = quiet_lines(r)
    H.check(any("waited meanwhile:" in l and "pad log" in l for l in lines),
            "hub: the pad log's try waited (said as the tree is quiet again): %s" % lines)
    pad = read(r.save("gpsp_pad.txt.tns"))
    H.check("try ended" in pad and "the device is not a controller" in pad,
            "hub: the try's end that waited is in the pad log written after: %s" % pad[:200])
    H.check(not os.path.exists(r.save(MARK)), "hub: the marker gone once the tree is quiet")


TESTS.append(test_hub_port_in_transition)


def test_dongle_bringup():
    """A Bluetooth dongle on a hub whose bring-up takes 3 s: from its attach to 2 s after WORKING not one storage
    call (the live log, its markers, the link log all wait); the busy time lasts that long; the live log's
    bring-up lines are written after, all of them (a run that stops later still has them)."""
    script = P.START_GAME + """pad hub in
wait 5
bt dongle in 3
bt startup
wait 8
quit
"""
    r = H.Run("quiet_dongle").run(script)
    before("quiet_dongle", script, "dongle between attach and WORKING + 2 s")
    n, calls = busy_calls(r)
    H.check(n == 0, "dongle: no storage call between its attach and 2 s after WORKING: %d (%s)" % (n, calls))
    lines = quiet_lines(r)
    span = [int(m.group(1)) for l in lines for m in [re.search(r"quiet again after (\d+) ms \(the Bluetooth", l)] if m]
    H.check(span and span[0] >= 4900, "dongle: busy from the attach to WORKING + 2 s (3 s + 2 s): %s" % lines)
    H.check(any("Bluetooth markers" in l or "Bluetooth live log" in l for l in lines),
            "dongle: its markers or live log waited: %s" % lines)
    e = ended(H.Run("quiet_dongle_stop"), P.START_GAME + """pad hub in
wait 5
bt dongle in 3
bt startup
wait 8
crash
""")
    live = read(e.save("gpsp_bt_live.txt.tns"))
    H.check("hci: state WORKING" in live and "bt start: step 1" in live,
            "dongle: the bring-up's lines that waited are in the live log written once quiet: %s" % live[-400:])
    H.check(not os.path.exists(e.save(MARK)), "dongle: no marker left once quiet")


TESTS.append(test_dongle_bringup)


def test_try_in_flight():
    """A drive straight on the adapter: its come-up, its offer, the pad glue's try until its verdict (not a
    controller): no storage call meanwhile; the link log's lines of it written after."""
    script = P.START_GAME + """wait 2
pad in drive
wait 8
quit
"""
    r = H.Run("quiet_try").run(script)
    before("quiet_try", script, "try in flight")
    n, calls = busy_calls(r)
    busy = quiet_counts(r)[0]
    H.check(busy >= 1, "try: a busy time seen: %d" % busy)
    H.check(n == 0, "try in flight: no storage call until its verdict and the quiet after: %d (%s)" % (n, calls))
    log = P.link_log(r)
    H.check(any("try ended" in l for l in log) and any("waited meanwhile: " in l and "link log" in l for l in log),
            "try: the link log's lines waited and were written: %s" % quiet_lines(r))


TESTS.append(test_try_in_flight)


def test_save_waits():
    """A save state asked for while the dongle starts: the state is taken at once, its file waits for the quiet
    (the message line says so), then is written whole: it loads, and no storage call was made in the busy time."""
    script = P.START_GAME + """pad hub in
wait 5
bt dongle in 3
wait 0.5
press S
wait 8
press L
wait 2
quit
"""
    r = H.Run("quiet_save").run(script)
    before("quiet_save", script, "save state in the busy time")
    n, calls = busy_calls(r)
    H.check(n == 0, "save: no storage call while busy, the save's included: %d (%s)" % (n, calls))
    said = osd(r)
    saved = [t for t, x in said if x.startswith("Saved to slot")]
    attach = [t for t, x in P.pad_log(r) if x.startswith("bt script: dongle in")]
    H.check(any(x == WAIT_TEXT for _, x in said), "save: the message line says it waits: %s" % said)
    H.check(saved and attach and saved[0] >= attach[0] + 4.9,
            "save: written once the tree is quiet (WORKING + 2 s): saved %s, dongle in %s" % (saved, attach))
    H.check(any(x.startswith("Loaded slot") for _, x in said), "save: the state that waited loads: %s" % said)
    H.check(quiet_counts(r)[3] == 0, "save: nothing went ahead after the wait")


TESTS.append(test_save_waits)


def test_save_goes_ahead():
    """A save state asked for while the dongle takes 20 s to start: it goes ahead after 10 s (the link log says so,
    and the link log says so."""
    r = H.Run("quiet_save_long_exit").run(P.START_GAME + """pad hub in
wait 5
bt dongle in 20
wait 1
press S
wait 12
quit
""")
    log = P.link_log(r)
    H.check(any("a save state went ahead after waiting" in l for l in log), "save long: said in the link log: %s" %
            [l for l in log if "usb quiet" in l])
    H.check(quiet_counts(r)[3] == 1, "save long: one act went ahead: %s" % r.report.get("usb_quiet"))
    said = [x for _, x in osd(r)]
    H.check(any(x.startswith("Saved to slot") for x in said), "save long: it was saved: %s" % said)


TESTS.append(test_save_goes_ahead)


def test_marker_and_next_start():
    """A crash during a transition must not create a marker or overwrite an older one."""
    e = ended(H.Run("quiet_mark"), P.START_GAME + """pad hub in
wait 5
bt dongle in 30
wait 3
crash
""")
    H.check(not os.path.exists(e.save(MARK)), "mark: no marker written during a busy transition")
    n = H.Run("quiet_mark_next", reuse=e).run(P.START_GAME + "wait 1\nquit\n")
    H.check(not any(LAST_RUN in l for l in P.link_log(n)), "mark: no fabricated prior-run evidence")

    old = H.Run("quiet_legacy_marker")
    os.makedirs(os.path.dirname(old.save(MARK)), exist_ok=True)
    with open(old.save(MARK), "w") as f:
        f.write("gpSP: the USB tree busy from 12 ms: a port changed\n")
    old.run(P.START_GAME + "wait 1\nquit\n")
    H.check(os.path.exists(old.save(MARK_PREV)) and not os.path.exists(old.save(MARK)),
            "mark: an old marker is preserved at startup")
    H.check(any("the marker itself was written" in l for l in P.link_log(old)),
            "mark: the old marker is not claimed to be a write-free period")


TESTS.append(test_marker_and_next_start)


def test_dongle_unplug_held():
    """Pulling a dongle while a controller button is held makes no marker write."""
    r = H.Run("quiet_dongle_unplug_held").run(P.START_GAME + """pad hub in
wait 5
bt dongle in
wait 3
bt pad in dualsense DualSense Wireless Controller
wait 3
hold Pad_A
wait 0.2
bt dongle out
wait 0.2
peek gone 4000130:2
release Pad_A
wait 6
quit
""")
    n, calls = busy_calls(r)
    H.check(n == 0 and int(r.report.get("busy_marker_writes", 0)) == 0,
            "unplug while held: no storage calls while busy: %d (%s)" % (n, calls))
    H.check(P.p1(r, "gone") == "none", "unplug while held: key released")


TESTS.append(test_dongle_unplug_held)


def gone_span(run, words):
    """The busy time a departure began, from the link log's 'quiet again after N ms (WORDS ...)' line."""
    return [int(m.group(1)) for l in quiet_lines(run)
            for m in [re.search(r"quiet again after (\d+) ms \(" + re.escape(words), l)] if m]


def test_dongle_pulled_from_adapter():
    """(2026-12-02, the CX II's freeze on 70e9ce2) The TP-Link straight on the adapter, Bluetooth on, then pulled:
    not one storage call for QUIET_GONE_MS (5 s) after it (before: the live log 0-2 s after, the pad log 0.24 s
    after, then the freeze); what waited (the live log's 'dongle unplugged' lines) written after."""
    script = P.START_GAME + """wait 2
bt dongle in
wait 6
bt dongle out
wait 8
quit
"""
    r = H.Run("quiet_dongle_pulled").run(script)
    before("quiet_dongle_pulled", script, "the dongle pulled from the adapter")
    n, calls = busy_calls(r)
    H.check(n == 0, "dongle pulled: no storage call in the 5 s after it: %d (%s)" % (n, calls))
    span = gone_span(r, "the Bluetooth dongle left")
    H.check(span and span[0] >= 4900, "dongle pulled: busy 5 s from the pull: %s" % quiet_lines(r))
    H.check(any("Bluetooth live log" in l for l in quiet_lines(r)),
            "dongle pulled: the live log waited: %s" % quiet_lines(r))


TESTS.append(test_dongle_pulled_from_adapter)


def test_device_pulled_from_adapter():
    """A USB drive straight on the adapter (no hub), taken out: its wires empty, storage waits 5 s after it."""
    script = P.START_GAME + """wait 2
pad in drive
wait 10
pad out drive
wait 8
quit
"""
    r = H.Run("quiet_device_pulled").run(script)
    n, calls = busy_calls(r)
    H.check(n == 0, "device pulled: no storage call in the 5 s after it: %d (%s)" % (n, calls))
    span = gone_span(r, "a device left the adapter's port")
    H.check(span and span[0] >= 4900, "device pulled: busy 5 s from the pull: %s" % quiet_lines(r))


TESTS.append(test_device_pulled_from_adapter)


def test_quit_after_pull():
    """The player's quit 1 s after a controller was pulled from the adapter: the quit waits out the rest of the
    departure's 5 s (the link log says how long), then exits as ever, gpSP gone by itself, nothing written before."""
    r = H.Run("quiet_quit_after_pull").run(P.START_GAME + """pad in xinput
wait 1
pad out
wait 1
press Q
wait 7
note after
quit
""")
    H.check("after" not in r.notes, "quit after a pull: gpSP quit by itself")
    waited = [int(m.group(1)) for l in P.link_log(r) for m in [re.search(r"the quit waited (\d+) ms", l)] if m]
    H.check(waited and 3000 <= waited[0] <= 5000, "quit after a pull: waited the rest of the 5 s: %s" % waited)
    n, calls = busy_calls(r)
    H.check(n == 0, "quit after a pull: no storage call before the wait ended: %d (%s)" % (n, calls))


TESTS.append(test_quit_after_pull)


def test_dock_reset_leaves_logs():
    """(2026-12-03) A run on a dock: the Bluetooth dongle and the sound adapter on a hub, Bluetooth's page,
    a connect; the calculator reset by itself, and the run left no file of its own. The live log never wrote while
    the sound adapter was in (R11t), whether or not the game's sound played. Now the logs wait only while the game's
    sound plays through the adapter, and the live log writes while the player does Bluetooth (a search, a connect
    they asked for): a run that stops there has the live log with the attempt, the pad log and the link log."""
    import bt_tests as B
    dock = P.START_GAME + """wait 5
pad hub power self
pad hub in
wait 2
pad in sound
wait 1
bt dongle in
wait 4
bt near pad Pro Controller
"""
    e = ended(H.Run("quiet_dock_reset"), dock + B.to_bluetooth() + """wait 6
press down
wait 0.3
press enter
wait 30
crash
""")
    live = read(e.save("gpsp_bt_live.txt.tns"))
    H.check("the player's attempts" in live and "attempt " in live,
            "dock reset: the live log holds the player's connect: %s" % live[-400:])
    H.check("hci: state WORKING" in live, "dock reset: ... and the dongle's bring-up: %s" % live[-400:])
    H.check(os.path.exists(e.save("gpsp_pad.txt.tns")), "dock reset: the pad log was written")
    link = read(e.save("gpsp_link.txt.tns"))
    H.check("toast: Bluetooth on" in link, "dock reset: the link log has the lines up to Bluetooth on: %s" % link[-300:])
    # R11t stays for the game's sound: playing with the adapter in, a Bluetooth pad's comings and goings write nothing
    play = dock + """bt pad in
wait 2
bt pad out 1
wait 2
bt pad in
wait 2
bt pad out 1
wait 2
"""
    r = ended(H.Run("quiet_dock_play"), play + "crash\n")
    H.check(not os.path.exists(r.save("gpsp_bt_live.txt.tns")),
            "dock, the game's sound playing: no live write for the pads (a run stopped there has no live log)")
    # ... and the menu, where no sound plays, writes what waited (an exit's menu here; the exit then removes it)
    r = H.Run("quiet_dock_play_menu").run(play + B.QUIT)
    H.check(B.live_writes(r) >= 1, "dock, the menu after play: the live log written: %d" % B.live_writes(r))


TESTS.append(test_dock_reset_leaves_logs)


def main():
    if not os.path.exists(P.USBPAD_H):
        print("quiet tests skipped: no %s (gpsp-host has no pads)" % os.path.normpath(P.USBPAD_H))
        return 0
    wanted = sys.argv[1:]
    os.makedirs(H.WORK, exist_ok=True)
    for test in TESTS:
        name = test.__name__[5:]
        if wanted and name not in wanted:
            continue
        print(name)
        test()
    print("quiet: %d checks, %d failed" % (H.checks, len(H.failures)))
    return 1 if H.failures else 0


if __name__ == "__main__":
    sys.exit(main())

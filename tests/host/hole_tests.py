#!/usr/bin/env python3
"""Tests for what tests/mutants.py found no suite catching (a mutation of the frontend that every PC test still
passed): each one says which mutation it is for.

    hole_tests.py [NAME...]     all tests, or the ones named

The runs are host_tests.py's (its Run, check and helpers), in its work folder."""

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import host_tests as H  # noqa: E402

START = "wait 1\npress enter\nwait 1.5\n"   # the list's first game started
QUIT = "press Q\nwait 1\nquit\n"


def test_all_slots_used():
    """M10 (nspire_host_main.c): New slot per save with all 1000 slots taken: the save key says so, and nothing is
    written over (no slot's file changes)."""
    a = H.Run("hole_slots")
    a.run(START + "press S\nwait 1\n" + QUIT)
    b = H.Run("hole_slots_full", reuse=a)
    first = b.save("Pattern.gba0.svs.tns")
    H.check(os.path.exists(first), "1000 slots: one state saved to begin with: %s" % sorted(os.listdir(os.path.dirname(first))))
    for n in range(1, 1000):   # (the quit's state is slot 2; the rest the same file a thousand times: no room taken)
        if not os.path.exists(b.save("Pattern.gba%d.svs.tns" % n)):
            os.link(first, b.save("Pattern.gba%d.svs.tns" % n))
    before = os.stat(first).st_mtime_ns
    b.run(START + "press S\nwait 1\n" + QUIT)
    said = H.osd_toasts(b)
    H.check("All 1000 slots are used" in said, "1000 slots: the save key says all 1000 slots are used: %s" % said)
    H.check(not [t for t in said if t.startswith("Saved")], "1000 slots: and saves nothing: %s" % said)
    H.check(os.stat(b.save("Pattern.gba0.svs.tns")).st_mtime_ns == before and
            not os.path.exists(b.save("Pattern.gba1000.svs.tns")), "1000 slots: no slot written over, none past 999")


def texts(r):
    """The texts a run drew (GPSP_HOST_TEXTS: nspire_ui.c's hook), each once, in the order first drawn."""
    path = os.path.join(r.out, "texts.txt")
    return [l.rstrip("\n").split(" ", 1)[1] for l in open(path, encoding="utf-8", errors="replace")] if os.path.exists(path) else []


TEXTS = {"GPSP_HOST_TEXTS": "1"}


def test_saves_page_words():
    """M05, M06 (nspire_save_manager.c): a state picked on the paused menu's SAVES: the band says D Delete; D asks
    "Delete slot 1?" with "No, keep it" first and Delete second; esc: nothing deleted."""
    r = H.Run("hole_saves_words")
    r.run(START + "press S\nwait 1\npress menu\nwait 0.8\n" + H.saves_tile(0) + "wait 0.5\npress D\nwait 0.6\nshot asked\n"
          "press esc\nwait 0.5\npress esc\nwait 0.3\npress esc\nwait 0.3\n" + QUIT, env=TEXTS)
    t = texts(r)
    H.check("D" in t and "Delete" in t, "saves page: a state picked, the band says D Delete: %s" % t)
    H.check(r.notes["asked"]["ui"] == "dialog:0" and "DELETE SLOT 1?" in t and "NO, KEEP IT" in t and "DELETE" in t,
            "saves page: D asks Delete slot 1?, No, keep it first, Delete second: %s %s" % (r.notes["asked"]["ui"], t))
    H.check("Nothing deleted." in t and os.path.exists(r.save("Pattern.gba0.svs.tns")), "saves page: esc: nothing deleted: %s" % t)


def test_rom_manager_words():
    """M07, M08 (nspire_rom_manager.c): the ROM manager says each game's kind (GBA, then GBZ once made one) and
    what it is doing (Compressing 1/1: the file, its share), then what it did."""
    r = H.Run("hole_rom_words", roms=("Alpha", "Bravo"))
    r.run("wait 1\n" + H.NO_GAME_ROM_MANAGER + "press C\nwait 1\npress esc\nwait 0.3\npress esc\nwait 0.5\nquit\n", env=TEXTS)
    t = texts(r)
    H.check(any(x.startswith("GBA 1 KB") for x in t), "rom manager: a .gba's kind GBA: %s" % t)
    H.check(any(x.startswith("Compressing 1/1: Alpha.gba.tns") for x in t), "rom manager: C says Compressing 1/1 and the file: %s" % t)
    H.check(any(x.startswith("GBZ 1 KB") for x in t) and any(x.startswith("Compressed 1:") for x in t) and
            os.path.exists(r.file("Alpha.gbz.tns")), "rom manager: then its kind GBZ, and Compressed 1: %s" % t)


def test_cheats_not_supported():
    """M13 (nspire_cheats.c): a code the engine can't run is left out, and the Cheats page's band says where the
    codes are from and how many are not supported."""
    codes = H.GOOD[:3] + [("Bad", "ZZZZZZZZ+0000", "false")]
    r = H.cheat_calc("hole_cheats", [("gba", "Pattern.cht.tns", H.cht_text(codes))])
    r.run(H.START_GAME + H.OPEN_CHEATS + "shot page\n" + H.LEAVE_CHEATS + QUIT, env=TEXTS)
    t = texts(r)
    H.check("From the calculator. 1 not supported." in t, "cheats: the band: from the calculator, 1 not supported: %s" % t)


def drive_image(path, folders, files):
    """A small FAT16 drive image with these folders and files (name: bytes), as drive_tests.sh makes its own."""
    with open(path, "wb") as f:
        f.truncate(32 * 1024 * 1024)
    subprocess.run(["mkfs.vfat", "-F", "16", path], check=True, stdout=subprocess.DEVNULL)
    env = dict(os.environ, MTOOLS_SKIP_CHECK="1")
    for d in folders:
        subprocess.run(["mmd", "-i", path, "::/" + d], check=True, env=env)
    for name, data in files.items():
        src = path + ".part"
        with open(src, "wb") as f:
            f.write(data)
        subprocess.run(["mcopy", "-i", path, src, "::/" + name], check=True, env=env)
        os.remove(src)


def test_drive_empty_folder():
    """M09 (nspire_drive_page.c): a folder on the drive with no game and no folder in it: the drive's page says so."""
    r = H.Run("hole_drive_empty", roms=("Local",))
    img = os.path.join(r.dir, "drive.img")
    game = open(r.file("Local.gba.tns"), "rb").read()
    drive_image(img, ["GAMES", "GAMES/Empty"], {"GAMES/Game.gba": game})
    # u: the drive's page (GAMES/), enter: GAMES (its folder first), enter: the empty one
    r.run("wait 1\npress u\nwait 1\npress enter\nwait 1\npress enter\nwait 1\nshot empty\nquit\n",
          env=dict(TEXTS, GPSP_USB_IMAGE=img))
    t = texts(r)
    H.check("No GBA games or folders here" in t, "drive: an empty folder: No GBA games or folders here: %s" % t)


def test_rom_buffer_clamped():
    """A settings file's ROM buffer under 2 MB is taken as 2, over 32 as 32 (and kept so in the settings gpSP writes
    back). (M21, M22 change nspire_config.c's clamp alone: the same clamp in nspire_stubs.c and gui.c still makes 2
    and 32, so they are not caught, by this either: this pins what the three make together.)"""
    for asked, want in ((1, 2), (0, 2), (33, 32), (64, 32), (8, 8)):
        cfg = H.owner_config()
        cfg[31] = asked
        r = H.Run("hole_rombuf_%d" % asked, files={"gpsp_qol.cfg.tns": cfg})
        r.run(START + QUIT)
        kept = H.read_words(r.save("gpsp.cfg.tns")) if os.path.exists(r.save("gpsp.cfg.tns")) else []
        H.check(len(kept) > 31 and kept[31] == want, "ROM buffer %d MB in the settings: taken as %d: %s" %
                (asked, want, kept[31] if len(kept) > 31 else kept))


TESTS = [test_all_slots_used, test_saves_page_words, test_rom_manager_words, test_cheats_not_supported,
         test_drive_empty_folder, test_rom_buffer_clamped]


def main():
    wanted = sys.argv[1:]
    os.makedirs(H.WORK, exist_ok=True)
    for test in TESTS:
        name = test.__name__[5:]
        if wanted and name not in wanted:
            continue
        print(name)
        test()
    print("%d checks, %d failed" % (H.checks, len(H.failures)))
    return 1 if H.failures else 0


if __name__ == "__main__":
    sys.exit(main())

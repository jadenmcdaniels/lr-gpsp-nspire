/* Screen brightness on the CX II and the older CX (nspire_brightness.c).
 *
 * The setting is 0 for the calculator's own brightness (gpSP leaves the
 * backlight alone), or a level from 1 (dimmest) to 20 (brightest). The
 * calculator's own brightness comes back when gpSP closes. */
#ifndef NSPIRE_BRIGHTNESS_H
#define NSPIRE_BRIGHTNESS_H

#define BRIGHTNESS_LEVELS 20

extern u32 nspire_brightness;

/* At startup, before anything changes the backlight: notes the
 * calculator's own brightness. */
void nspire_brightness_init(void);
/* Sets the backlight for the setting (the menu calls it on every change). */
void nspire_brightness_apply(void);
/* The hotkeys: one level brighter (+1) or dimmer (-1), from the level shown
 * now; shows "Brightness 14/20". */
void nspire_brightness_step(int delta);
/* The calculator's own brightness back (gpSP is closing). */
void nspire_brightness_restore(void);
/* (2026-12-04) A level of gpSP's whose register something else wrote: put back, counted, said in the link log.
 * Called each frame and each menu pass (a register read every 250 ms). */
void nspire_brightness_watch(void);
u32 nspire_brightness_watch_changes(void);

/* For the speed test's file: what the backlight register read at start. */
void nspire_brightness_report(char *text, u32 size);

/* A level kept by a build with ten levels (0..10), as one of twenty (0..20). */
u32 nspire_brightness_from_ten(u32 old_level);

/* The backlight register value for a level, and the level nearest a value. */
u32 nspire_brightness_value(u32 level);
u32 nspire_brightness_level(u32 value);
/* The same for an older CX's register (0x11A dimmest to 0x1CE brightest). */
u32 nspire_brightness_cx_value(u32 level);
u32 nspire_brightness_cx_level(u32 value);

#endif

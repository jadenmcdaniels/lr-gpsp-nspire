/* Controllers' input latency (r19-lat, nspire_latency.c): from a report a
 * controller sends to the game frame whose key read has it.
 *
 *  - nspire_input_latency_mark: beside the game frame's key read
 *    (nspire_input.c keys_poll), for every source at once. On the PC
 *    (gpsp-host) each report the controllers' stand-ins stamped when they
 *    sent it is recorded with the first game frame whose read had it, and
 *    how long after its stamp (tests/host/host_latency.c: out/latency.txt).
 *    Nothing on the calculator (the macro is empty).
 *  - nspire_latency_wired_window: at the frame's emulation end
 *    (nspire_frameskip.c, NSPIRE_OSP_PRESENT) while a USB controller is in:
 *    the CPU's interrupts on for a moment, as the pad glue's window at the
 *    key read. A controller has one interrupt IN transfer on its pipe, which
 *    the OS queues again in that transfer's completion, so between two
 *    windows one report is fetched, the first after the last window: the
 *    glue's window at the read (after the driver's poll there) left the
 *    report fetched after it to the next window. This one takes it before the
 *    next read, a frame sooner, and queues the transfer again, so the read's
 *    window takes the one fetched meanwhile. Not while the link has the
 *    port's time, while a USB sound adapter's windows and sleeps serve the
 *    controller, or before the OS's USB is known; and only when the next
 *    read polls the driver (nspire_latency.c GLUE_POLL_GAP: once a frame in
 *    normal play, before every second or third read in fast forward). */
#ifndef NSPIRE_LATENCY_H
#define NSPIRE_LATENCY_H

#include <stdint.h>

enum { NSPIRE_LAT_USB = 1, NSPIRE_LAT_BT = 2, NSPIRE_LAT_PADS = 3 };

#ifdef NSPIRE_HOST
/* sources: NSPIRE_LAT_* bits; frame: the game frame's number (1..), 0 a menu's read */
void nspire_input_latency_mark(unsigned sources, uint32_t frame);
#else
#define nspire_input_latency_mark(sources, frame) ((void)0)
#endif

void nspire_latency_wired_window(void);
/* (2026-12-05) The window moved: none at the emulation's end; the frame's wait opens one NSPIRE_LAT_TAIL_MS before
 * the next read (nspire_latency_tail_lead ticks before the wait's end: the last frame's emulation covers the
 * rest), so that the controller's transfer, queued again there, fetches the state of then; the read opens one
 * right before the glue's poll, which hands that report over. */
#define NSPIRE_LAT_TAIL_MS 5
int nspire_latency_tail_owed(void);
uint32_t nspire_latency_tail_lead(void);
void nspire_latency_tail_window(uint32_t frame_at);
void nspire_latency_frame_start(void);
/* Before each read of the pads' keys (nspire_input.c keys_poll): the window's
 * view of when the pad glue polls its driver. */
void nspire_latency_read(void);
/* The windows above so far (the logs, the PC tests). */
uint32_t nspire_latency_wired_windows(void);

#endif

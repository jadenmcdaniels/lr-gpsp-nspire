/* Controllers' input latency (r19-lat): see nspire_latency.h. Cold (-Os):
 * a few compares and a moment of interrupts a frame while a USB controller
 * is in, nothing otherwise. */
#include "common.h"
#include "nspire.h"
#include "nspire_latency.h"
#include "nspire_os.h"
#include "nspire_link.h"
#include "nspire_usbpad_glue.h"

int nspire_audio_serves_os(void) __attribute__((weak));

static uint32_t wired_windows;
/* Defined by a pad glue whose own window comes before its driver's poll at
 * the read (the same effect as this one, which then steps aside: the two
 * would bring three reports between two polls in fast forward). */
extern const int nspire_usbpad_window_first __attribute__((weak));
/* The pad glue polls its driver at a read at most 80 times a second
 * (nspire_usbpad_glue.c POLL_GAP), and the driver's ring keeps the last two
 * reports: a window here only when the next read is due to poll (the time
 * since the last read that polled, and the last frame's time from here to
 * its read, past the glue's gap), so the ring holds this window's report and
 * the read's own, never three (fast forward's frames come closer than that). */
#define GLUE_POLL_GAP (NSPIRE_TICK_HZ / 80)
static uint32_t poll_at, window_at, to_read;
static int poll_seen, window_seen;
/* (2026-12-05) the tail window: taken since the last read; its lead on the frame's start; the frame's start to
 * its read (the last frame's emulation) */
static int tail_done, frame_seen;
static uint32_t frame_start, emu_est;
#ifdef NSPIRE_HOST
int host_latency_before(void) __attribute__((weak));
#endif

/* (2026-12-05) the window's conditions: a USB controller in, the OS's USB known, the port not the link's, the
 * sound's windows not serving the controller; and not in gpsp-host's "before" comparison */
static int window_wanted(void)
{
#ifdef NSPIRE_HOST
  if (host_latency_before && host_latency_before())
    return 0;   /* (gpsp-host GPSP_HOST_LATENCY=before: the frame loop as it was, for the tests' comparison) */
#endif
  if (&nspire_usbpad_window_first != 0)
    return 0;
  return nspire_usbpad_pads() && nspire_timer_runs() && nspire_os_ready() && nspire_link_state() == LINK_OFF &&
         !link_cable_fast_up() && !(nspire_audio_serves_os && nspire_audio_serves_os());
}

static void window(void)
{
  uint32_t old;
  volatile unsigned spin;

  /* (the pad glue's window: the keypad line off first, the OS's after-time checks after) */
  nspire_os_keypad_keep_off();
  old = nspire_irqs_unmask();
  for (spin = 0; spin < 4; spin++)
    ;   /* (a pending interrupt is taken at the first instruction with them on) */
  nspire_irqs_restore(old);
  nspire_os_after_os_time();
  wired_windows++;
}

void nspire_latency_read(void)
{
  uint32_t now = nspire_ticks();

  if (window_seen)
  {
    to_read = now - window_at;   /* (from the last window to this read) */
    window_seen = 0;
  }
  if (!poll_seen || now - poll_at >= GLUE_POLL_GAP)
  {
    poll_at = now;
    poll_seen = 1;
    /* (2026-12-05) right before the glue's poll: hands the driver the report the transfer fetched since the
     * last window (the tail window's, below: a few ms old) */
    if (window_wanted())
      window();
  }
  if (frame_seen)
  {
    emu_est = now - frame_start;   /* (the frame's emulation: its start to this read) */
    frame_seen = 0;
  }
  tail_done = 0;
}

/* (2026-12-05) the frame's start (its wait's end, nspire_frameskip.c): the emulation to the read measured from it */
void nspire_latency_frame_start(void)
{
  frame_start = nspire_ticks();
  frame_seen = 1;
}

/* (2026-12-05) The emulation's end (NSPIRE_OSP_PRESENT): no window of its own any more (the read's comes right
 * after it); kept for the frame loop's call. */
void nspire_latency_wired_window(void)
{
}

/* (2026-12-05) A window in the frame's wait, NSPIRE_LAT_TAIL_MS before the next read: gpSP reads the keys at a
 * frame's end, before the wait, so the next read comes the next frame's emulation after the wait's end. The
 * controller's one interrupt IN transfer is queued again only in a window, and fetches the controller's state at
 * its next interval slot: the read's window only handed over a report fetched just after the last read's, ~16 ms
 * old (gpsp-host usb: median 12.6 ms from a report to the read that had it). This one queues the transfer an
 * endpoint interval or so before the read (the wait's end less what of NSPIRE_LAT_TAIL_MS the last frame's
 * emulation does not cover); the read's window hands over what it fetched. Two windows a poll, as before. */
int nspire_latency_tail_owed(void)
{
  return !tail_done && window_wanted();
}

uint32_t nspire_latency_tail_lead(void)
{
  uint32_t tail = NSPIRE_LAT_TAIL_MS * (NSPIRE_TICK_HZ / 1000);
  return emu_est < tail ? tail - emu_est : 0;
}

void nspire_latency_tail_window(uint32_t frame_at)
{
  uint32_t now = nspire_ticks();

  if (tail_done)
    return;
  tail_done = 1;
  if (!window_wanted())
    return;
  if (poll_seen && frame_at + emu_est - poll_at < GLUE_POLL_GAP)
    return;   /* (the next read will not poll: fast forward's frames) */
  window_at = now;
  window_seen = 1;
  window();
}

uint32_t nspire_latency_wired_windows(void)
{
  return wired_windows;
}

#ifdef NSPIRE_HOST
/* gpsp-host: the recorder is tests/host/host_latency.c's */
void host_latency_mark(unsigned sources, uint32_t frame) __attribute__((weak));

void nspire_input_latency_mark(unsigned sources, uint32_t frame)
{
  if (host_latency_mark)
    host_latency_mark(sources, frame);
}
#endif

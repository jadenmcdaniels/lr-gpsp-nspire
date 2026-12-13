/* Controllers' input latency on gpsp-host (nspire_latency.h): the
 * controllers' stand-ins (host_usbpad.c "pad reports hc", host_bt.c "bt
 * reports") stamp each report when the controller sends it
 * (host_latency_send) and say which is the newest one gpSP's glue has taken
 * (host_latency_visible: the driver's state published, the library's state
 * or its read-ahead); nspire_input.c's mark beside each game frame's key read
 * (host_latency_mark) gives every report taken since its frame and time.
 * At the exit, out/latency.txt:
 *   read FRAME T            each game frame's key read (T: virtual seconds)
 *   rep SRC SEQ STAMP FRAME T   each report (SRC usb or bt): sent at STAMP,
 *                           first had by FRAME's read at T (0 0: never)
 * tests/host/latency_tests.py reads it. */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include "nspire_latency.h"

double host_hw_now(void);
const char *host_hw_out_dir(void);

#define REPS 40000
#define READS 40000

struct rep
{
  double stamp, at;
  uint32_t frame;
};
static struct rep reps[2][REPS];
static unsigned n_reps[2], first_new[2], visible[2];
static struct
{
  uint32_t frame;
  double at;
} reads[READS];
static unsigned n_reads;
static int registered;
/* (2026-12-11) each game frame's vertical blank (nspire_input_vblank): where the game reads its buttons */
static struct
{
  uint32_t frame;
  double at;
} vbls[READS];
static unsigned n_vbls;

/* GPSP_HOST_LATENCY=before: what r19-lat added to the read left out (the
 * wired controller's window at the emulation's end, Bluetooth's read-ahead
 * in host_bt.c): the paths as they were, measured the same way */
int host_latency_before(void)
{
  static int v = -1;
  if (v < 0)
  {
    const char *e = getenv("GPSP_HOST_LATENCY");
    v = e && !strcmp(e, "before");
  }
  return v;
}

static void write_out(void)
{
  static const char *const name[2] = { "usb", "bt" };
  char path[4200];
  FILE *f;
  unsigned s, i;

  snprintf(path, sizeof(path), "%s/latency.txt", host_hw_out_dir());
  f = fopen(path, "w");
  if (!f)
    return;
  for (i = 0; i < n_reads; i++)
    fprintf(f, "read %u %.6f\n", (unsigned)reads[i].frame, reads[i].at);
  for (i = 0; i < n_vbls; i++)
    fprintf(f, "vbl %u %.6f\n", (unsigned)vbls[i].frame, vbls[i].at);
  for (s = 0; s < 2; s++)
    for (i = 0; i < n_reps[s]; i++)
      fprintf(f, "rep %s %u %.6f %u %.6f\n", name[s], i + 1, reps[s][i].stamp, (unsigned)reps[s][i].frame,
              reps[s][i].at);
  fclose(f);
}

static int src_index(int src)
{
  return src == NSPIRE_LAT_BT ? 1 : 0;
}

/* a report sent at stamp (virtual seconds): its number (1..) */
uint32_t host_latency_send(int src, double stamp)
{
  int s = src_index(src);

  if (!registered)
  {
    registered = 1;
    atexit(write_out);
  }
  if (n_reps[s] >= REPS)
    return 0;
  reps[s][n_reps[s]].stamp = stamp;
  reps[s][n_reps[s]].frame = 0;
  reps[s][n_reps[s]].at = 0;
  return ++n_reps[s];
}

/* the glue now has report seq and every one before it */
void host_latency_visible(int src, uint32_t seq)
{
  int s = src_index(src);

  if (seq > visible[s] && seq <= n_reps[s])
    visible[s] = seq;
}

void host_latency_mark(unsigned sources, uint32_t frame)
{
  double t = host_hw_now();
  int s;

  if (!frame)
    return;
  if (!registered)
  {
    registered = 1;
    atexit(write_out);
  }
  if (n_reads < READS && (!n_reads || reads[n_reads - 1].frame != frame))
  {
    reads[n_reads].frame = frame;
    reads[n_reads++].at = t;
  }
  for (s = 0; s < 2; s++)
  {
    if (!(sources & (s ? NSPIRE_LAT_BT : NSPIRE_LAT_USB)))
      continue;
    for (; first_new[s] < visible[s]; first_new[s]++)
    {
      reps[s][first_new[s]].frame = frame;
      reps[s][first_new[s]].at = t;
    }
  }
}

/* (2026-12-11) a game frame's vertical blank (frame: its read's number; 0 none) */
void host_latency_vblank(uint32_t frame)
{
  if (!frame)
    return;
  if (!registered)
  {
    registered = 1;
    atexit(write_out);
  }
  if (n_vbls < READS && (!n_vbls || vbls[n_vbls - 1].frame != frame))
  {
    vbls[n_vbls].frame = frame;
    vbls[n_vbls++].at = host_hw_now();
  }
}

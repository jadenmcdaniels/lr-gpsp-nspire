/* fast17: every remove(), rename() and rmdir() of gpSP's goes through
 * these (the Makefile's -Wl,--wrap=remove,--wrap=rename,--wrap=rmdir), so
 * the OS's file list is known stale or not at exit without reading the
 * saves folder again (nspire_paths.h nspire_file_gone). The PC's tests do
 * the same in host_hw.c's wrappers. */

#include <stdio.h>
#include <string.h>

#include "nspire_paths.h"
#include "nspire_usbquiet.h"

int __real_remove(const char *path);
FILE *__real_fopen(const char *path, const char *mode);
int __real_rename(const char *from, const char *to);
int __real_rmdir(const char *path);

/* (r19-quiet) a file opened to write, as every write's first call: counted
 * when made while the USB tree is busy (nspire_usbquiet.h: the next start
 * then says whether any write was made in a busy time that ended in a stop) */
FILE *__wrap_fopen(const char *path, const char *mode)
{
  if (mode[0] == 'w' || mode[0] == 'a' || strchr(mode, '+'))
  {
    nspire_usb_quiet_file_call("write", path);
    if (mode[0] != 'r')
      nspire_file_made(path);   /* (a .tns made outside the saves folder: not in the OS's list; "r+" makes none) */
  }
  return __real_fopen(path, mode);
}

int __wrap_remove(const char *path)
{
  int r;
  nspire_usb_quiet_file_call("remove", path);
  r = __real_remove(path);
  if (r == 0)
    nspire_file_gone(path);
  return r;
}

int __wrap_rename(const char *from, const char *to)
{
  int r;
  nspire_usb_quiet_file_call("rename", to);
  r = __real_rename(from, to);
  if (r == 0)
  {
    nspire_file_gone(from);
    nspire_file_back(to);   /* (r19-usb-quit) the name renamed onto is there again */
  }
  return r;
}

int __wrap_rmdir(const char *path)
{
  int r = __real_rmdir(path);
  if (r == 0)
    nspire_file_list_touched();   /* a folder gone: the OS shows folders */
  return r;
}

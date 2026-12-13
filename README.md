# lr-gpsp-nspire

To use, transfer the latest 2.0 release on a calculator with ndless installed and click enter on the file to run it.

Standalone [libretro gpsp](https://github.com/libretro/gpsp) for TI-Nspire calculators (CX, CX CAS, CX II, etc.).

**Version 2.0.** Tested on the PC and on a CX CAS and a CX II. [CHANGES.md](CHANGES.md) lists what it does
(and where a Realtek Bluetooth dongle's firmware files go); `docs/ui/r19.txt` describes the menus as they
are now (some sections below describe earlier builds' menus, which r19 replaced).

The GUI and host code come from legacy gpSP; the emulation core is libretro-gpsp, without a libretro frontend.

## Wired controllers and sound

- A wired controller has to be plugged **straight into the OTG adapter**, not into a USB hub. On a hub with no
  power of its own, the calculator's port can't power the hub and a controller (most controllers charge their
  battery from it): the controller connects, then drops a few seconds later.
- That leaves no port for a USB sound adapter, so **for sound and a controller at the same time, use a
  Bluetooth controller**: put the Bluetooth dongle and the USB sound adapter on the hub (or use Bluetooth
  headphones).



## Building

```
git clone --recursive https://github.com/andymcca/lr-gpsp-nspire
cd lr-gpsp-nspire
make
```

`--recursive` brings the libraries in `deps/`: Bluetooth (nspire-bt and BTstack v1.8.3), USB controllers
(nspire-usbpad), USB drives (nspire-usbms), USB sound (nspire-usbaudio) and nspire-usbshim. In a clone
made without it, run `git submodule update --init`. Needs the Ndless toolchain (`nspire-gcc` on PATH).
The program is `gpsp.tns`; install it on the calculator as `_gpSP.tns`. `tests/gate.sh` runs the tests.

## Licences

- gpSP and this port: the GNU General Public License, version 2 (`libretro-gpsp/COPYING`).
- Bluetooth: a build with Bluetooth (the default, from `deps/`, and the
  released program) contains BTstack, copyright BlueKitchen GmbH, under BTstack's own licence, reproduced
  in `docs/licences/BTSTACK-LICENSE.txt`. That licence allows personal, non-commercial use only; a
  build with `BT=0` contains none of it.
- USB drives: FatFs, copyright ChaN, under its own licence (`fatfs/LICENSE.txt` in nspire-usbms).
- The five libraries (nspire-usbpad, nspire-usbms, nspire-usbshim, nspire-usbaudio, nspire-bt) are released
  into the public domain (the Unlicense), apart from the third-party parts each one's README names.
- The menus' type is drawn from IBM Plex Mono, under the SIL Open Font License 1.1 (`docs/fonts/`).

## Releases

Older releases (including v0.5) remain on the [Releases](https://github.com/andymcca/lr-gpsp-nspire/releases) page.

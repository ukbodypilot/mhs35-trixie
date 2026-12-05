# MHS35 3.5" SPI touchscreen on Raspberry Pi OS Trixie, without LCD-show

Setup notes and two small scripts for the common **MHS35 3.5 inch 480x320 SPI display**
(ILI9486 panel, XPT2046 / ADS7846 resistive touch), using the **driver already in the Raspberry Pi
kernel** and the normal Wayland desktop. The vendor's `LCD-show` / `MHS35-show` script is not used.

It covers the things that go wrong:

- **The screen seems frozen.** The clock stops, taps appear to do nothing, then it catches up
  minutes later.
- **Touch lands in the wrong place**, often off by a flipped axis.
- **The picture is sluggish** at the default 24 MHz SPI speed.
- **Landscape or portrait** comes out the other way round from what you expect.

## Tested on

One setup only, so treat other combinations as untested:

| | |
|---|---|
| Board | Raspberry Pi 4 Model B Rev 1.5, 1 GB |
| OS | Raspberry Pi OS (Debian 13 "trixie"), desktop |
| Kernel | 6.18.65+rpt-rpi-v8 |
| Compositor | labwc 0.20.2 |
| Display | MHS35 (not the "B" or IPS variants) |

## Quick start

On the Pi:

```bash
git clone https://github.com/ukbodypilot/mhs35-trixie.git
cd mhs35-trixie
./install.sh              # 64 MHz, landscape
sudo reboot
python3 calibrate.py      # tap nine crosses
sudo reboot
```

If you used `LCD-show` on this card before, restore your original `config.txt` (or reflash) first.

## What it changes

**1. `/boot/firmware/config.txt`** (the original is saved as `config.txt.bak-pre-mhs35`). Keep the
existing `dtoverlay=vc4-kms-v3d` line.

```
dtparam=spi=on
dtoverlay=piscreen,drm,speed=64000000,rotate=0
```

`piscreen` is a stock overlay for a different board with the same panel controller and wiring.
`drm` selects the modern graphics driver (`ili9486`), so the desktop sees an ordinary screen.

**2. `~/.config/kanshi/config`**, the frozen-screen fix:

```
profile {
	output SPI-1 enable mode --custom 480x320@30Hz position 0,0 transform normal
}
```

**3. `/etc/udev/rules.d/99-mhs35-touch.rules`**, written by `calibrate.py` for your panel.

## The frozen screen

`wlr-randr` shows the cause:

```
480x320 px, 0.007000 Hz (preferred, current)
```

The driver reports a refresh rate of about one frame every 143 seconds. On an idle desktop,
programs could sit waiting to redraw: the taskbar clock ran minutes behind and a menu opened by a
tap did not appear. It looks like dead touch or a hung Pi. With a custom 30 Hz mode the clock kept
time through idle periods and menus opened normally.

## Orientation

With the `drm` driver, `rotate=0` was the correct landscape (480x320) on this panel, and
`rotate=90` gave portrait. Use `180` if yours is upside down (`./install.sh 64000000 180`), then
calibrate again.

## SPI speed

Full-screen redraws per second, measured by repainting the whole screen and counting the bytes sent
over SPI:

| `speed=` | Redraws per second | On this panel |
|---|---|---|
| 24000000 (overlay default) | about 6 | worked |
| 48000000 | about 11.5 | clean |
| **64000000** (installer default) | about 16 | clean |
| 84000000 | about 21 | clean in a short test |

Small updates (typing, the pointer) are much quicker than a full redraw. 84 MHz is well beyond what
these boards are normally rated for. If you see speckles or a shifted picture, go back down; SSH
keeps working, and `./install.sh 48000000` changes it.

## Touch calibration

`calibrate.py` shows nine crosses, reads the raw touch values, fits a libinput calibration matrix
and writes the udev rule.

![The calibration screen](calibrate.png)

A stylus or fingernail works best. If a tap misses badly it refuses the
result and asks you to run it again; `--dry-run` prints the rule without writing it. It can be
started from a terminal on the Pi or over SSH while the desktop is logged in.

On my panel the fit left a mean error of about 1.3 px (worst 2.6 px). Before calibration the
vertical axis was upside down.

## Colour

The desktop renders 24-bit colour and the driver sends the panel 16-bit (RGB565), so some banding in
smooth gradients is normal. I compared the vendor overlay's gamma tables with the kernel driver's:
they are identical. Some power and voltage registers differ, which would need a modified driver; I
did not try it.

## Why not LCD-show?

I read the vendor script and did not run it, so this is not a side-by-side comparison. It replaces
`config.txt`, changes X11 and login files, installs its own overlay and is written around older
releases. The stock driver needs two lines and updates with the kernel.

## Undo

```bash
sudo cp /boot/firmware/config.txt.bak-pre-mhs35 /boot/firmware/config.txt   # if nothing else changed since
sudo rm /etc/udev/rules.d/99-mhs35-touch.rules
rm ~/.config/kanshi/config                                                  # if this script created it
sudo reboot
```

## Something to run on it

[radio-gateway's Pi panel](https://github.com/ukbodypilot/radio-gateway/tree/main/tools/pi_panel)
is the 480x320 touch app this screen was set up for.

## Licence

MIT. No warranty; I have one of these displays.

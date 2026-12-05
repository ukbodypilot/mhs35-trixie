#!/bin/sh
# Set up an MHS35 3.5" SPI display on Raspberry Pi OS (desktop) with the stock kernel driver.
#   ./install.sh [spi-speed-hz] [rotate]        defaults: 64000000 0
set -eu
speed=${1:-64000000}
rotate=${2:-0}
case $speed in ''|*[!0-9]*) echo "speed must be a number in Hz" >&2; exit 1;; esac
case $rotate in 0|180) w=480 h=320;; 90|270) w=320 h=480;; *) echo "rotate must be 0, 90, 180 or 270" >&2; exit 1;; esac
config=${CONFIG_TXT:-/boot/firmware/config.txt}
kanshi=$HOME/.config/kanshi/config
mark='# MHS35 3.5in SPI LCD (mhs35-trixie)'

[ -f "$config" ] || { echo "$config not found: is this Raspberry Pi OS?" >&2; exit 1; }
if grep -Eq '^[[:space:]]*dtoverlay=(mhs35|tft35a)' "$config"; then
    echo "$config still loads the vendor (LCD-show) overlay. Restore your original config first." >&2
    exit 1
fi
if grep -Eq '^[[:space:]]*dtoverlay=piscreen' "$config" && ! grep -qF "$mark" "$config"; then
    echo "$config already has a piscreen line that this script did not add. Edit it by hand." >&2
    exit 1
fi

sudo apt-get install -y python3-tk

[ -f "$config.bak-pre-mhs35" ] || sudo cp "$config" "$config.bak-pre-mhs35"
if grep -qF "$mark" "$config"; then
    sudo sed -i "s/^dtoverlay=piscreen,.*/dtoverlay=piscreen,drm,speed=$speed,rotate=$rotate/" "$config"
else
    printf '\n[all]\n%s\ndtparam=spi=on\ndtoverlay=piscreen,drm,speed=%s,rotate=%s\n' \
        "$mark" "$speed" "$rotate" | sudo tee -a "$config" >/dev/null
fi

# The driver reports a 0.007 Hz mode, which leaves idle windows unpainted. Override it.
mkdir -p "$(dirname "$kanshi")"
if [ ! -s "$kanshi" ] || grep -qF "$mark" "$kanshi"; then
    printf '%s\nprofile {\n\toutput SPI-1 enable mode --custom %sx%s@30Hz position 0,0 transform normal\n}\n' \
        "$mark" "$w" "$h" > "$kanshi"
else
    echo "NOTE: $kanshi already has settings, so it was left alone."
    echo "      Add to your profile:  output SPI-1 mode --custom ${w}x${h}@30Hz"
fi

echo "Done. Reboot, then run: python3 calibrate.py"

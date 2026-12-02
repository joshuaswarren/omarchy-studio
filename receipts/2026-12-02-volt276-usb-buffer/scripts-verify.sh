#!/usr/bin/env bash
# Verify the packaged WirePlumber rule: install it as the only omarchy-studio rule, run 64 x 3.
set -euo pipefail
work=$HOME/rtl-work
wpd=$HOME/.config/wireplumber/wireplumber.conf.d
cd "$work"
cp 51-omarchy-studio-proaudio.conf.packaged "$wpd/51-omarchy-studio-proaudio.conf"
if [ -f "$wpd/52-rtl-exp.conf" ]; then mv "$wpd/52-rtl-exp.conf" "$work/last-52-exp.conf"; fi
ls "$wpd"
systemctl --user restart pipewire pipewire-pulse wireplumber
sleep 4
PW_FORCE=0 SIZES=64 RUNS=3 X60=0 ./loopback.sh pw "s1-packaged-$(date -u +%H%M%S)" | sed 's/distinct=\[\([^]]\{0,40\}\)[^]]*\]/[\1]/' | cut -c1-300

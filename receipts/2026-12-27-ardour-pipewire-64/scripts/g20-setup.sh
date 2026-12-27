#!/usr/bin/env bash
# G20 setup on the measurement host. Applies C1..C4 and captures the pre-state. No deletes.
set -euo pipefail

S=/var/tmp/g20-ardour
H="$S/harness"
L="$S/logs"
mkdir -p "$H" "$L" "$S/session"
exec > >(tee -a "$L/00-setup.log") 2>&1

echo "== $(date -u +%FT%TZ) setup start =="
echo "host=$(hostname) kernel=$(uname -r) model=$(tr -d '\0' </proc/device-tree/model)"
echo "boot=$(uptime -s) loadavg=$(cat /proc/loadavg)"

echo "== pre-state =="
wpctl status > "$L/pre-wpctl-status.txt" 2>&1 || true
pw-metadata -n settings > "$L/pre-pw-metadata.txt" 2>&1 || true
timeout 6 pw-top -b -n 2 > "$L/pre-pwtop.txt" 2>&1 || true
SINK_ID=$(wpctl status | awk '/Sinks:/{f=1;next} /Sources:/{f=0} f' | grep -m1 -oE '[0-9]+\.' | tr -d '.')
echo "$SINK_ID" > "$S/sink-id"
echo "SINK_ID=$SINK_ID"
wpctl get-volume "$SINK_ID" | tee "$L/pre-sink-volume.txt"
pacman -Q pipewire pipewire-jack wireplumber ardour omarchy-studio-base linux-aurora alsa-lib > "$L/versions.txt"
if pacman -Q jack-example-tools >/dev/null 2>&1; then pacman -Q jack-example-tools >> "$L/versions.txt"; else echo "jack-example-tools: not installed (pre)" >> "$L/versions.txt"; fi
cat "$L/versions.txt"
echo "-- pipewire thread priorities (pre) --"
ps -L -C pipewire -o pid,tid,rtprio,ni,cls,comm || true
echo "-- governor --"
cat /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor | sort | uniq -c
echo "-- rt limits --"
echo "ulimit -r=$(ulimit -r) ulimit -l=$(ulimit -l)"

echo "== C3 harness copies (sha256 pinned in the entry) =="
cd "$H"
sha256sum loopback.sh xrunc.c 51-omarchy-studio-jack-latency.conf
echo "39af1afc9244895bb0fbcc38e6590e73a3cb3c5034da735fb958ecd9034b140f  loopback.sh" | sha256sum -c -
echo "f1f97404f95c86b10951f5d081566e645168e62eb4f9f22c9ae882697873383f  xrunc.c" | sha256sum -c -
echo "68d6ccea0da02e6b9f769a72d1dc3f3afb19611169f9c6104df9e2c3c24261c1  51-omarchy-studio-jack-latency.conf" | sha256sum -c -

echo "== C4 backup ~/.config/ardour9 =="
cp -a ~/.config/ardour9 "$S/ardour9-config-backup"
ls -laR "$S/ardour9-config-backup"

echo "== C1 install jack-example-tools =="
sudo -n pacman -S --needed --noconfirm jack-example-tools
pacman -Q jack-example-tools
which jack_iodelay jack_lsp jack_connect jack_disconnect jack_thru

echo "== build xrunc =="
CC=$(command -v cc || command -v gcc)
echo "CC=$CC ($($CC --version | head -1))"
"$CC" -O2 -o xrunc xrunc.c -ljack -lm
ls -la xrunc

echo "== C2 stage the JACK drop-in (user level) =="
mkdir -p ~/.config/pipewire/jack.conf.d
install -m644 51-omarchy-studio-jack-latency.conf ~/.config/pipewire/jack.conf.d/51-omarchy-studio-jack-latency.conf
sha256sum ~/.config/pipewire/jack.conf.d/51-omarchy-studio-jack-latency.conf
cat ~/.config/pipewire/jack.conf.d/51-omarchy-studio-jack-latency.conf

echo "== $(date -u +%FT%TZ) setup done =="

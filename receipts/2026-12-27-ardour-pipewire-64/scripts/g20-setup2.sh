#!/usr/bin/env bash
# G20 setup part 2 on studio-host: build xrunc + the pass-through control client, stage C2.
# (Part 1 stopped at the missing jack_thru, after C1 and C4.) No deletes.
set -euo pipefail
S=/var/tmp/g20-ardour
H="$S/harness"
L="$S/logs"
exec > >(tee -a "$L/00-setup.log") 2>&1
echo "== $(date -u +%FT%TZ) setup part 2 =="
cd "$H"
CC=$(command -v cc || command -v gcc)
echo "CC=$CC ($($CC --version | head -1))"
"$CC" -O2 -o xrunc xrunc.c -ljack -lm
"$CC" -O2 -Wall -o thru thru.c -ljack
sha256sum thru.c xrunc thru
ls -la xrunc thru

echo "== C2 stage the JACK drop-in (user level) =="
mkdir -p ~/.config/pipewire/jack.conf.d
install -m644 51-omarchy-studio-jack-latency.conf ~/.config/pipewire/jack.conf.d/51-omarchy-studio-jack-latency.conf
sha256sum ~/.config/pipewire/jack.conf.d/51-omarchy-studio-jack-latency.conf
cat ~/.config/pipewire/jack.conf.d/51-omarchy-studio-jack-latency.conf
echo "== $(date -u +%FT%TZ) setup part 2 done =="

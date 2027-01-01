#!/usr/bin/env bash
set -euo pipefail
S=/var/tmp/g20-ardour32
L="$S/logs"
mkdir -p "$L" "$S/config-backup"
exec > >(tee "$L/00-prestate.log") 2>&1

echo "utc=$(date -u +%Y-%m-%dT%H:%M:%SZ) event=prestate-start"
echo "model=$(tr -d '\0' </proc/device-tree/model 2>/dev/null || echo unknown)"
echo "kernel=$(uname -srvmo)"
echo "loadavg=$(cat /proc/loadavg)"
echo "-- versions --"
pacman -Q pipewire pipewire-jack pipewire-audio wireplumber ardour jack-example-tools qpwgraph linux-aurora alsa-lib 2>&1 || true
echo "-- metadata --"
pw-metadata -n settings 2>&1 | tee "$L/pre-pw-metadata.txt" || true
echo "-- wpctl status --"
wpctl status 2>&1 | tee "$L/pre-wpctl-status.txt" || true
echo "-- pw-top --"
timeout 5 pw-top -b -n 1 2>&1 | tee "$L/pre-pw-top.txt" || true
echo "-- ardour config backup --"
if [ -d "$HOME/.config/ardour9" ]; then
  cp -a "$HOME/.config/ardour9/." "$S/config-backup/"
  find "$S/config-backup" -maxdepth 2 -type f -print -exec sha256sum {} \;
else
  echo "no pre-existing ardour9 config"
fi
echo "utc=$(date -u +%Y-%m-%dT%H:%M:%SZ) event=prestate-complete"

#!/usr/bin/env bash
# Benchmark environment facts for receipts (issue #2): kernel, PipeWire /
# WirePlumber versions, audio interfaces, and the running clock. Commit the
# output at the top of every benchmark receipt so runs are comparable.
# Usage: env.sh  — prints an RFC822-style block; missing tools read "n/a".
set -u

kv() { printf '%-18s %s\n' "$1:" "$2"; }

kv kernel "$(uname -srmo 2>/dev/null || echo n/a)"
pw_ver=$(pipewire --version 2>/dev/null | awk '/Compiled/{print $3}' | head -1)
kv pipewire "${pw_ver:-n/a}"
wp_ver=$(wireplumber --version 2>/dev/null | awk '{print $3}' | head -1)
kv wireplumber "${wp_ver:-n/a}"
ifaces=$(awk -F'[][]' 'NR>1 && $2 != "" {printf "%s ", $2}' /proc/asound/cards 2>/dev/null)
kv interfaces "${ifaces:-n/a}"
kv governor "$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null || echo n/a)"

if command -v pw-metadata > /dev/null 2>&1; then
  meta=$(timeout 5 pw-metadata -n settings 2>/dev/null)
  kv quantum "$(printf '%s' "$meta" | sed -n 's/.*clock\.quantum = \([0-9]*\).*/\1/p' | tail -1 || echo n/a)"
  kv rate "$(printf '%s' "$meta" | sed -n 's/.*clock\.rate = \([0-9]*\).*/\1/p' | tail -1 || echo n/a)"
else
  kv quantum n/a
  kv rate n/a
fi

#!/usr/bin/env bash
# Benchmark environment facts for receipts (issue #2): kernel, PipeWire /
# WirePlumber versions, audio interfaces, and the running clock. Commit the
# output at the top of every benchmark receipt so runs are comparable.
# Usage: env.sh  — prints an RFC822-style block; missing tools read "n/a".
set -u

kv() { printf '%-18s %s\n' "$1:" "$2"; }

kv kernel "$(uname -srmo 2>/dev/null || echo n/a)"
# Both daemons print `<argv0>`, `Compiled with lib<name> X`, `Linked with lib<name> X`.
# The version is the last word; prefer the library the daemon actually runs with.
lib_ver() { awk '/^Linked with/ { l = $NF } /^Compiled with/ { c = $NF } END { print (l != "" ? l : c) }'; }
pw_ver=$(pipewire --version 2>/dev/null | lib_ver)
kv pipewire "${pw_ver:-n/a}"
wp_ver=$(wireplumber --version 2>/dev/null | lib_ver)
kv wireplumber "${wp_ver:-n/a}"
ifaces=$(awk -F'[][]' 'NR>1 && $2 != "" {printf "%s ", $2}' /proc/asound/cards 2>/dev/null)
kv interfaces "${ifaces:-n/a}"
kv governor "$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null || echo n/a)"

# pw-metadata prints `update: id:0 key:'clock.quantum' value:'64' type:''`.
PW_METADATA=${PW_METADATA:-pw-metadata -n settings}
if command -v ${PW_METADATA%% *} > /dev/null 2>&1; then
  meta=$(timeout 5 $PW_METADATA 2>/dev/null)
  quantum=$(printf '%s' "$meta" | sed -n "s/.*key:'clock\.quantum' value:'\([0-9]*\)'.*/\1/p" | tail -1)
  rate=$(printf '%s' "$meta" | sed -n "s/.*key:'clock\.rate' value:'\([0-9]*\)'.*/\1/p" | tail -1)
  kv quantum "${quantum:-n/a}"
  kv rate "${rate:-n/a}"
else
  kv quantum n/a
  kv rate n/a
fi

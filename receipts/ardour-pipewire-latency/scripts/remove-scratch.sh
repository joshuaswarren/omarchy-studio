#!/usr/bin/env bash
set -euo pipefail
S=/var/tmp/g20-ardour32
L="$S/logs/timestamped-log.txt"

# guarded removal of this experiment's own scratch directory only
case "$S" in /var/tmp/g20-ardour32) ;; *) echo "REFUSE: unexpected scratch path $S"; exit 4 ;; esac
[ -f "$S/ardour.pid" ] || { echo "REFUSE: marker file missing, not my scratch"; exit 4; }
[ -d "$S/harness" ] || { echo "REFUSE: harness dir missing, unexpected layout"; exit 4; }

echo "utc=$(date -u +%Y-%m-%dT%H:%M:%SZ) event=scratch-remove-begin files=$(find "$S" -type f | wc -l)"
echo "deletion list:"
find "$S" -maxdepth 2 -mindepth 1 | sort | sed 's/^/  /'
rm -r -- "$S"
echo "utc=$(date -u +%Y-%m-%dT%H:%M:%SZ) event=scratch-removed"

# final host state
if pgrep -a -x ardour-9.10.0; then echo "WARNING: ardour still running"; else echo "no ardour process"; fi
if pgrep -a -x qpwgraph; then echo "WARNING: qpwgraph still running"; else echo "no qpwgraph process"; fi
if pgrep -a -x jack_iodelay; then echo "WARNING: jack_iodelay still running"; else echo "no jack_iodelay process"; fi
pw-metadata -n settings | grep -E "clock.(force-quantum|force-rate|quantum|rate)"
ls -la ~/.config/ardour9

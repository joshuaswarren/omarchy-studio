#!/usr/bin/env bash
# One guarded measurement row: kernel-log marks around the ABBA ladder.
#
#   run-row.sh            (run from the staged repo tree; ABBA_OUT overrides the output dir,
#                          ABBA_LOAD=N runs N CPU spinners in app.slice during every soak, default 0)
#
# Output (under ABBA_OUT, default $TMPDIR/live-abba-<UTC stamp>): ladder/ (legs.txt, legs.json),
# dmesg-delta.txt (kernel log lines added during the row). The row fails if the ladder exits
# non-zero or the delta holds an oops-class line.
set -u
repo=$(cd "$(dirname "$0")/../../.." && pwd)
out=${ABBA_OUT:-${TMPDIR:-/tmp}/live-abba-$(date -u +%Y%m%dT%H%M%SZ)}
mkdir -p "$out"
before=$(sudo -n dmesg | wc -l)
LIVE_ABBA_XRUNC=${LIVE_ABBA_XRUNC:-$repo/benchmarks/rtl/xrunc} \
  bash "$repo/benchmarks/rtl/live-abba.sh" "$out/ladder" --secs 60 --load "${ABBA_LOAD:-0}"
rc=$?
sudo -n dmesg | tail -n +$((before + 1)) > "$out/dmesg-delta.txt"
bad=$(grep -ciE 'Oops|BUG:|KASAN|Unable to handle|kernel panic|WARNING:' "$out/dmesg-delta.txt")
echo "ladder rc=$rc dmesg-lines=$(wc -l < "$out/dmesg-delta.txt") bad=$bad out=$out"
[ "$rc" = 0 ] && [ "$bad" = 0 ]

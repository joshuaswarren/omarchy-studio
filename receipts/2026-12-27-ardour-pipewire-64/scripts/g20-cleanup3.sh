#!/usr/bin/env bash
# G20 cleanup part 3 on studio-host: my four debug files in /tmp (literal absolute paths).
# usage: g20-cleanup3.sh [--dry-run]
set -euo pipefail
dry=0
[ "${1:-}" = "--dry-run" ] && dry=1
echo "host=$(hostname) dry=$dry"
for p in /tmp/a.txt /tmp/g20-cleanup2.sh /tmp/g20-pwtop-dbg.txt /tmp/g20-sample-test.txt /tmp/g20-cleanup3.sh; do
  case "$p" in /tmp/g20-*|/tmp/a.txt) ;; *) echo "REFUSE: $p"; exit 9;; esac
  if [ -f "$p" ]; then echo "$( [ "$dry" = 1 ] && echo DRY || echo DO ): rm -f -- $p"; [ "$dry" = 1 ] || rm -f -- "$p"; else echo "SKIP (absent): $p"; fi
done

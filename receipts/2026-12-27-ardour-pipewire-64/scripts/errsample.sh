#!/usr/bin/env bash
# G20 all-node sampler for studio-host: every node's QUANT/RATE/ERR from pw-top, plus
# loadavg and clock.force-quantum, several times per 8 s leg.
# pw-top prints either pipe-delimited or column-aligned lines depending on how
# its stdout is handled; both are normalized to: N|STATE|ID|QUANT|RATE|ERR|NAME
# usage: errsample.sh <outfile> <max-seconds> [interval-seconds]
out=$1; max=$2; iv=${3:-5}
: > "$out"
end=$((SECONDS + max))
while [ "$SECONDS" -lt "$end" ]; do
  fq=$(pw-metadata -n settings 2>/dev/null | sed -n "s/.*clock.force-quantum' value:'\([0-9]*\)'.*/\1/p")
  echo "### $(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg) force-quantum=$fq"
  timeout 6 pw-top -b -n 2 2>&1 | awk '
    /^[SIRC]\|[0-9]+\|/ { printf "N|%s|%s|%s|%s|%s|", $1,$2,$3,$4,$9; for (i=10;i<=NF;i++) printf "%s%s", (i>10?"|":""), $i; print ""; next }
    /^[SIRC][ \t]+[0-9]+[ \t]/ { printf "N|%s|%s|%s|%s|%s|", $1,$2,$3,$4,$9; for (i=10;i<=NF;i++) printf "%s%s", (i>10?" ":""), $i; print "" }'
  sleep "$iv"
done >> "$out"

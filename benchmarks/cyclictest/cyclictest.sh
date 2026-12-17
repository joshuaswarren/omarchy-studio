#!/usr/bin/env bash
# cyclictest scheduling-jitter harness (issue #2 / gate A1.2).
#
#   cyclictest.sh run [tag]     unloaded pass, then the same run under
#                               stress-ng CPU + I/O load; writes
#                               <tag>-unloaded.txt / <tag>-stress.txt
#   cyclictest.sh parse FILE    metrics line from a cyclictest -h output
#
# Run options (env): DURATION=120 PRIORITY=90 INTERVAL_US=200 HIST_US=1000
#                    THREADS (default: cyclictest -t, all CPUs)
#                    STRESS_CPU=0 (all) STRESS_IO=2 STRESS_VM=0
#                    CYCLICTEST=cyclictest STRESSNG=stress-ng
#
# Output of parse: `samples=N min=U avg=V p99=W p99.9=X max=Y` (µs).
# p99/p99.9 come from the histogram, so they need `cyclictest -h`.
set -u

die() { printf 'cyclictest.sh: %s\n' "$*" >&2; exit 1; }

# parse <file>: cyclictest -h histogram + summary -> metrics line.
parse() {
  awk '
    /^# Histogram/ { hist = 1; next }
    hist && $1 ~ /^[0-9]+$/ {
      # rows are ascending: <bucket-us> <count-thread0> <count-thread1> ...
      nb++
      bucket[nb] = $1 + 0
      c = 0
      for (i = 2; i <= NF; i++) c += $i
      cnt[nb] = c
      next
    }
    hist && /^#/ { hist = 0 }
    /^# Total:/ {
      total = 0
      for (i = 3; i <= NF; i++) total += $i
    }
    /^# Min Latencies:/ {
      for (i = 4; i <= NF; i++) { v = $i + 0; if (i == 4 || v < min) min = v }
    }
    /^# Avg Latencies:/ {
      s = 0; n = 0
      for (i = 4; i <= NF; i++) { s += $i + 0; n++ }
      if (n) avg = s / n
    }
    /^# Max Latencies:/ {
      for (i = 4; i <= NF; i++) { v = $i + 0; if (v > max) max = v }
    }
    END {
      if (nb == 0) { exit 1 }  # no histogram rows: not a cyclictest -h output
      if (total == "" || total == 0) { for (i = 1; i <= nb; i++) total += cnt[i] }
      cum = 0; p99 = ""; p999 = ""
      want99 = int(total * 0.99 + 0.9999)
      want999 = int(total * 0.999 + 0.9999)
      for (i = 1; i <= nb; i++) {
        cum += cnt[i]
        if (p99 == "" && cum >= want99) p99 = bucket[i]
        if (cum >= want999) { p999 = bucket[i]; break }
      }
      printf "samples=%d min=%d avg=%.2f p99=%s p99.9=%s max=%d\n", \
        total, min, avg, (p99 == "" ? "n/a" : p99), (p999 == "" ? "n/a" : p999), max
    }' "$1"
}

run_one() { # $1=outfile $2=label; returns cyclictest's rc (caller cleans up)
  # -t with no number = one thread per online CPU.
  "$CYCLICTEST" -m -p"$PRIORITY" -i"$INTERVAL_US" "-t${THREADS:-}" \
    -D"$DURATION" -h"$HIST_US" > "$1" || return 1
  local line
  line=$(parse "$1") || return 1
  printf '%s %s\n' "$2" "$line"
}

cmd_run() {
  tag=${1:-cyclictest}
  DURATION=${DURATION:-120}; PRIORITY=${PRIORITY:-90}; INTERVAL_US=${INTERVAL_US:-200}
  HIST_US=${HIST_US:-1000}; CYCLICTEST=${CYCLICTEST:-cyclictest}; STRESSNG=${STRESSNG:-stress-ng}
  command -v "$CYCLICTEST" > /dev/null || die "$CYCLICTEST not found (install rt-tests)"
  command -v "$STRESSNG" > /dev/null || die "$STRESSNG not found"

  run_one "$tag-unloaded.txt" unloaded || die "cyclictest failed for unloaded"

  "$STRESSNG" --cpu "${STRESS_CPU:-0}" --io "${STRESS_IO:-2}" \
    ${STRESS_VM:+--vm "$STRESS_VM"} --timeout "${DURATION}s" > /dev/null 2>&1 &
  sp=$!
  if ! run_one "$tag-stress.txt" stress; then
    kill "$sp" 2> /dev/null
    wait "$sp" 2> /dev/null
    die "cyclictest failed for stress"
  fi
  # A stress-ng that failed to start leaves the "stress" row measured unloaded.
  wait "$sp" 2> /dev/null || die "$STRESSNG failed: the stress run was not under load"
}

case "${1:-}" in
  run) shift; cmd_run "$@";;
  parse) shift; [ -f "${1:-}" ] || die "parse needs a cyclictest -h output file"; parse "$1";;
  *) printf 'usage: cyclictest.sh run [tag] | parse FILE\n' >&2; exit 2;;
esac

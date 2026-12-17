#!/bin/bash
# Fail-closed evaluator for the numeric bars in GATES.md Track A, so a
# receipt's verdict is a command, not a hand comparison.
#
#   gate.sh A1.2 CYCLICTEST_HIST_FILE   p99.9 < 100 us (the *-stress.txt row)
#   gate.sh A2.3 RTL_RESULTS_FILE       every buf=64 run: RTL < 6.5 ms, xruns=0
#   gate.sh A3.2 SOAK_OUTPUT_FILE       soak.sh verdict: PASS, no FAIL line
#
# Prints one line "PASS|FAIL <gate> ..." and exits 0 / 1; 2 = usage. Absent
# or unparseable evidence is a FAIL: nothing observed proves nothing.
set -u

here=$(cd "$(dirname "$0")" && pwd)
A12_LIMIT_US=${A12_LIMIT_US:-100}
A23_LIMIT_MS=${A23_LIMIT_MS:-6.5}
A23_BUFSIZE=${A23_BUFSIZE:-64}

usage() {
  printf 'usage: gate.sh A1.2 CYCLICTEST_HIST | A2.3 RTL_RESULTS | A3.2 SOAK_OUTPUT\n' >&2
  exit 2
}

verdict() { # $1=ok(0|1) $2=gate $3=detail
  if [ "$1" -eq 0 ]; then printf 'PASS %s %s\n' "$2" "$3"; else printf 'FAIL %s %s\n' "$2" "$3"; fi
  [ "$1" -eq 0 ]
}

gate_a12() {
  local f=$1 line p
  [ -f "$f" ] || { verdict 1 A1.2 "no cyclictest histogram at $f"; return; }
  line=$(bash "$here/cyclictest/cyclictest.sh" parse "$f" 2> /dev/null) \
    || { verdict 1 A1.2 "unparseable cyclictest histogram $f"; return; }
  p=$(printf '%s' "$line" | grep -o 'p99.9=[^ ]*' | cut -d= -f2)
  case "$p" in
    '' | n/a) verdict 1 A1.2 "no p99.9 in: $line"; return ;;
  esac
  if awk -v p="$p" -v lim="$A12_LIMIT_US" 'BEGIN{exit !(p+0 < lim+0)}'; then
    verdict 0 A1.2 "p99.9=$p us < $A12_LIMIT_US us ($line)"
  else
    verdict 1 A1.2 "p99.9=$p us not < $A12_LIMIT_US us ($line)"
  fi
}

gate_a23() {
  local f=$1 rows out
  [ -f "$f" ] || { verdict 1 A2.3 "no RTL results at $f"; return; }
  rows=$(grep -E " buf=$A23_BUFSIZE " "$f" || true)
  [ -n "$rows" ] || { verdict 1 A2.3 "no buf=$A23_BUFSIZE rows in $f"; return; }
  out=$(printf '%s\n' "$rows" | awk -v lim="$A23_LIMIT_MS" '
    {
      run = "?"; ms = ""; xr = ""; status = ""
      for (i = 1; i <= NF; i++) if ($i ~ /^run=/) run = substr($i, 5)
      n = split($0, parts, " \\| ")
      status = parts[2]; gsub(/[ ,]/, "", status)
      # Rows from before the status column (receipts predating #31) have the
      # latency where the status would be. Score them on the numbers alone and
      # say so, instead of reading a latency as a status.
      if (status ~ /roundtrip/) { status = "ok"; legacy++ }
      if (match($0, /[0-9.]+ ms total roundtrip/)) { ms = substr($0, RSTART, RLENGTH); sub(/ ms.*/, "", ms) }
      if (match($0, /xruns=[0-9]+/)) xr = substr($0, RSTART + 6, RLENGTH - 6)
      runs++
      if (status != "ok") { bad = bad sprintf(" run=%s status=%s", run, (status == "" ? "none" : status)); next }
      if (ms == "") { bad = bad sprintf(" run=%s no-reading", run); next }
      if (xr == "") { bad = bad sprintf(" run=%s no-xruns", run); next }
      if (ms + 0 >= lim + 0) bad = bad sprintf(" run=%s rtl=%s", run, ms)
      if (xr + 0 != 0) bad = bad sprintf(" run=%s xruns=%s", run, xr)
      if (ms + 0 > worst) worst = ms + 0
    }
    END {
      note = (legacy > 0) ? sprintf(" (%d legacy rows without a status column, scored on numbers only)", legacy) : ""
      if (bad == "") { printf "runs=%d worst=%.3f ms < %s ms, xruns=0%s\n", runs, worst, lim, note; exit 0 }
      printf "runs=%d violations:%s%s\n", runs, bad, note; exit 1
    }' 2>&1)
  verdict $? A2.3 "$out"
}

gate_a32() {
  local f=$1
  [ -f "$f" ] || { verdict 1 A3.2 "no soak output at $f"; return; }
  # soak.sh prints "PASS err_start=.. delta=0" from cmd_check before xruns are
  # measured. Only its final bare PASS/FAIL line is the verdict, so a file cut
  # off after the ERR check, or holding only that line, must not pass.
  if grep -q '^FAIL' "$f"; then
    verdict 1 A3.2 "$(grep -m1 '^FAIL' "$f")"
  elif grep -qx 'PASS' "$f"; then
    verdict 0 A3.2 "$(grep -m1 '^PASS err' "$f" || echo PASS)"
  else
    verdict 1 A3.2 "no final bare PASS verdict in $f (ERR check alone, dry run, or cut off)"
  fi
}

[ $# -eq 2 ] || usage
case "$1" in
  A1.2) gate_a12 "$2" ;;
  A2.3) gate_a23 "$2" ;;
  A3.2) gate_a32 "$2" ;;
  *) usage ;;
esac

#!/usr/bin/env bash
# Headless tests for benchmarks/rtl/reaper_rtl.sh: the harness that measures REAPER's
# round-trip latency next to a standalone JACK client. PipeWire, pw-jack, REAPER, vloop
# and xrunc are replaced by stubs, so what is checked is the harness: the result lines,
# the client names it wires, how it counts links and xruns, which conditions fail a run,
# the force-quantum reset on exit, and the summarize table.
set -u
cd "$(dirname "$0")/.." || exit 1
H=$PWD/benchmarks/rtl/reaper_rtl.sh
TD=$(mktemp -d "${TMPDIR:-/tmp}/reaper-rtl-test.XXXXXX")
trap 'rm -rf "$TD"' EXIT
pass=0
fail=0

eq() { # name want got
  if [ "$2" = "$3" ]; then pass=$((pass + 1)); else
    fail=$((fail + 1)); printf 'FAIL %s\n  want: %s\n  got:  %s\n' "$1" "$2" "$3" >&2; fi
}
has() { # name substring text
  if printf '%s' "$3" | grep -qF -- "$2"; then pass=$((pass + 1)); else
    fail=$((fail + 1)); printf 'FAIL %s\n  wanted substring: %s\n  got: %s\n' "$1" "$2" "$3" >&2; fi
}

mkdir -p "$TD/bin" "$TD/reaper" "$TD/rt"
# ---- stub PipeWire tools --------------------------------------------------------------------
cat > "$TD/bin/pw-metadata" << 'EOF'
#!/usr/bin/env bash
# pw-metadata -n settings [0 key value]: reads the stub graph's quantum; records every call.
echo "set $*" >> "$STUB/meta.log"
if [ "$4" = clock.force-quantum ]; then
  echo "$5" > "$STUB/forced"
fi
if [ -z "$3" ]; then
  printf "update: id:0 key:'clock.rate' value:'48000' type:''\n"
  printf "update: id:0 key:'clock.quantum' value:'1024' type:''\n"
  printf "update: id:0 key:'clock.force-quantum' value:'%s' type:''\n" "$(cat "$STUB/forced")"
fi
EOF
cat > "$TD/bin/pw-link" << 'EOF'
#!/usr/bin/env bash
# pw-link [-l | -o | src dst]: a client is wired once its name appears in four recorded
# links; -l lists each of them from both ends, as the real one does.
case "$1" in
  -l) for f in "$STUB"/wired.*; do
        [ -f "$f" ] || continue
        while read -r a b; do
          if printf '%s' "$a" | grep -q -E '^(REAPER|vloop):'; then printf '%s\n  |-> %s\n' "$a" "$b"
          else printf '%s\n  |<- %s\n' "$b" "$a"; fi
        done < "$f"
      done ;;
  -o) printf 'REAPER:out1\nREAPER:out2\n' ;;
  *)  for p in "$1" "$2"; do
        case "$p" in REAPER:*) [ -f "$STUB/up.REAPER" ] || exit 1 ;; vloop:*) [ -f "$STUB/up.vloop" ] || exit 1 ;; esac
      done
      echo "$1 $2" >> "$STUB/links.log"
      for name in REAPER vloop; do
        low=$name; [ "$name" = REAPER ] && low=reaper
        n=$(grep -c "$name:" "$STUB/links.log")
        if [ "$n" = 4 ]; then grep "$name:" "$STUB/links.log" > "$STUB/wired.$low"; fi
      done ;;
esac
EOF
cat > "$TD/bin/pw-top" << 'EOF'
#!/usr/bin/env bash
# pw-top -b -n K prints K blocks like the real one: a configuration block, then samples.
# The REAPER node's ERR grows by one per block, so a run of S seconds sums to S increases.
blocks=2
while [ $# -gt 0 ]; do [ "$1" = -n ] && blocks=$2; shift; done
for blk in $(seq 1 "$blocks"); do
  printf 'S   ID  QUANT   RATE    WAIT    BUSY   W/Q   B/Q  ERR FORMAT           NAME\n'
  if [ $blk = 1 ]; then w='---'; e=0; else w='0.0us'; e=$((blk - 1)); fi
  printf 'C   28      0      0    %s     %s   ---   ---     0                  Dummy-Driver\n' "$w" "$w"
  printf 'S   41      0      0    %s     %s  ???   ???     0                  omarchy_studio_bus_rtl_loop\n' "$w" "$w"
  printf 'S   46      0      0    %s     %s  ???   ???     %s                  REAPER\n' "$w" "$w" "$e"
done
EOF
cat > "$TD/bin/pw-jack" << 'EOF'
#!/usr/bin/env bash
exec "$@"
EOF
chmod +x "$TD"/bin/*
# ---- stub clients ------------------------------------------------------------------------------
cat > "$TD/reaper/reaper" << 'EOF'
#!/usr/bin/env bash
# Stub headless REAPER: writes the driver's log, then stays up like the real one.
[ "${FAKE_NO_READY:-0}" = 1 ] && { sleep 1000; exit; }
q=$(cat "$STUB/forced"); [ "$q" = 0 ] && q=1024; r=${FAKE_RTL:-$((2 * q))}
[ "${FAKE_UNSTABLE:-0}" = 1 ] && hi=$((r + 64)) || hi=$r
touch "$STUB/up.REAPER"
echo "device BSIZE true $q" > "$RTL_LOG"
echo READY >> "$RTL_LOG"
sleep 0.3
echo "RESULT bsize=$q srate=48000 last=$r min=$r max=$hi hits=3 miss=1" >> "$RTL_LOG"
echo DONE >> "$RTL_LOG"
sleep 1000
EOF
cat > "$TD/vloop" << 'EOF'
#!/usr/bin/env bash
q=$(cat "$STUB/forced"); [ "$q" = 0 ] && q=1024; r=${FAKE_RTL:-$q}
touch "$STUB/up.vloop"
echo "READY srate=48000 bufsize=$q"; sleep 0.2
echo "RESULT srate=48000 bufsize=$q last=$r min=$r max=$r hits=3 miss=1 xruns=${FAKE_XRUNS:-0} inpeak=0.500"
EOF
cat > "$TD/xrunc" << 'EOF'
#!/usr/bin/env bash
echo "bufsize=64 rate=48000"; sleep 0.6; echo "xruns=${FAKE_XRUNS:-0} in $1 s"
EOF
chmod +x "$TD/reaper/reaper" "$TD/vloop" "$TD/xrunc"
echo 0 > "$TD/forced"
export STUB=$TD PIPEWIRE_RUNTIME_DIR=$TD/rt REAPER_DIR=$TD/reaper VLOOP=$TD/vloop XRUNC=$TD/xrunc
export PATH=$TD/bin:$PATH REAPER_RTL_POLL=0.01

reset_stub() { # fresh logs and graph state
  ( cd "$TD" && rm -f t-results.txt meta.log links.log wired.* up.* t-pwtop-* && : > meta.log && : > links.log && echo 0 > forced )
}
run() { # $@ env assignments, then one size; sets out, rc, results
  reset_stub
  ( cd "$TD" && env "$@" SIZES=64 RUNS=1 X60=1 X60SECS=1 SECS=1 "$H" t > out 2>&1; echo $? > rc )
  out=$(cat "$TD/out"); rc=$(cat "$TD/rc"); results=$(cat "$TD/t-results.txt")
}

# ---- a clean size -----------------------------------------------------------------------------
run FAKE_XRUNS=0
eq "clean: exits 0" 0 "$rc"
eq "clean: four result lines, vloop then reaper, short run then 60 s run" 4 "$(printf '%s\n' "$results" | wc -l)"
has "clean: vloop line carries the client's period, the loop's RTL in samples and its own xrun count" \
  "vloop buf=64 run=1 secs=1 quantum=64 bsize=64 srate=48000 | ok | rtl_last=64 rtl_min=64 rtl_max=64 hits=3 miss=1 | xruns=0 xrunc=NA" "$results"
has "clean: reaper line carries REAPER's period and RTL; REAPER exposes no xrun callback of its own" \
  "reaper buf=64 run=1 secs=1 quantum=64 bsize=64 srate=48000 | ok | rtl_last=128 rtl_min=128 rtl_max=128 hits=3 miss=1 | xruns=NA xrunc=NA" "$results"
has "clean: the 60 s REAPER run takes its xrun count from xrunc, which finishes after DONE" \
  "reaper buf=64 run=x60 secs=1 quantum=64 bsize=64 srate=48000 | ok | rtl_last=128 rtl_min=128 rtl_max=128 hits=3 miss=1 | xruns=NA xrunc=0" "$results"
eq "clean: every run sees four links" 4 "$(printf '%s\n' "$results" | grep -c 'links=4')"
eq "clean: pw-top ERR is the sum of the per-block increases over the run (one per sample after the first)" 4 "$(printf '%s\n' "$results" | grep -c 'pw_err=1')"
eq "clean: the pw-top samples are kept per run" 4 "$(ls "$TD"/t-pwtop-* | wc -l)"
has "clean: REAPER's ports are wired under its uppercase JACK client name" "REAPER:out1 omarchy_studio_bus_rtl_loop:playback_FL" "$(cat "$TD/links.log")"
eq "clean: never the lowercase harness name" 0 "$(grep -c '^reaper:' "$TD/links.log")"
has "clean: the reported quantum is the forced one, not the configured 1024" "quantum=64 bsize=64" "$(head -1 "$TD/t-results.txt")"
eq "clean: the quantum is forced before each of the four runs, read back after, and reset once at exit" \
"force 64 / read
force 64 / read
force 64 / read
force 64 / read
force 0" "$(awk '/clock.force-quantum 64/ {printf "force 64"} $0 == "set -n settings" {print " / read"} /clock.force-quantum 0/ {print "force 0"}' "$TD/meta.log")"

# ---- xruns and error counters are reported, not hidden -----------------------------------------
run FAKE_XRUNS=7
has "xruns: REAPER's 60 s run reports xrunc's count" "| xruns=NA xrunc=7 pw_err=1 links=4" "$(printf '%s\n' "$results" | grep '^reaper buf=64 run=x60')"
has "xruns: vloop reports its own callback count and xrunc's in the 60 s run" "hits=3 miss=1 | xruns=7 xrunc=7 pw_err=1" "$(printf '%s\n' "$results" | grep '^vloop buf=64 run=x60')"
eq "xruns: xruns alone do not fail the run (the gate decides)" 0 "$rc"

# ---- conditions that fail a run -----------------------------------------------------------------
run FAKE_UNSTABLE=1
has "unstable: min != max fails the REAPER runs" "| UNSTABLE, |" "$(printf '%s\n' "$results" | grep '^reaper')"
eq "unstable: vloop is unaffected" "ok" "$(printf '%s\n' "$results" | grep '^vloop buf=64 run=1' | sed 's/.*| \(.*\) | rtl.*/\1/')"
eq "unstable: exit 1" 1 "$rc"
run FAKE_RTL=0
has "no reading: a zero RTL fails vloop, and nothing else is wrong" \
  "vloop buf=64 run=1 secs=1 quantum=64 bsize=64 srate=48000 | NO_READING, | rtl_last=0 rtl_min=0 rtl_max=0 hits=3 miss=1 | xruns=0 xrunc=NA" "$results"
has "no reading: REAPER too" "reaper buf=64 run=1 secs=1 quantum=64 bsize=64 srate=48000 | NO_READING, |" "$results"
run FAKE_NO_READY=1
has "no READY: wiring and reading fail, and the harness moves on" "NO_READY,WIRE_FAILED,NO_READING,UNSTABLE,MISSES,LINKS," "$(printf '%s\n' "$results" | grep '^reaper buf=64 run=1')"
eq "no READY: exit 1" 1 "$rc"
has "no READY: vloop still measured" "vloop buf=64 run=1 secs=1 quantum=64 bsize=64 srate=48000 | ok" "$results"

# ---- PW_FORCE=0 leaves the quantum to the config --------------------------------------------------
reset_stub
( cd "$TD" && env PW_FORCE=0 SIZES=64 RUNS=1 X60=0 "$H" t > out 2>&1; echo $? > rc )
eq "PW_FORCE=0: exits 0" 0 "$(cat "$TD/rc")"
eq "PW_FORCE=0: forces nothing" 0 "$(grep -c 'clock.force-quantum' "$TD/meta.log")"
has "PW_FORCE=0: still reads the quantum the graph runs" "quantum=1024" "$(head -1 "$TD/t-results.txt")"

# ---- summarize ----------------------------------------------------------------------------------
cat > "$TD/sum.txt" << 'EOF'
vloop buf=64 run=1 secs=8 quantum=64 bsize=64 srate=48000 | ok | rtl_last=64 rtl_min=64 rtl_max=64 hits=7 miss=1 | xruns=NA xrunc=NA pw_err=0 links=4
vloop buf=64 run=2 secs=8 quantum=64 bsize=64 srate=48000 | ok | rtl_last=64 rtl_min=64 rtl_max=64 hits=7 miss=1 | xruns=NA xrunc=NA pw_err=0 links=4
vloop buf=64 run=3 secs=8 quantum=64 bsize=64 srate=48000 | ok | rtl_last=64 rtl_min=64 rtl_max=64 hits=7 miss=1 | xruns=NA xrunc=NA pw_err=0 links=4
vloop buf=64 run=x60 secs=60 quantum=64 bsize=64 srate=48000 | ok | rtl_last=64 rtl_min=64 rtl_max=64 hits=59 miss=1 | xruns=0 xrunc=0 pw_err=0 links=4
reaper buf=64 run=1 secs=8 quantum=64 bsize=64 srate=48000 | ok | rtl_last=192 rtl_min=192 rtl_max=192 hits=7 miss=1 | xruns=NA xrunc=NA pw_err=0 links=4
reaper buf=64 run=2 secs=8 quantum=64 bsize=64 srate=48000 | MISSES, | rtl_last=192 rtl_min=192 rtl_max=192 hits=6 miss=2 | xruns=NA xrunc=NA pw_err=1 links=4
reaper buf=64 run=3 secs=8 quantum=64 bsize=64 srate=48000 | UNSTABLE, | rtl_last=192 rtl_min=192 rtl_max=256 hits=7 miss=1 | xruns=NA xrunc=NA pw_err=0 links=4
reaper buf=64 run=x60 secs=60 quantum=64 bsize=64 srate=48000 | ok | rtl_last=192 rtl_min=192 rtl_max=192 hits=59 miss=1 | xruns=NA xrunc=2 pw_err=3 links=4
reaper buf=32 run=1 secs=8 quantum=32 bsize=32 srate=48000 | NO_READING, | rtl_last=NA rtl_min=NA rtl_max=NA hits=NA miss=NA | xruns=NA xrunc=NA pw_err=0 links=4
EOF
sum=$(bash "$H" summarize "$TD/sum.txt")
eq "summarize: header" \
"| Client | Quantum | BSIZE seen by the client | RTL short runs (samples) | RTL 60 s (samples) | RTL 60 s (ms) | Xruns in 60 s: own callback / xrunc | pw-top ERR increases in 60 s | Status |
| :--- | ---: | ---: | :--- | ---: | ---: | ---: | ---: | :--- |" "$(printf '%s\n' "$sum" | head -2)"
has "summarize: a clean row: three readings, the 60 s reading in samples and ms, both xrun counts, ERR" \
  "| vloop | 64 | 64 | 64 / 64 / 64 | 64 | 1.33 | 0 / 0 | 0 | ok |" "$sum"
has "summarize: a row with flagged runs names each flag" \
  "| reaper | 64 | 64 | 192 / 192 / 192 | 192 | 4.00 | NA / 2 | 3 | UNSTABLE x1 MISSES x1 |" "$sum"
has "summarize: a row without a 60 s run has dashes, not zeros" \
  "| reaper | 32 | 32 | NA | - | - | - / - | - | NO_READING x1 |" "$sum"

printf 'test_reaper_rtl: %s passed, %s failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]

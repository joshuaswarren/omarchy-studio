#!/bin/bash
# Headless tests for the harness run modes that drive hardware on a studio host:
# cyclictest.sh run, soak.sh run, rtl/loopback.sh, and env.sh. The tools they call
# (cyclictest, stress-ng, jackd, jack_iodelay, jack_connect, pw-jack, pw-metadata,
# pw-top, pipewire, wireplumber) are shell shims on PATH that behave like the real
# programs' documented output, so the scripts' own logic runs end to end:
# command lines, file names, row format, exit codes, and what happens on failure.
# test_bench_harness.sh covers the parsers; this covers the runs.
set -u

BENCH=${BENCH_DIR:-$(dirname "$0")/../benchmarks}
TD=$(mktemp -d /tmp/bench-modes-test.XXXXXX)
trap 'pkill -P $$ -f "tail -f /dev/null" 2> /dev/null; rm -rf "$TD"' EXIT
pass=0
fail=0

check() { # $1=name $2=expected-substring $3=actual
  if printf '%s' "$3" | grep -qF -- "$2"; then pass=$((pass + 1)); else
    fail=$((fail + 1)); printf 'FAIL %s\n  wanted substring: %s\n  got: %s\n' "$1" "$2" "$3" >&2; fi
}
absent() { # $1=name $2=forbidden-substring $3=actual
  if printf '%s' "$3" | grep -qF -- "$2"; then
    fail=$((fail + 1)); printf 'FAIL %s\n  forbidden substring: %s\n  got: %s\n' "$1" "$2" "$3" >&2
  else pass=$((pass + 1)); fi
}
eq() { # $1=name $2=want $3=got
  if [ "$2" = "$3" ]; then pass=$((pass + 1)); else
    fail=$((fail + 1)); printf 'FAIL %s\n  want: %s\n  got:  %s\n' "$1" "$2" "$3" >&2; fi
}

# The scripts under test run from a copy, so nothing is written into the repo.
cp -r "$BENCH" "$TD/bench"
CYC=$TD/bench/cyclictest/cyclictest.sh
SOAK=$TD/bench/soak/soak.sh
LOOP=$TD/bench/rtl/loopback.sh
ENVSH=$TD/bench/env.sh

BIN=$TD/bin
STATE=$TD/state
CALLS=$TD/calls.log
mkdir -p "$BIN" "$STATE"
export CALLS STATE

shim() { # $1=name; body on stdin
  cat > "$BIN/$1"
  chmod +x "$BIN/$1"
}

# ---- shims ------------------------------------------------------------------------
shim sleep << 'EOF'
#!/bin/sh
# Instant, except the two background snapshots in loopback.sh, which keep their order.
case "$1" in
  2) exec /bin/sleep 0.4 ;;
  3) exec /bin/sleep 0.6 ;;
esac
exit 0
EOF
shim pw-metadata << 'EOF'
#!/bin/bash
echo "pw-metadata $*" >> "$CALLS"
[ "$4" = clock.force-quantum ] && echo "$5" > "$STATE/quantum"
exit 0
EOF
shim pw-jack << 'EOF'
#!/bin/bash
echo "pw-jack $*" >> "$CALLS"
exec "$@"
EOF
shim jackd << 'EOF'
#!/bin/bash
echo "jackd $*" >> "$CALLS"
while [ $# -gt 0 ]; do [ "$1" = -p ] && echo "$2" > "$STATE/quantum"; shift; done
exec tail -f /dev/null
EOF
shim jack_connect << 'EOF'
#!/bin/bash
echo "jack_connect $*" >> "$CALLS"
if [ "$1" = system:capture_1 ]; then exit "${FAKE_CONNECT_IN_RC:-0}"; fi
exit "${FAKE_CONNECT_OUT_RC:-0}"
EOF
shim jack_iodelay << 'EOF'
#!/bin/bash
echo "jack_iodelay" >> "$CALLS"
if [ -z "${FAKE_NO_READING:-}" ]; then
  printf '   402.000 frames      8.375 ms total roundtrip latency\n\textra loopback latency: 338 frames\n\tuse 169 for the backend arguments -I and -O\n'
  printf '   402.000 frames      8.375 ms total roundtrip latency\n\textra loopback latency: 338 frames\n\tuse 169 for the backend arguments -I and -O\n'
fi
exec tail -f /dev/null
EOF
shim pw-top << 'EOF'
#!/bin/bash
# Before xrunc has finished = the start snapshot, after = the end snapshot.
if [ ! -e "$STATE/xrunc-done" ]; then a=${FAKE_ERR_START_OUT:-1}; b=${FAKE_ERR_START_IN:-2}; else a=${FAKE_ERR_END_OUT:-3}; b=${FAKE_ERR_END_IN:-4}; fi
printf 'S   ID  QUANT   RATE    WAIT    BUSY   W/Q   B/Q  ERR FORMAT           NAME\n'
printf 'R   41     64  48000   1.0us   2.0us  0.00  0.00    %s S32LE 2 48000    alsa_output.usb-Fake\n' "$a"
printf 'R   42     64  48000   1.0us   2.0us  0.00  0.00    %s S32LE 2 48000    alsa_input.usb-Fake\n' "$b"
EOF
# xrunc sits next to loopback.sh, which runs "$here/xrunc"; it sleeps a real second so the
# end snapshot is taken after the start snapshot.
shim xrunc << 'EOF'
#!/bin/bash
echo "xrunc $*" >> "$CALLS"
/bin/sleep 1
: > "$STATE/xrunc-done"
printf 'bufsize=%s rate=48000\n' "$(cat "$STATE/quantum" 2> /dev/null || echo 0)"
printf 'xruns=%s in %s s\n' "${FAKE_XRUNS:-0}" "$1"
exit "${FAKE_XRUNC_RC:-0}"
EOF
mv "$BIN/xrunc" "$TD/bench/rtl/xrunc"
shim cyclictest << 'EOF'
#!/bin/bash
echo "cyclictest $*" >> "$CALLS"
[ -n "${FAKE_CYC_FAIL:-}" ] && [ "$(grep -c '^cyclictest' "$CALLS")" -ge "${FAKE_CYC_FAIL}" ] && exit 1
if [ -n "${FAKE_CYC_JUNK:-}" ]; then echo "not a histogram"; exit 0; fi
tail_us=${FAKE_TAIL_US:-0}
printf '# Histogram\n000000 000990\n%06d 000010\n# Total: 000000001000\n# Min Latencies: 00000\n# Avg Latencies: 00001\n# Max Latencies: %05d\n' "$tail_us" "$tail_us"
EOF
shim stress-ng << 'EOF'
#!/bin/bash
echo "stress-ng $*" >> "$CALLS"
if [ -n "${FAKE_STRESS_HANG:-}" ]; then echo $$ > "$STATE/stress.pid"; exec tail -f /dev/null; fi
exit "${FAKE_STRESS_RC:-0}"
EOF
shim pipewire << 'EOF'
#!/bin/sh
printf '%s\nCompiled with libpipewire 1.6.12\nLinked with libpipewire %s\n' "$0" "${FAKE_PW_LINKED:-1.6.12}"
EOF
shim wireplumber << 'EOF'
#!/bin/sh
printf '%s\nCompiled with libwireplumber 0.5.19\nLinked with libwireplumber %s\n' "$0" "${FAKE_WP_LINKED:-0.5.19}"
EOF
shim fake-pw-metadata-settings << 'EOF'
#!/bin/bash
printf 'Found "settings" metadata 32\n'
printf "update: id:0 key:'clock.rate' value:'48000' type:''\n"
printf "update: id:0 key:'clock.quantum' value:'1024' type:''\n"
printf "update: id:0 key:'clock.force-quantum' value:'64' type:''\n"
printf "update: id:0 key:'clock.quantum' value:'256' type:''\n"
EOF

PATH_SHIMS=$BIN:$PATH
calls() { cat "$CALLS" 2> /dev/null; }
reset() { : > "$CALLS"; rm -f "$STATE"/*; }

# =============================== cyclictest.sh run ===================================
run_cyc() { # runs in a clean scratch dir with the shims first on PATH
  mkdir -p "$TD/cyc" && cd "$TD/cyc" || return 1
  rm -f ./*.txt
  PATH=$PATH_SHIMS timeout 15 "$CYC" run "$@"
}

reset
out=$(DURATION=5 run_cyc t1 2>&1); rc=$?
eq "cyc: exits 0" 0 "$rc"
check "cyc: unloaded metrics line" "unloaded samples=1000" "$out"
check "cyc: stress metrics line" "stress samples=1000" "$out"
ls "$TD/cyc" > "$TD/ls.out"
check "cyc: unloaded histogram file" "t1-unloaded.txt" "$(cat "$TD/ls.out")"
check "cyc: stress histogram file" "t1-stress.txt" "$(cat "$TD/ls.out")"
check "cyc: default cyclictest argv" "cyclictest -m -p90 -i200 -t -D5 -h1000" "$(calls)"
check "cyc: default stress argv" "stress-ng --cpu 0 --io 2 --timeout 5s" "$(calls)"
eq "cyc: unloaded run starts before the load" "cyclictest" "$(calls | head -1 | cut -d' ' -f1)"
eq "cyc: two cyclictest runs and one stress-ng" "2 1" "$(calls | grep -c '^cyclictest') $(calls | grep -c '^stress-ng')"

reset
out=$(DURATION=7 PRIORITY=80 INTERVAL_US=500 HIST_US=2000 THREADS=4 STRESS_CPU=2 STRESS_IO=3 STRESS_VM=1 run_cyc t2 2>&1)
check "cyc: option env reaches cyclictest" "cyclictest -m -p80 -i500 -t4 -D7 -h2000" "$(calls)"
check "cyc: option env reaches stress-ng" "stress-ng --cpu 2 --io 3 --vm 1 --timeout 7s" "$(calls)"

reset
out=$(CYCLICTEST=/nonexistent/cyclictest DURATION=5 run_cyc t3 2>&1); rc=$?
check "cyc: missing cyclictest is a clear error" "not found" "$out"
eq "cyc: missing cyclictest exits non-zero" 1 "$rc"
eq "cyc: nothing ran" "" "$(calls)"
out=$(STRESSNG=/nonexistent/stress-ng DURATION=5 run_cyc t3 2>&1); rc=$?
check "cyc: missing stress-ng is a clear error" "not found" "$out"
eq "cyc: missing stress-ng exits non-zero" 1 "$rc"

reset
out=$(FAKE_CYC_FAIL=1 DURATION=5 run_cyc t4 2>&1); rc=$?
check "cyc: a failed unloaded run is reported" "cyclictest failed for unloaded" "$out"
eq "cyc: and exits non-zero" 1 "$rc"
eq "cyc: no stress load starts after it" 0 "$(calls | grep -c '^stress-ng')"

reset
out=$(FAKE_CYC_FAIL=2 DURATION=5 run_cyc t5 2>&1); rc=$?
check "cyc: a failed stress run is reported" "cyclictest failed for stress" "$out"
eq "cyc: and exits non-zero (stress)" 1 "$rc"

reset
out=$(FAKE_STRESS_HANG=1 FAKE_CYC_FAIL=2 DURATION=5 run_cyc t5b 2>&1); rc=$?
eq "cyc: a failed stress run with a live load exits 1, not by timeout" 1 "$rc"
pid=$(cat "$STATE/stress.pid" 2> /dev/null)
sleep 0.3
if [ -n "$pid" ] && kill -0 "$pid" 2> /dev/null; then kill "$pid"; alive=yes; else alive=no; fi
eq "cyc: a failed stress run stops its stress-ng" no "$alive"

reset
out=$(FAKE_CYC_JUNK=1 DURATION=5 run_cyc t6 2>&1); rc=$?
eq "cyc: a cyclictest that prints no histogram fails the run" 1 "$rc"

reset
out=$(FAKE_STRESS_RC=1 DURATION=5 run_cyc t7 2>&1); rc=$?
eq "cyc: a stress-ng that fails means the stress row was not under load: non-zero exit" 1 "$rc"
check "cyc: the failure names stress-ng" "stress-ng" "$out"
reset
out=$(FAKE_STRESS_RC=0 DURATION=5 run_cyc t8 2>&1); rc=$?
eq "cyc: a stress-ng that succeeds exits 0" 0 "$rc"

eq "cyc: no mode exits 2" 2 "$(PATH=$PATH_SHIMS "$CYC" > /dev/null 2>&1; echo $?)"

# ================================ soak.sh run =====================================
run_soak() { # run in a scratch dir; PW_TOP, AUDIO_LOAD_CMD and AI_LOAD_CMD come from the env
  mkdir -p "$TD/soak" && cd "$TD/soak" || return 1
  rm -f ./*
  PATH=$PATH_SHIMS "$SOAK" "$@"
}
cat > "$TD/fake-top.sh" << 'EOF'
#!/bin/bash
# First call = start snapshot, second = end snapshot (ERR totals differ by FAKE_TOP_DELTA).
n=$(cat "$STATE/top-n" 2> /dev/null || echo 0)
echo $((n + 1)) > "$STATE/top-n"
err=4
[ "$n" -ge 1 ] && err=$((4 + ${FAKE_TOP_DELTA:-0}))
[ -n "${FAKE_TOP_NONODES:-}" ] && { echo "S   ID  QUANT   RATE    WAIT    BUSY   W/Q   B/Q  ERR FORMAT           NAME"; exit 0; }
printf 'S   ID  QUANT   RATE    WAIT    BUSY   W/Q   B/Q  ERR FORMAT           NAME\n'
printf 'R   41     64  48000   1.0us   2.0us  0.00  0.00    %s S32LE 2 48000    alsa_output.usb\n' "$err"
EOF
cat > "$TD/audio-ok.sh" << 'EOF'
#!/bin/bash
echo "bufsize=64 rate=48000"
echo "xruns=${FAKE_AUDIO_XRUNS:-0} in 5 s"
exit "${FAKE_AUDIO_RC:-0}"
EOF
cat > "$TD/ai-ok.sh" << 'EOF'
#!/bin/bash
exit "${FAKE_AI_RC:-0}"
EOF
run_soak_ok() { # $@ = extra env assignments, then args after --
  local envs=()
  while [ "$1" != "--" ]; do envs+=("$1"); shift
  done
  shift
  reset
  env PW_TOP="bash $TD/fake-top.sh" AUDIO_LOAD_CMD="bash $TD/audio-ok.sh" AI_LOAD_CMD="bash $TD/ai-ok.sh" "${envs[@]}" \
    /usr/bin/bash -c "$(declare -f run_soak); TD='$TD'; PATH_SHIMS='$PATH_SHIMS'; SOAK='$SOAK'; run_soak \"\$@\"" _ "$@" 2>&1
}

out=$(run_soak_ok FAKE_TOP_DELTA=0 -- run 5 s1); rc=$?
eq "soak: a clean run exits 0" 0 "$rc"
check "soak: the ERR check line" "PASS err_start=4 err_end=4 delta=0" "$out"
check "soak: the summary line" "soak 5s: xruns=0 audio_rc=0 ai_rc=0" "$out"
eq "soak: the last line is the bare verdict" "PASS" "$(printf '%s\n' "$out" | tail -1)"
check "soak: the load line names both commands" "soak: 5s audio_load=[bash $TD/audio-ok.sh] ai_load=[bash $TD/ai-ok.sh]" "$out"
ls "$TD/soak" > "$TD/ls.out"
for f in s1-pwtop-start.txt s1-pwtop-end.txt s1-audio.log s1-ai.log; do check "soak: writes $f" "$f" "$(cat "$TD/ls.out")"; done
check "soak: the audio log holds the load's output" "xruns=0 in 5 s" "$(cat "$TD/soak/s1-audio.log")"

out=$(run_soak_ok FAKE_TOP_DELTA=5 -- run 5 s2); rc=$?
eq "soak: an ERR delta exits 1" 1 "$rc"
check "soak: the ERR failure line" "FAIL err_start=4 err_end=9 delta=5" "$out"
check "soak: the summary still prints after an ERR failure" "soak 5s: xruns=0 audio_rc=0 ai_rc=0" "$out"
eq "soak: an ERR failure prints one bare FAIL and no PASS verdict" "1 0" "$(printf '%s\n' "$out" | grep -cx FAIL) $(printf '%s\n' "$out" | grep -cx PASS)"

out=$(run_soak_ok FAKE_AUDIO_XRUNS=3 -- run 5 s3); rc=$?
eq "soak: xruns exit 1" 1 "$rc"
check "soak: the xruns failure" "FAIL xruns=3" "$out"
check "soak: the summary carries the xruns" "xruns=3" "$out"
eq "soak: xruns print one bare FAIL and no PASS verdict" "1 0" "$(printf '%s\n' "$out" | grep -cx FAIL) $(printf '%s\n' "$out" | grep -cx PASS)"

out=$(run_soak_ok FAKE_AUDIO_RC=2 -- run 5 s4); rc=$?
eq "soak: a failed audio load exits 1" 1 "$rc"
check "soak: names the audio exit status" "FAIL audio load exited 2" "$out"
out=$(run_soak_ok FAKE_AI_RC=3 -- run 5 s5); rc=$?
eq "soak: a failed AI load exits 1" 1 "$rc"
check "soak: names the AI exit status" "FAIL AI load exited 3" "$out"

reset
out=$(env PW_TOP="bash $TD/fake-top.sh" AUDIO_LOAD_CMD="true" AI_LOAD_CMD="bash $TD/ai-ok.sh" \
  /usr/bin/bash -c "$(declare -f run_soak); TD='$TD'; PATH_SHIMS='$PATH_SHIMS'; SOAK='$SOAK'; run_soak run 5 s6" 2>&1); rc=$?
eq "soak: an audio load that never measured exits 1" 1 "$rc"
check "soak: names the missing xruns line" "no xruns= line" "$out"

out=$(run_soak_ok FAKE_TOP_NONODES=1 -- run 5 s7); rc=$?
eq "soak: no ALSA nodes exits 1" 1 "$rc"
check "soak: says no interface nodes were seen" "no interface nodes observed" "$out"

reset
out=$(OMARCHY_STUDIO_NOEXEC=1 PW_TOP="bash $TD/fake-top.sh" \
  /usr/bin/bash -c "$(declare -f run_soak); TD='$TD'; PATH_SHIMS='$PATH_SHIMS'; SOAK='$SOAK'; run_soak run 9 s8" 2>&1); rc=$?
eq "soak: a dry run exits 0" 0 "$rc"
check "soak: a dry run says the gate was not evaluated" "noexec: gate not evaluated" "$out"
check "soak: a dry run prints the audio load" "[noexec]" "$out"
eq "soak: a dry run never prints a bare PASS" 0 "$(printf '%s\n' "$out" | grep -cx PASS)"

shim systemd-run << 'EOF'
#!/bin/sh
exit 0
EOF
reset
out=$(OMARCHY_STUDIO_NOEXEC=1 PW_TOP="bash $TD/fake-top.sh" \
  /usr/bin/bash -c "$(declare -f run_soak); TD='$TD'; PATH_SHIMS='$PATH_SHIMS'; SOAK='$SOAK'; run_soak run 9 s9" 2>&1)
check "soak: the audio load runs in audio-rt.slice" "--slice=audio-rt.slice" "$out"
check "soak: the AI load runs in studio-ai.slice" "--slice=studio-ai.slice" "$out"
check "soak: the AI load is stress-ng for the soak length" "stress-ng --cpu 0 --timeout 9s" "$out"
rm -f "$BIN/systemd-run"
mkdir -p "$TD/emptybin"
out=$(cd "$TD/soak" && OMARCHY_STUDIO_NOEXEC=1 PATH="$TD/emptybin" /usr/bin/bash "$SOAK" run 9 s10 2>&1)
absent "soak: without systemd-run no slice is named" "--slice" "$out"
check "soak: without systemd-run the load runs directly" "stress-ng --cpu 0 --timeout 9s" "$out"

out=$(PATH=$PATH_SHIMS "$SOAK" 2>&1); rc=$?
eq "soak: no mode exits 2" 2 "$rc"

# ================================== loopback.sh =====================================
run_loop() { # $@ = args to loopback.sh; env from the caller
  mkdir -p "$TD/loop" && cd "$TD/loop" || return 1
  rm -f ./*
  PATH=$PATH_SHIMS "$LOOP" "$@"
}
PCMROOT=$TD/card
mkdir -p "$PCMROOT/pcm0p/sub0" "$PCMROOT/pcm0c/sub0"
printf 'access: MMAP_INTERLEAVED\nperiod_size: 32\nbuffer_size: 128\n' > "$PCMROOT/pcm0p/sub0/hw_params"
printf 'access: MMAP_INTERLEAVED\nperiod_size: 32\nbuffer_size: 128\n' > "$PCMROOT/pcm0c/sub0/hw_params"
printf 'state: RUNNING\n' > "$PCMROOT/pcm0p/sub0/status"
printf 'state: RUNNING\n' > "$PCMROOT/pcm0c/sub0/status"

reset
out=$(SIZES=64 RUNS=1 X60=0 PCM=$PCMROOT/pcm0 run_loop pw lb1 2>&1); rc=$?
row=$(cat "$TD/loop/lb1-results.txt" 2> /dev/null)
eq "loop: a good pw run exits 0" 0 "$rc"
eq "loop: X60=0 with one run gives exactly one row" 1 "$(wc -l < "$TD/loop/lb1-results.txt")"
check "loop: row names tag, size, run, seconds, bufsize" "lb1 buf=64 run=1 secs=8 bufsize=64 |" "$row"
check "loop: row status is ok" "| ok |" "$row"
check "loop: row carries the iodelay reading" "402.000 frames      8.375 ms total roundtrip latency" "$row"
check "loop: row carries the extra latency" "extra loopback latency: 338" "$row"
check "loop: row counts readings and distinct values" "n=2 distinct=[402.000 ]" "$row"
check "loop: row carries the xruns" "| xruns=0" "$row"
check "loop: row carries the ERR deltas end-start per node" "pw_err_end-start=3-1/4-2/" "$row"
check "loop: row carries the ALSA period and buffer" "alsa_p/b_play/capt=32/128/32/128/" "$row"
check "loop: stdout shows the row too" "lb1 buf=64 run=1" "$out"
check "loop: the engine is forced to the run's buffer" "pw-metadata -n settings 0 clock.force-quantum 64" "$(calls)"
eq "loop: the force is cleared at exit" "pw-metadata -n settings 0 clock.force-quantum 0" "$(calls | grep pw-metadata | tail -1)"
check "loop: clients run through pw-jack" "pw-jack $TD/bench/rtl/xrunc 8" "$(calls)"
check "loop: iodelay is connected both ways" "jack_connect jack_delay:out system:playback_1" "$(calls)"
check "loop: capture side connected" "jack_connect system:capture_1 jack_delay:in" "$(calls)"
check "loop: per-run files are kept" "lb1-iod-64-1.log" "$(ls "$TD/loop")"

reset
SIZES=64 RUNS=1 X60=0 PW_FORCE=0 PCM=$PCMROOT/pcm0 run_loop pw lb2 > /dev/null 2>&1
eq "loop: PW_FORCE=0 never touches the quantum" 0 "$(calls | grep -c 'pw-metadata')"

reset
SIZES="32 64" RUNS=2 X60=1 PCM=$PCMROOT/pcm0 run_loop pw lb3 > /dev/null 2>&1
eq "loop: sizes x (runs + x60) rows" 6 "$(wc -l < "$TD/loop/lb3-results.txt")"
eq "loop: rows run in size then run order" "32/1 32/2 32/x60 64/1 64/2 64/x60" \
  "$(sed -n 's/^lb3 buf=\([0-9]*\) run=\([^ ]*\) .*/\1\/\2/p' "$TD/loop/lb3-results.txt" | tr '\n' ' ' | sed 's/ $//')"
check "loop: x60 runs are 60 s" "run=x60 secs=60" "$(cat "$TD/loop/lb3-results.txt")"
check "loop: normal runs are 8 s" "run=1 secs=8" "$(cat "$TD/loop/lb3-results.txt")"
eq "loop: each size is forced before its runs" "32 32 32 64 64 64" "$(calls | sed -n 's/^pw-metadata .*force-quantum \([1-9][0-9]*\)$/\1/p' | tr '\n' ' ' | sed 's/ $//')"

reset
FAKE_CONNECT_IN_RC=1 SIZES=64 RUNS=1 X60=0 PCM=$PCMROOT/pcm0 run_loop pw lb4 > /dev/null 2>&1; rc=$?
check "loop: a failed capture connect is named" "CONNECT_IN_FAILED," "$(cat "$TD/loop/lb4-results.txt")"
eq "loop: and the run exits 1" 1 "$rc"
reset
FAKE_CONNECT_OUT_RC=1 SIZES=64 RUNS=1 X60=0 PCM=$PCMROOT/pcm0 run_loop pw lb5 > /dev/null 2>&1; rc=$?
check "loop: a failed playback connect is named" "CONNECT_OUT_FAILED," "$(cat "$TD/loop/lb5-results.txt")"
eq "loop: and exits 1 (out)" 1 "$rc"
reset
FAKE_XRUNC_RC=1 SIZES=64 RUNS=1 X60=0 PCM=$PCMROOT/pcm0 run_loop pw lb6 > /dev/null 2>&1; rc=$?
check "loop: a failed xrun counter is named" "XRUNC_FAILED," "$(cat "$TD/loop/lb6-results.txt")"
eq "loop: and exits 1 (xrunc)" 1 "$rc"
reset
FAKE_NO_READING=1 SIZES=64 RUNS=1 X60=0 PCM=$PCMROOT/pcm0 run_loop pw lb7 > /dev/null 2>&1; rc=$?
check "loop: no iodelay reading is named" "NO_READING," "$(cat "$TD/loop/lb7-results.txt")"
eq "loop: and exits 1 (no reading)" 1 "$rc"
reset
FAKE_XRUNS=3 SIZES=64 RUNS=1 X60=0 PCM=$PCMROOT/pcm0 run_loop pw lb8 > /dev/null 2>&1; rc=$?
check "loop: xruns are recorded for the gate" "| xruns=3" "$(cat "$TD/loop/lb8-results.txt")"
eq "loop: counting xruns does not fail the run" 0 "$rc"

reset
SIZES=64 RUNS=1 X60=0 DEV=hw:5 NPER=3 PCM=$PCMROOT/pcm0 run_loop raw lb9 > /dev/null 2>&1; rc=$?
eq "loop: a good raw run exits 0" 0 "$rc"
check "loop: jackd gets the device, rate, period, and count" "jackd -v -R -P 80 -d alsa -d hw:5 -r 48000 -p 64 -n 3" "$(calls)"
eq "loop: raw mode never touches pw-metadata" 0 "$(calls | grep -c 'pw-metadata')"
eq "loop: raw mode runs clients directly" 0 "$(calls | grep -c '^pw-jack')"
check "loop: raw row has the bufsize" "bufsize=64 |" "$(cat "$TD/loop/lb9-results.txt")"
absent "loop: raw rows carry no ERR snapshot" "pw_err_end-start=3-" "$(cat "$TD/loop/lb9-results.txt")"
check "loop: the jackd log is kept per run" "lb9-jackd-64-1.log" "$(ls "$TD/loop")"

reset
SIZES=64 RUNS=1 X60=0 run_loop raw lb10 > /dev/null 2>&1
check "loop: DEV defaults to hw:0 and NPER to 2" "-d hw:0 -r 48000 -p 64 -n 2" "$(calls)"

reset
out=$(SIZES=64 RUNS=1 X60=0 run_loop typo lb11 2>&1); rc=$?
eq "loop: an unknown mode exits 2" 2 "$rc"
check "loop: an unknown mode prints usage" "usage" "$out"
eq "loop: an unknown mode changes nothing" "" "$(calls)"

reset
SIZES=64 RUNS=1 X60=0 PCM=$PCMROOT/pcm0 run_loop pw > /dev/null 2>&1
check "loop: the tag defaults to the mode" "pw buf=64" "$(cat "$TD/loop/pw-results.txt")"

# ===================================== env.sh ========================================
run_env() { PATH=$PATH_SHIMS "$ENVSH" 2>&1; }
out=$(PW_METADATA="$BIN/fake-pw-metadata-settings" run_env)
for key in kernel pipewire wireplumber interfaces governor quantum rate; do check "env: has the $key line" "$key:" "$out"; done
check "env: kernel comes from uname" "Linux" "$(printf '%s\n' "$out" | grep '^kernel:')"
eq "env: pipewire is the library version, not the word libpipewire" "1.6.12" "$(printf '%s\n' "$out" | sed -n 's/^pipewire: *//p')"
eq "env: wireplumber is the library version" "0.5.19" "$(printf '%s\n' "$out" | sed -n 's/^wireplumber: *//p')"
out=$(FAKE_PW_LINKED=1.7.0 FAKE_WP_LINKED=0.5.20 PW_METADATA="$BIN/fake-pw-metadata-settings" run_env)
eq "env: the linked library wins over the compiled-with one (pipewire)" "1.7.0" "$(printf '%s\n' "$out" | sed -n 's/^pipewire: *//p')"
eq "env: the linked library wins over the compiled-with one (wireplumber)" "0.5.20" "$(printf '%s\n' "$out" | sed -n 's/^wireplumber: *//p')"
eq "env: quantum is the last clock.quantum, not clock.force-quantum" "256" "$(printf '%s\n' "$out" | sed -n 's/^quantum: *//p')"
eq "env: rate comes from clock.rate" "48000" "$(printf '%s\n' "$out" | sed -n 's/^rate: *//p')"
out=$(PATH=$PATH_SHIMS PW_METADATA="/nonexistent/pw-metadata -n settings" "$ENVSH" 2>&1)
eq "env: missing pw-metadata reads n/a for quantum" "n/a" "$(printf '%s\n' "$out" | sed -n 's/^quantum: *//p')"
eq "env: missing pw-metadata reads n/a for rate" "n/a" "$(printf '%s\n' "$out" | sed -n 's/^rate: *//p')"
mkdir -p "$TD/nobin"
out=$(PATH="$TD/nobin:/usr/bin:/bin" PW_METADATA="/nonexistent/x" "$ENVSH" 2>&1)
eq "env: missing pipewire reads n/a" "n/a" "$(printf '%s\n' "$out" | sed -n 's/^pipewire: *//p')"
eq "env: missing wireplumber reads n/a" "n/a" "$(printf '%s\n' "$out" | sed -n 's/^wireplumber: *//p')"

printf '%s passed, %s failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]

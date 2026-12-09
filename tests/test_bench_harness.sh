#!/bin/bash
# Headless tests for the benchmark harness parsers (issue #2): the
# cyclictest -h histogram -> percentile math and the soak pw-top ERR delta
# rule. Run modes that need cyclictest/stress-ng/PipeWire stay untested
# here; the parsers are the parts where math can silently go wrong.
set -u

CYC=$(dirname "$0")/../benchmarks/cyclictest/cyclictest.sh
SOAK=$(dirname "$0")/../benchmarks/soak/soak.sh
ENV=$(dirname "$0")/../benchmarks/env.sh
TD=$(mktemp -d /tmp/bench-harness-test.XXXXXX)
trap 'rm -rf "$TD"' EXIT
pass=0
fail=0

check() { # $1=name $2=expected-substring $3=actual
  if printf '%s' "$3" | grep -qF -- "$2"; then
    pass=$((pass + 1))
  else
    fail=$((fail + 1))
    printf 'FAIL %s\n  wanted substring: %s\n  got: %s\n' "$1" "$2" "$3" >&2
  fi
}

# ---- cyclictest parse: single-thread histogram --------------------------
# 100 samples: 40@0us, 30@1, 20@2, 9@5, 1@50. p99 needs cum>=99 -> bucket 5;
# p99.9 needs cum>=100 -> bucket 50.
cat > "$TD/ct" << 'EOF'
T: 0 ( 1234) P:90 I:200 C:    100 Min:      0 Act:      1 Avg:      1 Max:     50
# Histogram
000000 000040
000001 000030
000002 000020
000005 000009
000050 000001
# Total: 000000000100
# Min Latencies: 00000
# Avg Latencies: 00001
# Max Latencies: 00050
EOF
out=$(bash "$CYC" parse "$TD/ct")
check "ct samples" "samples=100" "$out"
check "ct min"     "min=0"        "$out"
check "ct avg"     "avg=1.00"     "$out"
check "ct p99"     "p99=5"        "$out"
check "ct p999"    "p99.9=50"     "$out"
check "ct max"     "max=50"       "$out"

# ---- cyclictest parse: two threads sum the count columns ---------------
cat > "$TD/ct2" << 'EOF'
# Histogram
000000 000050 000040
000010 000004 000005
000200 000001 000000
# Total: 000000000055 000000000045
# Min Latencies: 00000 00000
# Avg Latencies: 00003 00002
# Max Latencies: 00200 00010
EOF
out=$(bash "$CYC" parse "$TD/ct2")
check "ct2 samples" "samples=100" "$out"
# cum: 90 @0, 99 @10, 100 @200 -> p99 needs cum>=99 -> 10; p99.9 needs 100 -> 200.
check "ct2 p99"  "p99=10"   "$out"
check "ct2 p999" "p99.9=200" "$out"
check "ct2 max"  "max=200"  "$out"

# ---- cyclictest parse: parse mode refuses a missing file ---------------
out=$(bash "$CYC" parse "$TD/nonexistent" 2>&1); rc=$?
check "ct missing rc" "1" "$rc"

# ---- cyclictest parse: a file with no histogram rows fails -------------
# Review catch: a histogram-less file used to exit 0 with a bogus all-zero line.
printf '# Total: 000000000000\n# Min Latencies: 00000\n' > "$TD/ct-empty"
out=$(bash "$CYC" parse "$TD/ct-empty" 2>&1); rc=$?
check "ct nohist rc" "1" "$rc"

# ---- soak check: zero ERR delta passes ---------------------------------
cat > "$TD/top0" << 'EOF'
R  61  0  0  0  48000  0.00  1.2  0  EasyEffectsSink
R  62  0  0  0  48000  0.00  1.5  0  alsa_output.usb-focusrite
R  63  0  0  0  48000  0.00  1.1  0  alsa_input.usb-focusrite
EOF
cat > "$TD/top1" << 'EOF'
R  61  0  0  0  48000  0.00  1.2  0  EasyEffectsSink
R  62  0  0  0  48000  0.00  1.5  0  alsa_output.usb-focusrite
R  63  0  0  0  48000  0.00  1.1  0  alsa_input.usb-focusrite
EOF
out=$(bash "$SOAK" check "$TD/top0" "$TD/top1"); rc=$?
check "soak pass"  "PASS" "$out"
check "soak rc0"   "0"    "$rc"

# ---- soak check: an ERR on an ALSA node fails --------------------------
cat > "$TD/top2" << 'EOF'
R  61  0  0  0  48000  0.00  1.2  0  EasyEffectsSink
R  62  0  0  0  48000  0.00  1.5  3  alsa_output.usb-focusrite
R  63  0  0  0  48000  0.00  1.1  0  alsa_input.usb-focusrite
EOF
out=$(bash "$SOAK" check "$TD/top0" "$TD/top2"); rc=$?
check "soak fail"     "FAIL"      "$out"
check "soak delta"    "delta=3"   "$out"
check "soak rc1"      "1"         "$rc"

# ---- soak check: ERR on a non-ALSA node does not trip the gate ---------
cat > "$TD/top3" << 'EOF'
R  61  0  0  0  48000  0.00  1.2  2  EasyEffectsSink
R  62  0  0  0  48000  0.00  1.5  0  alsa_output.usb-focusrite
EOF
out=$(bash "$SOAK" check "$TD/top0" "$TD/top3"); rc=$?
check "soak non-alsa ignored" "PASS" "$out"

# ---- soak check: no observed ALSA nodes is a FAIL, not a zero delta ----
# Review catch: a delta over nodes never observed proves nothing.
cat > "$TD/top-noalsa" << 'EOF'
R  61  0  0  0  48000  0.00  1.2  0  EasyEffectsSink
EOF
out=$(bash "$SOAK" check "$TD/top-noalsa" "$TD/top-noalsa" 2>&1); rc=$?
check "soak no-alsa"    "FAIL"           "$out"
check "soak no-alsa rc" "1"              "$rc"
: > "$TD/top-empty"
out=$(bash "$SOAK" check "$TD/top-empty" "$TD/top-empty" 2>&1); rc=$?
check "soak empty rc"   "1"              "$rc"

# ---- soak check: counter reset mid-run is a FAIL, not a negative delta -
cat > "$TD/top4" << 'EOF'
R  61  0  0  0  48000  0.00  1.2  0  EasyEffectsSink
R  62  0  0  0  48000  0.00  1.5  0  alsa_output.usb-focusrite
EOF
cat > "$TD/top5" << 'EOF'
R  61  0  0  0  48000  0.00  1.2  0  EasyEffectsSink
R  62  0  0  0  48000  0.00  1.5  9  alsa_output.usb-focusrite
EOF
out=$(bash "$SOAK" check "$TD/top5" "$TD/top4"); rc=$?
check "soak reset"   "counters reset" "$out"
check "soak reset rc" "1"             "$rc"

# ---- soak run under NOEXEC prints both loads, claims no verdict --------
out=$(OMARCHY_STUDIO_NOEXEC=1 bash "$SOAK" run 2 "$TD/nx" 2>&1); rc=$?
check "soak noexec runs"  "audio_load=" "$out"
check "soak noexec slice" "audio-rt.slice" "$out"
check "soak noexec ai"    "studio-ai.slice" "$out"
check "soak noexec truth" "gate not evaluated" "$out"
rc=1; printf '%s' "$out" | grep -qF "PASS err_start=" || rc=0
check "soak noexec no-PASS" "0" "$rc"

# ---- env.sh parses real pw-metadata output ------------------------------
cat > "$TD/fake-pw-metadata" << 'EOF'
#!/bin/sh
printf '%s\n' "found: id:0 type:PipeWire:Interface:Metadata/32" \
  "update: id:0 key:'clock.rate' value:'48000' type:''" \
  "update: id:0 key:'clock.quantum' value:'64' type:''"
EOF
chmod +x "$TD/fake-pw-metadata"
out=$(PW_METADATA="$TD/fake-pw-metadata" bash "$ENV" 2>/dev/null)
check "env quantum" "quantum:           64"    "$out"
check "env rate"    "rate:              48000" "$out"

printf 'test_bench_harness: %d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]

#!/bin/bash
# Headless CI tests for the Studio Waybar status script: fixture pw-metadata
# and pw-top outputs, no audio subsystem. The fixtures pin the parse rules
# (numeric-ID rows only for ERR, the forced-vs-running clock params, the
# last-snapshot-per-node rule for pw-top -b -n 2) and the JSON contract
# (text/tooltip/class, the xrun class switch, offline, the ear meter fields).
set -u

SCRIPT=$(dirname "$0")/../packaging/omarchy-studio-base/omarchy-studio-status.sh
TD=$(mktemp -d /tmp/ear-waybar-test.XXXXXX)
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

# Fixture: pw-metadata -n settings with a forced quantum and rate.
cat > "$TD/settings-forced" << 'EOF'
Object: 0
  clock.force-quantum = 512
  clock.force-rate = 48000
  clock.quantum = 1024
  clock.rate = 48000
EOF

# Fixture: settings with no forced override (the running values rule).
cat > "$TD/settings-running" << 'EOF'
Object: 0
  clock.force-quantum = 0
  clock.force-rate = 0
  clock.quantum = 1024
  clock.rate = 44100
EOF

# Fixture: pw-top -b -n 2 (two snapshots), one node with 3 cumulative ERRs.
# Real pw-top rows have ten columns with the numeric node ID in field 2 and
# the cumulative ERR in field 9; the header rows shift columns, so the
# parser counts only numeric-ID rows.
cat > "$TD/top-xrun" << 'EOF'
R  61  0  0  0  48000  0.00  0.02  0  EasyEffectsSink
R  62  0  0  0  48000  0.00  0.04  3  alsa_output.usb-focusrite
R  61  0  0  0  48000  0.00  0.02  0  EasyEffectsSink
R  62  0  0  0  48000  0.00  0.04  3  alsa_output.usb-focusrite
EOF

# Fixture: no errors.
cat > "$TD/top-clean" << 'EOF'
R  61  0  0  0  48000  0.00  0.02  0  EasyEffectsSink
R  61  0  0  0  48000  0.00  0.02  0  EasyEffectsSink
EOF

# Fixture: the ear feed's last line (the serve/tap JSON).
cat > "$TD/meter" << 'EOF'
{"t_s":0.800,"momentary_lufs":-23.00,"short_term_lufs":-23.00,"true_peak_dbtp":-21.83}
EOF

# 1. Forced quantum/rate, clean xruns: ok class, text 512@48k 0x.
out=$("$SCRIPT" --settings-file "$TD/settings-forced" --top-file "$TD/top-clean" --state-file "$TD/state1")
check "ok-class"        '"class": "ok"'     "$out"
check "text-512-48k-0x" '"text": "512@48k 2% 0x"' "$out"

# 2. Running values rule when nothing is forced.
out=$("$SCRIPT" --settings-file "$TD/settings-running" --top-file "$TD/top-clean" --state-file "$TD/state2")
check "running-rate" '"text": "1024@44.1k 2% 0x"' "$out"

# 3. Xruns: the cumulative delta lands in the text and switches the class.
out=$("$SCRIPT" --settings-file "$TD/settings-forced" --top-file "$TD/top-xrun" --state-file "$TD/state3")
check "xrun-class"  '"class": "xrun"'  "$out"
check "xrun-text"   '"text": "512@48k 4% 3x"' "$out"

# 4. The ear meter file rides the text and tooltip.
out=$("$SCRIPT" --settings-file "$TD/settings-forced" --top-file "$TD/top-clean" --meter-file "$TD/meter" --state-file "$TD/state4")
check "meter-lufs"  ' -23.00 LUFS -21.83 dBTP' "$out"
check "meter-json"  '"meter": {"lufs": -23.00, "dbtp": -21.83}' "$out"

# 5. Missing PipeWire: offline.
out=$("$SCRIPT" --settings-file "$TD/missing" --top-file "$TD/top-clean" --state-file "$TD/state5")
check "offline-class" '"class": "offline"' "$out"

# 6. The JSON is an object with balanced braces (the #22-class suffix bug).
out=$("$SCRIPT" --settings-file "$TD/settings-forced" --top-file "$TD/top-clean" --state-file "$TD/state6")
check "json-object" '"text"' "$out"
printf '%s' "$out" | grep -qE '^\{.*\}$' && pass=$((pass + 1)) || { fail=$((fail + 1)); printf 'FAIL json-shape: %s\n' "$out" >&2; }

# 7. The no-argument default is the LIVE path: with no PipeWire the script
# prints offline (the review's repro 1 - the /dev/null default made it always
# 'no pipewire' even on a live host; headless CI pins the offline contract).
out=$("$SCRIPT" --state-file "$TD/state7")
check "live-offline" '"class": "offline"' "$out"

# 8. The JSON parses through python json.tool (the review's repro 5: a regex check
# cannot catch the -inf literal class).
out=$("$SCRIPT" --settings-file "$TD/settings-forced" --top-file "$TD/top-clean" --meter-file "$TD/meter" --state-file "$TD/state8")
printf '%s' "$out" | python3 -m json.tool > /dev/null 2>&1 && pass=$((pass + 1)) || { fail=$((fail + 1)); printf 'FAIL json-parses: %s\n' "$out" >&2; }

# 9. A silent window (true_peak_dbtp null) serializes as JSON null - the
# text renders -inf but the JSON object never carries the -inf literal
# (the review's repro 2).
cat > "$TD/meter-silent" << 'MEOF'
{"t_s":0.400,"momentary_lufs":-72.00,"short_term_lufs":-72.00,"true_peak_dbtp":null}
MEOF
out=$("$SCRIPT" --settings-file "$TD/settings-forced" --top-file "$TD/top-clean" --meter-file "$TD/meter-silent" --state-file "$TD/state9")
printf '%s' "$out" | python3 -m json.tool > /dev/null 2>&1 && pass=$((pass + 1)) || { fail=$((fail + 1)); printf 'FAIL silent-json: %s\n' "$out" >&2; }
check "silent-dbtp-null" '"dbtp": null' "$out"

# 10. A negative delta (a PipeWire restart resetting the cumulative ERR
# counters) clamps to 0x and re-bases the state (the review's repro 3).
printf '100
' > "$TD/state10"
out=$("$SCRIPT" --settings-file "$TD/settings-forced" --top-file "$TD/top-clean" --state-file "$TD/state10")
check "restart-clamp" '"text": "512@48k 2% 0x"' "$out"
check "restart-rebase" '(cumulative 0)' "$out"

# 11. Issue #3: the tooltip names the interface, and the text and tooltip
# carry the DSP load (max B/Q across nodes: 0.04 on the alsa node -> 4%).
out=$("$SCRIPT" --settings-file "$TD/settings-forced" --top-file "$TD/top-xrun" --state-file "$TD/state11")
check "iface-name" 'usb-focusrite' "$out"
check "dsp-text"   '512@48k 4%'    "$out"
check "dsp-tip"    'dsp load: 4% of the period budget' "$out"

# 12. Issue #3: an interval with new ERRs appends one line to the xrun log.
export OMARCHY_STUDIO_XRUN_LOG="$TD/xruns.log"
out=$("$SCRIPT" --settings-file "$TD/settings-forced" --top-file "$TD/top-xrun" --state-file "$TD/state12")
[ -f "$TD/xruns.log" ] && pass=$((pass + 1)) || { fail=$((fail + 1)); printf 'FAIL xrun-log-missing\n' >&2; }
check "xrun-log-line" 'xruns=3 cumulative=3 quantum=512 rate=48000 dsp=4%' "$(cat "$TD/xruns.log" 2>/dev/null)"

# 13. A clean interval writes no xrun-log line.
rm -f "$TD/xruns.log"
out=$("$SCRIPT" --settings-file "$TD/settings-forced" --top-file "$TD/top-clean" --state-file "$TD/state13")
[ ! -f "$TD/xruns.log" ] && pass=$((pass + 1)) || { fail=$((fail + 1)); printf 'FAIL xrun-log-on-clean: %s\n' "$(cat "$TD/xruns.log")" >&2; }
unset OMARCHY_STUDIO_XRUN_LOG

printf '%d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]

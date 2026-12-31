#!/usr/bin/env bash
# test_workflow_e2e.sh — static checks for the music/podcast workflow artifacts:
# tools/pipe-audio/workflow_e2e.sh (the lab runner), workflow_session.lua (the
# REAPER session), docs/music-podcast-workflow.md (the guide), and the receipt.
#
# The lab run itself needs PipeWire + a headless REAPER build and is NOT run
# here: this test verifies the scripts bail cleanly without their dependencies,
# and that the guide, receipt, scripts, and CI render config stay consistent.
# Exit 1 only on a real inconsistency.
set -u
cd "$(dirname "$0")/.." || exit 1

pass=0; fail=0
eq() { if [ "$2" = "$3" ]; then pass=$((pass + 1)); else
  fail=$((fail + 1)); printf 'FAIL %s\n  want: %s\n  got:  %s\n' "$1" "$2" "$3" >&2; fi; }
has() { if printf '%s' "$3" | grep -qF -- "$2"; then pass=$((pass + 1)); else
  fail=$((fail + 1)); printf 'FAIL %s\n  wanted substring: %s\n  got: %s\n' "$1" "$2" "$3" >&2; fi; }

E2E=tools/pipe-audio/workflow_e2e.sh
LUA=tools/pipe-audio/workflow_session.lua
GUIDE=docs/music-podcast-workflow.md
RECEIPT=receipts/2026-12-30-music-podcast-pipewire-workflow.md

for f in "$E2E" "$LUA" "$GUIDE" "$RECEIPT"; do
  [ -f "$f" ] || { printf 'FAIL missing %s\n' "$f" >&2; exit 1; }
done

bash -n "$E2E" && pass=$((pass + 1)) || { fail=$((fail + 1)); printf 'FAIL %s: syntax\n' "$E2E" >&2; }

# Without a REAPER build the script must refuse cleanly, exit 2, before touching anything.
TD=$(mktemp -d /tmp/workflow-e2e-test.XXXXXX)
trap 'rm -rf "$TD"' EXIT
err=$(REAPER_DIR="$TD/no-reaper" bash "$E2E" "$TD/lab" 2>&1); rc=$?
eq "no REAPER: exits 2" 2 "$rc"
has "no REAPER: names the missing binary" "has no reaper binary" "$err"
[ -d "$TD/lab" ] && { fail=$((fail + 1)); printf 'FAIL refusal: created the lab dir before checking REAPER\n' >&2; } || pass=$((pass + 1))

# Missing required tools must also refuse with exit 2 (script checks pw-cli early).
if ! command -v pw-cli > /dev/null; then
  err=$(PATH="$TD/bin:/usr/bin:/bin" REAPER_DIR="$TD/no-reaper" bash "$E2E" "$TD/lab" 2>&1); rc=$?
  eq "no PipeWire tools: exits 2" 2 "$rc"
fi

# The session script must keep its deferred loop failure-visible and record-safe.
has "lua: defer loop is pcall-wrapped" "pcall(tick)" "$(cat "$LUA")"
has "lua: sets a record path before recording" 'GetSetProjectInfo_String(0, "RECORD_PATH"' "$(cat "$LUA")"
has "lua: waits for the harness handshake" "WF_GO" "$(cat "$LUA")"

# The RENDER_CFG the session renders must be the same 24-bit WAV block CI renders.
eq "render cfg matches the CI host-matrix render" \
  "$(grep -o 'ZXZhdxgAAQ==' tests/test_clap_host_matrix.sh | head -1)" \
  "$(grep -o 'ZXZhdxgAAQ==' "$LUA" | head -1)"

# Every docs/receipts path the guide links must exist.
for ref in $(grep -oE '\]\((\.\./|\.\./\.\./)*(receipts|docs|benchmarks|packaging|tests)/[^)#]+' "$GUIDE" \
             | sed 's/](//' | sed 's|^\(\.\./\)*||' | sort -u); do
  if [ -f "$ref" ]; then pass=$((pass + 1)); else
    fail=$((fail + 1)); printf 'FAIL guide links missing %s\n' "$ref" >&2; fi
done

# The receipt's evidence directory and the files it quotes must exist.
for f in run.log reaper-session.log capture-autolinks.txt xrunc-record.log render-stats.txt \
         podcast-session.RPP labmic-finding.txt swell-clicks-head.txt settings-forced.txt; do
  if [ -f "receipts/pipe-audio/workflow-48000-128/$f" ]; then pass=$((pass + 1)); else
    fail=$((fail + 1)); printf 'FAIL receipt evidence missing %s\n' "$f" >&2; fi
done
has "receipt quotes the pass verdict" "PASS as a workflow verification" "$(cat "$RECEIPT")"
has "receipt records the no-hardware limit" "no A2/A5 hardware gate" "$(cat "$RECEIPT")"

# The guide must not overclaim: hardware gates stay gated.
grep -q "Only a run with a cabled interface can satisfy" "$GUIDE" \
  && pass=$((pass + 1)) || { fail=$((fail + 1)); printf 'FAIL guide: no hardware-gate caveat\n' >&2; }

printf 'test_workflow_e2e: %s passed, %s failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]

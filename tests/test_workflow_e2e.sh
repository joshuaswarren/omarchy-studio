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
MATRIX=docs/pro-audio/verification-matrix.md

for f in "$E2E" "$LUA" "$GUIDE" "$RECEIPT" "$MATRIX"; do
  [ -f "$f" ] || { printf 'FAIL missing %s\n' "$f" >&2; exit 1; }
done

bash -n "$E2E" && pass=$((pass + 1)) || { fail=$((fail + 1)); printf 'FAIL %s: syntax\n' "$E2E" >&2; }

# Without a REAPER build the script must refuse cleanly, exit 2, before touching anything.
# Stub the CLI prerequisites on PATH so this check runs identically on CI hosts without PipeWire.
TD=$(mktemp -d /tmp/workflow-e2e-test.XXXXXX) || exit 1
[ -n "$TD" ] && [ -d "$TD" ] || exit 1
trap 'rm -rf "$TD"' EXIT
mkdir -p "$TD/bin" "$TD/min-bin"
for t in pipewire wireplumber dbus-daemon pw-cli pw-cat pw-record pw-play \
         pw-link pw-metadata pw-jack jack_lsp wpctl sox soxi ffmpeg ffprobe; do
  printf '#!/bin/sh\nexit 0\n' > "$TD/bin/$t"
  chmod +x "$TD/bin/$t"
done
BASH_BIN=$(command -v bash)
ln -s "$(command -v readlink)" "$TD/min-bin/readlink"
ln -s "$(command -v dirname)" "$TD/min-bin/dirname"

err=$(PATH="$TD/bin:/usr/bin:/bin" REAPER_DIR="$TD/no-reaper" "$BASH_BIN" "$E2E" "$TD/lab" 2>&1); rc=$?
eq "no REAPER: exits 2" 2 "$rc"
has "no REAPER: names the missing binary" "has no reaper binary" "$err"
[ -d "$TD/lab" ] && { fail=$((fail + 1)); printf 'FAIL refusal: created the lab dir before checking REAPER\n' >&2; } || pass=$((pass + 1))

# Missing required tools must also refuse with exit 2 before creating the lab dir.
err=$(PATH="$TD/min-bin" REAPER_DIR="$TD/no-reaper" "$BASH_BIN" "$E2E" "$TD/lab" 2>&1); rc=$?
eq "no PipeWire tools: exits 2" 2 "$rc"
has "no PipeWire tools: names missing tool" "not found" "$err"
[ -d "$TD/lab" ] && { fail=$((fail + 1)); printf 'FAIL refusal: created the lab dir before checking tools\n' >&2; } || pass=$((pass + 1))

# The session script must keep its deferred loop failure-visible and record-safe.
has "lua: defer loop is pcall-wrapped" "pcall(tick)" "$(cat "$LUA")"
has "lua: sets a record path before recording" 'GetSetProjectInfo_String(0, "RECORD_PATH"' "$(cat "$LUA")"
has "lua: waits for the harness handshake" "WF_GO" "$(cat "$LUA")"

# The RENDER_CFG the session renders must be the same 24-bit WAV block CI renders.
eq "render cfg matches the CI host-matrix render" \
  "$(grep -o 'ZXZhdxgAAQ==' tests/test_clap_host_matrix.sh | head -1)" \
  "$(grep -o 'ZXZhdxgAAQ==' "$LUA" | head -1)"

# Every repo-relative path the guide links must exist (file or directory).
for ref in $(grep -oE '\]\((\.\./|\.\./\.\./)*(receipts|docs|benchmarks|packaging|tests|tools)/[^)#]+' "$GUIDE" \
             | sed 's/](//' | sed 's|^\(\.\./\)*||' | sort -u); do
  if [ -e "$ref" ]; then pass=$((pass + 1)); else
    fail=$((fail + 1)); printf 'FAIL guide links missing %s\n' "$ref" >&2; fi
done

# The receipt's evidence directory and the committed files it quotes must exist.
for f in capture-autolinks.txt capture-stats.txt deliverable-flac.txt deliverable-mp3.txt \
         env.txt labmic-finding.txt phase2-verdict.txt phase4-verdict.txt \
         podcast-session.RPP pw-links-recording.txt render-ffprobe.json render-stats.txt \
         settings-before.txt settings-forced.txt swell-clicks-head.txt; do
  if [ -f "receipts/pipe-audio/workflow-48000-128/$f" ]; then pass=$((pass + 1)); else
    fail=$((fail + 1)); printf 'FAIL receipt evidence missing %s\n' "$f" >&2; fi
done
has "receipt quotes the pass verdict" "PASS as a workflow verification" "$(cat "$RECEIPT")"
has "receipt records the no-hardware limit" "no A2/A5 hardware gate" "$(cat "$RECEIPT")"

# Guide covers verified low-latency settings, cites measured receipts, and links bidirectionally
# with the Pro Audio verification matrix without overclaiming hardware gates.
guide_text=$(cat "$GUIDE")
matrix_text=$(cat "$MATRIX")
has "guide: verified low-latency settings heading" "## Verified low-latency settings" "$guide_text"
has "guide: records REAPER JACK device mode" "linux_audio_mode=0" "$guide_text"
has "guide: records PipeWire JACK drop-in path" "jack.conf.d" "$guide_text"
has "guide: records PipeWire forced quantum lever" "clock.force-quantum" "$guide_text"
has "guide: links to verification matrix" "pro-audio/verification-matrix.md" "$guide_text"
has "guide: cites Omarchy Pro Audio REAPER receipt" "2027-01-01-reaper-omarchy-proaudio-rtl.md" "$guide_text"
has "guide: cites Bitwig receipt" "2026-12-29-bitwig-pipewire-latency.md" "$guide_text"
has "guide: cites Ardour receipt" "2026-12-27-ardour-pipewire-64.md" "$guide_text"
has "guide: hardware-gate caveat" "Only a run with a cabled interface can satisfy" "$guide_text"
has "matrix: links to music/podcast workflow guide" "../music-podcast-workflow.md" "$matrix_text"
has "matrix: links to workflow receipt" "2026-12-30-music-podcast-pipewire-workflow.md" "$matrix_text"

printf 'test_workflow_e2e: %s passed, %s failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]

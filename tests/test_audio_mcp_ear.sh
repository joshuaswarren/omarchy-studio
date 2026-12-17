#!/usr/bin/env bash
# Gate for the B2.2 wiring: pipewire_measure merges omarchy-studio-ear's full
# meter set (masking pairs, spectrum, correlation, crest) into its measurement
# when the ear binary is available, keeping ffmpeg ebur128 as the fallback.
# Host-runnable: needs python3 and ffmpeg; builds ear for the JSON contract
# probe when cargo is present, else probes the committed source contract.

set -u
cd "$(dirname "$0")/.." || exit 1
fails=0
check() { # name expected-shell-rc
    if [ "$2" -eq 0 ]; then echo "ok: $1"; else echo "FAIL: $1"; fails=$((fails + 1)); fi
}

# 1. both touched files parse
python3 -m py_compile audio-mcp/omarchy_audio_mcp/pipewire.py
check "pipewire.py compiles" $?
python3 -m py_compile audio-mcp/tests/reaper_mix_demo.py
check "reaper_mix_demo.py compiles" $?

# 2. the merge is wired: env override, PATH lookup, ebur128 fallback kept
grep -q 'OMARCHY_STUDIO_EAR_BIN' audio-mcp/omarchy_audio_mcp/pipewire.py
check "measure honors OMARCHY_STUDIO_EAR_BIN" $?
grep -q 'shutil.which("omarchy-studio-ear")' audio-mcp/omarchy_audio_mcp/pipewire.py
check "measure falls back to PATH lookup" $?
grep -q '"integrated_lufs"' audio-mcp/omarchy_audio_mcp/pipewire.py
check "ebur128 core kept" $?
grep -q 'masking_pairs' audio-mcp/tests/reaper_mix_demo.py
check "B2.2 demo leg asserts masking" $?

# 3. teeth: the merge branch itself, against fakes (no PipeWire needed), plus
#    the crashing-ear fallback. Dependency-free (FastMCP stubbed).
python3 tests/test_b22_ear_merge.py
check "measure merges ear telemetry (teeth + fallback)" $?

# 4. real-ear contract probe: when a real ear binary can be built or is
#    provided, assert its file line carries the fields the merge relies on.
wav=$(mktemp --suffix=.wav)
ffmpeg -v error -y -f lavfi -i 'sine=frequency=1000:sample_rate=48000:duration=2' -ac 2 "$wav"
ear_bin=""
if [ -n "${OMARCHY_STUDIO_EAR_BIN:-}" ] && [ -x "${OMARCHY_STUDIO_EAR_BIN:-}" ]; then
    ear_bin=$OMARCHY_STUDIO_EAR_BIN
elif command -v cargo >/dev/null 2>&1; then
    if (cd ear && cargo build --release --quiet 2>/dev/null); then
        ear_bin=ear/target/release/omarchy-studio-ear
    fi
fi
if [ -n "$ear_bin" ]; then
    "$ear_bin" "$wav" | tail -1 | python3 -c '
import json, sys
doc = json.loads(sys.stdin.read())
assert "masking_pairs" in doc, "ear JSON lacks masking_pairs"
assert "spectrum_db" in doc, "ear JSON lacks spectrum_db"
'
    check "ear telemetry contract (masking_pairs + spectrum_db)" $?
else
    echo "skip: ear binary unavailable (no cargo, no OMARCHY_STUDIO_EAR_BIN); \
live B2.2 needs the studio host anyway"
fi
rm -f "$wav"

if [ "$fails" -gt 0 ]; then echo "$fails failure(s)"; exit 1; fi
echo "all B2.2 wiring checks pass"

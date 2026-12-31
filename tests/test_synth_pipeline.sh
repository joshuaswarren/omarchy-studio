#!/usr/bin/env bash
# test_synth_pipeline.sh — Track B3 prompt-to-CLAP pipeline on the real toolchain.
#
#   synth prompt -> Faust source -> `synth run` (faust2clap -> .clap ->
#   omarchy-studio-clap-render -> ear dspgate -> install into a temp CLAP dir)
#   -> the installed .clap is loaded again by the CLAP host and measured.
#
# Needs faust + faust2clap (Faust >= 2.74), cmake and cc; the CLAP SDK and
# clap-helpers where faust2clap finds them (CLAP_SDK_DIR, see `faust2clap
# --help`); CLAP headers for the renderer (CLAP_INCLUDE or /usr/include);
# and cargo or DSPGATE. Skips, exit 0, when any is missing.
set -u
cd "$(dirname "$0")/.." || exit 1
PKG=packaging/omarchy-studio-base
CLI=$PWD/$PKG/omarchy-studio
INC=${CLAP_INCLUDE:-/usr/include}
TD=$(mktemp -d /tmp/synth-pipeline-test.XXXXXX)
trap 'rm -rf "$TD"' EXIT
pass=0
fail=0
note() { printf 'test_synth_pipeline: %s\n' "$*"; }
check() { # $1=name $2=expected-substring-or-file $3=actual-or-mode
  local name=$1 want=$2 have=$3
  if [ "$3" = "--file" ]; then
    [ -f "$want" ] && have=present || have=missing
    want=present
  elif [ "$3" = "--nofile" ]; then
    [ -f "$want" ] && have=present || have=missing
    want=missing
  fi
  if printf '%s' "$have" | grep -qF -- "$want"; then
    pass=$((pass + 1))
  else
    fail=$((fail + 1))
    printf 'FAIL %s\n  wanted: %s\n  got: %s\n' "$name" "$want" "$have" >&2
  fi
}

missing=
for t in faust faust2clap cmake cc; do
  command -v "$t" >/dev/null || missing="$missing $t"
done
[ -f "$INC/clap/clap.h" ] || missing="$missing CLAP headers (CLAP_INCLUDE)"
# faust2clap needs clap/clap.h and clap/helpers: CLAP_SDK_DIR, or a merged
# /usr/include. Anything else is left to faust2clap's own search.
if [ -z "${CLAP_SDK_DIR:-}" ] && [ ! -d "$INC/clap/helpers" ]; then
  missing="$missing clap-helpers (set CLAP_SDK_DIR to a dir holding clap-sdk/include and clap-helpers/include)"
fi
if [ -z "${DSPGATE:-}" ] && ! command -v cargo >/dev/null; then
  missing="$missing cargo or DSPGATE"
fi
[ -z "$missing" ] || { note "SKIPPED (needs:$missing)"; exit 0; }

# The packaged tools are not required: build the renderer, the structural
# validator and the dspgate from this tree and put them first on PATH.
mkdir -p "$TD/bin" "$TD/home"
cc -O2 -Wall -Wextra -Werror -I"$INC" -o "$TD/bin/omarchy-studio-clap-render" \
  "$PKG/clap-render.c" -ldl -lm -lpthread || { note "cannot build renderer"; exit 1; }
cc -O2 -Wall -Wextra -Werror -I"$INC" -o "$TD/bin/omarchy-studio-clap-validate" \
  "$PKG/clap-validate.c" -ldl -lm || { note "cannot build validator"; exit 1; }
if [ -z "${DSPGATE:-}" ]; then
  (cd ear && cargo build -q --release) || { note "cannot build ear"; exit 1; }
  DSPGATE=$PWD/ear/target/release/omarchy-studio-ear
fi
export PATH="$TD/bin:$PATH" DSPGATE HOME="$TD/home"
# HOME is a scratch dir: any install that bypasses the gate lands where the
# test can see it. `synth install` itself is redirected into $TD/clap.
export OMARCHY_STUDIO_ROOT="$TD/root" CLAP_DIR="$TD/clap"
note "faust: $(faust --version | head -1) | $(uname -m) | CC=$(cc --version | head -1)"

# 1. the prompt compiles to Faust source.
P='lowpass at 2.5 khz with resonance 0.8'
out=$(bash "$CLI" synth prompt "$P" "$TD/warm-lowpass.dsp" 2>&1); rc=$?
check "synth prompt rc" "0" "$rc"
check "synth prompt writes" "$TD/warm-lowpass.dsp" "--file"

# 2. the whole chain: compile -> render -> gate -> install, gated install only.
out=$(bash "$CLI" synth run "$TD/warm-lowpass.dsp" "$TD/render" 2>&1); rc=$?
check "synth run rc" "0" "$rc"
check "synth run builds" "$TD/warm-lowpass.clap" "--file"
check "synth run installs" "omarchy-studio: installed $TD/clap/warm-lowpass.clap" "$out"
check "synth run installs gated build" "$TD/clap/warm-lowpass.clap" "--file"
check "faust2clap never installed ungated" "$TD/home/.clap/warm-lowpass.clap" "--nofile"
check "gate passed" '"pass":true' "$out"
ok=$(cat "$TD/render/gate.ok")
check "gate.ok binds build" "build_sha256=$(sha256sum "$TD/clap/warm-lowpass.clap" | awk '{print $1}')" "$ok"
check "gate.ok structural ran" '"fender-studio-pro-generic-editor-single-knob":"pass"' "$ok"
check "gate.ok names the faust waiver" "clap_validate_waived=plugin-requires-bypass" "$ok"

# 3. the installed .clap is the measured build and still processes audio the
#    way the prompt says: a 997 Hz tone is cut hard by a 200 Hz cutoff and
#    passes at 20 kHz. The host loads it from the CLAP dir exactly as a DAW
#    would after a rescan.
check "installed is the measured build" "$(cat "$TD/render/build.sha256")" "$(sha256sum "$TD/clap/warm-lowpass.clap" | awk '{print $1}')"
rms_db() { # $1=32-bit float wav -> RMS of all samples in dBFS
  od -A n -v -t f4 -j 44 "$1" | tr -s ' ' '\n' | awk 'NF { s += $1 * $1; n++ } END { printf "%.2f", 10 * log(s / n) / log(10) }'
}
mkdir -p "$TD/low" "$TD/high" # the renderer writes into an existing dir, as `synth render` ensures
omarchy-studio-clap-render --set lowpass_cutoff=200 "$TD/clap/warm-lowpass.clap" "$TD/low" >/dev/null 2>&1 || check "reload at 200 Hz" "0" "1"
omarchy-studio-clap-render --set lowpass_cutoff=20000 "$TD/clap/warm-lowpass.clap" "$TD/high" >/dev/null 2>&1 || check "reload at 20 kHz" "0" "1"
lo=$(rms_db "$TD/low/tone.wav"); hi=$(rms_db "$TD/high/tone.wav")
note "997 Hz tone through the installed plugin: cutoff 200 Hz -> ${lo} dBFS RMS, cutoff 20 kHz -> ${hi} dBFS RMS"
check "low cutoff attenuates" "cut" "$(awk -v lo="$lo" 'BEGIN { print (lo <= -20) ? "cut" : "not cut: " lo }')"
check "high cutoff passes" "pass" "$(awk -v hi="$hi" 'BEGIN { print (hi >= -10) ? "pass" : "too low: " hi }')"
check "cutoff knob moves the filter" "moves" "$(awk -v lo="$lo" -v hi="$hi" 'BEGIN { print (hi - lo >= 15) ? "moves" : "static: " hi - lo " dB" }')"

# 4. negative control: the same filter without the generated output floor
#    fails the gate on the real toolchain — the PASS above is not vacuous.
cat > "$TD/naive.dsp" << 'EOF'
import("stdfaust.lib");
cutoff = hslider("cutoff", 1000, 20, 20000, 1);
process = _, _ : fi.lowpass(2, cutoff), fi.lowpass(2, cutoff);
EOF
bash "$CLI" synth compile "$TD/naive.dsp" >/dev/null 2>&1 || check "naive compiles" "0" "1"
bash "$CLI" synth render "$TD/naive.dsp" "$TD/nrender" >/dev/null 2>&1 || check "naive renders" "0" "1"
out=$(bash "$CLI" synth gate "$TD/nrender" 2>&1); rc=$?
check "naive fails the gate rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "naive fails on subnormals" "NaN/Inf/subnormal samples" "$out"
check "naive never marked" "$TD/nrender/gate.ok" "--nofile"

printf 'test_synth_pipeline: %d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ] || exit 1
note "PASS"

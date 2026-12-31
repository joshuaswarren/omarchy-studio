#!/usr/bin/env bash
# test_clap_host_matrix.sh — probe the prompt-to-CLAP plugin through the three
# target DAW hosts and write one machine-readable row per host.
#
#   REAPER 7.x  offline:  -renderproject over a hand-written .rpp, then the WAV
#                         is measured with tools/clap_tone.py (pass only when
#                         the tone actually went through the plugin).
#   Bitwig      blocked:  its PluginHost CLI hands create_plugin an empty id and
#                         crashes before process(); no headless alternative.
#   Ardour      unsupported: no CLAP plugin type exists in Ardour 9 (verified
#                         against package, nightly bundle and source tree).
#
# REAPER needs the tarball's binary (REAPER=... or REAPER_DIR=...) or `reaper`
# on PATH, xorg-server-xvfb, and the prompt toolchain (faust + faust2clap,
# CLAP_SDK_DIR / CLAP headers) or a prebuilt CLAP=... plugin. Hosts without a
# probe SKIP in the results JSON rather than guessing a status. Exit 1 only
# when a probed host violates its contract (a tone that failed to attenuate),
# or when REQUIRE_REAPER=1 (CI) and the REAPER probe could not run.
# Results go to HOST_MATRIX_OUT (default build/clap-host-results.json); the
# committed evidence matrix is docs/pro-audio/clap-host-compatibility.json and
# is updated by hand from receipts, never by this script.
set -u
cd "$(dirname "$0")/.." || exit 1
OUT=${HOST_MATRIX_OUT:-build/clap-host-results.json}
mkdir -p "$(dirname "$OUT")"
now=$(date -u +%Y-%m-%dT%H:%M:%SZ)
TD=$(mktemp -d /tmp/clap-host-matrix.XXXXXX)
trap 'rm -rf "$TD"' EXIT
mkdir -p "$TD/home"

json_str() { printf '%s' "$1" | python3 -c 'import json,sys;print(json.dumps(sys.stdin.read()))'; }
row() { # host name status fragment...
  local host=$1 name=$2 status=$3
  shift 3
  {
    printf '{"name":%s,"status":%s' "$(json_str "$name")" "$(json_str "$status")"
    [ "$#" -gt 0 ] && printf ',%s' "$*"
    printf '}\n'
  } > "$TD/$host-row.json"
}

# ---- the prompt-generated plugin ---------------------------------------------------
plugin=${CLAP:-}
plugin_src=""
if [ -z "$plugin" ] && command -v faust >/dev/null && command -v faust2clap >/dev/null; then
  CLI=packaging/omarchy-studio-base/omarchy-studio
  HOME=$TD/home bash "$CLI" synth prompt 'lowpass at 200 hz' \
    "$TD/g20host.dsp" >"$TD/prompt.log" 2>&1 || {
    echo "test_clap_host_matrix: synth prompt failed:"; cat "$TD/prompt.log"; exit 1; }
  plugin_src=$TD/g20host.dsp
  plugin=$TD/g20host.clap
  HOME=$TD/home bash "$CLI" synth compile "$plugin_src" >"$TD/compile.log" 2>&1 || {
    echo "test_clap_host_matrix: faust2clap failed:"; cat "$TD/compile.log"; exit 1; }
  [ -f "$plugin" ] || { echo "test_clap_host_matrix: no $plugin after compile"; cat "$TD/compile.log"; exit 1; }
fi

# ---- REAPER: offline render through the plugin --------------------------------------
reaper_probe() {
  local reaper_bin=${REAPER:-}
  if [ -z "$reaper_bin" ] && [ -n "${REAPER_DIR:-}" ]; then
    # The tarball layout and the Arch package disagree about one level.
    for cand in "$REAPER_DIR/reaper" "$REAPER_DIR/REAPER/reaper"; do
      [ -x "$cand" ] && { reaper_bin=$cand; break; }
    done
  fi
  if [ -z "$reaper_bin" ]; then reaper_bin=$(command -v reaper || true); fi
  if [ -z "$reaper_bin" ] || ! [ -x "$reaper_bin" ] || [ ! -f "$plugin" ] || \
     ! command -v xvfb-run >/dev/null; then
    row reaper "REAPER 7.x" skipped '"probe":"offline-render","reason":"REAPER binary, prompt-built plugin or xvfb-run missing"'
    return 0
  fi
  local validator=${CLAP_VALIDATE:-omarchy-studio-clap-validate}
  if ! command -v cc >/dev/null || [ ! -f "${CLAP_INCLUDE:-/usr/include}/clap/clap.h" ]; then
    row reaper "REAPER 7.x" skipped '"probe":"offline-render","reason":"CLAP headers or cc missing (need the validator for the plugin id)"'
    return 0
  fi
  if [ "$(command -v "$validator" || true)" = "" ]; then
    INC=${CLAP_INCLUDE:-/usr/include}
    cc -O2 -Wall -Wextra -Werror -I"$INC" -o "$TD/validate" \
      packaging/omarchy-studio-base/clap-validate.c -ldl -lm || {
      row reaper "REAPER 7.x" skipped '"probe":"offline-render","reason":"clap-validate did not build"'; return 0; }
    validator=$TD/validate
  fi
  python3 tools/clap_tone.py write "$TD/in.wav" --frequency 997 --seconds 1 --amplitude 0.25 >/dev/null

  # REAPER resolves CLAP plugins through its scan cache, not the .rpp path.
  local id name
  id=$("$validator" "$plugin" 2>/dev/null | python3 -c 'import json,sys;print(json.load(sys.stdin)["plugin"])' 2>/dev/null || true)
  [ -n "$id" ] || { echo "test_clap_host_matrix: cannot read plugin id"; return 1; }
  name=$(basename "$plugin" .clap)
  mkdir -p "$TD/cfg" "$TD/render"
  cat > "$TD/cfg/reaper-clap-linux-x86_64.ini" <<EOF
[$name.clap]
$id=0|$name (omarchy-studio synth prompt)
EOF
  cat > "$TD/cfg/reaper.ini" <<'EOF'
[audioconfig]
audiodev=dummy
mode=0
[reaper]
audiocfgopen=0
EOF
  cat > "$TD/probe.rpp" <<EOF
<REAPER_PROJECT 0.1 "7.86/linux-x86_64" 0
  RENDER_FILE "$TD/render/tone.wav"
  RENDER_FMT 0 2 48000
  RENDER_RANGE 0 0 1 0 1000
  SAMPLERATE 48000 1 0
  <RENDER_CFG
    ZXZhdxgAAQ==
  >
  <TRACK
    NAME "probe"
    <FXCHAIN
      <CLAP "CLAP: $name (omarchy-studio synth prompt)" $id ""
        CFG 4 0 0 ""
      >
    >
    <ITEM
      POSITION 0
      LENGTH 1
      <SOURCE WAVE
        FILE "$TD/in.wav"
      >
    >
  >
>
EOF
  # A missing plugin renders dry with exit 0, so the verdict is the audio.
  local rc=0
  CLAP_PATH=$TD HOME=$TD/home timeout 300 xvfb-run -a "$reaper_bin" \
    -newinst -nosplash -ignoreerrors -cfgfile "$TD/cfg/reaper.ini" \
    -renderproject "$TD/probe.rpp" >"$TD/reaper.log" 2>&1 || rc=$?
  if [ ! -s "$TD/render/tone.wav" ]; then
    row reaper "REAPER 7.x" fail "\"probe\":\"offline-render\",\"reason\":\"no render output\",\"exit\":$rc,\"log\":$(json_str "$(tail -5 "$TD/reaper.log")")"
    return 1
  fi
  local delta pass verdict
  pass=fail
  if verdict=$(python3 tools/clap_tone.py check-attenuation "$TD/in.wav" "$TD/render/tone.wav"); then
    pass=pass
  fi
  printf 'reaper compare: %s\n' "$verdict"
  delta=$(printf '%s' "$verdict" | python3 -c '
import json, math, sys
try:
    d = json.load(sys.stdin)["rms_delta_db"]
except Exception:
    print("null")
else:
    print("%.2f" % d if math.isfinite(d) else "null")')
  # The 200 Hz lowpass must cut a 997 Hz tone hard; a dry render is ~0 dB.
  # Silence fails too: infinite attenuation is not evidence that the plugin ran.
  row reaper "REAPER 7.x" "$pass" "\"probe\":\"offline-render\",\"rms_delta_db\":$delta,\"exit\":$rc"
  [ "$pass" = pass ]
}

# ---- Bitwig: the only headless entry point is its broken PluginHost CLI -------------
bitwig_probe() {
  local exe=${BITWIG_PLUGINHOST:-/opt/bitwig-studio/bin/BitwigPluginHost-X64-AVX2}
  if [ -z "$plugin" ] || [ ! -f "$plugin" ]; then
    row bitwig "Bitwig Studio 6" skipped '"probe":"pluginhost-cli","reason":"prompt-built plugin missing"'
    return 0
  fi
  if ! [ -x "$exe" ] || ! command -v xvfb-run >/dev/null; then
    row bitwig "Bitwig Studio 6" skipped '"probe":"pluginhost-cli","reason":"Bitwig PluginHost binary or xvfb-run missing"'
    return 0
  fi
  local brc=0 reason
  timeout 60 xvfb-run -a "$exe" test-local "$plugin" >"$TD/bitwig.log" 2>&1 || brc=$?
  if [ "$brc" = 0 ]; then
    row bitwig "Bitwig Studio 6" skipped '"probe":"pluginhost-cli","reason":"test-local exited zero, but the CLI exposes no rendered tone to measure"'
    return 0
  fi
  if [ "$brc" = 124 ]; then
    reason='test-local timed out before producing a measurable tone'
  else
    reason='reproduced here: test-local exits nonzero on the prompt plugin before process()'
  fi
  row bitwig "Bitwig Studio 6" blocked "\"probe\":\"pluginhost-cli\",\"reason\":$(json_str "$reason"),\"exit\":$brc"
}

# ---- Ardour: capability fact, not a guess -------------------------------------------
ardour_probe() {
  local bin=${ARDOUR_BIN:-$(command -v ardour9 || command -v ardour || true)}
  local version=unknown
  [ -n "$bin" ] && version=$("$bin" --version 2>/dev/null | head -1 || echo unknown)
  row ardour "Ardour 9" unsupported "\"native_clap_host\":false,\"reason\":\"no CLAP plugin type in Ardour 9 (source PluginType enum, nightly 9.11.90 bundle and package strings re-verified 2026-12-30)\",\"version\":$(json_str "$version")"
}

rc=0
reaper_probe || rc=1
bitwig_probe
ardour_probe
{
  echo '{'
  echo "  \"generated\": \"$now\","
  echo '  "hosts": {'
  first=1
  for host in reaper bitwig ardour; do
    [ "$first" = 1 ] || printf ', '
    first=0
    printf '"%s": ' "$host"
    tr -d '\n' < "$TD/$host-row.json"
  done
  echo '  }'
  echo '}'
} > "$OUT"

echo "test_clap_host_matrix: wrote $OUT"
python3 - "$OUT" <<'PY' || exit 1
import json, os, sys
with open(sys.argv[1]) as report:
    reaper = json.load(report)["hosts"]["reaper"]
if os.environ.get("REQUIRE_REAPER") == "1" and reaper["status"] != "pass":
    sys.exit(f"test_clap_host_matrix: required REAPER render did not pass: {reaper}")
PY
exit "$rc"

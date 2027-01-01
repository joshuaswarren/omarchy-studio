#!/usr/bin/env bash
# test_clap_host_matrix.sh — probe the prompt-to-CLAP plugin through the three
# target DAW hosts and write one machine-readable row per host.
#
#   REAPER 7.x  offline:  -renderproject over a hand-written .rpp, then the WAV
#                         is measured with tools/clap_tone.py (pass only when
#                         the tone actually went through the plugin).
#   REAPER 7.x  drive:    the same offline render for the newest prompt fixture
#                         (tests/fixtures/prompts/drive-effect.txt, 'warm tape
#                         drive 65%'): a 997 Hz input rendered wet (plugin in
#                         the FX chain), dry (no plugin), missing (CLAP_PATH
#                         emptied) and broken (the DC-bias sibling fixture).
#                         tools/clap_drive_check.py must accept only the wet
#                         render: finite, non-silent, not clipped, DC-clean and
#                         >= 0.3 dB away from the dry render. A missing or
#                         broken plugin fails; hosts without the probe report
#                         "skipped", never pass.
#   REAPER 7.x  reverb:   the same offline render for the reverb fixture
#                         (tests/fixtures/prompts/reverb-effect.txt, 'cathedral
#                         reverb, mix 35%'): one synthetic impulse rendered
#                         wet (plugin active) and with the same FX chain
#                         bypassed (BYPASS 1 0 0). tools/clap_reverb_check.py
#                         must find a finite render with a measurable, decaying
#                         tail after the impulse in the wet render, and must
#                         reject the bypassed render as a negative control
#                         (it is the bare click — no tail).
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

# ---- the drive-effect fixture plugin ------------------------------------------------
# tests/fixtures/prompts/drive-effect.txt is the newest prompt fixture (the
# drive/waveshaper block, 'warm tape drive 65%'). It goes through the same
# real toolchain (synth prompt -> faust2clap) and the same host probe; its
# verdict and its two negative controls are scored by tools/clap_drive_check.py.
drive_plugin=""
if command -v faust >/dev/null && command -v faust2clap >/dev/null; then
  CLI=packaging/omarchy-studio-base/omarchy-studio
  drive_prompt=$(cat tests/fixtures/prompts/drive-effect.txt) || {
    echo "test_clap_host_matrix: cannot read tests/fixtures/prompts/drive-effect.txt"; exit 1; }
  [ -n "$drive_prompt" ] || { echo "test_clap_host_matrix: empty drive-effect prompt fixture"; exit 1; }
  HOME=$TD/home bash "$CLI" synth prompt "$drive_prompt" "$TD/drive-effect.dsp" >"$TD/drive-prompt.log" 2>&1 || {
    echo "test_clap_host_matrix: drive synth prompt failed:"; cat "$TD/drive-prompt.log"; exit 1; }
  cp tests/fixtures/prompts/drive-effect-broken.dsp "$TD/"
  for src in drive-effect drive-effect-broken; do
    HOME=$TD/home bash "$CLI" synth compile "$TD/$src.dsp" >"$TD/$src-compile.log" 2>&1 || {
      echo "test_clap_host_matrix: faust2clap failed on $src:"; cat "$TD/$src-compile.log"; exit 1; }
    [ -f "$TD/$src.clap" ] || { echo "test_clap_host_matrix: no $TD/$src.clap after compile"; exit 1; }
  done
  drive_plugin=$TD/drive-effect.clap
  drive_broken=$TD/drive-effect-broken.clap
fi

# ---- the reverb-effect fixture plugin ----------------------------------------------
# tests/fixtures/prompts/reverb-effect.txt is the reverb prompt fixture
# ('cathedral reverb, mix 35%'). It goes through the same real toolchain
# (synth prompt -> faust2clap); its impulse response is scored by
# tools/clap_reverb_check.py.
reverb_plugin=""
if command -v faust >/dev/null && command -v faust2clap >/dev/null; then
  CLI=packaging/omarchy-studio-base/omarchy-studio
  reverb_prompt=$(cat tests/fixtures/prompts/reverb-effect.txt) || {
    echo "test_clap_host_matrix: cannot read tests/fixtures/prompts/reverb-effect.txt"; exit 1; }
  [ -n "$reverb_prompt" ] || { echo "test_clap_host_matrix: empty reverb-effect prompt fixture"; exit 1; }
  HOME=$TD/home bash "$CLI" synth prompt "$reverb_prompt" "$TD/reverb-effect.dsp" >"$TD/reverb-prompt.log" 2>&1 || {
    echo "test_clap_host_matrix: reverb synth prompt failed:"; cat "$TD/reverb-prompt.log"; exit 1; }
  HOME=$TD/home bash "$CLI" synth compile "$TD/reverb-effect.dsp" >"$TD/reverb-compile.log" 2>&1 || {
    echo "test_clap_host_matrix: faust2clap failed on reverb-effect:"; cat "$TD/reverb-compile.log"; exit 1; }
  [ -f "$TD/reverb-effect.clap" ] || { echo "test_clap_host_matrix: no $TD/reverb-effect.clap after compile"; exit 1; }
  reverb_plugin=$TD/reverb-effect.clap
fi

# ---- REAPER: offline render through the plugin --------------------------------------
# Both offline probes (the lowpass row and the drive-effect fixture below) run
# the same way: REAPER under Xvfb, plugin resolved through the scan cache, the
# verdict taken from the rendered WAV — never from REAPER's exit code.
find_reaper() {
  REAPER_BIN=${REAPER:-}
  if [ -z "$REAPER_BIN" ] && [ -n "${REAPER_DIR:-}" ]; then
    # The tarball layout and the Arch package disagree about one level.
    for cand in "$REAPER_DIR/reaper" "$REAPER_DIR/REAPER/reaper"; do
      [ -x "$cand" ] && { REAPER_BIN=$cand; break; }
    done
  fi
  [ -n "$REAPER_BIN" ] || REAPER_BIN=$(command -v reaper || true)
  [ -n "$REAPER_BIN" ] && [ -x "$REAPER_BIN" ] || REAPER_BIN=""
}

find_validator() {
  # Sets VALIDATOR ("" when unusable) plus the skip reason for the matrix row.
  VALIDATOR=""
  VALIDATOR_REASON=""
  local validator=${CLAP_VALIDATE:-omarchy-studio-clap-validate}
  if ! command -v cc >/dev/null || [ ! -f "${CLAP_INCLUDE:-/usr/include}/clap/clap.h" ]; then
    VALIDATOR_REASON='CLAP headers or cc missing (need the validator for the plugin id)'
    return 0
  fi
  if [ "$(command -v "$validator" || true)" = "" ]; then
    INC=${CLAP_INCLUDE:-/usr/include}
    if ! cc -O2 -Wall -Wextra -Werror -I"$INC" -o "$TD/validate" \
       packaging/omarchy-studio-base/clap-validate.c -ldl -lm; then
      VALIDATOR_REASON='clap-validate did not build'
      return 0
    fi
    validator=$TD/validate
  fi
  VALIDATOR=$validator
}

clap_fxchain() { # $1=plugin name $2=plugin id -> the .rpp FXCHAIN lines
  printf '    <FXCHAIN\n      <CLAP "CLAP: %s (omarchy-studio synth prompt)" %s ""\n        CFG 4 0 0 ""\n      >\n    >\n' "$1" "$2"
}

clap_fxchain_bypassed() { # $1=plugin name $2=plugin id -> the FX chain with the FX bypassed
  # BYPASS 1 0 0 is what REAPER itself writes at FXCHAIN level for a bypassed FX
  # (saved from a live TrackFX_SetEnabled(tr, fx, false)); the render proves it.
  printf '    <FXCHAIN\n      BYPASS 1 0 0\n      <CLAP "CLAP: %s (omarchy-studio synth prompt)" %s ""\n        CFG 4 0 0 ""\n      >\n    >\n' "$1" "$2"
}

cache_section() { # $1=plugin file name $2=id $3=label -> appends a scan-cache entry
  cache_section_in "$TD/cfg" "$1" "$2" "$3"
}

write_probe_rpp() { # $1=out.rpp $2=RENDER_FILE $3=FXCHAIN block ("" = dry) $4=source
  cat > "$1" <<EOF
<REAPER_PROJECT 0.1 "7.86/linux-x86_64" 0
  RENDER_FILE "$2"
  RENDER_FMT 0 2 48000
  RENDER_RANGE 0 0 1 0 1000
  SAMPLERATE 48000 1 0
  <RENDER_CFG
    ZXZhdxgAAQ==
  >
  <TRACK
    NAME "probe"
$3
    <ITEM
      POSITION 0
      LENGTH 1
      <SOURCE WAVE
        FILE "$4"
      >
    >
  >
>
EOF
}

write_reaper_ini() { # $1=config dir (default: the lowpass probe's)
  local dir=${1:-$TD/cfg}
  mkdir -p "$dir"
  cat > "$dir/reaper.ini" <<'EOF'
[audioconfig]
audiodev=dummy
mode=0
[reaper]
audiocfgopen=0
EOF
}

cache_section_in() { # $1=config dir $2=plugin file name $3=id $4=label
  mkdir -p "$1"
  { printf '[%s]\n' "$2"; printf '%s=0|%s\n' "$3" "$4"; } >> "$1/reaper-clap-linux-x86_64.ini"
}

reaper_offline_render() { # $1=rpp $2=logfile $3=CLAP_PATH $4=config dir
  # Each probe renders in its own config dir: REAPER rewrites the scan cache
  # with its own sections for every .clap in CLAP_PATH, so hand-appended
  # sections in a shared config dir duplicate them and the first render after
  # the append loads nothing (a dry render that looks like a missing plugin).
  local cfgdir=${4:-$TD/cfg}
  CLAP_PATH=${3:-$TD} HOME=$TD/home timeout 300 xvfb-run -a "$REAPER_BIN" \
    -newinst -nosplash -ignoreerrors -cfgfile "$cfgdir/reaper.ini" \
    -renderproject "$1" >"$2" 2>&1
}

plugin_id() { # $1=validator $2=plugin -> the id REAPER's scan cache must carry
  "$1" "$2" 2>/dev/null | python3 -c 'import json,sys;print(json.load(sys.stdin)["plugin"])' 2>/dev/null
}

reaper_probe() {
  find_reaper; find_validator
  if [ -z "$REAPER_BIN" ] || [ ! -f "$plugin" ] || ! command -v xvfb-run >/dev/null; then
    row reaper "REAPER 7.x" skipped '"probe":"offline-render","reason":"REAPER binary, prompt-built plugin or xvfb-run missing"'
    return 0
  fi
  if [ -n "$VALIDATOR_REASON" ]; then
    row reaper "REAPER 7.x" skipped "\"probe\":\"offline-render\",\"reason\":$(json_str "$VALIDATOR_REASON")"
    return 0
  fi
  python3 tools/clap_tone.py write "$TD/in.wav" --frequency 997 --seconds 1 --amplitude 0.25 >/dev/null

  # REAPER resolves CLAP plugins through its scan cache, not the .rpp path.
  local id name
  id=$(plugin_id "$VALIDATOR" "$plugin")
  [ -n "$id" ] || { echo "test_clap_host_matrix: cannot read plugin id"; return 1; }
  name=$(basename "$plugin" .clap)
  write_reaper_ini
  cache_section "$name.clap" "$id" "$name (omarchy-studio synth prompt)"
  write_probe_rpp "$TD/probe.rpp" "$TD/render/tone.wav" "$(clap_fxchain "$name" "$id")" "$TD/in.wav"
  # A missing plugin renders dry with exit 0, so the verdict is the audio.
  local rc=0
  reaper_offline_render "$TD/probe.rpp" "$TD/reaper.log" || rc=$?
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

# ---- REAPER: the drive-effect fixture, headless -------------------------------------
# The lowpass row above proves the host-load pipeline; this proves it for the
# newest audio-effect fixture. One known input (997 Hz, 0.7, 1 s) is rendered
# four times under Xvfb: through the drive CLAP (wet), with no plugin (dry),
# with the plugin deliberately absent from CLAP_PATH (missing), and through the
# deliberately broken DC-bias sibling fixture. tools/clap_drive_check.py must
# accept only the wet render — a missing or broken plugin is a FAIL, not a skip.
reaper_drive_probe() {
  find_reaper; find_validator
  if [ -z "$REAPER_BIN" ] || [ -z "$drive_plugin" ] || [ ! -f "$drive_plugin" ] || \
     ! command -v xvfb-run >/dev/null; then
    row drive_effect "drive-effect fixture" skipped '"probe":"offline-render","reason":"REAPER binary, drive-effect plugin or xvfb-run missing (needs faust + faust2clap for the fixture build)"'
    echo "test_clap_host_matrix: drive-effect host probe SKIPPED (REAPER binary, plugin or xvfb-run missing)"
    return 0
  fi
  if [ -n "$VALIDATOR_REASON" ]; then
    row drive_effect "drive-effect fixture" skipped "\"probe\":\"offline-render\",\"reason\":$(json_str "$VALIDATOR_REASON")"
    echo "test_clap_host_matrix: drive-effect host probe SKIPPED ($VALIDATOR_REASON)"
    return 0
  fi
  python3 tools/clap_tone.py write "$TD/drive-in.wav" --frequency 997 --seconds 1 --amplitude 0.7 >/dev/null

  local id bid name
  id=$(plugin_id "$VALIDATOR" "$drive_plugin")
  if [ -z "$id" ]; then
    row drive_effect "drive-effect fixture" fail '"probe":"offline-render","reason":"cannot read drive-effect plugin id (validator output empty)"'
    echo "test_clap_host_matrix: cannot read drive-effect plugin id"; return 1
  fi
  bid=$(plugin_id "$VALIDATOR" "$drive_broken")
  if [ -z "$bid" ]; then
    row drive_effect "drive-effect fixture" fail '"probe":"offline-render","reason":"cannot read drive-effect-broken plugin id (validator output empty)"'
    echo "test_clap_host_matrix: cannot read drive-effect-broken plugin id"; return 1
  fi
  name=$(basename "$drive_plugin" .clap)
  write_reaper_ini "$TD/cfg-drive"
  cache_section_in "$TD/cfg-drive" "$name.clap" "$id" "$name (omarchy-studio synth prompt)"
  cache_section_in "$TD/cfg-drive" "$(basename "$drive_broken" .clap).clap" "$bid" "$(basename "$drive_broken" .clap) (omarchy-studio synth prompt)"
  mkdir -p "$TD/drive-wet" "$TD/drive-dry" "$TD/drive-broken" "$TD/drive-missing" "$TD/empty-clap"
  write_probe_rpp "$TD/drive-wet.rpp" "$TD/drive-wet/tone.wav" "$(clap_fxchain "$name" "$id")" "$TD/drive-in.wav"
  # The missing-plugin control is the wet project itself, pointed at its own
  # render target and rendered with an empty CLAP_PATH + a cache-less config
  # dir: nothing in REAPER's state can name the plugin, so the render is
  # exactly what a host produces when a plugin cannot load.
  write_probe_rpp "$TD/drive-missing.rpp" "$TD/drive-missing/tone.wav" "$(clap_fxchain "$name" "$id")" "$TD/drive-in.wav"
  write_probe_rpp "$TD/drive-dry.rpp" "$TD/drive-dry/tone.wav" "" "$TD/drive-in.wav"
  write_probe_rpp "$TD/drive-broken.rpp" "$TD/drive-broken/tone.wav" "$(clap_fxchain "$(basename "$drive_broken" .clap)" "$bid")" "$TD/drive-in.wav"

  local wrc=0 drc=0 brc=0 mrc=0
  reaper_offline_render "$TD/drive-wet.rpp" "$TD/drive-wet.log" "$TD" "$TD/cfg-drive" || wrc=$?
  reaper_offline_render "$TD/drive-dry.rpp" "$TD/drive-dry.log" "$TD" "$TD/cfg-drive" || drc=$?
  reaper_offline_render "$TD/drive-missing.rpp" "$TD/drive-missing.log" "$TD/empty-clap" "$TD/cfg-missing" || mrc=$?
  reaper_offline_render "$TD/drive-broken.rpp" "$TD/drive-broken.log" "$TD" "$TD/cfg-drive" || brc=$?
  if [ ! -s "$TD/drive-wet/tone.wav" ] || [ ! -s "$TD/drive-dry/tone.wav" ] || \
     [ ! -s "$TD/drive-missing/tone.wav" ] || [ ! -s "$TD/drive-broken/tone.wav" ]; then
    row drive_effect "drive-effect fixture" fail "\"probe\":\"offline-render\",\"reason\":\"no render output\",\"exit\":$wrc,\"log\":$(json_str "$(tail -5 "$TD/drive-wet.log")")"
    return 1
  fi

  local verdict missverdict brokverdict
  local pass=fail missing_ctl=unproven broken_ctl=unproven
  if verdict=$(python3 tools/clap_drive_check.py "$TD/drive-dry/tone.wav" "$TD/drive-wet/tone.wav"); then
    pass=pass
  fi
  if missverdict=$(python3 tools/clap_drive_check.py --expect-broken "$TD/drive-dry/tone.wav" "$TD/drive-missing/tone.wav"); then
    missing_ctl=rejected
  else
    missing_ctl=accepted
  fi
  if brokverdict=$(python3 tools/clap_drive_check.py --expect-broken "$TD/drive-dry/tone.wav" "$TD/drive-broken/tone.wav"); then
    broken_ctl=rejected
  else
    broken_ctl=accepted
  fi
  printf 'drive-effect compare: %s\n' "$verdict"
  printf 'drive-effect controls: missing-plugin %s, broken fixture %s\n' "$missing_ctl" "$broken_ctl"
  verdict=$(printf '%s' "$verdict" | python3 -c '
import json, math, sys
try:
    d = json.load(sys.stdin)
except Exception:
    print("null null")
    raise SystemExit
print("%.2f %.2f" % (
    d["rms_delta_db"] if math.isfinite(d["rms_delta_db"]) else float("nan"),
    d["wet"]["dc_db"] if math.isfinite(d["wet"]["dc_db"]) else float("nan")))' 2>/dev/null || echo "null null")
  local delta dcdb
  delta=$(printf '%s' "$verdict" | cut -d' ' -f1)
  dcdb=$(printf '%s' "$verdict" | cut -d' ' -f2)
  # The fixture passes only when the wet render meets every drive contract AND
  # both controls were rejected: a scorer that stopped measuring must fail red.
  if [ "$pass" = pass ] && [ "$missing_ctl" = rejected ] && [ "$broken_ctl" = rejected ]; then
    row drive_effect "drive-effect fixture" pass "\"probe\":\"offline-render\",\"rms_delta_db\":$delta,\"dc_offset_db\":$dcdb,\"missing_plugin_control\":\"rejected\",\"broken_control\":\"rejected\",\"exit\":$wrc"
    return 0
  fi
  row drive_effect "drive-effect fixture" fail "\"probe\":\"offline-render\",\"rms_delta_db\":$delta,\"dc_offset_db\":$dcdb,\"missing_plugin_control\":\"$missing_ctl\",\"broken_control\":\"$broken_ctl\",\"exit\":$wrc"
  return 1
}

# ---- REAPER: the reverb-effect fixture, headless -----------------------------------
# The drive probe above proves a nonlinear fixture through the host; this one
# proves the reverb fixture's impulse response. One synthetic impulse (a
# one-sample click, 0.5, 48 kHz, 1 s) is rendered twice under Xvfb: through the
# reverb CLAP (wet) and with the same FX chain bypassed (BYPASS 1 0 0, the
# setting REAPER itself saves for a bypassed FX). tools/clap_reverb_check.py
# must accept only the wet render: finite, with a measurable tail after the
# impulse and that tail decaying; the bypassed render is the bare click and
# must be rejected as the negative control, not skipped.
reaper_reverb_probe() {
  find_reaper; find_validator
  if [ -z "$REAPER_BIN" ] || [ -z "$reverb_plugin" ] || [ ! -f "$reverb_plugin" ] || \
     ! command -v xvfb-run >/dev/null; then
    row reverb_effect "reverb-effect fixture" skipped '"probe":"offline-render","reason":"REAPER binary, reverb-effect plugin or xvfb-run missing (needs faust + faust2clap for the fixture build)"'
    echo "test_clap_host_matrix: reverb-effect host probe SKIPPED (REAPER binary, plugin or xvfb-run missing)"
    return 0
  fi
  if [ -n "$VALIDATOR_REASON" ]; then
    row reverb_effect "reverb-effect fixture" skipped "\"probe\":\"offline-render\",\"reason\":$(json_str "$VALIDATOR_REASON")"
    echo "test_clap_host_matrix: reverb-effect host probe SKIPPED ($VALIDATOR_REASON)"
    return 0
  fi
  python3 tools/clap_reverb_check.py write "$TD/impulse.wav" >/dev/null

  local id name
  id=$(plugin_id "$VALIDATOR" "$reverb_plugin")
  if [ -z "$id" ]; then
    row reverb_effect "reverb-effect fixture" fail '"probe":"offline-render","reason":"cannot read reverb-effect plugin id (validator output empty)"'
    echo "test_clap_host_matrix: cannot read reverb-effect plugin id"; return 1
  fi
  name=$(basename "$reverb_plugin" .clap)
  write_reaper_ini "$TD/cfg-reverb"
  cache_section_in "$TD/cfg-reverb" "$name.clap" "$id" "$name (omarchy-studio synth prompt)"
  mkdir -p "$TD/rv-wet" "$TD/rv-bypassed"
  write_probe_rpp "$TD/rv-wet.rpp" "$TD/rv-wet/tone.wav" "$(clap_fxchain "$name" "$id")" "$TD/impulse.wav"
  write_probe_rpp "$TD/rv-bypassed.rpp" "$TD/rv-bypassed/tone.wav" "$(clap_fxchain_bypassed "$name" "$id")" "$TD/impulse.wav"

  local wrc=0 brc=0
  reaper_offline_render "$TD/rv-wet.rpp" "$TD/rv-wet.log" "$TD" "$TD/cfg-reverb" || wrc=$?
  reaper_offline_render "$TD/rv-bypassed.rpp" "$TD/rv-bypassed.log" "$TD" "$TD/cfg-reverb" || brc=$?
  if [ ! -s "$TD/rv-wet/tone.wav" ] || [ ! -s "$TD/rv-bypassed/tone.wav" ]; then
    row reverb_effect "reverb-effect fixture" fail "\"probe\":\"offline-render\",\"reason\":\"no render output\",\"exit\":$wrc,\"log\":$(json_str "$(tail -5 "$TD/rv-wet.log")")"
    return 1
  fi

  local verdict ctlverdict
  local pass=fail bypassed_ctl=unproven
  if verdict=$(python3 tools/clap_reverb_check.py check "$TD/impulse.wav" "$TD/rv-wet/tone.wav"); then
    pass=pass
  fi
  if ctlverdict=$(python3 tools/clap_reverb_check.py check --expect-broken "$TD/impulse.wav" "$TD/rv-bypassed/tone.wav"); then
    bypassed_ctl=rejected
  else
    bypassed_ctl=accepted
  fi
  printf 'reverb-effect compare: %s\n' "$verdict"
  printf 'reverb-effect control: bypassed %s\n' "$bypassed_ctl"
  local tails
  tails=$(printf '%s' "$verdict" | python3 -c '
import json, math, sys
try:
    d = json.load(sys.stdin)
    e, l = d["tail"]["early_db"], d["tail"]["late_db"]
except Exception:
    print("null null")
    raise SystemExit
print("%s %s" % (
    "%.2f" % e if e is not None and math.isfinite(e) else "null",
    "%.2f" % l if l is not None and math.isfinite(l) else "null"))' 2>/dev/null || echo "null null")
  local early late
  early=$(printf '%s' "$tails" | cut -d' ' -f1)
  late=$(printf '%s' "$tails" | cut -d' ' -f2)
  # Pass only when the wet render meets every reverb contract AND the bypassed
  # control was rejected: a scorer that stopped measuring must fail red.
  if [ "$pass" = pass ] && [ "$bypassed_ctl" = rejected ]; then
    row reverb_effect "reverb-effect fixture" pass "\"probe\":\"offline-render\",\"tail_early_db\":$early,\"tail_late_db\":$late,\"bypassed_control\":\"rejected\",\"exit\":$wrc"
    return 0
  fi
  row reverb_effect "reverb-effect fixture" fail "\"probe\":\"offline-render\",\"tail_early_db\":$early,\"tail_late_db\":$late,\"bypassed_control\":\"$bypassed_ctl\",\"exit\":$wrc"
  return 1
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
reaper_drive_probe || rc=1
reaper_reverb_probe || rc=1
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
  echo '  },'
  printf '  "drive_effect": '
  tr -d '\n' < "$TD/drive_effect-row.json"
  echo ','
  printf '  "reverb_effect": '
  tr -d '\n' < "$TD/reverb_effect-row.json"
  echo
  echo '}'
} > "$OUT"

echo "test_clap_host_matrix: wrote $OUT"
python3 - "$OUT" <<'PY' || exit 1
import json, os, sys
with open(sys.argv[1]) as report:
    report = json.load(report)
    reaper = report["hosts"]["reaper"]
    drive = report["drive_effect"]
    reverb = report["reverb_effect"]
if os.environ.get("REQUIRE_REAPER") == "1":
    problems = []
    if reaper["status"] != "pass":
        problems.append(f"reaper={reaper}")
    if drive["status"] != "pass":
        problems.append(f"drive_effect={drive}")
    if reverb["status"] != "pass":
        problems.append(f"reverb_effect={reverb}")
    if problems:
        sys.exit("test_clap_host_matrix: required offline render did not pass: " + "; ".join(problems))
PY
exit "$rc"

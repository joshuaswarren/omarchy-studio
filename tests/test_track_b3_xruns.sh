#!/usr/bin/env bash
# test_track_b3_xruns.sh — build the plugins/track-b3 scaffold CLAP and run it in
# a headless realtime host (benchmarks/rtl/xrunc-clap.c, a JACK client) on a
# private PipeWire graph with a null sink: no sound card, display or session
# manager. Passes when the plugin rendered the host's sine on both channels with
# 0 xruns, 0 overruns and no skipped cycles. The negative control, a CLAP that
# burns 3 ms per block, must fail the same host, or a clean run proves nothing.
#
# Needs cc, cmake, git, pipewire and pipewire-jack. Without them it prints
# SKIPPED and exits 0; REQUIRE_XRUN_HOST=1 (CI) fails instead.
# QUANTUM (128), RATE (48000) and SECS (10) set the run; the control needs a
# period under 3 ms.
set -u
cd "$(dirname "$0")/.." || exit 1

QUANTUM=${QUANTUM:-128} RATE=${RATE:-48000} SECS=${SECS:-10}
OUT=build/track-b3-xruns
me=test_track_b3_xruns

for tool in cc cmake git pipewire pw-cli pw-link pw-metadata pw-jack; do
  command -v "$tool" > /dev/null && continue
  echo "$me: SKIPPED (no $tool)"
  [ "${REQUIRE_XRUN_HOST:-0}" = 1 ] && exit 1
  exit 0
done
die() { echo "$me: FAIL: $1" >&2; exit 1; }
if [ $((QUANTUM * 1000)) -ge $((3 * RATE)) ]; then
  die "QUANTUM=$QUANTUM at $RATE Hz is 3 ms or longer; the negative control could not overrun it"
fi

TD=$(mktemp -d "${TMPDIR:-/tmp}/track-b3-xruns.XXXXXX")
pw_pid=
cleanup() {
  [ -n "$pw_pid" ] && kill "$pw_pid" 2> /dev/null && wait "$pw_pid" 2> /dev/null
  rm -rf "$TD"
}
trap cleanup EXIT
mkdir -p "$OUT"
rm -f "$OUT"/*.log

# ---- build: the scaffold plugin, the host, the overrunning control ------------
{ cmake -S plugins/track-b3 -B build/track-b3 -DCMAKE_BUILD_TYPE=Release &&
  cmake --build build/track-b3 --parallel --target track_b3_prompt; } > "$OUT/build.log" 2>&1 ||
  { tail -30 "$OUT/build.log" >&2; die "the scaffold did not build"; }
plugin=$PWD/build/track-b3/track-b3-prompt.clap
inc=build/track-b3/_deps/clap-src/include # the headers the plugin was built with

# Some distros ship pipewire-jack without JACK headers or a linkable libjack.so;
# the repo's fixture header declares what the host calls.
cc -O2 -Wall -Wextra -I"$inc" -o "$TD/host" benchmarks/rtl/xrunc-clap.c \
  -ljack -ldl -lm 2> "$TD/cc.log" ||
  cc -O2 -Wall -Wextra -I"$inc" -Itests/fixtures/jack -o "$TD/host" benchmarks/rtl/xrunc-clap.c \
    ${JACK_LIBDIR:+-L"$JACK_LIBDIR"} -l:libjack.so.0 -ldl -lm 2>> "$TD/cc.log" ||
  { cat "$TD/cc.log" >&2; die "the host did not build"; }
cc -O2 -shared -fPIC -DFIXTURE=10 -I"$inc" -o "$TD/overrun.clap" tests/fixtures/clap/fixture.c ||
  die "the negative control did not build"

# ---- a private PipeWire graph, driven by a null sink --------------------------
mkdir -m 700 "$TD/runtime" "$TD/home"
export XDG_RUNTIME_DIR=$TD/runtime PIPEWIRE_RUNTIME_DIR=$TD/runtime HOME=$TD/home
pipewire > "$OUT/pipewire.log" 2>&1 & pw_pid=$!
wait_for() { # failure message, command...
  local what=$1; shift
  for _ in $(seq 50); do "$@" > /dev/null 2>&1 && return 0; sleep 0.2; done
  cat "$OUT/pipewire.log" >&2
  die "$what"
}
wait_for "PipeWire did not start" pw-cli info 0
pw-cli create-node adapter '{ factory.name=support.null-audio-sink node.name=XrunLab node.description=XrunLab media.class=Audio/Sink object.linger=true audio.channels=2 audio.position=[ FL FR ] }' \
  > "$OUT/sink.log" 2>&1
sink_id() { pw-cli ls Node | awk '$1 == "id" { id = $2 + 0 } /node.name = "XrunLab"/ { print id; f = 1 } END { exit !f }'; }
wait_for "the null sink was not created: $(cat "$OUT/sink.log")" sink_id
# No session manager configures the ports here, and adapter.auto-port-config
# yields one mono port on PipeWire 1.4.2, so ask for the stereo pair outright.
pw-cli set-param "$(sink_id)" PortConfig '{ direction: Input, mode: dsp, monitor: true, format: { mediaType: audio, mediaSubtype: raw, format: F32P, rate: '"$RATE"', channels: 2, position: [ FL, FR ] } }' \
  >> "$OUT/sink.log" 2>&1
sink_up() { pw-link -i | grep '^XrunLab:playback_FR'; }
wait_for "the null sink has no stereo ports: $(cat "$OUT/sink.log")" sink_up
pw-metadata -n settings 0 clock.force-rate "$RATE" > /dev/null || die "cannot force the rate"
pw-metadata -n settings 0 clock.force-quantum "$QUANTUM" > /dev/null || die "cannot force the quantum"

host() { # name plugin -> the host's exit status; output in $OUT/<name>.log
  timeout $((SECS + 20)) pw-jack "$TD/host" "$2" "$SECS" > "$OUT/$1.log" 2>&1
  local rc=$?
  sed "s/^/$1: /" "$OUT/$1.log"
  return $rc
}
field() { sed -n "s/.*\\b$2=\\([^ ,]*\\).*/\\1/p" "$OUT/$1.log" | head -1; }
# Both runs must be real ones: finished, on the null sink, at the forced quantum
# and rate. Host exit 1 with an xruns= line is a verdict; anything else is not.
on_graph() { # name host-exit-status
  [ -n "$(field "$1" xruns)" ] || die "$1: the host stopped before its verdict (exit $2)"
  [ "$(field "$1" sink)" = XrunLab:playback_FL ] || die "$1: the host was not linked to the null sink"
  [ "$(field "$1" bufsize)/$(field "$1" rate)" = "$QUANTUM/$RATE" ] ||
    die "$1: ran at $(field "$1" bufsize)/$(field "$1" rate), want $QUANTUM/$RATE"
}

# ---- the scaffold: audio through, no xruns ------------------------------------
host scaffold "$plugin"; rc=$?
on_graph scaffold "$rc"
# A skipped cycle is a dropout even when nobody reports an xrun for it.
blocks=$(field scaffold blocks) want=$((SECS * RATE / QUANTUM * 99 / 100))
[ "${blocks:-0}" -ge "$want" ] || die "scaffold: ${blocks:-0} blocks in $SECS s, want at least $want"
# The host plays a 0.005-peak sine and the scaffold's default gain is 1.
[ "$(field scaffold channels)" = 2/2 ] || die "scaffold: $(field scaffold channels) channels, want 2/2"
awk -v p="$(field scaffold out_peak)" 'BEGIN { n = split(p, c, "/")
  for (i = 1; i <= 2; i++) if (c[i] < 0.0049 || c[i] > 0.0051) bad = 1; exit n != 2 || bad }' ||
  die "scaffold: output peaks $(field scaffold out_peak), want the host's 0.005 sine on both channels"
[ "$(field scaffold xruns)/$(field scaffold overruns)" = 0/0 ] ||
  die "scaffold: $(field scaffold xruns) xruns, $(field scaffold overruns) overruns"
[ "$rc" -eq 0 ] || die "scaffold: the host exited $rc"

# ---- negative control: an overrunning plugin must be caught -------------------
host overrun "$TD/overrun.clap"; rc=$?
on_graph overrun "$rc"
# Every block burns past its period, so every block must be counted; a stray
# xrun from a busy machine is not a detection.
[ "$(field overrun blocks)" -gt 0 ] && [ "$(field overrun overruns)" = "$(field overrun blocks)" ] &&
  [ "$rc" -eq 1 ] ||
  die "negative control: $(field overrun overruns) overruns in $(field overrun blocks) blocks of 3 ms, host exit $rc; the gate cannot see an overrun"

echo "$me: PASS ($blocks blocks of $QUANTUM at $RATE Hz, 0 xruns, 0 overruns;" \
  "negative control rejected with $(field overrun overruns) overruns)"

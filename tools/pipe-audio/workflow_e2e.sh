#!/usr/bin/env bash
# workflow_e2e.sh — run the docs/music-podcast-workflow.md steps end to end on a
# private PipeWire graph and a headless REAPER, and say PASS only when capture,
# routing, mixing and export are each *measured*, not assumed.
#
#   bash tools/pipe-audio/workflow_e2e.sh <lab-dir>
#     REAPER_DIR   REAPER install dir from benchmarks/rtl/reaper/headless-setup.sh
#                  (default: <repo>/reaper-headless/reaper_linux_x86_64/REAPER)
#     WF_SECS      seconds to record (default 6)
#     PW_QUANTUM   graph quantum in frames (default 128, the mixing quantum)
#     PW_RATE      graph sample rate (default 48000)
#
# The lab is a container-grade stand-in: a private pipewire daemon with its own
# WirePlumber and D-Bus session (no hardware), a null sink "PodcastBus" whose
# monitor plays the role of the microphone feeds, and "Studio monitors" as the
# default playback sink. A physical interface run on Omarchy uses the same
# commands with system:capture_*/system:playback_*; only such a run can claim the
# A2/A5 gates. Raw phase output lands in <lab-dir>; the receipt quotes it.
# Exit 0 only when every phase passes.
set -euo pipefail
umask 022

fail() { printf 'workflow_e2e: %s\n' "$*" >&2; exit 2; }

[ $# -ge 1 ] || fail "usage: workflow_e2e.sh <lab-dir>"
lab=$(readlink -m "$1")
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
reaper_dir=${REAPER_DIR:-$repo/reaper-headless/reaper_linux_x86_64/REAPER}
secs=${WF_SECS:-6}
quantum=${PW_QUANTUM:-128}
rate=${PW_RATE:-48000}
rt=$lab/rt

for tool in pipewire wireplumber dbus-daemon pw-cli pw-cat pw-record pw-play \
            pw-link pw-metadata pw-jack jack_lsp wpctl sox soxi ffmpeg ffprobe; do
  command -v "$tool" > /dev/null || fail "$tool not found (see the guide's Prerequisites)"
done
[ -x "$reaper_dir/reaper" ] || fail "REAPER_DIR=$reaper_dir has no reaper binary (run benchmarks/rtl/reaper/headless-setup.sh)"
xrunc=${XRUNC:-$(dirname "$(dirname "$reaper_dir")")/xrunc}
[ -x "$xrunc" ] || fail "no xrun counter at $xrunc (headless-setup.sh builds it beside the REAPER tree; set XRUNC=)"
[ -S "$rt/pipewire-0" ] && fail "a private graph already runs on $rt"

mkdir -p "$lab"
phase() { printf '\n=== %s ===\n' "$*"; }
summary=''
pids=()
cleanup() {
  for p in "${pids[@]:-}"; do kill "$p" 2> /dev/null || true; done
  for p in "${pids[@]:-}"; do wait "$p" 2> /dev/null || true; done
}
trap cleanup EXIT

# ── Phase 0: environment ──────────────────────────────────────────────────────
phase "environment"
{
  printf 'kernel %s\n' "$(uname -r)"
  printf 'pipewire %s\n' "$(pipewire --version | tr '\n' ' ')"
  printf 'wireplumber %s\n' "$(dpkg -l wireplumber wireplumber 2> /dev/null | awk '/^ii/{print $3}' || echo unknown)"
  printf 'reaper %s (version logged by the session in phase 3)\n' "${REAPER_VERSION:-7.86}"
  printf 'jackd2 %s\n' "$(dpkg -l jackd2 2> /dev/null | awk '/^ii/{print $3}' || echo unknown)"
  printf 'ffmpeg %s\n' "$(ffmpeg -version | head -1 | awk '{print $3}')"
  printf 'sox %s\n' "$(sox --version | awk '{print $3}')"
  printf 'dev-snd %s\n' "$([ -d /dev/snd ] && echo present || echo absent-no-hardware-in-path)"
  printf 'quantum %s rate %s (forced below)\n' "$quantum" "$rate"
  printf 'commit %s\n' "$(git -C "$repo" rev-parse HEAD 2> /dev/null || echo unknown)"
} | tee "$lab/env.txt"

# ── Phase 1: private graph up (pipewire + wireplumber + session bus) ─────────
phase "private PipeWire graph"
export PIPEWIRE_RUNTIME_DIR=$rt XDG_RUNTIME_DIR=$rt
mkdir -p "$rt"
dbus-daemon --session --fork --address="unix:path=$rt/bus" \
  --print-address=3 --print-pid=4 3> "$rt/bus.addr" 4> "$rt/bus.pid"
export DBUS_SESSION_BUS_ADDRESS
DBUS_SESSION_BUS_ADDRESS=$(cat "$rt/bus.addr")
pids+=("$(cat "$rt/bus.pid")")

setsid nohup pipewire > "$lab/pipewire.log" 2>&1 &
pids+=("$!")
up=0
for _ in $(seq 1 60); do
  pw-metadata -n settings > /dev/null 2>&1 && up=1 && break
  sleep 0.25
done
[ $up = 1 ] || fail "pipewire did not come up; see $lab/pipewire.log"

setsid nohup wireplumber > "$lab/wireplumber.log" 2>&1 &
pids+=("$!")
wp=0
for _ in $(seq 1 60); do
  pw-dump 2> /dev/null | grep -q '"WirePlumber"' && wp=1 && break
  sleep 0.25
done
[ $wp = 1 ] || fail "wireplumber did not come up; see $lab/wireplumber.log"

pw-metadata -n settings > "$lab/settings-before.txt"
pw-metadata -n settings 0 clock.force-rate "$rate" > /dev/null
pw-metadata -n settings 0 clock.force-quantum "$quantum" > /dev/null
pw-metadata -n settings > "$lab/settings-forced.txt"

# Studio monitors (default playback sink, created first so WirePlumber makes it
# default), then PodcastBus: the call / interface playback that stands in for microphones.
pw-cli create-node adapter "{ factory.name = support.null-audio-sink node.name = MonitorBus media.class = Audio/Sink object.linger = true audio.position = [ FL FR ] monitor.channel-names = [ FL FR ] }" > "$lab/create-monitorbus.txt"
pw-cli create-node adapter "{ factory.name = support.null-audio-sink node.name = PodcastBus media.class = Audio/Sink object.linger = true audio.position = [ FL FR ] monitor.channel-names = [ FL FR ] }" > "$lab/create-podcastbus.txt"
mon_id=
for _ in $(seq 1 20); do
  mon_id=$(wpctl status | grep MonitorBus | grep -oE '[0-9]+\.' | head -1 | tr -d '.') || true
  [ -n "$mon_id" ] && break
  sleep 0.25
done
[ -n "${mon_id:-}" ] || fail "Studio monitors sink did not appear in wpctl status"
wpctl set-default "$mon_id"
wpctl status | tee "$lab/wpctl-status.txt" | sed -n '/Sinks:/,/Sources:/p'
ports=
for _ in $(seq 1 40); do
  pw-jack jack_lsp -cptL > "$lab/jack-lsp-initial.txt"
  grep -q 'PodcastBus:monitor_FL' "$lab/jack-lsp-initial.txt" && ports=1 && break
  sleep 0.25
done
[ -n "$ports" ] || fail "PodcastBus monitor ports missing after session manager start"

# ── Phase 2: PipeWire-native capture (pw-play -> PodcastBus -> pw-record) ────
phase "capture: pw-record off the PodcastBus monitor"
# The "call": 440 Hz on the guest's channel, 880 Hz on the host's, -12 dBFS peak.
sox -n -r "$rate" -c 2 -b 24 "$lab/guest-call.wav" synth 8 sine 440 sine 880 gain -12 2> "$lab/sox-tone.log"
sox "$lab/guest-call.wav" -n trim 2 4 stats > "$lab/tone-stats.txt" 2>&1
tone_left=$(awk '/RMS lev/{print $5}' "$lab/tone-stats.txt")
tone_right=$(awk '/RMS lev/{print $6}' "$lab/tone-stats.txt")
printf 'tone RMS left=%s right=%s dBFS (sox trim 2 4)\n' "$tone_left" "$tone_right"

sleep 1.5 # let the session manager settle on the new sinks before streams appear
pw-play --target PodcastBus "$lab/guest-call.wav" > "$lab/pw-play.log" 2>&1 &
play_pid=$!
# Measured finding on WirePlumber 0.4: --target does not win for capture streams;
# the session manager links them to the default sink's monitor. So wire the exact
# monitor explicitly, like the guide teaches: check pw-link -l, disconnect what
# the session manager guessed, connect the bus you mean.
pw-record "$lab/guest-capture.wav" > "$lab/pw-record.log" 2>&1 &
rec_pid=$!
sleep 1.5
pw-link -l | awk '/^[^ ]/{src=$0} /pw-record:input_/{print src, $2}' > "$lab/capture-autolinks.txt"
while read -r src dst; do
  [ -n "$src" ] && [ -n "$dst" ] && pw-link -d "$src" "$dst" 2> /dev/null || true
done < "$lab/capture-autolinks.txt"
pw-link PodcastBus:monitor_FL pw-record:input_FL
pw-link PodcastBus:monitor_FR pw-record:input_FR
pw-link -l | grep -E 'pw-|PodcastBus|MonitorBus' > "$lab/pw-links-midcapture.txt" 2>&1 || true
sleep 8
kill -INT "$rec_pid" 2> /dev/null || true
wait "$rec_pid" 2> /dev/null || true
wait "$play_pid" 2> /dev/null || true
pw-link -l > "$lab/pw-links-after-capture.txt" || true

[ -s "$lab/guest-capture.wav" ] || fail "pw-record produced no file: $(cat "$lab/pw-record.log")"
cap_dur=$(soxi -D "$lab/guest-capture.wav")
sox "$lab/guest-capture.wav" -n trim 2 6 stats > "$lab/capture-stats.txt" 2>&1
cap_left=$(awk '/RMS lev/{print $5}' "$lab/capture-stats.txt")
cap_right=$(awk '/RMS lev/{print $6}' "$lab/capture-stats.txt")
cap_fl=$(sox "$lab/guest-capture.wav" -n trim 2 6 remix 1 stat 2>&1 | awk '/Rough +frequency/{print $3}')
cap_fr=$(sox "$lab/guest-capture.wav" -n trim 2 6 remix 2 stat 2>&1 | awk '/Rough +frequency/{print $3}')
printf 'capture %ss RMS left=%s right=%s dBFS; rough frequency left=%s right=%s Hz\n' \
  "$cap_dur" "$cap_left" "$cap_right" "$cap_fl" "$cap_fr"

dur_pass=$(awk -v d="$cap_dur" 'BEGIN{print (d >= 7) ? "pass" : "FAIL"}')
lvl_pass=$(awk -v a="$cap_left" -v b="$tone_left" 'BEGIN{print ((a-b<0.75)&&(b-a<0.75)) ? "pass":"FAIL"}')
lvl_pass2=$(awk -v a="$cap_right" -v b="$tone_right" 'BEGIN{print ((a-b<0.75)&&(b-a<0.75)) ? "pass":"FAIL"}')
fr_pass=$(awk -v f="$cap_fl" 'BEGIN{print ((f>425)&&(f<455)) ? "pass":"FAIL"}')
fr_pass2=$(awk -v f="$cap_fr" 'BEGIN{print ((f>865)&&(f<895)) ? "pass":"FAIL"}')
printf 'capture duration %s: %s | left level vs tone: %s | right level vs tone: %s | left freq: %s | right freq: %s\n' \
  "$cap_dur" "$dur_pass" "$lvl_pass" "$lvl_pass2" "$fr_pass" "$fr_pass2" | tee "$lab/phase2-verdict.txt"
p2=$([ "$dur_pass$lvl_pass$lvl_pass2$fr_pass$fr_pass2" = "passpasspasspasspass" ] && echo pass || echo FAIL)
summary+=$'\n'"phase2 capture: $p2"

# ── Phase 3: REAPER on PipeWire-JACK — record, route, mix, render ────────────
phase "REAPER: record the call, route through PipeWire"
wf_log=$lab/reaper-session.log
rm -f "$wf_log" "$lab/go"
mkdir -p "$lab/media"
WF_LOG=$wf_log WF_GO=$lab/go WF_SECS="$secs" WF_MEDIA=$lab/media \
  WF_PROJECT=$lab/podcast-session.RPP WF_RENDER=$lab/mixdown.wav \
  SWELL_HEADLESS_DEBUG=$lab/swell-clicks.txt \
  pw-jack "$reaper_dir/reaper" -nosplash -ignoreerrors -new \
  "$repo/tools/pipe-audio/workflow_session.lua" > "$lab/reaper-stdout.log" 2>&1 &
reaper_pid=$!
ready=
for _ in $(seq 1 480); do grep -q '^READY' "$wf_log" 2> /dev/null && ready=1 && break; sleep 0.25; done
[ -n "$ready" ] || fail "REAPER never reached READY: $(tail -5 "$wf_log" 2> /dev/null; tail -3 "$lab/reaper-stdout.log")"
grep -q '^REAPER:in1$' <(pw-jack jack_lsp) || fail "REAPER opened no JACK input ports (audio backend wrong?)"

# The session manager auto-links REAPER's outputs to the default sink. If any of
# them landed on PodcastBus, the monitored track would feed its own input: break
# that link before wiring (the guide's feedback check).
for p in REAPER:out1:PodcastBus:playback_FL REAPER:out2:PodcastBus:playback_FR; do
  src=${p%%:PodcastBus:*}; dst=PodcastBus:${p##*:PodcastBus:}
  if pw-link -l | grep -A3 "^$src\$" | grep -q "$dst"; then
    pw-link -d "$src" "$dst"
    printf 'disconnected feedback link %s -> %s\n' "$src" "$dst" >> "$lab/feedback-guard.txt"
  fi
done
link() { # make one link; an existing (session-manager) link is fine, including one
         # WirePlumber adds between our check and our pw-link call ("File exists")
  pw-link -l | grep -A3 "^$1\$" | grep -q "$2" && return 0
  if ! pw-link "$1" "$2"; then
    pw-link -l | grep -A3 "^$1\$" | grep -q "$2" || fail "link failed: $1 -> $2"
  fi
}
link PodcastBus:monitor_FL REAPER:in1
link PodcastBus:monitor_FR REAPER:in2
link REAPER:out1 MonitorBus:playback_FL
link REAPER:out2 MonitorBus:playback_FR
pw-link -l | tee "$lab/pw-links-recording.txt"
pw-jack jack_lsp -c | tee "$lab/jack-lsp-recording.txt" > /dev/null
for pair in 'PodcastBus:monitor_FL REAPER:in1' 'PodcastBus:monitor_FR REAPER:in2' \
            'REAPER:out1 MonitorBus:playback_FL' 'REAPER:out2 MonitorBus:playback_FR'; do
  set -- $pair
  grep -A3 "^$1\$" "$lab/jack-lsp-recording.txt" | grep -qF "$2" || fail "link not in graph: $1 -> $2"
done

pw-jack "$xrunc" "$((secs + 5))" > "$lab/xrunc-record.log" 2>&1 &
xr_pid=$!
# the "call" joins the recording window: the same tone file the capture phase used
pw-play --target PodcastBus "$lab/guest-call.wav" > "$lab/pw-play-reaper.log" 2>&1 &
call_pid=$!
touch "$lab/go"
done=
for _ in $(seq 1 600); do grep -q '^DONE' "$wf_log" 2> /dev/null && done=1 && break; sleep 0.5; done
wait "$xr_pid" 2> /dev/null || true
[ -n "$done" ] || fail "REAPER session never reached DONE: $(tail -8 "$wf_log")"
xruns=$(sed -n 's/^xruns=\([0-9]*\) in .*/\1/p' "$lab/xrunc-record.log" | tail -1)
[ -n "$xruns" ] || fail "xrunc produced no count: $(tail -2 "$lab/xrunc-record.log")"
kill "$reaper_pid" 2> /dev/null || true
wait "$reaper_pid" 2> /dev/null || true
grep -E '^(RECORDED|MIXED|SAVED|RENDER_CFG|RENDERED|device (BSIZE|SRATE|MODE)|workflow_session)' "$wf_log" | tee "$lab/reaper-session-key.txt"
p3=$([ "$xruns" = 0 ] && echo pass || echo "FAIL(xruns=$xruns)")
summary+=$'\n'"phase3 REAPER record/route: $p3"

# ── Phase 4: the mix, measured in the render ─────────────────────────────────
phase "mix + export: render measured, not assumed"
mix=$lab/mixdown.wav
[ -s "$mix" ] || fail "no render: $(grep FAIL "$wf_log" || true)"
ffprobe -v error -show_entries stream=codec_name,sample_rate,channels,bits_per_raw_sample -show_entries format=duration -of json "$mix" > "$lab/render-ffprobe.json"
mix_dur=$(soxi -D "$mix")
sox "$mix" -n trim 1 "$((secs > 3 ? secs - 2 : 1))" stats > "$lab/render-stats.txt" 2>&1
mix_left=$(awk '/RMS lev/{print $5}' "$lab/render-stats.txt")
mix_right=$(awk '/RMS lev/{print $6}' "$lab/render-stats.txt")
mix_lufs=$(ffmpeg -hide_banner -nostats -i "$mix" -af ebur128=peak=true -f null - 2>&1 | sed -n '/Summary:/,$p' | sed -n 's/.*I: *\(-\?[0-9.]*\) LUFS.*/\1/p' | tail -1)
mix_fl=$(sox "$mix" -n trim 1 "$((secs > 3 ? secs - 2 : 1))" remix 1 stat 2>&1 | awk '/Rough +frequency/{print $3}')
mix_fr=$(sox "$mix" -n trim 1 "$((secs > 3 ? secs - 2 : 1))" remix 2 stat 2>&1 | awk '/Rough +frequency/{print $3}')
printf 'render %ss RMS left=%s right=%s dBFS, LUFS I=%s, rough frequency left=%s right=%s\n' \
  "$mix_dur" "$mix_left" "$mix_right" "${mix_lufs:-NA}" "$mix_fl" "$mix_fr"

# The mix math: guest (440, hard left) -3 dB vs the tone; host (880, hard right) +3 dB.
d_left=$(awk -v a="$mix_left" -v b="$tone_left" 'BEGIN{printf "%.2f", a-b}')
d_right=$(awk -v a="$mix_right" -v b="$tone_right" 'BEGIN{printf "%.2f", a-b}')
pan_pass=$(awk -v l="$d_left" 'BEGIN{print ((l>-3.75)&&(l<-2.25)) ? "pass":"FAIL"}')
pan_pass2=$(awk -v r="$d_right" 'BEGIN{print ((r>2.25)&&(r<3.75)) ? "pass":"FAIL"}')
freq_pass=$(awk -v f="$mix_fl" 'BEGIN{print ((f>425)&&(f<455)) ? "pass":"FAIL"}')
freq_pass2=$(awk -v f="$mix_fr" 'BEGIN{print ((f>865)&&(f<895)) ? "pass":"FAIL"}')
dur_pass3=$(awk -v d="$mix_dur" -v s="$secs" 'BEGIN{print ((d>s-0.75)&&(d<s+1.5)) ? "pass":"FAIL"}')
printf 'mix deltas vs tone: left %+ss (want -3), right %+ss (want +3): %s/%s | freq separation: %s/%s | render length: %s\n' \
  "$d_left" "$d_right" "$pan_pass" "$pan_pass2" "$freq_pass" "$freq_pass2" "$dur_pass3" | tee "$lab/phase4-verdict.txt"
p4=$([ "$pan_pass$pan_pass2$freq_pass$freq_pass2$dur_pass3" = "passpasspasspasspass" ] && echo pass || echo FAIL)
summary+=$'\n'"phase4 mix in render: $p4"

# ── Phase 5: deliverables — FLAC lossless, MP3 lossy ─────────────────────────
phase "deliverables: FLAC + MP3"
ffmpeg -v error -y -i "$mix" -c:a flac "$lab/mixdown.flac" 2> "$lab/ffmpeg-flac.log"
ffmpeg -v error -y -i "$mix" -b:a 192k "$lab/mixdown.mp3" 2> "$lab/ffmpeg-mp3.log"
ffprobe -v error -show_entries stream=codec_name,sample_rate,channels -of csv=p=0 "$lab/mixdown.flac" > "$lab/deliverable-flac.txt"
ffprobe -v error -show_entries stream=codec_name,sample_rate,bit_rate -of csv=p=0 "$lab/mixdown.mp3" > "$lab/deliverable-mp3.txt"
ffmpeg -v error -i "$lab/mixdown.flac" -f wav -c:a pcm_s24le "$lab/mixdown-flac-decoded.wav"
sox "$lab/mixdown-flac-decoded.wav" -n stats > "$lab/flac-decoded-stats.txt" 2>&1
sox "$mix" -n stats > "$lab/render-stats-full.txt" 2>&1
flac_identical=$(diff <(grep -E '^RMS lev|^RMS pk|^Peak level' "$lab/render-stats-full.txt") \
                     <(grep -E '^RMS lev|^RMS pk|^Peak level' "$lab/flac-decoded-stats.txt") > /dev/null && echo pass || echo FAIL)
flac_codec=$(head -1 "$lab/deliverable-flac.txt")
mp3_codec=$(head -1 "$lab/deliverable-mp3.txt")
printf 'FLAC %s decode-identical: %s | MP3: %s\n' "$flac_codec" "$flac_identical" "$mp3_codec"
p5=$([ "$flac_identical" = pass ] && grep -q '^flac,48000' "$lab/deliverable-flac.txt" && grep -q '^mp3,48000' "$lab/deliverable-mp3.txt" && echo pass || echo FAIL)
summary+=$'\n'"phase5 deliverables: $p5"

# ── Finding: a virtual Audio/Source (virtual mic) with WirePlumber ───────────
phase "finding: virtual microphone adapter"
pw-cli create-node adapter "{ factory.name = support.null-audio-sink node.name = LabMic node.description = \"Virtual mic experiment\" media.class = Audio/Source object.linger = true audio.position = [ FL FR ] }" > "$lab/create-labmic.txt" 2>&1
sleep 0.5
if pw-jack jack_lsp | grep -q '^LabMic:'; then
  echo "Audio/Source adapter: ports $(pw-jack jack_lsp | grep '^LabMic:' | tr '\n' ' ')" | tee "$lab/labmic-finding.txt"
else
  echo "Audio/Source adapter produced no JACK ports on this PipeWire build" | tee "$lab/labmic-finding.txt"
fi

# ── Verdict ───────────────────────────────────────────────────────────────────
phase "verdict"
overall=pass
for s in "$p2" "$p3" "$p4" "$p5"; do [ "$s" = pass ] || overall=FAIL; done
printf '%s\n' "$summary"
printf 'workflow_e2e: %s\n' "$overall"
[ "$overall" = pass ]

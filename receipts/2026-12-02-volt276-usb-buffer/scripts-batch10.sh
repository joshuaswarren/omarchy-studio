#!/usr/bin/env bash
# Fixed 64x2 USB buffer plus node.max-latency 64: does desktop audio at 1024 still play clean?
set -u
cd ~/rtl-work || exit 1
(while sleep 2; do sync; done) &
syncer=$!
trap 'kill $syncer' EXIT
wp=~/.config/wireplumber/wireplumber.conf.d
P='api.alsa.disable-batch = true api.alsa.period-size = 64 api.alsa.period-num = 2 node.max-latency = "64/48000"'
printf 'monitor.alsa.rules = [\n  { matches = [ { node.name = "~alsa_input.usb-*" } { node.name = "~alsa_output.usb-*" } ]\n    actions = { update-props = { %s } } }\n]\n' "$P" > "$wp/52-rtl-exp.conf"
systemctl --user restart pipewire pipewire-pulse wireplumber
sleep 4
# 1) desktop-only: a 1024-latency 1 kHz tone at -20 dBFS through the Volt, recorded back on input 1.
pw-record --latency 1024 --channels 2 --format s32 --rate 48000 p1-desktop-rec.wav &
rp=$!
sleep 0.5
pw-play --latency 1024 sine-20.wav &
pp=$!
sleep 1.5
timeout 5 pw-top -b -n 2 | grep -E 'alsa_(input|output)|pw-play|pw-record' | tail -4 > p1-desktop-pwtop.txt
wait "$pp"
kill "$rp"
sleep 1
python3 - > p1-desktop-level.txt <<'PY'
import math, struct, wave
w = wave.open("p1-desktop-rec.wav"); n = w.getnframes()
d = struct.unpack("<%di" % (2 * n), w.readframes(n))
s = [x / 2**31 for x in d[0::2]][48000:48000 * 2]
pk = max(abs(x) for x in s); rms = math.sqrt(sum(x * x for x in s) / len(s))
print("ch1 peak dBFS %.1f rms dBFS %.1f crest %.2f" % (20 * math.log10(pk + 1e-12), 20 * math.log10(rms + 1e-12), pk / (rms + 1e-12)))
PY
# 2) DAW at 64 after the desktop stream opened the device; 3) forced 256.
pw-play --latency 1024 silence.wav &
pp=$!
sleep 2
PW_FORCE=0 SIZES=64 X60=0 ./loopback.sh pw "p2-maxlat-desktop-$(date -u +%H%M%S)" > /dev/null
kill "$pp"
RUNS=1 X60=0 SIZES=256 ./loopback.sh pw "p3-maxlat-q256-$(date -u +%H%M%S)" > /dev/null
echo BATCH10-END

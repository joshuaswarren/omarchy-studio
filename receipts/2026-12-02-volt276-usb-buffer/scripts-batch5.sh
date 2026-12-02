#!/usr/bin/env bash
# Robustness: the Volt is already open by a 1024-quantum desktop stream when the DAW (JACK client) arrives.
set -u
cd ~/rtl-work || exit 1
[ -f silence.wav ] || python3 -c '
import wave
w = wave.open("silence.wav", "wb"); w.setnchannels(2); w.setsampwidth(2); w.setframerate(48000)
w.writeframes(bytes(4 * 48000 * 150))'
with_desktop() { # $1 name $2 props
  name=$1 props=$2
  wp=~/.config/wireplumber/wireplumber.conf.d
  printf 'monitor.alsa.rules = [\n  { matches = [ { node.name = "~alsa_input.usb-*" } { node.name = "~alsa_output.usb-*" } ]\n    actions = { update-props = { %s } } }\n]\n' "$props" > "$wp/52-rtl-exp.conf"
  systemctl --user restart pipewire pipewire-pulse wireplumber
  sleep 4
  pw-play --latency 1024 silence.wav &
  pp=$!
  sleep 3
  grep -H . /proc/asound/card0/pcm0p/sub0/hw_params > "$name-desktop-only-hw.txt"
  # No suspend between runs here: the desktop stream keeps the device open.
  PW_FORCE=0 SIZES=64 X60=0 ./loopback.sh pw "$name" > /dev/null
  kill "$pp"
}
with_desktop j1-n4-desktop "api.alsa.period-num = 4"
with_desktop j2-nobatch-ps64-n2-desktop "api.alsa.disable-batch = true api.alsa.period-size = 64 api.alsa.period-num = 2"
echo BATCH5-END

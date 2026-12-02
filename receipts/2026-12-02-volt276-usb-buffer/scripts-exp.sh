#!/usr/bin/env bash
# One PipeWire USB-node experiment: exp.sh <name> <quantum> "<props>"
# props: WirePlumber update-props lines for the Volt nodes, e.g. "api.alsa.period-num = 2".
set -u
name=$1-$(date -u +%H%M%S) q=$2 props=$3
cd ~/rtl-work || exit 1
wp=~/.config/wireplumber/wireplumber.conf.d
mkdir -p "$wp" ~/.config/pipewire/jack.conf.d
cp 51-omarchy-studio-proaudio.conf "$wp/"
cp 51-omarchy-studio-jack-latency.conf ~/.config/pipewire/jack.conf.d/
{
  echo 'monitor.alsa.rules = ['
  echo '  { matches = [ { node.name = "~alsa_input.usb-*" } { node.name = "~alsa_output.usb-*" } ]'
  echo "    actions = { update-props = { $props } } }"
  echo ']'
} > "$wp/52-rtl-exp.conf"
cp "$wp/52-rtl-exp.conf" "$name-wp.conf"
systemctl --user restart pipewire pipewire-pulse wireplumber
sleep 4
if [ "$q" = 64 ]; then force=0; else force=1; fi
PW_FORCE=$force SIZES=$q X60=${X60:-0} ./loopback.sh pw "$name" > /dev/null

# bitwig.sh — sourced by run.sh; starts Bitwig Studio 6 in demo mode.
#
# One-time setup in the same HOME (Bitwig keeps it): start Bitwig, accept the
# EULA yourself, choose "Run in Demo Mode", then
#   Settings > Audio        Driver model PipeWire, device g20dev, block size auto
#   Settings > Controllers  Add Controller > omarchy-studio > G20 Host Load
# with G20HostLoad.control.js in "~/Bitwig Studio/Controller Scripts/" and
# jack_dev running (command below) so that the device can be selected.
#
# On PipeWire 1.6.12 Bitwig's *JACK* driver never finished a cycle in this lab;
# its native PipeWire driver works, so that is what is used. Every launch shows
# the welcome window again in demo mode; the two clicks below assume a 1600x1000
# Xvfb with openbox. On a licensed desktop set HL_NO_CLICKS=1.
[ -f "$HOME/Bitwig Studio/Controller Scripts/G20HostLoad.control.js" ] || die "G20HostLoad.control.js is not installed, see bitwig.sh"

PIPEWIRE_PROPS='{ node.name="g20dev" node.description="g20dev" media.class="Audio/Sink" }' "$LAB/bin/jack_dev" &
extra=$!
sleep 1
${BITWIG:-/opt/bitwig-studio/bitwig-studio} >"$work/stdout.log" 2>&1 &
daw=$!
if [ -z "${HL_NO_CLICKS:-}" ]; then
  for _ in $(seq 1 120); do
    xdotool search --name 'Bitwig Studio' >/dev/null 2>&1 && break
    sleep 1
  done
  sleep 10
  xdotool mousemove 708 759 click 1   # Run in Demo Mode
  sleep 4
  xdotool mousemove 625 598 click 1   # Continue
fi
in_port="Bitwig Studio's audio engine:in1" out_port="Bitwig Studio's audio engine:out1"

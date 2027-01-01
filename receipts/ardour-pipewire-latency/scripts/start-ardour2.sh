#!/usr/bin/env bash
set -euo pipefail
S=/var/tmp/g20-ardour32
L="$S/logs"
CFG=~/.config/ardour9/config

if pgrep -x ardour9 >/dev/null 2>&1 || pgrep -x ardour-9.10.0 >/dev/null 2>&1; then
  echo "utc=$(date -u +%Y-%m-%dT%H:%M:%SZ) event=ardour-refuse reason=ardour-already-running"
  pgrep -a -x ardour9 || true
  pgrep -a -x ardour-9.10.0 || true
  exit 3
fi

# what the first-run wizard would have written (AudioMIDISetup engine state selects
# the JACK/Pipewire backend; buffer-size is 32 for this receipt's quantum)
cat > "$CFG" <<XML
<?xml version="1.0" encoding="UTF-8"?>
<Ardour>
  <Config>
    <Option name="audio-backend" value="JACK"/>
    <Option name="default-session-parent-dir" value="$S/session"/>
  </Config>
  <Extra>
    <AudioMIDISetup>
      <EngineStates>
        <State backend="JACK/Pipewire" driver="" device="" input-device="" output-device="" sample-rate="48000" buffer-size="32" n-periods="2" input-latency="0" output-latency="0" lm-input="" lm-output="" active="1" use-buffered-io="0" midi-option="" lru="0">
          <MIDIDevices/>
        </State>
      </EngineStates>
    </AudioMIDISetup>
  </Extra>
</Ardour>
XML
python3 -c 'import sys, xml.dom.minidom as m; m.parse(sys.argv[1]); print("config XML: well-formed")' "$CFG"
touch ~/.config/ardour9/.a9
cat > ~/.config/ardour9/instant.xml <<XML
<?xml version="1.0" encoding="UTF-8"?>
<instant>
  <no-memory-warning/>
</instant>
XML
echo "utc=$(date -u +%Y-%m-%dT%H:%M:%SZ) event=ardour-config-seeded sha256=$(sha256sum "$CFG" | cut -d' ' -f1)"

cd "$S/session"
export XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-1 DISPLAY=:0 GDK_BACKEND=wayland,x11
if [ -f "$L/ardour-stderr.log" ]; then
  mv -f "$L/ardour-stderr.log" "$L/ardour-stderr-previous.log"
fi
setsid nohup ardour9 -N g20probe32 -P -n -a > "$L/ardour-stderr.log" 2>&1 < /dev/null &
pid=$!
echo "$pid" > "$S/ardour.pid"
echo "utc=$(date -u +%Y-%m-%dT%H:%M:%SZ) event=ardour-launch pid=$pid"

ready=0
for i in $(seq 1 90); do
  if ! kill -0 "$pid" 2>/dev/null; then
    echo "utc=$(date -u +%Y-%m-%dT%H:%M:%SZ) event=ardour-exited"
    tail -100 "$L/ardour-stderr.log" || true
    exit 4
  fi
  if pw-jack jack_lsp 2>/dev/null | grep -Fxq 'ardour:Master/audio_in 1'; then
    ready=1
    break
  fi
  sleep 1
done
echo "utc=$(date -u +%Y-%m-%dT%H:%M:%SZ) event=ardour-ready ready=$ready pid=$pid"

pw-jack jack_lsp > "$L/jack-ports-after-ardour.txt" 2>&1 || true
pw-jack jack_lsp -c > "$L/jack-connections-after-ardour.txt" 2>&1 || true
timeout 6 pw-top -b -n 2 > "$L/pwtop-after-ardour.txt" 2>&1 || true
printf '%s\n' '-- stderr grep --'
grep -n -i -E "jack|buffer|sample rate|backend|engine|quantum|latency|xrun|error|warn|session" "$L/ardour-stderr.log" | head -40 || true
printf '%s\n' '-- ardour audio ports --'
pw-jack jack_lsp 2>&1 | grep '^ardour:' | grep -v -i -E "midi|mtc|clock|scene|mmc|lut" | head -40 || true
printf '%s\n' '-- pw-top active --'
grep -E '^[SI]\|[0-9]+\|' "$L/pwtop-after-ardour.txt" | sort -u | head -30 || true
printf '%s\n' "-- force-quantum: $(pw-metadata -n settings | sed -n "s/.*clock.force-quantum' value:'\([0-9]*\)'.*/\1/p")"
printf '%s\n' '-- session files --'
find "$S/session" -maxdepth 2 | head -12
if [ "$ready" != 1 ]; then exit 5; fi

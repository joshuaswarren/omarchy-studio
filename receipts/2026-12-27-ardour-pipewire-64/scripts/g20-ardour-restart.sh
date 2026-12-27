#!/usr/bin/env bash
# G20: stop the wizard-blocked Ardour I started (pid file + cmdline check), pre-seed what the
# wizard would have written (marker ~/.config/ardour9/.a9, default-session-parent-dir), relaunch.
set -euo pipefail
S=/var/tmp/g20-ardour; L=$S/logs
echo "host=$(hostname)"
P=$(cat "$S/ardour.pid")
if kill -0 "$P" 2>/dev/null; then
  echo "stopping ardour pid=$P cmdline=$(tr '\0' ' ' < /proc/$P/cmdline)"
  case "$(tr '\0' ' ' < /proc/$P/cmdline)" in *g20probe*) ;; *) echo "REFUSE: pid $P is not my g20probe Ardour"; exit 4;; esac
  kill -TERM "$P"
  for i in $(seq 1 20); do kill -0 "$P" 2>/dev/null || break; sleep 1; done
  kill -0 "$P" 2>/dev/null && { echo "still alive after 20 s, SIGKILL"; kill -KILL "$P"; sleep 1; } || true
fi
echo "ardour procs left: $(pgrep -c -x ardour-9.10.0 || true)"
echo "ardour jack ports left: $(pw-jack jack_lsp 2>/dev/null | grep -c '^ardour:' || true)"

# what the wizard would have written
CFG=~/.config/ardour9/config
# Ardour's EngineControl picks the startup backend from its saved <AudioMIDISetup>
# state, not from audio-backend (set_default_state() takes the first available
# backend, which is ALSA). Seed the state its own Audio/MIDI Setup dialog writes.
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
        <State backend="JACK/Pipewire" driver="" device="" input-device="" output-device="" sample-rate="48000" buffer-size="64" n-periods="2" input-latency="0" output-latency="0" lm-input="" lm-output="" active="1" use-buffered-io="0" midi-option="" lru="0">
          <MIDIDevices/>
        </State>
      </EngineStates>
    </AudioMIDISetup>
  </Extra>
</Ardour>
XML
python3 -c 'import sys, xml.dom.minidom as m; m.parse(sys.argv[1]); print("config XML: well-formed")' "$CFG"
touch ~/.config/ardour9/.a9
# ARDOUR_UI::check_memory_locking(): skip the modal locked-memory nag when this
# instant-xml node exists (what its "Do not show this window again" box writes).
cat > ~/.config/ardour9/instant.xml <<XML
<?xml version="1.0" encoding="UTF-8"?>
<instant>
  <no-memory-warning/>
</instant>
XML
echo "== config now =="; cat "$CFG"; ls -la ~/.config/ardour9/

cd "$S/session"
export XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-1 DISPLAY=:0 GDK_BACKEND=wayland,x11
mv -f "$L/ardour-stderr.log" "$L/ardour-stderr-run1-wizard.log"
setsid nohup ardour9 -N g20probe -P -n -a > "$L/ardour-stderr.log" 2>&1 < /dev/null &
echo $! > "$S/ardour.pid"
sleep 30
P=$(cat "$S/ardour.pid")
echo "== $(date -u +%FT%TZ) ardour pid=$P alive=$(kill -0 "$P" 2>/dev/null && echo yes || echo no)"
echo "== stderr (grep) =="; grep -n -i -E "jack|buffer|sample rate|backend|engine|quantum|latency|xrun|error|warn|session" "$L/ardour-stderr.log" | head -40
echo "== ardour jack ports (audio) =="; pw-jack jack_lsp 2>&1 | grep '^ardour:' | grep -v -i -E "midi|mtc|clock|scene|mmc|lut" | head -30
echo "== pw-top active =="; timeout 8 pw-top -b -n 3 2>&1 | grep -E '^[SI]\|[0-9]+\|' | sort -u | head -30
echo "== force-quantum: $(pw-metadata -n settings | sed -n "s/.*clock.force-quantum' value:'\([0-9]*\)'.*/\1/p")"
echo "== session files =="; find "$S/session" -maxdepth 2 | head -12

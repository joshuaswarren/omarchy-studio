"""omarchy_akai_fire.device -- the AkaiFire wrapper: pads, LEDs, OLED, input.

    from omarchy_akai_fire import AkaiFire

    fire = AkaiFire()                       # finds the Fire's rawmidi port
    fire.clear_pads()
    fire.set_pad(0, 0, 127, 0, 0)           # top-left pad red
    fire.oled_text("AKAI FIRE", "hello")

    fire.on_pad = lambda r, c, v: fire.set_pad(r, c, 0, 127, 0)
    fire.on_button = lambda name: print("button:", name)
    fire.run()                              # blocking input loop (Ctrl-C)

Callbacks are plain attributes you assign (each optional; unhandled events are
ignored):

    on_pad(row, col, velocity)     on_pad_release(row, col)
    on_button(name)                on_button_release(name)
    on_dial(knob_index, delta)     on_dial_touch(knob_index)
    on_select(delta)               on_select_press()
    on_mute(row)

Output methods are thread-safe (they share IO_LOCK), so you can paint from a
callback and from another thread at the same time.
"""

import threading
import time

from . import protocol, oled, rawmidi

# One serialization point for EVERY MIDI write to the Fire. The OLED frame and
# the pad-LED grid are BIG SysEx messages; if they interleave on the wire the
# device draws a corrupted OLED frame.
IO_LOCK = threading.Lock()


class AkaiFire:
    def __init__(self, match="fire", port=None):
        """Open the Fire's rawmidi port.

        match: substring (case-insensitive) of the card's ALSA long name used
               to find the port. port: explicit (card, dev) tuple override.
        """
        if port is not None:
            card, dev = port
            path = "/dev/snd/midiC%dD%d" % (card, dev)
            name = path
        else:
            found = rawmidi.find_port(match)
            if found is None:
                raise RuntimeError(
                    "Akai Fire rawmidi port not found "
                    "(ports=%r)" % rawmidi.list_midi_ports())
            card, dev, path, name = found
        try:
            self._io = rawmidi.Port(path)
        except OSError as e:
            hint = (" -- add your user to the audio group"
                    if isinstance(e, PermissionError) else "")
            raise RuntimeError("cannot open %s: %s%s" % (path, e.strerror or e, hint)) from e
        self.card, self.dev, self.path, self.port_name = card, dev, path, name
        self._io.drain()                    # drop stale queued events

        # Callbacks -- assign any of these; all optional.
        self.on_pad = None            # (row, col, velocity)
        self.on_pad_release = None    # (row, col)
        self.on_button = None         # (name)
        self.on_button_release = None  # (name)
        self.on_dial = None           # (knob_index, delta)
        self.on_dial_touch = None     # (knob_index)
        self.on_select = None         # (delta)
        self.on_select_press = None   # ()
        self.on_mute = None           # (row)

        self._running = False
        self._thread = None

    # -- output ------------------------------------------------------------- #

    def _write(self, data):
        with IO_LOCK:
            self._io.write(data)

    def _send_pads(self, cells):
        if not cells:
            return
        n_pads = protocol.N_ROWS * protocol.N_COLS
        for idx, r, g, b in cells:
            if not 0 <= idx < n_pads:
                raise ValueError("pad index %r is outside 0..%d" % (idx, n_pads - 1))
            if not all(0 <= v <= 127 for v in (r, g, b)):
                raise ValueError("pad color %r is outside 0..127" % ((r, g, b),))
        self._write([0xF0] + protocol.pad_leds_sysex(cells) + [0xF7])

    @staticmethod
    def _pad_index(row, col):
        if not (0 <= row < protocol.N_ROWS and 0 <= col < protocol.N_COLS):
            raise ValueError("pad (%r,%r) is outside the %dx%d grid"
                             % (row, col, protocol.N_ROWS, protocol.N_COLS))
        return protocol.pad_index(row, col)

    def set_pad_index(self, index, r, g, b):
        """Light one pad by 0..63 index."""
        self._send_pads([(index, r, g, b)])

    def set_pad(self, row, col, r, g, b):
        """Light one pad by (row, col)."""
        self._send_pads([(self._pad_index(row, col), r, g, b)])

    def set_pads(self, cells):
        """Light many pads at once. Each cell is (row, col, r, g, b) or
        (index, r, g, b). Only the pads you pass change."""
        norm = []
        for c in cells:
            if len(c) == 5:
                row, col, r, g, b = c
                norm.append((self._pad_index(row, col), r, g, b))
            else:
                norm.append(tuple(c))
        self._send_pads(norm)

    def clear_pads(self):
        """Turn every pad off."""
        n = protocol.N_ROWS * protocol.N_COLS
        self._send_pads([(i, 0, 0, 0) for i in range(n)])

    def set_button_led(self, name, brightness=2):
        """Light a button LED by name (see protocol.BUTTON_LED_NOTE).
        brightness 0..4 (0 = off)."""
        note = protocol.BUTTON_LED_NOTE[name]
        self._write([0x90, note, max(0, min(4, brightness))])

    def clear_button_leds(self):
        for name in protocol.BUTTON_LED_NOTE:
            self.set_button_led(name, 0)

    # -- OLED --------------------------------------------------------------- #

    def oled_buffer(self, buf):
        """Push a raw 1175-byte OLED payload buffer."""
        self._write([0xF0] + protocol.oled_buffer_to_sysex(buf) + [0xF7])

    def oled_lines(self, lines, scale=1, x=2):
        """Draw text lines (top to bottom) on the OLED."""
        self.oled_buffer(oled.text_frame([str(s) for s in lines],
                                        scale=scale, x=x))

    def oled_text(self, *lines, scale=1, x=2):
        """Convenience: draw up to a few left-aligned lines, top to bottom."""
        self.oled_lines(list(lines), scale=scale, x=x)

    def oled_clear(self):
        self.oled_buffer(oled.blank())

    # -- input -------------------------------------------------------------- #

    def _dispatch(self, ev):
        mtype, note, velocity, control, value = ev
        name, args = protocol.route_event(
            mtype, note=note, velocity=velocity, control=control, value=value)
        if name is None:
            return
        cb = getattr(self, name, None)
        if cb is not None:
            cb(*args)

    def poll(self):
        """Process any pending input once, non-blocking."""
        for ev in self._io.poll_events():
            self._dispatch(ev)

    def run(self):
        """Blocking input loop. Ctrl-C to stop."""
        self._running = True
        try:
            for ev in self._io.iter_events():
                if not self._running:
                    break
                self._dispatch(ev)
        except KeyboardInterrupt:
            pass

    def start(self):
        """Run the input loop on a background daemon thread."""
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self.run,
                                        name="akai-fire-input", daemon=True)
        self._thread.start()

    def close(self):
        self._running = False
        self._io.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

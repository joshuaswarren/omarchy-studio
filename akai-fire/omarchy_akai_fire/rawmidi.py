"""omarchy_akai_fire.rawmidi -- ALSA rawmidi I/O with zero third-party deps.

Opens /dev/snd/midiC*D* directly: writes raw MIDI byte streams (SysEx = the
bytes F0..F7 verbatim), reads and parses the channel-message stream the Fire
emits (note_on / note_off / control_change, with running status). This is all
the Fire needs -- its fancy surfaces (pad LEDs, OLED) are SysEx, its inputs
are plain 3-byte channel messages.

Why not mido/python-rtmidi: they pull a C extension (rtmidi) plus a driver
stack omarchy-studio doesn't otherwise need. A rawmidi device file is just a
byte stream; the parser below is ~60 lines and unit-tested.
"""

import glob
import os
import re
import select
import sys
import time


def _card_long_name(idx):
    """The card's long name from /proc/asound/cards (e.g. 'Akai Fire ...')."""
    try:
        for line in open("/proc/asound/cards"):
            m = re.match(r"\s*(\d+)\s+\[\S+\s*\]:\s*(.*)", line)
            if m and int(m.group(1)) == idx:
                return m.group(2).strip()
    except OSError:
        pass
    return ""


def _card_subdevices(card):
    """midi device numbers present on a card -> sorted list of ints."""
    out = []
    for dev in glob.glob("/dev/snd/midiC%dD*" % card):
        m = re.search(r"D(\d+)$", dev)
        if m:
            out.append((int(m.group(1)), dev))
    return sorted(out)


def list_midi_ports():
    """All rawmidi ports -> [(card, device, path, card_name)]."""
    ports = []
    for card_dir in sorted(glob.glob("/dev/snd/midiC*D*")):
        m = re.search(r"midiC(\d+)D(\d+)$", card_dir)
        if m:
            card, dev = int(m.group(1)), int(m.group(2))
            ports.append((card, dev, card_dir, _card_long_name(card)))
    return ports


def find_port(match="fire"):
    """First rawmidi port whose card long-name contains `match`
    (case-insensitive). Returns (card, device, path, card_name) or None."""
    for card, dev, path, name in list_midi_ports():
        if match.lower() in name.lower():
            return (card, dev, path, name)
    return None


class Port:
    """An open rawmidi device. write() sends raw MIDI bytes; iter_events()
    yields parsed (msg_type, note, velocity, control, value) tuples."""

    def __init__(self, path):
        self.path = path
        self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        self._running_status = None
        self._pending = bytearray()

    # -- output ------------------------------------------------------------- #

    def write(self, data):
        """Write raw MIDI bytes (e.g. [0xF0, ... ,0xF7] for SysEx)."""
        buf = memoryview(bytes(data))
        while buf:
            try:
                n = os.write(self.fd, buf)
            except BlockingIOError:
                select.select([], [self.fd], [], 1.0)
                continue
            buf = buf[n:]

    def send_sysex(self, data):
        """Send a SysEx message given the payload BETWEEN F0 and F7."""
        self.write([0xF0] + list(data) + [0xF7])

    def send(self, msg_type, channel=0, data1=0, data2=0):
        """Send a 3-byte channel message ('note_on', 'note_off',
        'control_change')."""
        status = {"note_on": 0x90, "note_off": 0x80,
                  "control_change": 0xB0}[msg_type] | (channel & 0x0F)
        self.write([status, data1 & 0x7F, data2 & 0x7F])

    # -- input -------------------------------------------------------------- #

    def _parse(self, data):
        """Parse MIDI stream bytes -> event tuples. Maintains running status
        and the sysex-skip state across calls."""
        out = []
        for b in data:
            if self._pending:
                # inside a skipped SysEx: swallow until F7
                if b == 0xF7:
                    self._pending.clear()
                continue
            if b >= 0xF0:                      # system messages
                if b == 0xF0:
                    self._pending.append(b)    # skip SysEx payload
                elif b in (0xF1, 0xF3):        # MTC quarter / song-select: 1 data
                    pass
                self._running_status = None if b != 0xF8 else self._running_status
                continue
            if b & 0x80:                       # channel status byte
                self._running_status = b
                self._need = 2 if (b & 0xF0) not in (0xC0, 0xD0) else 1
                self._got = []
                continue
            if self._running_status is None:
                continue                       # stray data byte
            self._got.append(b)
            if len(self._got) == self._need:
                st = self._running_status & 0xF0
                d1 = self._got[0]
                d2 = self._got[1] if len(self._got) > 1 else 0
                if st == 0x90:
                    out.append(("note_on" if d2 else "note_off", d1, d2, None, 0))
                elif st == 0x80:
                    out.append(("note_off", d1, d2, None, 0))
                elif st == 0xB0:
                    out.append(("control_change", None, 0, d1, d2))
                self._got = []
        return out

    def poll_events(self):
        """Non-blocking: drain pending input, return parsed event tuples."""
        out = []
        while True:
            r, _, _ = select.select([self.fd], [], [], 0)
            if not r:
                return out
            chunk = os.read(self.fd, 4096)
            if not chunk:
                return out
            out.extend(self._parse(chunk))

    def iter_events(self):
        """Blocking generator of parsed event tuples."""
        while True:
            r, _, _ = select.select([self.fd], [], [], None)
            if r:
                chunk = os.read(self.fd, 4096)
                if not chunk:
                    return
                for ev in self._parse(chunk):
                    yield ev

    def drain(self, seconds=0.1):
        """Throw away stale input (e.g. events queued while we were busy)."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            r, _, _ = select.select([self.fd], [], [], 0.01)
            if r:
                os.read(self.fd, 4096)

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

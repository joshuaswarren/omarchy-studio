import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from omarchy_akai_fire.rawmidi import Port  # noqa: E402


def _parse_bytes(data):
    """Feed bytes through the stream parser without touching hardware."""
    p = Port.__new__(Port)
    p._running_status = None
    p._pending = bytearray()
    p._need = 0
    p._got = []
    return p._parse(data)


def test_parse_note_on():
    ev = _parse_bytes([0x90, 54, 100])
    assert ev == [("note_on", 54, 100, None, 0)]


def test_parse_note_on_zero_vel_is_note_off():
    ev = _parse_bytes([0x90, 54, 0])
    assert ev == [("note_off", 54, 0, None, 0)]


def test_parse_note_off():
    ev = _parse_bytes([0x80, 51, 64])
    assert ev == [("note_off", 51, 64, None, 0)]


def test_parse_cc():
    ev = _parse_bytes([0xB0, 16, 1])
    assert ev == [("control_change", None, 0, 16, 1)]


def test_parse_running_status():
    ev = _parse_bytes([0x90, 54, 100, 55, 90])
    assert ev == [("note_on", 54, 100, None, 0), ("note_on", 55, 90, None, 0)]


def test_parse_sysex_skipped():
    ev = _parse_bytes([0x90, 54, 100, 0xF0, 0x47, 0x7F, 0x43, 0xF7,
                       0xB0, 16, 2])
    assert ev == [("note_on", 54, 100, None, 0),
                  ("control_change", None, 0, 16, 2)]


def test_parse_realtime_ignored():
    ev = _parse_bytes([0x90, 54, 100, 0xF8, 0x90, 55, 90])
    assert ev[0][0] == "note_on" and ev[-1] == ("note_on", 55, 90, None, 0)


def test_parse_split_write():
    p = Port.__new__(Port)
    p._running_status = None
    p._pending = bytearray()
    p._need = 0
    p._got = []
    assert p._parse([0x90, 54]) == []
    assert p._parse([100]) == [("note_on", 54, 100, None, 0)]

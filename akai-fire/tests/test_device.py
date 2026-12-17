"""AkaiFire device wrapper against a fake rawmidi port: exact bytes written for
pads, button LEDs and the OLED, the input callback routing, the shared write
lock, and the input thread. No hardware and no /dev/snd access."""
import os
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from omarchy_akai_fire import device, oled, protocol  # noqa: E402

HEADER_PADS = [0x47, 0x7F, 0x43, 0x65]
HEADER_OLED = [0x47, 0x7F, 0x43, 0x0E]


class FakePort:
    def __init__(self, path):
        self.path = path
        self.writes = []
        self.drained = 0
        self.closed = False
        self.pending = []   # events for poll_events
        self.stream = []    # events for iter_events

    def write(self, data):
        self.writes.append(list(data))

    def drain(self):
        self.drained += 1

    def poll_events(self):
        out, self.pending = self.pending, []
        return out

    def iter_events(self):
        yield from self.stream

    def close(self):
        self.closed = True


@pytest.fixture
def fake(monkeypatch):
    made = []

    def factory(path):
        port = FakePort(path)
        made.append(port)
        return port

    monkeypatch.setattr(device.rawmidi, "Port", factory)
    monkeypatch.setattr(
        device.rawmidi, "find_port",
        lambda match="fire": (1, 0, "/dev/snd/midiC1D0", "Akai FIRE"))
    monkeypatch.setattr(device.rawmidi, "list_midi_ports", lambda: [])
    return made


def open_fire(fake):
    f = device.AkaiFire()
    return f, fake[-1]


# -- opening ---------------------------------------------------------------- #

def test_explicit_port_builds_the_device_path_and_skips_discovery(fake, monkeypatch):
    monkeypatch.setattr(device.rawmidi, "find_port",
                        lambda m="fire": pytest.fail("discovery must not run"))
    f = device.AkaiFire(port=(3, 1))
    assert fake[-1].path == "/dev/snd/midiC3D1"
    assert (f.card, f.dev, f.path) == (3, 1, "/dev/snd/midiC3D1")


def test_open_drains_stale_events_once_and_uses_the_found_port(fake):
    f, port = open_fire(fake)
    assert port.drained == 1
    assert port.path == "/dev/snd/midiC1D0" and f.port_name == "Akai FIRE"


def test_missing_port_raises_with_the_listed_ports(fake, monkeypatch):
    monkeypatch.setattr(device.rawmidi, "find_port", lambda m="fire": None)
    monkeypatch.setattr(device.rawmidi, "list_midi_ports",
                        lambda: [(0, 0, "/dev/snd/midiC0D0", "USB MIDI")])
    with pytest.raises(RuntimeError, match="port not found") as err:
        device.AkaiFire()
    assert "USB MIDI" in str(err.value)
    assert fake == []


# -- pads ----------------------------------------------------------------------- #

def test_set_pad_sends_one_framed_sysex_at_the_row_major_index(fake):
    f, port = open_fire(fake)
    f.set_pad(1, 2, 10, 20, 30)
    assert port.writes == [[0xF0] + HEADER_PADS + [0, 4, 18, 10, 20, 30] + [0xF7]]


def test_set_pads_accepts_row_col_and_index_cells_in_one_message(fake):
    f, port = open_fire(fake)
    f.set_pads([(0, 1, 1, 2, 3), (5, 4, 5, 6)])
    assert port.writes == [[0xF0] + HEADER_PADS + [0, 8, 1, 1, 2, 3, 5, 4, 5, 6] + [0xF7]]


def test_set_pads_with_no_cells_writes_nothing(fake):
    f, port = open_fire(fake)
    f.set_pads([])
    assert port.writes == []


def test_clear_pads_turns_all_64_off_in_one_message(fake):
    f, port = open_fire(fake)
    f.clear_pads()
    (msg,) = port.writes
    payload = msg[1 + 4 + 2:-1]
    assert msg[0] == 0xF0 and msg[-1] == 0xF7
    assert msg[5:7] == [(256 >> 7) & 0x7F, 256 & 0x7F]
    assert len(payload) == 256
    assert [payload[i] for i in range(0, 256, 4)] == list(range(64))
    assert set(payload[i] for i in range(256) if i % 4) == {0}


@pytest.mark.parametrize("row,col", [(4, 0), (0, 16), (-1, 0), (0, -1), (99, 99)])
def test_a_pad_outside_the_4x16_grid_is_refused_not_wrapped(fake, row, col):
    f, port = open_fire(fake)
    with pytest.raises(ValueError, match="outside"):
        f.set_pad(row, col, 1, 1, 1)
    with pytest.raises(ValueError, match="outside"):
        f.set_pads([(row, col, 1, 1, 1)])
    assert port.writes == []


@pytest.mark.parametrize("index", [64, -1, 100])
def test_a_pad_index_outside_0_to_63_is_refused(fake, index):
    f, port = open_fire(fake)
    with pytest.raises(ValueError):
        f.set_pad_index(index, 1, 1, 1)
    assert port.writes == []


@pytest.mark.parametrize("color", [(128, 0, 0), (0, 200, 0), (0, 0, -1)])
def test_a_color_outside_0_to_127_is_refused_not_masked(fake, color):
    f, port = open_fire(fake)
    with pytest.raises(ValueError):
        f.set_pad(0, 0, *color)
    assert port.writes == []


def test_a_bad_cell_in_a_batch_sends_nothing(fake):
    f, port = open_fire(fake)
    with pytest.raises(ValueError):
        f.set_pads([(0, 0, 1, 1, 1), (4, 0, 1, 1, 1)])
    assert port.writes == []


def test_edge_pads_and_full_scale_colors_are_accepted(fake):
    f, port = open_fire(fake)
    f.set_pad(3, 15, 127, 127, 127)
    f.set_pad(0, 0, 0, 0, 0)
    assert port.writes[0][7:11] == [63, 127, 127, 127]
    assert port.writes[1][7:11] == [0, 0, 0, 0]


# -- button LEDs ------------------------------------------------------------------ #

def test_button_led_writes_note_on_with_the_named_note(fake):
    f, port = open_fire(fake)
    f.set_button_led("PLAY", 3)
    assert port.writes == [[0x90, protocol.BUTTON_LED_NOTE["PLAY"], 3]]


def test_button_brightness_is_clamped_to_0_to_4(fake):
    f, port = open_fire(fake)
    f.set_button_led("STOP", -5)
    f.set_button_led("STOP", 99)
    assert [w[2] for w in port.writes] == [0, 4]


def test_a_button_without_an_led_is_refused(fake):
    f, port = open_fire(fake)
    with pytest.raises(KeyError):
        f.set_button_led("SHIFT", 2)
    assert port.writes == []


def test_clear_button_leds_switches_off_every_led_button(fake):
    f, port = open_fire(fake)
    f.clear_button_leds()
    assert sorted(w[1] for w in port.writes) == sorted(protocol.BUTTON_LED_NOTE.values())
    assert all(w[0] == 0x90 and w[2] == 0 for w in port.writes)


# -- OLED ----------------------------------------------------------------------------- #

def test_oled_buffer_wraps_the_1175_byte_payload_in_one_sysex(fake):
    f, port = open_fire(fake)
    buf = oled.blank()
    f.oled_buffer(buf)
    (msg,) = port.writes
    assert msg[0] == 0xF0 and msg[-1] == 0xF7
    assert msg[1:5] == HEADER_OLED
    assert msg[5:7] == [1175 >> 7, 1175 & 0x7F]
    assert msg[7:-1] == list(buf) and len(msg[7:-1]) == 1175


def test_oled_text_draws_each_argument_on_its_own_line(fake):
    f, port = open_fire(fake)
    f.oled_text("AB", 7, scale=1, x=4)
    assert bytes(port.writes[0][7:-1]) == bytes(oled.text_frame(["AB", "7"], scale=1, x=4))


def test_oled_clear_sends_a_blank_frame(fake):
    f, port = open_fire(fake)
    f.oled_clear()
    assert port.writes[0][1:-1] == [0x47, 0x7F, 0x43, 0x0E, 1175 >> 7, 1175 & 0x7F] + list(oled.blank())


# -- input routing ------------------------------------------------------------------ #

def collect(f):
    seen = []
    for name in ("on_pad", "on_pad_release", "on_button", "on_button_release", "on_dial",
                 "on_dial_touch", "on_select", "on_select_press", "on_mute"):
        setattr(f, name, lambda *a, _n=name: seen.append((_n, *a)))
    return seen


def test_poll_routes_every_event_kind_to_its_callback(fake):
    f, port = open_fire(fake)
    seen = collect(f)
    port.pending = [
        ("note_on", 54 + 17, 100, None, 0),      # pad row 1 col 1
        ("note_off", 54 + 17, 0, None, 0),
        ("note_on", 51, 90, None, 0),            # PLAY
        ("note_off", 51, 0, None, 0),
        ("control_change", None, 0, 16, 127),    # knob 0, -1
        ("control_change", None, 0, 19, 3),      # knob 3, +3
        ("note_on", 17, 64, None, 0),            # touch knob 1
        ("control_change", None, 0, 118, 125),   # select -3
        ("note_on", 25, 64, None, 0),            # select press
        ("note_on", 38, 64, None, 0),            # MUTE3 -> row 2
    ]
    f.poll()
    assert seen == [
        ("on_pad", 1, 1, 100), ("on_pad_release", 1, 1),
        ("on_button", "PLAY"), ("on_button_release", "PLAY"),
        ("on_dial", 0, -1), ("on_dial", 3, 3), ("on_dial_touch", 1),
        ("on_select", -3), ("on_select_press",), ("on_mute", 2),
    ]


def test_unassigned_callbacks_and_unknown_events_are_ignored(fake):
    f, port = open_fire(fake)
    port.pending = [("note_on", 54, 100, None, 0), ("control_change", None, 0, 99, 5),
                    ("note_on", 1, 100, None, 0)]
    f.poll()   # no callbacks assigned: must not raise
    seen = collect(f)
    f.poll()
    assert seen == []


def test_poll_consumes_pending_events_once(fake):
    f, port = open_fire(fake)
    seen = collect(f)
    port.pending = [("note_on", 54, 100, None, 0)]
    f.poll()
    f.poll()
    assert seen == [("on_pad", 0, 0, 100)]


# -- the blocking loop and the input thread --------------------------------------------- #

def test_run_dispatches_the_whole_stream_then_returns(fake):
    f, port = open_fire(fake)
    seen = collect(f)
    port.stream = [("note_on", 54, 100, None, 0), ("note_on", 55, 50, None, 0)]
    f.run()
    assert seen == [("on_pad", 0, 0, 100), ("on_pad", 0, 1, 50)]


def test_run_swallows_ctrl_c_from_the_input_loop(fake):
    f, port = open_fire(fake)

    def raising():
        yield ("note_on", 54, 100, None, 0)
        raise KeyboardInterrupt

    port.iter_events = raising
    seen = collect(f)
    f.run()
    assert seen == [("on_pad", 0, 0, 100)]


def test_run_stops_when_close_clears_the_running_flag(fake):
    f, port = open_fire(fake)
    seen = collect(f)

    def stream():
        yield ("note_on", 54, 100, None, 0)
        f.close()
        yield ("note_on", 55, 100, None, 0)

    port.iter_events = stream
    f.run()
    assert seen == [("on_pad", 0, 0, 100)]
    assert port.closed


def test_start_runs_one_daemon_thread_even_when_called_twice(fake):
    f, port = open_fire(fake)
    gate = threading.Event()
    seen = collect(f)

    def stream():
        yield ("note_on", 54, 100, None, 0)
        gate.wait(5)

    port.iter_events = stream
    f.start()
    first = f._thread
    f.start()
    assert f._thread is first and first.daemon and first.name == "akai-fire-input"
    deadline = time.time() + 2
    while not seen and time.time() < deadline:
        time.sleep(0.01)
    assert seen == [("on_pad", 0, 0, 100)]
    gate.set()
    first.join(2)
    assert not first.is_alive()


def test_context_manager_closes_the_port(fake):
    with device.AkaiFire() as f:
        port = fake[-1]
        assert not port.closed
    assert port.closed and f._running is False


# -- one write at a time -------------------------------------------------------------------- #

def test_big_writes_from_two_threads_never_interleave(fake):
    f, port = open_fire(fake)
    log = []

    def slow_write(data):
        log.append(("begin", data[0], len(data)))
        time.sleep(0.02)   # a long SysEx: the other thread must wait
        log.append(("end", data[0], len(data)))

    port.write = slow_write
    t1 = threading.Thread(target=f.clear_pads)
    t2 = threading.Thread(target=f.oled_clear)
    t1.start(); t2.start(); t1.join(); t2.join()
    assert [e[0] for e in log] == ["begin", "end", "begin", "end"]
    assert log[0][2] == log[1][2] and log[2][2] == log[3][2]

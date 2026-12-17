"""rawmidi Port I/O and the MIDI stream parser, against real file descriptors.

A FIFO opened read-write stands in for /dev/snd/midiC*D*: what Port.write sends can be read
back by Port.poll_events, so the real os.open / os.write / select / os.read paths run, including
partial writes and a full device. /proc/asound/cards and /dev/snd are faked by patching the
module's own lookups. No sound hardware is used.
"""
import errno
import os
import stat
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from omarchy_akai_fire import device, rawmidi  # noqa: E402
from omarchy_akai_fire.rawmidi import Port  # noqa: E402


@pytest.fixture
def fifo(tmp_path):
    path = tmp_path / "midiC9D0"
    os.mkfifo(path)
    return str(path)


@pytest.fixture
def port(fifo):
    with Port(fifo) as p:
        yield p


def note_on(n, v=100, ch=0):
    return [0x90 | ch, n, v]


# -- the stream parser ----------------------------------------------------------- #

REALTIME = [0xF8, 0xF9, 0xFA, 0xFB, 0xFC, 0xFD, 0xFE, 0xFF]


@pytest.mark.parametrize("rt", REALTIME)
def test_a_realtime_byte_never_breaks_running_status(port, rt):
    ev = port._parse(note_on(60) + [rt, 61, 100, rt, 62, 100])
    assert [e[1] for e in ev] == [60, 61, 62]


@pytest.mark.parametrize("rt", REALTIME)
def test_a_realtime_byte_inside_a_message_does_not_lose_it(port, rt):
    assert port._parse([0x90, 60, rt, 100]) == [("note_on", 60, 100, None, 0)]
    assert port._parse([0x90, rt, 61, 100]) == [("note_on", 61, 100, None, 0)]


def test_active_sensing_every_300_ms_does_not_stop_a_stream_of_running_status_notes(port):
    stream = [0x90]
    for n in range(40, 48):
        stream += [n, 90, 0xFE]
    assert [e[1] for e in port._parse(stream)] == list(range(40, 48))


def test_realtime_bytes_inside_a_sysex_are_ignored_and_the_sysex_still_ends(port):
    assert port._parse([0xF0, 1, 0xF8, 2, 0xF7] + note_on(60)) == [("note_on", 60, 100, None, 0)]


def test_a_status_byte_ends_a_truncated_sysex(port):
    ev = port._parse([0xF0, 1, 2, 3] + note_on(60) + [61, 100])
    assert [e[1] for e in ev] == [60, 61]


def test_a_second_sysex_start_inside_a_sysex_restarts_the_skip(port):
    ev = port._parse([0xF0, 1, 0xF0, 2, 0xF7] + note_on(60))
    assert ev == [("note_on", 60, 100, None, 0)]


def test_a_sysex_cancels_running_status(port):
    ev = port._parse(note_on(60) + [0xF0, 1, 0xF7, 61, 100])
    assert [e[1] for e in ev] == [60], "bytes after a sysex with no new status are stray data"


def test_a_stray_sysex_end_is_ignored(port):
    assert port._parse([0xF7] + note_on(60)) == [("note_on", 60, 100, None, 0)]


@pytest.mark.parametrize("status,data", [(0xC0, [5]), (0xD0, [9]), (0xE0, [1, 2]), (0xA0, [60, 3])])
def test_channel_messages_the_fire_does_not_use_are_consumed_without_desync(port, status, data):
    assert port._parse([status] + data + note_on(60)) == [("note_on", 60, 100, None, 0)]


def test_one_data_byte_messages_use_running_status_too(port):
    assert port._parse([0xC0, 5, 6, 7] + note_on(60)) == [("note_on", 60, 100, None, 0)]


@pytest.mark.parametrize("system", [[0xF1, 5], [0xF3, 7], [0xF2, 1, 2], [0xF6]])
def test_system_common_messages_drop_running_status_and_their_data(port, system):
    ev = port._parse(note_on(60) + system + [61, 100] + note_on(62))
    assert [e[1] for e in ev if e[0] == "note_on"][-1] == 62
    assert 61 not in [e[1] for e in ev]


def test_a_new_status_byte_discards_a_half_finished_message(port):
    assert port._parse([0x90, 60] + [0xB0, 16, 5]) == [("control_change", None, 0, 16, 5)]


def test_channel_bits_are_ignored_for_routing(port):
    ev = port._parse(note_on(60, ch=5) + [0xB7, 17, 1])
    assert ev == [("note_on", 60, 100, None, 0), ("control_change", None, 0, 17, 1)]


def test_data_bytes_before_any_status_are_dropped(port):
    assert port._parse([60, 100, 61, 100] + note_on(62)) == [("note_on", 62, 100, None, 0)]


def test_a_message_split_across_three_reads(port):
    assert port._parse([0x90]) == [] and port._parse([60]) == []
    assert port._parse([100]) == [("note_on", 60, 100, None, 0)]


def test_a_sysex_split_across_reads_is_skipped_whole(port):
    assert port._parse([0xF0, 1, 2]) == []
    assert port._parse([3, 4, 0xF7] + note_on(60)) == [("note_on", 60, 100, None, 0)]


# -- writing and reading through a real file descriptor ------------------------------------- #

def test_a_note_written_comes_back_through_the_read_path(port):
    port.write(note_on(54, 100))
    assert port.poll_events() == [("note_on", 54, 100, None, 0)]
    assert port.poll_events() == []


def test_send_frames_channel_messages_and_masks_data_bytes(port):
    port.send("note_on", channel=3, data1=0xFF, data2=0x85)
    port.send("note_off", channel=0x13, data1=10, data2=20)
    port.send("control_change", channel=1, data1=16, data2=127)
    assert os.read(port.fd, 64) == bytes([0x93, 0x7F, 0x05, 0x83, 10, 20, 0xB1, 16, 127])


def test_send_refuses_an_unknown_message_type(port):
    with pytest.raises(KeyError):
        port.send("program_change")


def test_send_sysex_wraps_the_payload_in_f0_f7(port):
    port.send_sysex([0x47, 0x7F, 0x43, 0x65])
    assert os.read(port.fd, 64) == bytes([0xF0, 0x47, 0x7F, 0x43, 0x65, 0xF7])


def test_write_accepts_any_byte_iterable(port):
    port.write(bytearray([0x90, 60, 100]))
    port.write(b"\x90\x3d\x64")
    port.write(x for x in (0x90, 62, 100))
    assert [e[1] for e in port.poll_events()] == [60, 61, 62]


def test_write_of_nothing_returns_at_once(port):
    port.write([])
    assert port.poll_events() == []


def test_a_write_larger_than_the_pipe_is_completed_as_the_reader_drains(fifo):
    payload = bytes(range(256)) * 600                      # 153,600 bytes > the 64 KiB pipe
    received = bytearray()
    reader_fd = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)
    done = threading.Event()

    def drain():
        while len(received) < len(payload):
            try:
                chunk = os.read(reader_fd, 65536)
            except BlockingIOError:
                time.sleep(0.001)
                continue
            if chunk:
                received.extend(chunk)
        done.set()

    t = threading.Thread(target=drain)
    with Port(fifo) as p:
        t.start()
        p.write(payload)
        assert done.wait(10)
    t.join(5)
    os.close(reader_fd)
    assert bytes(received) == payload


def test_a_device_that_never_drains_makes_write_give_up_instead_of_hanging(port):
    port.write(b"\x00" * 60000)          # near the pipe capacity; the reader never reads
    start = time.monotonic()
    with pytest.raises(TimeoutError):
        port.write(b"\x00" * 200000, timeout=0.3)
    assert time.monotonic() - start < 3


def test_a_write_to_a_gone_device_raises_the_os_error(port):
    os.close(port.fd)
    with pytest.raises(OSError):
        port.write([0x90, 60, 100])
    port.fd = -1


def test_drain_discards_queued_input(port):
    port.write(note_on(60) + note_on(61))
    port.drain(seconds=0.05)
    assert port.poll_events() == []


def test_drain_waits_about_as_long_as_asked(port):
    start = time.monotonic()
    port.drain(seconds=0.15)
    assert 0.12 <= time.monotonic() - start < 1.0


def test_poll_events_collects_everything_queued_in_one_call(port):
    port.write(sum((note_on(n) for n in range(54, 64)), []))
    assert [e[1] for e in port.poll_events()] == list(range(54, 64))


def test_poll_events_returns_a_partial_message_later(port):
    port.write([0x90, 54])
    assert port.poll_events() == []
    port.write([100])
    assert port.poll_events() == [("note_on", 54, 100, None, 0)]


def test_iter_events_yields_as_input_arrives(port):
    events = port.iter_events()
    port.write(note_on(70))
    assert next(events)[1] == 70
    threading.Timer(0.1, port.write, args=(note_on(71),)).start()
    assert next(events)[1] == 71


def test_iter_events_and_poll_events_end_at_end_of_input(tmp_path):
    read_end, write_end = os.pipe()
    p = Port.__new__(Port)
    p.path, p.fd = "pipe", read_end
    p._running_status, p._pending, p._need, p._got = None, bytearray(), 0, []
    os.write(write_end, bytes(note_on(60)))
    os.close(write_end)
    assert [e[1] for e in p.iter_events()] == [60]
    assert p.poll_events() == []
    p.close()


# -- opening and closing ------------------------------------------------------------------------- #

def test_a_new_port_is_nonblocking_and_not_a_controlling_terminal(fifo):
    with Port(fifo) as p:
        import fcntl
        assert fcntl.fcntl(p.fd, fcntl.F_GETFL) & os.O_NONBLOCK
        assert stat.S_ISFIFO(os.fstat(p.fd).st_mode)


def test_opening_a_missing_device_raises_the_os_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        Port(str(tmp_path / "midiC7D0"))


def test_close_is_idempotent_and_never_closes_someone_elses_descriptor(fifo):
    p = Port(fifo)
    old = p.fd
    p.close()
    other = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
    assert other == old, "the kernel reuses the lowest free descriptor"
    try:
        p.close()
        os.fstat(other)
    finally:
        os.close(other)


def test_using_a_closed_port_fails_loudly(fifo):
    p = Port(fifo)
    p.close()
    with pytest.raises(OSError, match="closed") as err:
        p.write([0x90, 60, 100])
    assert err.value.errno == errno.EBADF
    with pytest.raises(OSError, match="closed"):
        p.poll_events()
    with pytest.raises(OSError, match="closed"):
        p.drain(0.01)


def test_iter_events_on_a_closed_port_ends_instead_of_failing(fifo):
    p = Port(fifo)
    p.close()
    assert list(p.iter_events()) == []


def test_the_context_manager_closes_the_descriptor(fifo):
    with Port(fifo) as p:
        fd = p.fd
    with pytest.raises(OSError) as err:
        os.fstat(fd)
    assert err.value.errno == errno.EBADF


# -- finding the controller ------------------------------------------------------------------------ #

CARDS = """\
 0 [PCH            ]: HDA-Intel - HDA Intel PCH
                      HDA Intel PCH at 0xf7e10000 irq 140
 1 [FIRE           ]: USB-Audio - Akai FIRE
                      Akai Professional, LLC Akai FIRE at usb-0000:00:14.0-3, full speed
10 [Pad            ]: USB-Audio - Other Fire Pad
                      Other Fire Pad at usb-0000:00:14.0-5, full speed
"""


@pytest.fixture
def fake_alsa(monkeypatch):
    nodes = ["/dev/snd/midiC10D0", "/dev/snd/midiC1D0", "/dev/snd/midiC1D1", "/dev/snd/midiC0D0",
             "/dev/snd/midiC3D0", "/dev/snd/pcmC1D0p", "/dev/snd/controlC1"]

    def fake_glob(pattern):
        import fnmatch
        return [n for n in nodes if fnmatch.fnmatch(n, pattern)]

    class Cards:
        def __init__(self, text):
            self.lines = text.splitlines(True)

        def __iter__(self):
            return iter(self.lines)

        def close(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    state = {"text": CARDS}

    def fake_open(path, *a, **k):
        if path != "/proc/asound/cards":
            raise AssertionError(f"unexpected open of {path}")
        if state["text"] is None:
            raise FileNotFoundError(path)
        return Cards(state["text"])

    monkeypatch.setattr(rawmidi.glob, "glob", fake_glob)
    monkeypatch.setattr(rawmidi, "open", fake_open, raising=False)
    return state


def test_ports_are_listed_in_card_then_device_order(fake_alsa):
    got = [(c, d) for c, d, _, _ in rawmidi.list_midi_ports()]
    assert got == [(0, 0), (1, 0), (1, 1), (3, 0), (10, 0)]


def test_a_port_carries_its_path_and_the_cards_long_name(fake_alsa):
    ports = {(c, d): (p, n) for c, d, p, n in rawmidi.list_midi_ports()}
    assert ports[(1, 0)] == ("/dev/snd/midiC1D0", "USB-Audio - Akai FIRE")
    assert ports[(10, 0)][1] == "USB-Audio - Other Fire Pad"
    assert ports[(3, 0)][1] == "", "a card missing from /proc/asound/cards has an empty name"


def test_pcm_and_control_nodes_are_not_midi_ports(fake_alsa):
    assert all("midi" in path for _, _, path, _ in rawmidi.list_midi_ports())


def test_find_port_matches_the_name_case_insensitively(fake_alsa):
    for needle in ("fire", "FIRE", "Akai FIRE"):
        found = rawmidi.find_port(needle)
        assert found and found[:3] == (1, 0, "/dev/snd/midiC1D0")


def test_find_port_returns_the_lowest_numbered_match_not_the_first_string_match(fake_alsa):
    assert rawmidi.find_port("fire")[0] == 1, "card 10 sorts before card 2 as text, but 1 < 10"
    assert rawmidi.find_port("pad")[0] == 10


def test_find_port_returns_none_when_nothing_matches(fake_alsa):
    assert rawmidi.find_port("push 3") is None


def test_a_missing_cards_file_means_no_names_not_a_crash(fake_alsa):
    fake_alsa["text"] = None
    assert all(name == "" for _, _, _, name in rawmidi.list_midi_ports())
    assert rawmidi.find_port("fire") is None


def test_the_cards_file_is_closed_after_reading(fake_alsa, monkeypatch):
    closed = []

    class Cards:
        def __iter__(self):
            return iter(CARDS.splitlines(True))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            closed.append(True)
            return False

        def close(self):
            closed.append(True)

    monkeypatch.setattr(rawmidi, "open", lambda p, *a, **k: Cards(), raising=False)
    rawmidi.list_midi_ports()
    assert closed


# -- the device wrapper opening a real descriptor ------------------------------------------------------ #

def test_opening_a_missing_port_is_a_runtime_error_that_names_the_path():
    with pytest.raises(RuntimeError, match="midiC98D0"):
        device.AkaiFire(port=(98, 0))


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file permissions")
def test_a_port_the_user_may_not_open_points_at_the_audio_group(monkeypatch, tmp_path):
    node = tmp_path / "midiC5D0"
    os.mkfifo(node)
    node.chmod(0o000)
    monkeypatch.setattr(device.rawmidi, "Port", lambda path: Port(str(node)))
    with pytest.raises(RuntimeError, match="audio group") as err:
        device.AkaiFire(port=(5, 0))
    assert "Permission denied" in str(err.value)
    node.chmod(0o600)

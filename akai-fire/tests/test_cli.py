"""omarchy-akai-fire command line: argument handling, exit codes, and what each
subcommand sends to the device. AkaiFire is replaced by a recording fake, so
no rawmidi port is opened."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from omarchy_akai_fire import cli, protocol  # noqa: E402


class FakeFire:
    instances = []
    run_effect = None   # callable(fire) run by .run()

    def __init__(self, match="fire", port=None):
        self.match, self.port = match, port
        self.path, self.port_name = "/dev/snd/midiC1D0", "Akai FIRE"
        self.calls = []
        self.closed = False
        FakeFire.instances.append(self)

    def __getattr__(self, name):
        if name.startswith(("set_", "clear_", "oled_")):
            return lambda *a, **k: self.calls.append((name, a, k))
        raise AttributeError(name)

    def run(self):
        self.calls.append(("run", (), {}))
        if FakeFire.run_effect:
            FakeFire.run_effect(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True


@pytest.fixture(autouse=True)
def fake_fire(monkeypatch):
    FakeFire.instances = []
    FakeFire.run_effect = None
    monkeypatch.setattr(cli, "AkaiFire", FakeFire)
    monkeypatch.setattr(cli.time, "sleep", lambda s: None)


def names(fire):
    return [c[0] for c in fire.calls]


# -- port selection and errors ---------------------------------------------------- #

def test_port_option_is_parsed_into_a_card_dev_tuple():
    assert cli.main(["--port", "2,1", "oled-clear"]) == 0
    assert FakeFire.instances[0].port == (2, 1)


def test_match_option_reaches_the_device_search():
    cli.main(["--match", "midi studio", "oled-clear"])
    assert FakeFire.instances[0].match == "midi studio"


@pytest.mark.parametrize("bad", ["abc", "1", "1,", ",0", "1,x", "1;0", "-1,0", "0,-2"])
def test_a_malformed_port_is_a_clean_error_not_a_traceback(bad, capsys):
    assert cli.main(["--port=" + bad, "oled-clear"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("omarchy-akai-fire: ") and "CARD,DEV" in err
    assert FakeFire.instances == []


def test_a_missing_device_prints_one_line_and_exits_1(monkeypatch, capsys):
    def boom(match="fire", port=None):
        raise RuntimeError("Akai Fire rawmidi port not found (ports=[])")

    monkeypatch.setattr(cli, "AkaiFire", boom)
    assert cli.main(["pads"]) == 1
    assert capsys.readouterr().err == \
        "omarchy-akai-fire: Akai Fire rawmidi port not found (ports=[])\n"


@pytest.mark.parametrize("error", [OSError(19, "No such device"), TimeoutError("port stuck")])
def test_a_device_that_fails_mid_run_is_a_one_line_error_not_a_traceback(error, capsys):
    def unplugged(f):
        raise error

    FakeFire.run_effect = unplugged
    assert cli.main(["listen"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("omarchy-akai-fire: ") and str(error) in err
    assert FakeFire.instances[0].closed


def test_no_subcommand_is_a_usage_error():
    with pytest.raises(SystemExit) as e:
        cli.main([])
    assert e.value.code == 2


# -- info ---------------------------------------------------------------------------- #

def test_info_with_no_ports_exits_1(monkeypatch, capsys):
    monkeypatch.setattr(cli.rawmidi, "list_midi_ports", lambda: [])
    assert cli.main(["info"]) == 1
    assert "no rawmidi ports found" in capsys.readouterr().out


def test_info_lists_ports_and_reports_the_fire(monkeypatch, capsys):
    ports = [(0, 0, "/dev/snd/midiC0D0", "USB MIDI"), (1, 0, "/dev/snd/midiC1D0", "Akai FIRE")]
    monkeypatch.setattr(cli.rawmidi, "list_midi_ports", lambda: ports)
    monkeypatch.setattr(cli.rawmidi, "find_port", lambda m="fire": ports[1])
    assert cli.main(["info"]) == 0
    out = capsys.readouterr().out
    assert "hw:0,0" in out and "hw:1,0" in out
    assert "Akai Fire: card 1 dev 0 (Akai FIRE)" in out


def test_info_exits_1_when_ports_exist_but_none_is_a_fire(monkeypatch, capsys):
    monkeypatch.setattr(cli.rawmidi, "list_midi_ports",
                        lambda: [(0, 0, "/dev/snd/midiC0D0", "USB MIDI")])
    monkeypatch.setattr(cli.rawmidi, "find_port", lambda m="fire": None)
    assert cli.main(["--match", "zzz", "info"]) == 1
    assert "not found (match='zzz')" in capsys.readouterr().out


# -- oled and pads --------------------------------------------------------------------- #

def test_oled_draws_the_given_lines_at_the_given_scale(capsys):
    assert cli.main(["oled", "ONE", "TWO", "--scale", "3"]) == 0
    fire = FakeFire.instances[0]
    assert fire.calls == [("oled_lines", (["ONE", "TWO"],), {"scale": 3})]
    assert fire.closed
    assert capsys.readouterr().out == "oled: 2 line(s) drawn\n"


@pytest.mark.parametrize("scale", ["0", "5", "-1", "two"])
def test_oled_scale_outside_1_to_4_is_a_usage_error(scale):
    with pytest.raises(SystemExit) as e:
        cli.main(["oled", "x", "--scale", scale])
    assert e.value.code == 2
    assert FakeFire.instances == []


def test_oled_needs_at_least_one_line():
    with pytest.raises(SystemExit):
        cli.main(["oled"])


def test_oled_clear_blanks_the_panel_and_closes(capsys):
    assert cli.main(["oled-clear"]) == 0
    fire = FakeFire.instances[0]
    assert names(fire) == ["oled_clear"] and fire.closed
    assert capsys.readouterr().out == "oled: cleared\n"


def test_pads_sends_a_64_cell_rainbow_then_clears():
    assert cli.main(["pads"]) == 0
    fire = FakeFire.instances[0]
    assert names(fire) == ["oled_text", "set_pads", "clear_pads"]
    cells = fire.calls[1][1][0]
    assert [c[0] for c in cells] == list(range(64))
    assert all(len(c) == 4 and all(0 <= v <= 127 for v in c[1:]) for c in cells)
    assert cells[0][1:] == protocol.hsv(0.0)
    assert len({c[1:] for c in cells}) > 32   # a sweep, not one color
    assert fire.closed


# -- listen ------------------------------------------------------------------------------- #

def test_listen_echoes_decoded_events(capsys):
    def fire_events(f):
        f.on_pad(1, 2, 100)
        f.on_pad_release(1, 2)
        f.on_button("PLAY")
        f.on_button_release("PLAY")
        f.on_dial(2, -3)
        f.on_dial(0, 5)
        f.on_dial_touch(1)
        f.on_select(-2)
        f.on_select_press()
        f.on_mute(3)

    FakeFire.run_effect = fire_events
    assert cli.main(["listen"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "listening on /dev/snd/midiC1D0 (Akai FIRE) -- Ctrl-C to stop",
        "pad (1,2) vel=100", "pad (1,2) released", "button PLAY", "button PLAY released",
        "dial 2 delta=-3", "dial 0 delta=+5", "dial 1 touched", "select delta=-2",
        "select pressed", "mute 3",
    ]


# -- demo ---------------------------------------------------------------------------------- #

def demo_handlers():
    seen = {}

    def grab(f):
        seen["f"] = f

    FakeFire.run_effect = grab
    assert cli.main(["demo"]) == 0
    return seen["f"]


def test_demo_paints_the_pads_and_mirrors_input_on_the_device():
    f = demo_handlers()
    assert names(f)[:2] == ["oled_text", "set_pads"]
    f.calls.clear()
    f.on_pad(1, 2, 90)
    f.on_pad_release(1, 2)
    assert f.calls[0] == ("set_pad", (1, 2, 127, 127, 127), {})
    assert f.calls[1] == ("set_pad", (1, 2, *protocol.hsv((1 * 16 + 2) / 64.0)), {})
    f.calls.clear()
    f.on_dial(2, -1)
    f.on_select_press()
    f.on_mute(1)
    assert [c[1] for c in f.calls] == [("DIAL 2", "delta -1"), ("SELECT", "pressed"), ("MUTE", "row 1")]


def test_demo_lights_only_buttons_that_have_an_led(capsys):
    f = demo_handlers()
    f.calls.clear()
    f.on_button("PLAY")
    f.on_button("SHIFT")        # no LED: must not raise or light anything
    f.on_button_release("PLAY")
    f.on_button_release("SHIFT")
    assert f.calls == [("set_button_led", ("PLAY", 3), {}), ("set_button_led", ("PLAY", 0), {})]
    assert "button SHIFT" in capsys.readouterr().out


def test_demo_always_blanks_the_device_on_exit():
    f = demo_handlers()
    assert names(f)[-3:] == ["clear_pads", "clear_button_leds", "oled_clear"]
    assert f.closed


def test_demo_blanks_the_device_even_when_the_input_loop_fails(capsys):
    def explode(f):
        raise RuntimeError("rawmidi write failed")

    FakeFire.run_effect = explode
    assert cli.main(["demo"]) == 1
    f = FakeFire.instances[0]
    assert names(f)[-3:] == ["clear_pads", "clear_button_leds", "oled_clear"]
    assert "rawmidi write failed" in capsys.readouterr().err


# -- photo ------------------------------------------------------------------------------------ #

@pytest.mark.parametrize("interval", ["0", "-1", "-0.5"])
def test_photo_hold_with_a_non_positive_interval_is_refused_before_opening(interval, capsys):
    assert cli.main(["photo", "--hold", "--interval", interval]) == 2
    assert "--interval must be > 0" in capsys.readouterr().err
    assert FakeFire.instances == []


def test_photo_without_hold_applies_once_and_leaves_the_display(monkeypatch, capsys):
    applied = []
    monkeypatch.setattr(cli.photo, "apply", lambda f: applied.append(f))
    monkeypatch.setattr(cli.photo, "keepalive", lambda *a, **k: pytest.fail("no keepalive"))
    assert cli.main(["photo", "--interval", "0"]) == 0    # interval only matters with --hold
    assert applied == [FakeFire.instances[0]] and FakeFire.instances[0].closed
    assert "held on device until unplug" in capsys.readouterr().out


def test_photo_hold_runs_the_keepalive_at_the_requested_interval(monkeypatch, capsys):
    got = {}
    monkeypatch.setattr(cli.photo, "apply", lambda f: None)
    monkeypatch.setattr(cli.photo, "keepalive", lambda f, interval: got.update(interval=interval))
    assert cli.main(["photo", "--hold", "--interval", "1.5"]) == 0
    assert got == {"interval": 1.5}
    out = capsys.readouterr().out
    assert "refreshed every 1.5s" in out and "keepalive stopped" in out


def test_photo_hold_ctrl_c_stops_cleanly(monkeypatch, capsys):
    def interrupted(f, interval):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli.photo, "apply", lambda f: None)
    monkeypatch.setattr(cli.photo, "keepalive", interrupted)
    assert cli.main(["photo", "--hold"]) == 0
    assert "keepalive stopped" in capsys.readouterr().out
    assert FakeFire.instances[0].closed

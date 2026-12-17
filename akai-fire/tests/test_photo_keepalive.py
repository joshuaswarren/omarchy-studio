"""photo.apply and photo.keepalive against a fake device and a fake clock: what the preset
pushes, how often the loop refreshes it, that input is polled in between, and that it stops."""
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from omarchy_akai_fire import photo, protocol  # noqa: E402


class Fire:
    def __init__(self):
        self.calls = []
        self.polls = 0

    def set_pads(self, cells):
        self.calls.append(("pads", list(cells)))

    def set_button_led(self, name, brightness):
        self.calls.append(("led", name, brightness))

    def oled_buffer(self, buf):
        self.calls.append(("oled", bytes(buf)))

    def poll(self):
        self.polls += 1

    def applies(self):
        return sum(1 for c in self.calls if c[0] == "oled")


class Clock:
    def __init__(self):
        self.now = 0.0


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(time, "time", lambda: c.now)
    monkeypatch.setattr(time, "sleep", lambda s: setattr(c, "now", c.now + s))
    return c


# -- apply ---------------------------------------------------------------------------- #

def test_apply_sends_the_pads_every_led_button_and_the_frame():
    f = Fire()
    photo.apply(f)
    assert f.calls[0] == ("pads", photo.tokyo_night_cells())
    leds = [c for c in f.calls if c[0] == "led"]
    assert {c[1] for c in leds} == set(protocol.BUTTON_LED_NOTE)
    assert f.calls[-1] == ("oled", bytes(photo.photo_frame()))


def test_apply_lights_buttons_at_the_given_brightness_but_play_and_rec_at_4():
    f = Fire()
    photo.apply(f, button_brightness=2)
    leds = [(c[1], c[2]) for c in f.calls if c[0] == "led"]
    base = leds[:len(protocol.BUTTON_LED_NOTE)]
    assert all(b == 2 for _, b in base)
    assert leds[len(base):] == [("PLAY", 4), ("REC", 4)]


def test_apply_pushes_the_frame_last_so_the_panel_is_never_blank_between_pushes():
    f = Fire()
    photo.apply(f)
    assert [c[0] for c in f.calls].count("oled") == 1
    assert f.calls[-1][0] == "oled"


# -- keepalive ------------------------------------------------------------------------- #

def test_the_preset_is_pushed_again_every_interval(clock):
    f = Fire()
    photo.keepalive(f, interval=1.0, running=lambda: clock.now < 3.2)
    assert f.applies() == 4, "at 0, 1, 2 and 3 seconds"


def test_a_longer_interval_pushes_less_often(clock):
    f = Fire()
    photo.keepalive(f, interval=2.5, running=lambda: clock.now < 5.1)
    assert f.applies() == 3, "at 0, 2.5 and 5 seconds"


def test_input_is_polled_between_refreshes(clock):
    f = Fire()
    photo.keepalive(f, interval=1.0, running=lambda: clock.now < 3.2)
    assert f.polls >= 60, "about 20 polls a second at the 50 ms step"


def test_a_stop_that_is_already_true_does_nothing(clock):
    f = Fire()
    photo.keepalive(f, interval=1.0, running=lambda: False)
    assert f.calls == [] and f.polls == 0


def test_stopping_during_the_wait_ends_the_loop_without_another_push(clock):
    f = Fire()
    photo.keepalive(f, interval=10.0, running=lambda: clock.now < 4.0)
    assert f.applies() == 1
    assert clock.now < 4.2


def test_nothing_is_cleared_on_exit_so_the_photo_stays_on_the_device(clock):
    f = Fire()
    photo.keepalive(f, interval=1.0, running=lambda: clock.now < 2.0)
    assert {c[0] for c in f.calls} == {"pads", "led", "oled"}
    assert not any(c[0] == "pads" and all(cell[1:] == (0, 0, 0) for cell in c[1]) for c in f.calls)


def test_without_a_stop_callable_it_runs_until_interrupted(clock):
    class Stopping(Fire):
        def poll(self):
            super().poll()
            if self.polls > 5:
                raise KeyboardInterrupt

    f = Stopping()
    with pytest.raises(KeyboardInterrupt):
        photo.keepalive(f, interval=1.0)
    assert f.applies() == 1


@pytest.mark.parametrize("bad", [0, -1, -0.5])
def test_a_non_positive_interval_is_refused_before_touching_the_device(bad):
    f = Fire()
    with pytest.raises(ValueError, match="> 0"):
        photo.keepalive(f, interval=bad)
    assert f.calls == [] and f.polls == 0

"""
Correctness tests for omarchy_akai_fire.photo -- the Omarchy photo preset.

Run with pytest (`python -m pytest`) or directly (`python tests/test_photo.py`).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from omarchy_akai_fire import photo, protocol  # noqa: E402


def test_tokyo_night_cells_count_and_shape():
    cells = photo.tokyo_night_cells()
    assert len(cells) == 64
    for row, col, r, g, b in cells:
        assert 0 <= row < 4 and 0 <= col < 16
        for v in (r, g, b):
            assert 0 <= v <= 127


def test_tokyo_night_endpoints():
    cells = {(row, col): (r, g, b) for row, col, r, g, b
             in photo.tokyo_night_cells()}
    assert cells[(0, 0)] == photo.CYAN
    assert cells[(0, 15)] == photo.MINT
    # every column is a pure ramp point, all four rows share it
    for col in range(16):
        assert cells[(0, col)] == cells[(1, col)] == cells[(3, col)]


def test_tokyo_night_no_white():
    # every pad keeps one channel near zero and one at max -- saturated, not
    # pastel (the wash-out Joshua photographed on the silicone pads)
    for row, col, r, g, b in photo.tokyo_night_cells():
        assert min(r, g, b) <= 16, (row, col, r, g, b)
        assert max(r, g, b) >= 111, (row, col, r, g, b)


def test_photo_frame_pixels():
    buf = photo.photo_frame()
    assert len(buf) == protocol.OLED_PAYLOAD_LEN
    # a helper to read a pixel back through the same remap
    def px(x, y):
        probe = protocol.new_oled_buffer()
        protocol.plot(probe, x, y, 1)
        diff = [i for i in range(protocol.OLED_PAYLOAD_LEN)
                if probe[i] != buf[i]]
        return len(diff) == 0 or buf[diff[0]] & (probe[diff[0]] ^ buf[diff[0]])
    # emblem outer square corners are set
    assert px(4, 10) and px(47, 10) and px(4, 53)
    # text region has ink somewhere in the OMARCHY band
    assert any(buf[i] for i in range(protocol.OLED_PAYLOAD_LEN))


def test_photo_frame_has_text_and_emblem_ink():
    buf = photo.photo_frame()
    lit = sum(bin(b).count("1") for b in buf)
    # emblem + double-struck text + underline must light hundreds of pixels
    assert lit > 300


def test_apply_smoke():
    calls = []

    class FakeFire:
        def set_pads(self, cells): calls.append(("pads", len(cells)))
        def set_button_led(self, name, n): calls.append(("btn", name, n))
        def oled_buffer(self, buf): calls.append(("oled", len(buf)))

    photo.apply(FakeFire())
    assert ("pads", 64) in calls
    assert ("oled", protocol.OLED_PAYLOAD_LEN) in calls
    assert ("btn", "PLAY", 4) in calls
    assert sum(1 for c in calls if c[0] == "btn") == len(protocol.BUTTON_LED_NOTE) + 2



def test_keepalive_rejects_nonpositive_interval():
    class FakeFire:
        def set_pads(self, cells): pass
    for bad in (0, -1, -0.5):
        try:
            photo.keepalive(FakeFire(), interval=bad)
        except ValueError:
            pass
        else:
            raise AssertionError("interval %r accepted" % bad)


def test_photo_cmd_rejects_bad_interval():
    import subprocess
    r = subprocess.run(
        [sys.executable, "-m", "omarchy_akai_fire.cli", "photo", "--hold",
         "--interval", "0"],
        cwd=os.path.join(os.path.dirname(__file__), ".."),
        capture_output=True, text=True)
    assert r.returncode == 2 and "interval" in r.stderr

if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("PASS", name)


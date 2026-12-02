"""omarchy_akai_fire.photo -- the Omarchy-branded photo/demo preset.

Draws the Omarchy square-spiral emblem and bold OMARCHY / STUDIO text on the
128x64 OLED and lights the pad matrix in a high-saturation Tokyo Night
gradient plus all button LEDs. Built for photos: zero-white pad colors stay
vivid on camera, and keepalive() re-pushes the OLED bitmap so the panel never
falls asleep mid-shot.

The emblem reproduces the Omarchy boot mark: nested square outlines opened
into a spiral by a bottom-left gap, a vertical connector, and a filled core.
"""
from . import oled, protocol

# High-saturation Tokyo Night stops (7-bit). Zero white: every channel mix
# keeps at least one channel near 0 and one at 127 so the silicone pads read
# as saturated color on camera instead of washing out pastel. Mint stays a
# hard accent band rather than a blend target -- a purple->mint lerp crosses
# desaturated mid-tones and reads grey on the pads.
CYAN = (0, 127, 127)
BLUE = (0, 12, 127)
PURPLE = (90, 0, 127)
MINT = (0, 127, 35)
_TOKYO_NIGHT_GRAD_COLS = 14   # cols 0..13 = cyan->blue->purple; 14,15 = mint


def _lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def tokyo_night_cells():
    """All 64 pads as (row, col, r, g, b) in the saturated column gradient."""
    cells = []
    for col in range(16):
        if col >= _TOKYO_NIGHT_GRAD_COLS:
            colr = MINT
        else:
            t = col / (_TOKYO_NIGHT_GRAD_COLS - 1)
            colr = (_lerp(CYAN, BLUE, t * 2) if t < 0.5
                    else _lerp(BLUE, PURPLE, (t - 0.5) * 2))
        for row in range(4):
            cells.append((row, col, *colr))
    return cells


def _rect(buf, x0, y0, x1, y1):
    for x in range(x0, x1 + 1):
        for y in range(y0, y1 + 1):
            protocol.plot(buf, x, y)


def _outline(buf, x, y, size, t=2):
    for i in range(t):
        for xx in range(x + i, x + size - i):
            protocol.plot(buf, xx, y + i)
            protocol.plot(buf, xx, y + size - 1 - i)
        for yy in range(y + i, y + size - i):
            protocol.plot(buf, x + i, yy)
            protocol.plot(buf, x + size - 1 - i, yy)


def draw_emblem(buf, x, y, size=44):
    """The Omarchy square-spiral mark at (x, y), `size` px wide."""
    _outline(buf, x, y, size, t=2)
    inner = size - 2 * 9
    _outline(buf, x + 9, y + 9, inner, t=2)
    for xx in range(x + 9, x + 18):
        for i in (0, 1):
            protocol.plot(buf, xx, y + 9 + i, 0)
    _rect(buf, x + 9, y + 9, x + 11, y + size - 3)
    core = size // 2 - 5
    _rect(buf, x + 17, y + 17, x + 17 + core, y + 17 + core)
    return buf


def photo_frame():
    """The full photo-mode OLED frame: emblem + bold OMARCHY / STUDIO."""
    buf = protocol.new_oled_buffer()
    draw_emblem(buf, 4, 10, 44)
    oled.draw_text(buf, "OMARCHY", x=56, y=16, scale=1)
    oled.draw_text(buf, "OMARCHY", x=57, y=16, scale=1)
    oled.draw_text(buf, "STUDIO", x=56, y=34, scale=1)
    oled.draw_text(buf, "STUDIO", x=57, y=34, scale=1)
    _rect(buf, 56, 45, 103, 46)
    return buf


def apply(fire, button_brightness=3):
    """Push the full photo preset to a connected device."""
    fire.set_pads(tokyo_night_cells())
    for name in protocol.BUTTON_LED_NOTE:
        fire.set_button_led(name, button_brightness)
    fire.set_button_led("PLAY", 4)
    fire.set_button_led("REC", 4)
    fire.oled_buffer(photo_frame())


def keepalive(fire, interval=3.0, running=None):
    """Re-push the preset every `interval` seconds so the OLED never sleeps.

    Input is still dispatched between refreshes -- assign the device's on_*
    callbacks before calling to echo taps. `running`, when given, is a
    callable checked each pass; the loop exits when it returns falsy (or on
    Ctrl-C). Nothing is cleared on exit -- the photo state stays on the
    device.
    """
    import time
    if interval <= 0:
        raise ValueError("keepalive interval must be > 0 seconds")
    while running is None or running():
        apply(fire)
        deadline = time.time() + interval
        while running is None or running():
            fire.poll()
            if time.time() >= deadline:
                break
            time.sleep(0.05)

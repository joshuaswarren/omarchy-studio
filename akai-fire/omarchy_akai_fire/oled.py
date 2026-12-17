"""omarchy_akai_fire.oled -- render text/graphics to the Akai Fire's 128x64 OLED.

Zero-dependency path: text rasterises through the built-in 8x8 VGA font
(font8x8, public domain) with integer scaling (1x = 16 chars/line, 2x = 8,
3x = 5). If Pillow happens to be installed, draw_bitmap() also accepts any
mode-'1' image. Everything ends up in the 1175-byte SEGGER-remapped payload
from protocol.new_oled_buffer()/plot().

One serialization point for EVERY write to the Fire lives in device.py
(IO_LOCK): the OLED frame and the pad-LED grid are big SysEx messages and must
never interleave on the wire.
"""

import threading
import time

from . import protocol
from .font8x8 import FONT8X8

OLED_W, OLED_H = protocol.OLED_W, protocol.OLED_H


def glyph(c):
    """8-byte glyph for a character (unknown -> blank)."""
    code = ord(c)
    return FONT8X8[code] if code < len(FONT8X8) else (0,) * 8


def draw_text(buf, text, x=0, y=0, scale=1):
    """Draw text into an OLED payload buffer. scale: integer pixel multiplier
    (1,2,3,4). Returns the x pixel after the last character drawn."""
    scale = max(1, int(scale))
    cx = x
    for ch in text:
        rows = glyph(ch)
        for ry, bits in enumerate(rows):
            for rx in range(8):
                if bits & (1 << rx):
                    for dy in range(scale):
                        for dx in range(scale):
                            protocol.plot(buf, cx + rx * scale + dx,
                                          y + ry * scale + dy, 1)
        cx += 8 * scale
        if cx >= OLED_W:
            break
    return cx


def draw_bitmap(buf, pixels, w=OLED_W, h=OLED_H, x0=0, y0=0):
    """Draw a 2-D truthy-pixel array ([y][x]) into the buffer."""
    for y in range(min(h, OLED_H - y0)):
        row = pixels[y]
        for x in range(min(w, OLED_W - x0)):
            if row[x]:
                protocol.plot(buf, x0 + x, y0 + y, 1)


def blank():
    """A fresh whole-panel OLED payload."""
    return protocol.new_oled_buffer()


def text_frame(lines, scale=1, x=2, y=0, line_h=None):
    """Render a list of text lines into one OLED payload buffer."""
    buf = blank()
    lh = line_h or 8 * scale + 2
    for i, line in enumerate(lines):
        draw_text(buf, str(line), x=x, y=y + i * lh, scale=scale)
    return buf


def clear_sysex():
    """SysEx data (between F0/F7) that blanks the whole OLED."""
    return protocol.oled_buffer_to_sysex(blank())

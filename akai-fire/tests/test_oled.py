"""OLED text and bitmap rendering. Expected frames are built pixel by pixel with
protocol.plot from the font data, not with the code under test."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from omarchy_akai_fire import oled, protocol  # noqa: E402
from omarchy_akai_fire.font8x8 import FONT8X8  # noqa: E402


def expected_text(text, x=0, y=0, scale=1, buf=None):
    buf = buf if buf is not None else oled.blank()
    cx = x
    for ch in text[:16]:
        for ry, bits in enumerate(FONT8X8[ord(ch)]):
            for rx in range(8):
                if bits & (1 << rx):
                    for dy in range(scale):
                        for dx in range(scale):
                            protocol.plot(buf, cx + rx * scale + dx, y + ry * scale + dy, 1)
        cx += 8 * scale
    return buf


def test_blank_selects_the_whole_panel_and_is_otherwise_empty():
    buf = oled.blank()
    assert len(buf) == protocol.OLED_PAYLOAD_LEN == 1175
    assert list(buf[:4]) == [0x00, 0x07, 0x00, 0x7F]
    assert not any(buf[4:])


def test_clear_sysex_is_the_blank_frame_in_sysex_form():
    assert oled.clear_sysex() == protocol.oled_buffer_to_sysex(oled.blank())


def test_glyph_returns_the_font_row_data_for_ascii():
    assert oled.glyph("A") == FONT8X8[ord("A")] == (12, 30, 51, 51, 63, 51, 51, 0)


@pytest.mark.parametrize("char", ["é", "€", "日", "\u00ff"])
def test_a_non_ascii_character_is_blank_not_a_lookalike(char):
    assert oled.glyph(char) == (0,) * 8


def test_draw_text_scale_1_sets_exactly_the_glyph_pixels():
    buf = oled.blank()
    nxt = oled.draw_text(buf, "A", x=3, y=5)
    assert bytes(buf) == bytes(expected_text("A", x=3, y=5))
    assert nxt == 3 + 8


@pytest.mark.parametrize("scale", [2, 3, 4])
def test_draw_text_scales_every_pixel_to_a_square_block(scale):
    buf = oled.blank()
    nxt = oled.draw_text(buf, "Hi", x=1, y=2, scale=scale)
    assert bytes(buf) == bytes(expected_text("Hi", x=1, y=2, scale=scale))
    assert nxt == 1 + 2 * 8 * scale


@pytest.mark.parametrize("scale", [0, -3])
def test_a_scale_below_1_draws_at_scale_1(scale):
    a, b = oled.blank(), oled.blank()
    oled.draw_text(a, "A", scale=scale)
    oled.draw_text(b, "A", scale=1)
    assert bytes(a) == bytes(b)


def test_a_fractional_scale_truncates():
    a, b = oled.blank(), oled.blank()
    oled.draw_text(a, "A", scale=2.9)
    oled.draw_text(b, "A", scale=2)
    assert bytes(a) == bytes(b)


def test_text_longer_than_the_panel_stops_at_the_edge():
    buf = oled.blank()
    nxt = oled.draw_text(buf, "A" * 40)
    assert nxt == 128
    assert bytes(buf) == bytes(expected_text("A" * 16))
    assert len(buf) == 1175


def test_drawing_past_the_panel_edges_does_not_raise_or_wrap():
    buf = oled.blank()
    oled.draw_text(buf, "AB", x=120, y=60)
    oled.draw_text(buf, "AB", x=-4, y=-4)
    assert len(buf) == 1175 and list(buf[:4]) == [0, 7, 0, 0x7F]


def test_text_with_unknown_characters_advances_over_blank_cells():
    buf = oled.blank()
    nxt = oled.draw_text(buf, "é")
    assert nxt == 8 and not any(buf[4:])


def test_draw_bitmap_places_truthy_pixels_at_the_offset():
    pixels = [[0] * 4 for _ in range(3)]
    pixels[0][1] = 1
    pixels[2][3] = "x"
    buf = oled.blank()
    oled.draw_bitmap(buf, pixels, w=4, h=3, x0=10, y0=20)
    want = oled.blank()
    protocol.plot(want, 11, 20, 1)
    protocol.plot(want, 13, 22, 1)
    assert bytes(buf) == bytes(want)


def test_draw_bitmap_clips_to_the_panel():
    pixels = [[1] * 10 for _ in range(10)]
    buf = oled.blank()
    oled.draw_bitmap(buf, pixels, w=10, h=10, x0=124, y0=60)
    want = oled.blank()
    for y in range(60, 64):
        for x in range(124, 128):
            protocol.plot(want, x, y, 1)
    assert bytes(buf) == bytes(want)


def test_text_frame_stacks_lines_scale_height_plus_two_apart():
    got = oled.text_frame(["AB", "C"], scale=2, x=5)
    want = expected_text("AB", x=5, y=0, scale=2)
    expected_text("C", x=5, y=18, scale=2, buf=want)
    assert bytes(got) == bytes(want)


def test_text_frame_honours_y_and_line_height():
    got = oled.text_frame(["A", "B"], y=4, line_h=12)
    want = expected_text("A", x=2, y=4)
    expected_text("B", x=2, y=16, buf=want)
    assert bytes(got) == bytes(want)


def test_text_frame_turns_non_strings_into_text():
    assert bytes(oled.text_frame([42, None])) == bytes(oled.text_frame(["42", "None"]))


def test_text_frame_with_no_lines_is_blank():
    assert bytes(oled.text_frame([])) == bytes(oled.blank())

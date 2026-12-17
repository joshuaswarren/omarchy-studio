# Receipt — tests for the Akai Fire device wrapper, OLED renderer, and CLI, and three bugs they found

- Date: 2026-12-17
- Scope: `akai-fire/tests/test_device.py`, `test_oled.py`, `test_cli.py`; fixes in `akai-fire/omarchy_akai_fire/{device,oled,cli}.py`; `STATUS.md`

## Why

`akai-fire/` had tests for the protocol, the rawmidi parser, and the photo preset (39 tests).
`device.py` (the `AkaiFire` wrapper that every command goes through), `oled.py`, and `cli.py` had
none. Those three files decide what bytes reach the controller.

## Bugs found and fixed (each failed a new test before the fix)

1. A pad outside the 4x16 grid lit a different pad. `set_pad(0, 16, ...)` lit row 1 column 0,
   and `set_pad(4, 0, ...)` lit pad 0, because the index was masked with `& 0x3F` on the wire.
   A color above 127 wrapped too (`128` became `0`, `200` became `72`). The device layer now
   raises `ValueError` for a row or column outside the grid, an index outside 0 to 63, and a
   color outside 0 to 127, and it checks a whole batch before it sends any of it.
2. `oled.glyph()` said "unknown -> blank" but masked the code point with `& 0x7F`. `é` drew as
   `i`, and `€` and `日` drew as other letters. A character outside the 128-glyph font now draws blank.
3. `omarchy-akai-fire --port abc` (and `1`, `1,`, `,0`, `-1,0`) died with a `ValueError`
   traceback. It now prints `omarchy-akai-fire: --port must be CARD,DEV such as 1,0 (got ...)`
   and exits 1. A negative card or device number no longer builds `/dev/snd/midiC-1D0`.

Before the fixes, 22 of the new tests failed (6 port, 12 pad and color range, 4 glyph) and the
rest passed.

## What the tests pin

- `AkaiFire` against a fake rawmidi port: the exact framed bytes for pad, button-LED, and OLED
  messages; clamps; one SysEx per batch; `clear_pads` sends all 64 cells; callback routing for
  every event kind (pad, release, button, dial delta sign, touch, select, mute); unassigned
  callbacks and unknown events are ignored; `run`, Ctrl-C, `start` (one daemon thread), `close`,
  the context manager; and two threads writing big SysEx never interleave.
- OLED: expected frames are built pixel by pixel with `protocol.plot` from the font data, for
  scales 1 to 4, scale clamping, edge clipping, bitmap placement and clipping, line stacking.
- CLI: `info`, `oled`, `oled-clear`, `pads`, `listen`, `demo`, and `photo` with a fake device:
  what each sends, exit codes, usage errors, and that `demo` blanks the device on exit, even when
  its input loop fails.

## Verified here (dev container, no Akai Fire, no /dev/snd)

- `python3 -m pytest akai-fire/tests` after the last edit: 132 passed (39 existing, 93 new).
- Mutation check on a copy: 22 mutants (write lock, brightness clamp, drain at open, grid and
  index and color bounds, `set_pads` cell shapes, double `start`, `clear_pads` size, Ctrl-C
  handling, context-manager close, glyph masking, scale floor, edge stop, line height, bit order,
  scale choices, `--interval` bound, negative `--port`, dial format, demo clean-up, button LED
  guard). All 22 fail the suite. The Ctrl-C mutant fails by aborting pytest with exit 2.

## Not checked

- No real Akai Fire. The byte layouts are checked against the module's own protocol constants and
  existing tests, not against a device.
- `rawmidi.Port` I/O (`/dev/snd` reads and writes) and `photo.keepalive` timing are not covered here.

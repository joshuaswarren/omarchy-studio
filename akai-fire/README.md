# omarchy-akai-fire

Open Linux support for the **Akai Fire** FL Studio controller — no FL Studio,
no Wine, no kernel module. Talks to the device's ALSA rawmidi port
(`/dev/snd/midiC*D*`) directly with the Python standard library only.

## Features

- **4×16 RGB pad grid** — per-pad 0–127 R/G/B via SysEx `0x65`
- **Button LEDs** — transport, mode, pattern, grid, and mute buttons
- **128×64 monochrome OLED** — full bitmap via SysEx `0x0E`; text rendering
  with a built-in public-domain 8×8 VGA font (no Pillow required)
- **All inputs** — velocity-sensitive pads, every button, the four
  touch-sensitive endless encoders (relative CC + touch note), the SELECT
  encoder (relative CC + press), and the four MUTE row buttons

## Install

```bash
pip install ./akai-fire          # from this repo
# or on Arch: pacman -U packaging-built omarchy-akai-fire pkg
```

Runtime deps: `python3` and a kernel with `snd-usb-audio` (the Fire is a
class-compliant USB-MIDI device). Nothing else.

## CLI

```bash
omarchy-akai-fire info                    # enumerate ports, find the Fire
omarchy-akai-fire pads                    # 64-pad rainbow sweep
omarchy-akai-fire oled "OMARCHY" "FIRE"   # OLED text (scale 1..4)
omarchy-akai-fire demo                    # pads + OLED + input mirror
omarchy-akai-fire listen                  # echo decoded input events
```

## Library

```python
from omarchy_akai_fire import AkaiFire

fire = AkaiFire()                       # finds the Fire's rawmidi port
fire.set_pad(0, 0, 127, 0, 0)           # top-left pad red
fire.oled_text("AKAI FIRE", "hello")

fire.on_pad = lambda r, c, v: fire.set_pad(r, c, 0, 127, 0)
fire.on_button = lambda name: print("button:", name)
fire.run()                              # blocking input loop
```

## Protocol provenance

- Pad/button/dial input map and pad-LED SysEx: measured on-device, vendored
  from [`jamisonx-dev/akai-fire-handler`](https://github.com/jamisonx-dev/akai-fire-handler)
  (MIT License, Copyright (c) 2026 Jamison).
- OLED bit remap: SEGGER's published reverse-engineering,
  ["Decoding the Akai Fire"](https://blog.segger.com/decoding-the-akai-fire-part-3/).
- Font: `font8x8` by Daniel Hepper (public domain).

## Tests

```bash
python3 -m pytest akai-fire/tests/      # or run the plain test fns directly
```

"""omarchy_akai_fire -- open Linux support for the Akai Fire FL Studio
controller: 4x16 RGB pads, button LEDs, 128x64 OLED, pads/buttons/touch-dial
input. Pure stdlib; talks to the device's ALSA rawmidi port directly.

Protocol vendored from jamisonx-dev/akai-fire-handler (MIT); the OLED bit
remap is SEGGER's published reverse-engineering. No FL Studio required.
"""

from .device import AkaiFire
from . import protocol, oled, rawmidi

__all__ = ["AkaiFire", "protocol", "oled", "rawmidi"]
__version__ = "0.1.0"

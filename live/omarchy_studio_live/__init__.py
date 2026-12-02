"""omarchy-studio-live: live low-latency audio mode for Omarchy.

Applies PipeWire ``clock.force-quantum`` and the ``performance`` CPU
governor for a session, with clean restore of the previous state.
"""

from .live import LiveMode, State, LiveError

__all__ = ["LiveMode", "State", "LiveError"]
__version__ = "0.1.0"

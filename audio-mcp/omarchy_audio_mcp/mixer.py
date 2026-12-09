from mcp.server.fastmcp import FastMCP

from .system_command import run


# /////////////////////////////////////////////////////////////////////////////
# ALSA hardware mixer
#
# Address the card by its ALSA ID and the control by its numeric ID. Using
# ALSA controls also supports hardware settings with no PipeWire equivalent.
# /////////////////////////////////////////////////////////////////////////////

def register(mcp: FastMCP) -> None:
    @mcp.tool()
    def alsa_cards() -> str:
        """List ALSA sound cards and their card IDs."""
        with open("/proc/asound/cards", encoding="utf-8") as cards:
            return cards.read()

    @mcp.tool()
    def alsa_mixer_controls(card: str) -> str:
        """List ALSA hardware controls and their current values."""
        return run("amixer", "-c", card, "contents")

    @mcp.tool()
    def alsa_mixer_set(card: str, control_id: int, value: str) -> str:
        """Set a hardware control by numid, then read back its value. Can affect live audio or phantom power."""
        if control_id <= 0 or not value or value.startswith("-"):
            raise ValueError("Use a positive numid and an ALSA control value")
        control = f"numid={control_id}"
        run("amixer", "-c", card, "cset", control, value)
        return run("amixer", "-c", card, "cget", control)

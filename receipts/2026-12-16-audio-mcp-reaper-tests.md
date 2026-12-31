# Receipt — headless tests for the omarchy-audio-mcp REAPER backend

- Date: 2026-12-16
- Scope: `tests/test_audio_mcp_reaper.py`, `STATUS.md`

## Why

`audio-mcp/omarchy_audio_mcp/reaper_backend.py` runs every project edit through one protocol:
register `reaper_edit.lua` as an action, write a hex-encoded request to ExtState, run the
action, read the result, then clean up. The only test of the REAPER half was the live mix demo,
which needs REAPER. Nothing pinned the protocol, the one-edit-at-a-time lock, the clean-up on
failure, the value bounds, or the single-owner bridge lock.

## What the tests pin

- Request format: hex fields joined by `:` as operation, label, then arguments. A Python port
  of the decoder in `reaper_edit.lua` round-trips text with `:`, a newline, unicode, and an
  empty field. Each edit gets a unique `Studio: ... [12 hex]` label.
- The exact REAPER call order: register, clear result, set request, run, read result, clear
  request, clear result, unregister. Clean-up also runs when the bridge fails mid-edit or REAPER
  returns `error:`. A failed registration (0, negative, None, non-int) sends no request.
- Four concurrent edits never have two actions registered at once.
- Refusals before REAPER is contacted: undo with a label that does not start with the `Studio:` prefix,
  and a MIDI note whose end is not after its start.
- Value bounds from the tool signatures, checked through pydantic: gain -150 to 24 dB on both
  gain tools, parameter 0 to 1, pitch 0 to 127, velocity 1 to 127, indices at least 0, times to
  86400 s.
- The tool list is exactly the reviewed set: 8 Studio tools plus 13 read and transport
  pass-throughs, nothing else.
- `main()` refuses a second server on the same bridge directory, whether the holder has an
  exclusive or a shared lock, and creates a missing directory.

## Verified here (dev container, no REAPER, no Lua interpreter)

- `python3 tests/test_audio_mcp_reaper.py`: 22 tests, OK. `server.*` (total-reaper-mcp) and
  FastMCP are fakes.
- Mutation check, run on a copy of the source: 17 mutants, all fail the suite. They remove the
  edit lock, each clean-up step, the registration check, label uniqueness, the undo label guard,
  the MIDI check, the status check, the hex encoding, and the lock mode, and move each bound.
  The first run left one survivor (the lock mode `LOCK_SH`). The shared-lock test kills it.
- Neighbors at this head: `test_audio_mcp_tools.py`, `test_audio_mcp_ear.sh`, and
  `test_b22_ear_merge.py` pass.

## Not checked

- `reaper_edit.lua` never ran: no Lua interpreter here, and no REAPER. The decoder test uses a
  Python port, so a drift between that port and the Lua file would not show.
- No call went to a real bridge, and total-reaper-mcp's own tools were not exercised.
- `server.py` (the combined stdio server) has no test in this change.

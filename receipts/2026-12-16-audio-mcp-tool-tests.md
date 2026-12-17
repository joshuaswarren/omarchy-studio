# Receipt — headless tests for the omarchy-audio-mcp PipeWire and ALSA tools

- Date: 2026-12-16
- Scope: `tests/test_audio_mcp_tools.py`, `STATUS.md`

## Why

Before this change the PipeWire and ALSA tools in `audio-mcp/omarchy_audio_mcp/` had one
test: the B2.2 ear merge. The input checks that stop a bad call from reaching `pw-metadata`,
`pw-cli`, `pw-link`, `wpctl`, or `amixer` had no test, and neither did the bus ownership check
in `pipewire_remove_bus` that keeps an agent from destroying a hardware node.

## What the tests pin

- Exact argv for `pipewire_set_clock`, `pipewire_set_profile`, `pipewire_wire_ports`,
  `pipewire_create_bus`, `pipewire_remove_bus`, `alsa_mixer_controls`, and `alsa_mixer_set`,
  including the read-back call after each write.
- Refusals happen before any command runs: clock bounds (inclusive at 16/8192 and 8000/384000),
  profile and port IDs, bus names that could inject node properties, a duplicate bus name, and
  an ALSA value that starts with `-`.
- `pipewire_remove_bus` destroys only a Node whose name starts with `omarchy_studio_bus_` and
  whose factory is `support.null-audio-sink`. A hardware sink, a wrong-factory node, a foreign
  null sink, a Port with the Studio name, and an unknown serial are all refused.
- `pipewire_xrun_counters` reads only the last `pw-top` snapshot and skips malformed rows.
- `pipewire_measure` refuses bad serials, durations, and non-audio nodes before it starts
  `pw-record`.

## Verified here (dev container, no PipeWire, no sound hardware)

- `python3 tests/test_audio_mcp_tools.py`: 17 tests, OK. The `mcp` package is stubbed and the
  command runner is a recorder, so no real command ran.
- Mutation check, run on a copy of the source: 15 mutants. 14 fail the suite (quantum bounds,
  inclusive upper bound, bus-name regex and length, each of the three `remove_bus` checks,
  the `-d` on disconnect, last-snapshot parsing, ERR column index, graph type filter, ALSA value
  check, read-back numid, profile index). One survives: dropping `target_serial <= 0` in
  `pipewire_measure` changes nothing observable, because a serial of 0 fails the lookup with the
  same `ValueError`.

## Not checked

- The `pw-top` text in the xrun test is synthetic. It follows the column order the parser
  assumes. No real `pw-top` output was parsed here, so a real-output mismatch would not show.
- No tool ran against a live PipeWire, WirePlumber, or ALSA device.
- `alsa_cards`, the REAPER backend, and `server.py` have no tests in this change.

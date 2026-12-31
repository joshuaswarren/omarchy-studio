# Receipt — per-DAW loopback RTL tool and its headless tests (no hardware run)

- Date: 2026-12-25
- Scope: `tools/pipe-audio/daw_rtl.py`, `tests/test_daw_rtl.py`, `.github/workflows/squeal-share.yml`,
  `benchmarks/README.md`, `STATUS.md`
- Host: dev container, kernel `Linux 7.0.14-36-pve x86_64`, Python 3.11.2. No PipeWire, JACK, DAW, audio
  interface or loopback cable: **no latency was measured and none is claimed here.**

## Why

Gates A2 and A5 need the round-trip latency with the DAW in the monitoring path, not only the bare engine that
`benchmarks/rtl/loopback.sh` measures, and the result has to be a file another script can read.

## What was built

`tools/pipe-audio/daw_rtl.py` patches, per pass and per DAW (REAPER, Ardour, Bitwig),
`jack_delay:out -> DAW input 1 -> DAW output 1 -> playback -> cable -> capture -> jack_delay:in`. For the pass it
removes the links that would corrupt that loop: anything feeding the DAW's input (WirePlumber's capture -> DAW
link would feed the DAW its own delayed output), anything else `jack_delay:out` feeds (WirePlumber links a new
client to the default sink, a shortcut past the DAW), and anything but the cable's capture port feeding
`jack_delay:in`. It then puts back the links it removed from the DAW's input and takes down the DAW-output
link it added, also on Ctrl-C. The `jack_delay:*` links go with the `jack_iodelay` process it starts, and the
tool refuses to run (exit 2) while a `jack_delay` client is already up, so nothing of anyone else's is left
changed. It writes `receipts/pipe-audio/YYYY-MM-DD-<daw>-rtl.json` and a `…-rtl.results.txt` in
`loopback.sh`'s row format that `benchmarks/gate.sh A2.3` scores; the verdict line goes into the JSON next to
the rows. Exit 0 only when every selected DAW reads `ok`; `no_reading`, `suspect`, `no_xruns`,
`wiring_failed`, `daw_not_running` and `daw_ports_incomplete` are written as such, never as numbers. The DAWs
must already be running with a track monitoring input 1 dry at unity gain to output 1; the tool never launches
or edits a DAW.

## Source formats the fake follows, so the parsers are pinned to something

- `jack_lsp -cptL` (jack-example-tools `tools/lsp.c`): port name at column 0, each connection as a `<port>` line indented three spaces,
  `\ttotal latency = N frames`, `\tproperties: input,output,physical,terminal,` (tab-indented, like the other
  detail lines), then `\t<type>`. `tests/test_daw_rtl.py` also parses a hand-written verbatim listing of this
  shape, so the parser is checked against the source's layout and not only against the fake's generator.
- `jack_iodelay` (jack2 `tests/iodelay.cpp`): `Signal below threshold...` with no loop, otherwise
  `%10.3lf frames %10.3lf ms total roundtrip latency`, `\textra loopback latency: %u frames`,
  `\tuse %u for the backend arguments -I and -O`, then " ??" when the fit error is above 0.2 and " Inv" on
  inverted polarity. The rows in `receipts/2026-12-02-volt276-loopback-rtl/` show the same reading line from
  the real tool on hardware.
- `jack_connect` / `jack_disconnect` (same source tree): exit 0 only once the link change was confirmed.
- `benchmarks/rtl/xrunc.c`, `benchmarks/env.sh`, `benchmarks/gate.sh`: this repo, run for real in the tests.

## Bugs found before merge

1. The restore bookkeeping ran after the wiring calls, so a Ctrl-C between a successful `jack_connect` and its
   bookkeeping left the DAW's output link behind. The interrupt test caught it; the links are now booked
   before they are changed.
2. The first cut's parser read the `properties:` line at column 0 and the fake printed it that way, but the
   real `jack_lsp -p` tab-indents it (`printf ("\tproperties: ")`). On hardware every port's direction would
   have stayed unknown and every DAW would have read `daw_not_running`, and the fake-driven suite could not
   see it. The PR review by a different model caught it; the parser now matches the source, the fake prints
   the tab, and the verbatim-listing test pins both. The same review led to the guard for a DAW with audio
   ports in one direction only, the refusal of a foreign `jack_iodelay`, and case-insensitive DAW arguments.
3. The session manager's links to a new client can land after the tool's first snapshot of the graph. A
   connect that reports "already connected" now counts as done when the graph holds the link, and a second
   sweep before the reading removes strays that arrived late; the fake models the race
   (`FAKE_LATE_AUTOLINK`), and the test fails without either half. That sweep runs once, not continuously:
   a link that lands after it is not removed. `jack_iodelay` usually marks a poorer fit with `??`, which the
   tool reports as `suspect`: that is the usual catch for such a link, not a guaranteed one, and a late link
   that leaves no flag reads `ok`. For a failed `jack_connect`, the graph check in `settled()` likewise
   passes a link the session manager added between the call and that look (a failed `jack_disconnect` whose
   link is back is recorded as a failure). Around the same change one reviewer run
   hit a `wiring_failed` in a second pass that 35 reruns of that scenario (15 of them under CPU load) did not
   reproduce. The likeliest cause is the fake's `jack_iodelay` reading its state file while a tool rewrote it
   and dying mid-wiring, so the fake now writes that file atomically; this is a diagnosis by inspection, not a
   reproduced failure.

## Verified here (dev container, no PipeWire, JACK, DAW or cable)

- `python3 -m pytest -q tests/test_daw_rtl.py` on the final file: **18 passed, 2 subtests passed** (about
  90 s unloaded).
- Mutation check on the final `daw_rtl.py`, one mutant at a time, whole file with `-x`: **43 mutants, 43 fail
  the suite**, the column-0 `properties:` parse and both halves of item 3 above among them (only comments and
  docstrings changed in `daw_rtl.py` after that run). The last round's
  three survivors were test gaps, closed in the tests: the interrupt test's Ctrl-C now always lands between a
  connect and the end of the wiring (the cable feed's connect is slow in the fake), the session-manager test
  also lands a new monitor feed that has to be put back, and a slow client registers its ports late. Earlier
  cuts' survivors were removed or covered: a noise link into `jack_delay:in` is now modelled by the fake, and a
  skip for loops that failed to wire (timing only) was deleted.
- `ruff check` on both files: clean. `pytest --collect-only tests/`: 302 tests collected, the 18 new ones
  included.
- `actionlint .github/workflows/squeal-share.yml`: only the pre-existing SC2242 on the `exit ${{ … }}` line of
  the publish job.
- CI: the pull-request job's step "per-DAW loopback RTL tool against the scripted fake JACK" (PR #77).

## Not checked

- Any real PipeWire host. The DAW client names (`reaper`, `ardour`, `bitwig` as substrings), channel 1 as the
  monitored port, `system:capture_1` / `system:playback_1` or else the first physical audio port under pw-jack,
  and the reading's settle time (passes are 5 s or more because the Dec 2 rows took about 2.5 s to settle) are
  assumptions from the tools' sources and the earlier receipts, not observations.
- Quantum forcing: the tool measures whatever `omarchy-studio quantum profile` has set and records it.
- Gate A2.3 is scored per DAW on its rows as a convenience; it does not make A2.1 to A2.3 pass.

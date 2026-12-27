# 2026-12-26 — REAPER PipeWire latency receipt template and measurement log

This is the REAPER-specific receipt format for `tools/pipe-audio/daw_rtl.py`.
The [completed receipt](2026-12-26-reaper-pipewire-latency.md) measures a virtual
return, not physical hardware. Real entries must link
to the JSON and raw results files written by the measurement run.

## Required receipt fields

Every REAPER latency entry must record:

- Measurement date and commit SHA
- Host hardware model and audio interface model
- REAPER version
- Kernel, PipeWire, and WirePlumber versions
- Loopback wiring: normally interface output 1 to input 1; label virtual returns separately
- REAPER monitoring path, normally input 1 monitored dry at unity gain to output 1
- Buffer size in samples
- Sample rate in Hz
- Measured round-trip latency in milliseconds, with frames where available
- Observed audio dropouts, including PipeWire/JACK xruns and any audible dropout not counted as an xrun
- Exact measurement command and the generated `receipts/pipe-audio/*reaper-rtl.json` / `*reaper-rtl.results.txt` files
- Pass/fail status and notes about suspect or missing readings

## Measurement procedure

Follow the [REAPER setup, feedback precautions, measurement and clock restoration steps](../docs/reaper-pipewire-latency.md). Record the **actual** rate and buffer from each pass, not just the requested settings. For a virtual control, name both ports and clearly mark the absence of a cable and converters.

For the standard 44.1 kHz / 128-sample comparison, use `clock.force-rate 44100` and `clock.force-quantum 128` instead of the guide's 48 kHz / 64-sample settings, **only on a graph that supports 128 frames**. Change the output directory too.

## Copyable entry template

```markdown
### YYYY-MM-DD — REAPER PipeWire round-trip latency

- Host: <hardware model>
- Interface: <interface model>
- REAPER: <version>
- Kernel: <kernel version>
- PipeWire / WirePlumber: <versions>
- Commit: <sha>
- Loopback: output 1 -> input 1
- Monitor path: input 1 -> dry monitor at unity gain -> output 1
- Buffer size: <samples> samples
- Sample rate: <Hz> Hz
- Measured round-trip latency: <ms> ms (<frames> frames)
- Observed audio dropouts: <count and description; include xruns>
- Command: `tools/pipe-audio/daw_rtl.py --runs 3 --secs 8 reaper`
- Evidence: `<json receipt>` / `<results.txt>`
- Status: <ok/no_reading/suspect/no_xruns/wiring_failed/daw_not_running/daw_ports_incomplete>
- Notes: <settle behavior, fit flags, audible artifacts, or configuration caveats>
```

## Measurement log

| Date | REAPER | Interface | Buffer size | Sample rate | Measured round-trip latency | Observed audio dropouts | Evidence | Status |
| :--- | :--- | :--- | ---: | ---: | ---: | :--- | :--- | :--- |
| 2026-12-26 | 7.86 | TestLoop (virtual) | 64 samples | 48,000 Hz | 2.667 ms | 0 xruns; listening not assessed | [Receipt and raw files](2026-12-26-reaper-pipewire-latency.md) | ok, software only |
| 2026-12-26 | 7.86 | TestLoop (virtual) | 128 samples | 48,000 Hz | 5.333 ms | 0 xruns; listening not assessed | [Receipt and raw files](2026-12-26-reaper-pipewire-latency.md) | ok, software only |
| 2026-12-26 | 7.86 | TestLoop (virtual) | 128 samples | 44,100 Hz | 5.805 ms | 0 xruns; listening not assessed | [Receipt and raw files](2026-12-26-reaper-pipewire-latency.md) | ok, software only |

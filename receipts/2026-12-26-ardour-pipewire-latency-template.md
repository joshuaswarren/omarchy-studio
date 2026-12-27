# 2026-12-26 — Ardour PipeWire latency receipt template and measurement log

This is the Ardour-specific receipt format for `tools/pipe-audio/daw_rtl.py`.
The [completed receipt](2026-12-27-ardour-pipewire-latency.md) measures a virtual
return, not physical hardware. Real entries must link to the JSON and raw
results files written by the measurement run.

## Required receipt fields

Every Ardour latency entry must record:

- Measurement date and commit SHA
- Host hardware model and audio interface model
- Ardour version
- Kernel, PipeWire, and WirePlumber versions
- Loopback wiring: normally interface output 1 to input 1; label virtual returns separately
- Ardour monitoring path, normally input 1 monitored dry at unity gain to output 1
- Buffer size in samples
- Sample rate in Hz
- Measured round-trip latency in milliseconds, with frames where available
- Observed audio dropouts, including PipeWire/JACK xruns and any audible dropout not counted as an xrun
- Exact measurement command and the generated `receipts/pipe-audio/*ardour-rtl.json` / `*ardour-rtl.results.txt` files
- Pass/fail status and notes about suspect or missing readings

## Measurement procedure

Follow the [Ardour setup, feedback precautions, port-order requirements, measurement and clock restoration steps](../docs/ardour-pipewire-latency.md). Record the **actual** rate and buffer from each pass, not just the requested settings. For a virtual control, name both ports and clearly mark the absence of a cable and converters.

For the standard 44.1 kHz / 128-sample comparison, use `clock.force-rate 44100` and `clock.force-quantum 128` instead of the guide's 48 kHz / 64-sample settings, **only on a graph that supports 128 frames**. Change the output directory too.

## Copyable entry template

```markdown
### YYYY-MM-DD — Ardour PipeWire round-trip latency

- Host: <hardware model>
- Interface: <interface model>
- Ardour: <version>
- Kernel: <kernel version>
- PipeWire / WirePlumber: <versions>
- Commit: <sha>
- Loopback: output 1 -> input 1
- Monitor path: input 1 -> dry monitor at unity gain -> output 1
- Buffer size: <samples> samples
- Sample rate: <Hz> Hz
- Measured round-trip latency: <ms> ms (<frames> frames)
- Observed audio dropouts: <count and description; include xruns>
- Command: `tools/pipe-audio/daw_rtl.py --runs 3 --secs 8 ardour`
- Evidence: `<json receipt>` / `<results.txt>`
- Status: <ok/no_reading/suspect/no_xruns/wiring_failed/daw_not_running/daw_ports_incomplete>
- Notes: <settle behavior, fit flags, audible artifacts, or configuration caveats>
```

## Measurement log

| Date | Ardour | Interface | Buffer size | Sample rate | Measured round-trip latency | Observed audio dropouts | Evidence | Status |
| :--- | :--- | :--- | ---: | ---: | ---: | :--- | :--- | :--- |
| 2026-12-27 | 7.3.0~ds0 | TestLoop (virtual) | 64 samples | 48,000 Hz | 3.333 ms | 0 xruns; listening not assessed | [Receipt and raw files](2026-12-27-ardour-pipewire-latency.md) | ok, software only |
| 2026-12-27 | 7.3.0~ds0 | TestLoop (virtual) | 128 samples | 48,000 Hz | 6.000 ms | 0 xruns; listening not assessed | [Receipt and raw files](2026-12-27-ardour-pipewire-latency.md) | ok, software only |
| 2026-12-27 | 7.3.0~ds0 | TestLoop (virtual) | 128 samples | 44,100 Hz | 6.531 ms | 0 xruns; listening not assessed | [Receipt and raw files](2026-12-27-ardour-pipewire-latency.md) | ok, software only |

## Completed entry — 48 kHz / 64-sample low-latency configuration

### 2026-12-27 — Ardour PipeWire round-trip latency

- Host: UM250, AMD Ryzen 5 PRO 2500U, Debian 12 container
- Interface: TestLoop virtual PipeWire null-sink return; no cable, converters or USB interface
- Ardour: 7.3.0~ds0 (`1:7.3.0+ds0-1`)
- Kernel: Linux `7.0.14-35-pve` x86_64
- PipeWire / WirePlumber: PipeWire and PipeWire-JACK `0.3.65` (`0.3.65-3+deb12u1`); WirePlumber package `0.4.13-1` installed but not run in the private daemon
- Commit: `2ae5213171d6520fe1121a8437917379cf64670d`
- Loopback: `TestLoop:playback_FL` -> `TestLoop:monitor_FL` inside the virtual sink
- Monitor path: `jack_delay:out` -> `ardour:AAAMeasure/audio_in 1` -> record-armed dry software input monitor at unity gain -> `ardour:AAAMeasure/audio_out 1` -> `TestLoop:playback_FL`; monitor return -> `jack_delay:in`
- Buffer size: 64 samples
- Sample rate: 48,000 Hz
- Measured round-trip latency: 3.333 ms (160.004 frames maximum final reading)
- Observed audio dropouts: 0 PipeWire/JACK xruns during three 8-second passes; listening not assessed
- Command: `tools/pipe-audio/daw_rtl.py --out receipts/pipe-audio/virtual-48000-64 --port-out TestLoop:playback_FL --port-in TestLoop:monitor_FL --runs 3 --secs 8 ardour`
- Evidence: [JSON receipt](pipe-audio/virtual-48000-64/2026-12-27-ardour-rtl.json) / [results.txt](pipe-audio/virtual-48000-64/2026-12-27-ardour-rtl.results.txt)
- Status: ok, software only
- Notes: at 48,000 Hz a 64-sample buffer is 1.333 ms per graph cycle before PipeWire and Ardour path latency. JACK reported 16 input plus 16 output frames, while `jack_iodelay` measured the full 160-frame software round trip. This virtual entry is not physical A2 or live A5.2 gate evidence.

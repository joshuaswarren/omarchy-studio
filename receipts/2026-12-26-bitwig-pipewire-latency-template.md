# 2026-12-26 — Bitwig Studio PipeWire latency receipt template and measurement log

This is the Bitwig-specific receipt format for `tools/pipe-audio/daw_rtl.py`.
The completed entry below is a formatting example with illustrative values, not
a hardware measurement; do not cite it as gate evidence. Real entries must link
to the JSON and raw results files written by the measurement run.

## Required receipt fields

Every Bitwig latency entry must record:

- Measurement date and commit SHA
- Host hardware model and audio interface model
- Bitwig Studio version
- Kernel, PipeWire, and WirePlumber versions
- Physical loopback wiring, normally interface output 1 to input 1
- Bitwig monitoring path, normally input 1 monitored dry at unity gain to output 1
- Buffer size in samples
- Sample rate in Hz
- Measured round-trip latency in milliseconds, with frames where available
- Observed audio dropouts, including PipeWire/JACK xruns and any audible dropout not counted as an xrun
- Exact measurement command and the generated `receipts/pipe-audio/*bitwig-rtl.json` / `*bitwig-rtl.results.txt` files
- Pass/fail status and notes about suspect or missing readings

## Measurement procedure

1. Connect the interface loopback cable from output 1 to input 1.
2. Open Bitwig Studio with a track monitoring input 1 dry at unity gain to output 1. Disable master-bus processing and plug-ins on the measured path.
3. Set the PipeWire clock for the configuration under test. For the standard 44.1 kHz / 128-sample configuration:

   ```sh
   pw-metadata -n settings 0 clock.force-rate 44100
   pw-metadata -n settings 0 clock.force-quantum 128
   ```

4. Measure three settling passes through Bitwig:

   ```sh
   tools/pipe-audio/daw_rtl.py --runs 3 --secs 8 bitwig
   ```

5. Copy `runs[].bufsize`, `runs[].rate`, the worst successful `runs[].ms` / `runs[].frames`, and the summed `xruns` from the JSON receipt. Record audible dropouts separately when they are not counted as xruns.
6. Restore the prior PipeWire clock overrides when they are not the desired session state.

## Copyable entry template

```markdown
### YYYY-MM-DD — Bitwig Studio PipeWire round-trip latency

- Host: <hardware model>
- Interface: <interface model>
- Bitwig Studio: <version>
- Kernel: <kernel version>
- PipeWire / WirePlumber: <versions>
- Commit: <sha>
- Loopback: output 1 -> input 1
- Monitor path: input 1 -> dry monitor at unity gain -> output 1
- Buffer size: <samples> samples
- Sample rate: <Hz> Hz
- Measured round-trip latency: <ms> ms (<frames> frames)
- Observed audio dropouts: <count and description; include xruns>
- Command: `tools/pipe-audio/daw_rtl.py --runs 3 --secs 8 bitwig`
- Evidence: `<json receipt>` / `<results.txt>`
- Status: <ok/no_reading/suspect/no_xruns/wiring_failed/daw_not_running/daw_ports_incomplete>
- Notes: <settle behavior, fit flags, audible artifacts, or configuration caveats>
```

## Measurement log

| Date | Bitwig Studio | Interface | Buffer size | Sample rate | Measured round-trip latency | Observed audio dropouts | Evidence | Status |
| :--- | :--- | :--- | ---: | ---: | ---: | :--- | :--- | :--- |
| 2026-12-26 | example only | example class-compliant USB interface | 128 samples | 44,100 Hz | 9.75 ms | 0 dropouts (0 xruns in the example) | formatting example; no measurement files | example, not evidence |

## Completed example entry — standard 44.1 kHz / 128-sample configuration

**Illustrative format example only; these values were not measured on hardware.**

### 2026-12-26 — Bitwig Studio PipeWire round-trip latency

- Host: example studio workstation
- Interface: example class-compliant USB interface
- Bitwig Studio: 6.x example version
- Kernel: example kernel
- PipeWire / WirePlumber: example versions
- Commit: `0000000000000000000000000000000000000000`
- Loopback: output 1 -> input 1
- Monitor path: input 1 -> dry monitor at unity gain -> output 1
- Buffer size: 128 samples
- Sample rate: 44,100 Hz
- Measured round-trip latency: 9.75 ms (430.0 frames)
- Observed audio dropouts: 0 audible dropouts; 0 PipeWire/JACK xruns during three 8-second passes
- Command: `tools/pipe-audio/daw_rtl.py --runs 3 --secs 8 bitwig`
- Evidence: no measurement files; this row demonstrates the required format only
- Status: example, not evidence
- Notes: at 44,100 Hz a 128-sample buffer is 2.90 ms per direction before interface and converter latency; real entries must report the measured loopback RTL rather than buffer math.

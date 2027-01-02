# 2027-01-01 — REAPER round-trip latency on Omarchy PipeWire Pro Audio

**REAPER 7.86 measured 1.333 ms at 64 frames and 2.667 ms at 128 frames, both at 48 kHz.** These are measured software round trips on an Omarchy laptop with the built-in audio card in PipeWire's **Pro Audio** profile. Both results matched the plain JACK control. Neither setting was xrun-free: the separate JACK counter reported **21 xruns at 64 frames** and **1 at 128 frames** during the respective 60-second REAPER passes. The test did not measure a physical cable round trip.

## Environment and signal path

| Item | Measured setup |
| :--- | :--- |
| Computer and interface | MacBook Pro (16-inch, M1 Max, 2021), built-in Apple J316 codec, no USB audio interface |
| OS and kernel | Omarchy `4.6.0.r8828.ge169d6e-1` on Arch Linux ARM, `aarch64`; running kernel `7.3.0-6-2-egpu-ARCH` |
| Audio stack | PipeWire and PipeWire-JACK `1.6.12`, WirePlumber `0.5.19`, `omarchy-studio-base 0.1.0-1` installed |
| DAW | REAPER `7.86/linux-aarch64` (portable build, headless SWELL), JACK device via `pw-jack`, no `jackd` |
| Harness | `benchmarks/rtl/reaper_rtl.sh`, base `9e9896f3ccd9877adf44430a14e4a795547941a6` plus the ARM64 setup/path changes accompanying this receipt |

On the live PipeWire graph, channel 1 went from the probe's output through a null sink and its monitor back to the probe input. REAPER's JSFX sent a 16-sample burst and measured its return on that input. The plain JACK `vloop` client used the same route and onset measurement. Channel 2 was separately wired to the Pro Audio capture port and the muted playback port so the codec was active; that pair was **not** the return path. `pw-top` shows the Pro Audio capture node driving the graph at the measured rate and quantum, with the playback node, null sink and REAPER as followers. The built-in card's profile was set manually, not by the package's USB rule.

## Results

Three 8-second passes and one 60-second pass per client and buffer. All 16 runs reported `ok` (stable probe returns and four wired ports). `ok` does not mean zero xruns. Milliseconds are the measured return in frames divided by the observed rate, not a latency estimate from the requested quantum.

| Client | Observed buffer | Short-pass return (frames) | 60 s return (frames / ms) | JACK callback xruns beside client (60 s) | `pw-top` ERR increases (60 s) |
| :--- | ---: | :--- | :--- | ---: | ---: |
| Plain JACK (`vloop`) | 64 | 64 / 64 / 64 | 64 / 1.333 | 10 | 38 |
| REAPER | 64 | 64 / 64 / 64 | 64 / 1.333 | 21 | 74 |
| Plain JACK (`vloop`) | 128 | 128 / 128 / 128 | 128 / 2.667 | 1 | 0 |
| REAPER | 128 | 128 / 128 / 128 | 128 / 2.667 | 1 | 0 |

REAPER added no detectable frames over the control **on this route**. The 64-frame REAPER run showed ERR increases on the codec playback (+24), REAPER (+22), codec capture (+21), `xrunc` (+4), and the null sink (+3). The JACK callback count and PipeWire ERR counters are different measures; the run does not isolate the source of the xruns. At 128 frames the callback still counted one despite zero sampled ERR increases. Neither this comparison nor the earlier [Ardour codec measurement](2026-12-27-ardour-pipewire-64.md) substitutes for an electrical loopback. Gates [A2.1/A2.3 and A5.2](../GATES.md) stay open.

## Reproduce

Use an idle Omarchy test session and a disposable build directory. The profile switch and forced quantum affect the live session. Disconnect monitors/headphones and stop other audio clients first. Save the profile and clock overrides before changing them. On this machine `wpctl set-profile <card-id> 2` selected `pro-audio` (check the profile index on your system with `pw-dump`). Verify the profile and both Pro Audio playback sinks, then set those sinks to zero volume and mute them with `wpctl set-volume <sink-id> 0` and `wpctl set-mute <sink-id> 1`. Do not run if the port mapping or mute state is uncertain. The capture and playback names below are specific to the tested codec; verify with `pw-link -o` and `pw-link -i`.

```sh
repo=$PWD
lab=$(mktemp -d)
"$repo/benchmarks/rtl/reaper/headless-setup.sh" "$lab/headless"
"$repo/benchmarks/rtl/reaper/graph.sh" sink omarchy_studio_bus_rtl_loop
cd "$lab"
REAPER_DIR="$lab/headless/reaper_linux_aarch64/REAPER" \
  VLOOP="$lab/headless/vloop" XRUNC="$lab/headless/xrunc" \
  PORT_IN2=alsa_input.platform-sound.pro-input-0:capture_AUX0 \
  PORT_OUT2=alsa_output.platform-sound.pro-output-0:playback_AUX0 \
  SIZES='64 128' RUNS=3 SECS=8 X60=1 X60SECS=60 \
  "$repo/benchmarks/rtl/reaper_rtl.sh" proaudio
```

The rate was already 48 kHz; only quantum was forced. After the run, restore the prior card profile and clock overrides and destroy only the test sink (`pw-cli destroy <node-id>`, resolved by its name). The harness resets `clock.force-quantum` to zero on exit, which was its previous value in this session. The [final state](2027-01-01-reaper-omarchy-proaudio-rtl/final-state.txt) confirms the card returned to `HiFi`, the test sinks were gone and both overrides were zero. For the physical test, see the [cable procedure](../docs/reaper-pipewire-latency.md).

## Evidence

- [Raw results, all 16 runs](2027-01-01-reaper-omarchy-proaudio-rtl/proaudio-results.txt) and REAPER probe logs at [64](2027-01-01-reaper-omarchy-proaudio-rtl/proaudio-reaper-64-x60.log) and [128 frames](2027-01-01-reaper-omarchy-proaudio-rtl/proaudio-reaper-128-x60.log).
- [Pro Audio profile and sink mute checks](2027-01-01-reaper-omarchy-proaudio-rtl/pro-state.txt), [profile after the run](2027-01-01-reaper-omarchy-proaudio-rtl/post-run-state.txt), and [package versions](2027-01-01-reaper-omarchy-proaudio-rtl/pre-versions.txt).
- [`pw-top` REAPER 64](2027-01-01-reaper-omarchy-proaudio-rtl/proaudio-pwtop-reaper-64-x60.txt) and [REAPER 128](2027-01-01-reaper-omarchy-proaudio-rtl/proaudio-pwtop-reaper-128-x60.txt), plus the control's `pw-top` captures and both clients' separate JACK callback logs in the same directory. Trailing padding was removed from the `pw-top` captures.
- [Evidence checksums](2027-01-01-reaper-omarchy-proaudio-rtl/SHA256SUMS).

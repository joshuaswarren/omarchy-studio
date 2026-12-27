# 2026-12-26 — REAPER PipeWire monitoring latency (virtual loopback)

**Measured software round trip: 2.667 ms at 48 kHz / 64 frames.** This is the signal through REAPER and a PipeWire sink monitor, not an estimate from buffer size. No cable, converters, USB interface or speakers were in the path. **Physical RTL and audible dropouts were not assessed.** See the [cable procedure](../docs/reaper-pipewire-latency.md) for a hardware run.

## Completed REAPER latency receipt

- Host: UM250, AMD Ryzen 5 PRO 2500U, Debian 12 container, Linux `7.0.14-35-pve` x86_64. No `/dev/snd` access. The `Generic_1` inventory entry in `env` was not used.
- REAPER: `7.86/linux-x86_64` rev `f6d046` under Xvfb, disposable configuration. PipeWire and PipeWire-JACK `0.3.65` (Debian `0.3.65-3+deb12u1`), `jack_iodelay` from `jackd2` `1.9.21~dfsg-3`. Private PipeWire daemon without WirePlumber or RTKit scheduling; no separate JACK server.
- Measurement commit: `2a50d41f958f72d57f3c78b9e1935f0ff148b2d7` ([tool](../tools/pipe-audio/daw_rtl.py), [JACK xrun counter](../benchmarks/rtl/xrunc.c)).
- Interface and loop: `TestLoop` (`support.null-audio-sink`), `jack_delay:out → REAPER:in1 → armed mono input 1, monitoring on, unity gain, dry master → REAPER:out1 → TestLoop:playback_FL → TestLoop:monitor_FL → jack_delay:in`. Stopped transport. No other links before or after the series.
- Status: **ok** for all nine 8-second passes. No final fit flags, wiring failures or restoration failures. Zero JACK callback xruns per pass; no separate PipeWire error-counter trace or listening test.

| Rate (Hz) | Buffer (frames) | One cycle (ms, calculated) | Final RTL per pass (ms, measured) | Worst RTL (frames) | Xruns | Raw evidence |
| ---: | ---: | ---: | :--- | ---: | ---: | :--- |
| 48,000 | 128 | 2.667 | 5.333 / 5.333 / 5.333 | 256.000 | 0 | [JSON](pipe-audio/virtual-48000-128/2026-12-26-reaper-rtl.json) · [results](pipe-audio/virtual-48000-128/2026-12-26-reaper-rtl.results.txt) |
| 48,000 | 64 | 1.333 | 2.667 / 2.667 / 2.667 | 128.001 | 0 | [JSON](pipe-audio/virtual-48000-64/2026-12-26-reaper-rtl.json) · [results](pipe-audio/virtual-48000-64/2026-12-26-reaper-rtl.results.txt) |
| 44,100 | 128 | 2.902 | 5.805 / 5.805 / 5.805 | 256.000 | 0 | [JSON](pipe-audio/virtual-44100-128/2026-12-26-reaper-rtl.json) · [results](pipe-audio/virtual-44100-128/2026-12-26-reaper-rtl.results.txt) |

The first two rows changed only the quantum in the same session. The last row covers the [receipt template](2026-12-26-reaper-pipewire-latency-template.md)'s 44.1 kHz configuration. Read `runs[].rate` and `runs[].bufsize` from the counter: `env.rate` and `env.quantum` reflect the unforced metadata defaults (48000/1024). JACK reported zero port latency, but `jack_iodelay` measured about two graph cycles on this route.

**Gate interpretation:** the tool's numerical A2.3 scorer prints `PASS` for the 64-frame file and `FAIL` (no 64-frame rows) for both 128-frame files. It does not validate the route. None qualifies as a [physical A2 or live A5.2 test](../GATES.md). The [Volt 276 cable measurements](2026-12-02-volt276-usb-buffer.md) did not include REAPER; do not add or compare those timings to these.

## Reproduce the software path

Use a disposable desktop session with its own `HOME`, `XDG_RUNTIME_DIR` and `PIPEWIRE_RUNTIME_DIR`, no hardware discovery and no other clients. The commands below use `lab` for the temporary directory, `REAPER` for the extracted [Linux executable](https://www.reaper.fm/files/7.x/reaper786_linux_x86_64.tar.xz) and `lib` for the unpacked Debian `usr/lib/x86_64-linux-gnu`. The package binaries were on `PATH`, with `$lib/pipewire-0.3/jack:$lib` on `LD_LIBRARY_PATH`, `$lib/pipewire-0.3` as `PIPEWIRE_MODULE_DIR` and `$lab/root/usr/share/pipewire` as `PIPEWIRE_CONFIG_DIR`.

Start `pipewire` on that private socket. From the checkout, create the sink and compile the counter:

```sh
pw-cli create-node adapter '{ factory.name=support.null-audio-sink node.name=TestLoop node.description=TestLoop media.class=Audio/Sink object.linger=true audio.position=[ FL FR ] adapter.auto-port-config={ mode=dsp monitor=true position=preserve } }'
export XRUNC=$lab/xrunc
cc -O2 -o "$XRUNC" -I$lab/root/usr/include benchmarks/rtl/xrunc.c -L$lib/pipewire-0.3/jack -ljack -lm
pw-metadata -n settings 0 clock.force-rate 48000
pw-metadata -n settings 0 clock.force-quantum 64
```

In the fresh profile, use the `reaper.ini` block from [the seeder](../packaging/omarchy-studio-base/omarchy-studio-first-run). Save this as `$lab/monitor.lua`:

```lua
reaper.InsertTrackAtIndex(0, true)
local t = reaper.GetTrack(0, 0)
reaper.SetMediaTrackInfo_Value(t, 'I_RECINPUT', 0)
reaper.SetMediaTrackInfo_Value(t, 'I_RECARM', 1)
reaper.SetMediaTrackInfo_Value(t, 'I_RECMON', 1)
reaper.SetMediaTrackInfo_Value(t, 'D_VOL', 1)
reaper.TrackList_AdjustWindows(false)
```

Launch `pw-jack "$REAPER" -newinst -nosplash "$lab/monitor.lua"`. The seeded device showed Dummy Audio, so I selected JACK manually, two channels each way, audio and MIDI auto-connect off. Confirm the four REAPER audio ports and unlinked sink with `pw-jack jack_lsp -c`. After a five-second wiring check, I ran this series from the repository root (use a fresh checkout to avoid overwriting existing receipts):

```sh
for pair in 48000:128 48000:64 44100:128; do
  rate=${pair%:*}; q=${pair#*:}
  pw-metadata -n settings 0 clock.force-rate "$rate"
  pw-metadata -n settings 0 clock.force-quantum "$q"
  tools/pipe-audio/daw_rtl.py --out "receipts/pipe-audio/virtual-$rate-$q" \
    --port-out TestLoop:playback_FL --port-in TestLoop:monitor_FL \
    --runs 3 --secs 8 reaper
done
pw-jack jack_lsp -c
pw-metadata -n settings 0 clock.force-quantum 0
pw-metadata -n settings 0 clock.force-rate 0
```

Close the disposable REAPER session and stop the private daemon to remove the lingering sink.

# 2026-12-27 — Ardour PipeWire monitoring latency (virtual loopback)

**Measured software round trip: 3.333 ms at 48 kHz / 64 frames.** This is the signal through Ardour's software input monitoring and a PipeWire sink monitor, not an estimate from buffer size. No cable, converters, USB interface or speakers were in the path. **Physical RTL and audible dropouts were not assessed.** See the [cable procedure](../docs/ardour-pipewire-latency.md) for a hardware run.

## Completed Ardour latency receipt

- Host: UM250, AMD Ryzen 5 PRO 2500U, Debian 12 container, Linux `7.0.14-35-pve` x86_64. No `/dev/snd` access. The `Generic_1` inventory entry in `env` was not used.
- Ardour: `7.3.0~ds0` (`ardour` Debian package `1:7.3.0+ds0-1`), headless through `ardour7-lua`. PipeWire and PipeWire-JACK `0.3.65` (Debian `0.3.65-3+deb12u1`), WirePlumber package `0.4.13-1` installed but not run in the private daemon, `jack_iodelay` from `jackd2` `1.9.21~dfsg-3`. No separate JACK server.
- Measurement commit: `2ae5213171d6520fe1121a8437917379cf64670d` ([tool](../tools/pipe-audio/daw_rtl.py), [JACK xrun counter](../benchmarks/rtl/xrunc.c)).
- Interface and loop: `TestLoop` (`support.null-audio-sink`), `jack_delay:out → ardour:AAAMeasure/audio_in 1 → record-armed mono input 1, software input monitoring on, unity gain, dry track → ardour:AAAMeasure/audio_out 1 → TestLoop:playback_FL → TestLoop:monitor_FL → jack_delay:in`. Stopped transport. The track's automatic outputs to the master bus were disconnected before the series, so no parallel master path was measured.
- Status: **ok** for all nine 8-second passes. No final fit flags, wiring failures or restoration failures. Zero JACK callback xruns per pass; no separate PipeWire error-counter trace or listening test.

| Rate (Hz) | Buffer (frames) | One cycle (ms, calculated) | Final RTL per pass (ms, measured) | Final frames per pass | Xruns | Raw evidence |
| ---: | ---: | ---: | :--- | :--- | ---: | :--- |
| 48,000 | 128 | 2.667 | 6.000 / 6.000 / 6.000 | 287.999 / 288.000 / 288.000 | 0 | [JSON](pipe-audio/virtual-48000-128/2026-12-27-ardour-rtl.json) · [results](pipe-audio/virtual-48000-128/2026-12-27-ardour-rtl.results.txt) |
| 48,000 | 64 | 1.333 | 3.333 / 3.333 / 3.333 | 160.001 / 160.003 / 160.004 | 0 | [JSON](pipe-audio/virtual-48000-64/2026-12-27-ardour-rtl.json) · [results](pipe-audio/virtual-48000-64/2026-12-27-ardour-rtl.results.txt) |
| 44,100 | 128 | 2.902 | 6.531 / 6.531 / 6.531 | 287.999 / 288.000 / 288.000 | 0 | [JSON](pipe-audio/virtual-44100-128/2026-12-27-ardour-rtl.json) · [results](pipe-audio/virtual-44100-128/2026-12-27-ardour-rtl.results.txt) |

The rows changed only the forced PipeWire clock settings in the same session. Read `runs[].rate` and `runs[].bufsize` from the counter: `env.rate` and `env.quantum` reflect the unforced metadata defaults (48000/1024). JACK reported 16 frames of input plus 16 frames of output port latency, but `jack_iodelay` measured 160 frames at 64/48000 and 288 frames at 128 frames in both rates.

**Gate interpretation:** the tool's numerical A2.3 scorer prints `PASS` for the 64-frame file and `FAIL` (no 64-frame rows) for both 128-frame files. It does not validate the route. None qualifies as a [physical A2 or live A5.2 test](../GATES.md). The [Volt 276 cable measurements](2026-12-02-volt276-usb-buffer.md) did not include Ardour; do not add or compare those timings to these.

**Replay the low-latency check (no audio devices required):**

```sh
python3 -m unittest tests.test_daw_rtl.ArdourLowLatencyReceipt -v
```

The test checks the effective 48 kHz / 64-frame settings, all three measured returns below 6.5 ms, and zero JACK xruns. It reruns the numeric scorer on the committed output; it does not make a new measurement.

## Reproduce the software path

Use a disposable session with its own `HOME`, `XDG_RUNTIME_DIR` and `PIPEWIRE_RUNTIME_DIR`, no hardware discovery and no other clients. The commands below use `/tmp/ardour-g20` as `lab` did in the measured run. Install the Debian packages `ardour`, `pipewire`, `pipewire-bin`, `pipewire-jack`, `jackd2`, `libjack-jackd2-dev` and their dependencies.

Start `pipewire` on that private socket:

```sh
mkdir -p /tmp/ardour-g20/home /tmp/ardour-g20/runtime /tmp/ardour-g20/session
chmod 700 /tmp/ardour-g20/runtime
env HOME=/tmp/ardour-g20/home XDG_RUNTIME_DIR=/tmp/ardour-g20/runtime \
  PIPEWIRE_RUNTIME_DIR=/tmp/ardour-g20/runtime pipewire
export HOME=/tmp/ardour-g20/home XDG_RUNTIME_DIR=/tmp/ardour-g20/runtime \
  PIPEWIRE_RUNTIME_DIR=/tmp/ardour-g20/runtime
```

From the checkout, create the sink and compile the counter:

```sh
pw-cli create-node adapter '{ factory.name=support.null-audio-sink node.name=TestLoop node.description=TestLoop media.class=Audio/Sink object.linger=true audio.position=[ FL FR ] adapter.auto-port-config={ mode=dsp monitor=true position=preserve } }'
cc -O2 -o benchmarks/rtl/xrunc benchmarks/rtl/xrunc.c -ljack -lm
```

Create a fresh 48 kHz session and this setup script:

```sh
ardour7-new_session -s 48000 /tmp/ardour-g20/session/Measure2 Measure2
```

```lua
local backend = AudioEngine:set_backend('JACK', 'ardour', '')
assert(backend, AudioEngine:get_last_backend_error())
local s = load_session('/tmp/ardour-g20/session/Measure2', 'Measure2')
assert(s, 'load_session failed')
ARDOUR.config():set_monitoring_model(ARDOUR.MonitorModel.SoftwareMonitoring)
ARDOUR.config():set_use_monitor_bus(false)
local tl = Session:new_audio_track(1, 2, nil, 1, 'AAAMeasure',
  ARDOUR.PresentationInfo.max_order, ARDOUR.TrackMode.Normal, true)
for t in tl:iter() do
  t:rec_enable_control():set_value(1, PBD.GroupControlDisposition.NoGroup)
  t:monitoring_control():set_value(ARDOUR.MonitorChoice.MonitorInput,
    PBD.GroupControlDisposition.NoGroup)
  ARDOUR.LuaAPI.usleep(500000)
  print('rec', t:rec_enable_control():get_value(),
    'monitor', t:monitoring_control():get_value(),
    'state', t:monitoring_state())
end
Session:save_state('')
print('ARDOUR_MEASURE_READY')
while true do ARDOUR.LuaAPI.usleep(1000000) end
```

Launch it with `pw-jack ardour7-lua run_measure2.lua`; the measured run printed `rec 1.0 monitor 1.0 state 2` (`MonitoringInput`). The current measurement tool selects the first Ardour audio input/output. `AAAMeasure` sorts before Ardour's `Click`, `Master`, `LTC` and auditioner ports. Disconnect the automatic track-to-master links so the tool measures one direct monitored path:

```sh
pw-jack jack_disconnect 'ardour:AAAMeasure/audio_out 1' 'ardour:Master/audio_in 1'
pw-jack jack_disconnect 'ardour:AAAMeasure/audio_out 2' 'ardour:Master/audio_in 2'
```

The three measured commands were:

```sh
pw-metadata -n settings 0 clock.force-rate 48000
pw-metadata -n settings 0 clock.force-quantum 64
tools/pipe-audio/daw_rtl.py --out receipts/pipe-audio/virtual-48000-64 \
  --port-out TestLoop:playback_FL --port-in TestLoop:monitor_FL \
  --runs 3 --secs 8 ardour

pw-metadata -n settings 0 clock.force-rate 48000
pw-metadata -n settings 0 clock.force-quantum 128
tools/pipe-audio/daw_rtl.py --out receipts/pipe-audio/virtual-48000-128 \
  --port-out TestLoop:playback_FL --port-in TestLoop:monitor_FL \
  --runs 3 --secs 8 ardour

pw-metadata -n settings 0 clock.force-rate 44100
pw-metadata -n settings 0 clock.force-quantum 128
tools/pipe-audio/daw_rtl.py --out receipts/pipe-audio/virtual-44100-128 \
  --port-out TestLoop:playback_FL --port-in TestLoop:monitor_FL \
  --runs 3 --secs 8 ardour
```

Afterwards the overrides were restored with `clock.force-quantum 0` and `clock.force-rate 0`. Close the Lua session and stop the private daemon to remove the lingering sink.

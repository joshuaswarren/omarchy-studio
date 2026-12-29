# 2026-12-29 — Bitwig Studio PipeWire monitoring latency (virtual loopback)

**Measured software round trip: 1.333 ms at 48 kHz / 64 frames, 2.667 ms at 48 kHz / 128 frames, and 2.902 ms at 44.1 kHz / 128 frames.** This is the signal through Bitwig Studio's input monitoring and a virtual PipeWire loopback, not an estimate from buffer size. No cable, converters, USB interface or speakers were in the path. **Physical RTL and audible dropouts were not assessed.**

## Completed Bitwig Studio latency receipt

- Host: UM250, AMD Ryzen 5 PRO 2500U, Debian 12 container, Linux `7.0.14-36-pve` x86_64. No `/dev/snd` access; `env.interfaces` reads `n/a`.
- Bitwig Studio: `6.0.11` (revision `160070`, build id `f2730b10e641fdf2e4ae82140089d5f6550ca3b7`) under Xvfb with a disposable configuration. The 6.1.x series needs glibc 2.38; this container has 2.36, so the measurement runs on the newest release that loads here. Demo mode was used, which does not affect monitoring.
- PipeWire and PipeWire-JACK `1.4.2-1~bpo12+1` (bookworm-backports packages unpacked into a private prefix, not installed system-wide), WirePlumber package `0.4.13-1` present but **not run** — the private daemon runs without WirePlumber or RTKit scheduling, and there is no separate JACK server. `jack_iodelay` from `jackd2` `1.9.21~dfsg-3`. The CPU governor was `performance`. `env.quantum` / `env.rate` show the unforced metadata defaults (1024 / 48000); the real per-pass values are `runs[].rate` and `runs[].bufsize`.
- Measurement commit: `12d4e67a06abaf9c3b8d810d351750252773e710` ([tool](../tools/pipe-audio/daw_rtl.py), [JACK xrun counter](../benchmarks/rtl/xrunc.c)).
- Interface and loop: virtual `TestLoop` loopback client. Bitwig's device list only shows PipeWire nodes, and on PipeWire 1.4.2 the `support.null-audio-sink` adapter does not build DSP/monitor ports without a session manager, so the loopback is a small JACK pass-through client (`playback_FL/FR` physical-flagged inputs copied to `monitor_FL/FR` outputs in the same callback) presented as an `Audio/Sink` node via `PIPEWIRE_PROPS`. Route: `jack_delay:out → Bitwig:in1 → armed Audio 2, mono input monitor_FL, monitoring on, dry master → Bitwig:out1 → TestLoop:playback_FL → TestLoop:monitor_FL → jack_delay:in`. Stopped transport. Track fader stayed at the demo project's default `-10.0 dB` (gain does not shift the latency fit).
- Status: **ok** for all nine 8-second passes (three per configuration). No final fit flags, wiring failures or restoration failures. Zero JACK callback xruns per pass; no separate PipeWire error-counter trace or listening test.

| Rate (Hz) | Buffer (frames) | One cycle (ms, calculated) | Final RTL per pass (ms, measured) | Worst RTL (frames) | Xruns | Raw evidence |
| ---: | ---: | ---: | :--- | ---: | ---: | :--- |
| 48,000 | 128 | 2.667 | 2.667 / 2.667 / 2.667 | 128.000 | 0 | [JSON](pipe-audio/virtual-48000-128/2026-12-29-bitwig-rtl.json) · [results](pipe-audio/virtual-48000-128/2026-12-29-bitwig-rtl.results.txt) |
| 48,000 | 64 | 1.333 | 1.333 / 1.333 / 1.333 | 64.002 | 0 | [JSON](pipe-audio/virtual-48000-64/2026-12-29-bitwig-rtl.json) · [results](pipe-audio/virtual-48000-64/2026-12-29-bitwig-rtl.results.txt) |
| 44,100 | 128 | 2.902 | 2.902 / 2.903 / 2.902 | 128.000 | 0 | [JSON](pipe-audio/virtual-44100-128/2026-12-29-bitwig-rtl.json) · [results](pipe-audio/virtual-44100-128/2026-12-29-bitwig-rtl.results.txt) |

Each measured value is one full graph cycle on this route — `jack_iodelay`'s `extra loopback latency` line reports the same quantum (127–128 at 128 frames, 63–64 at 64 frames) in every run, which is the cycle break of the virtual return, not Bitwig buffering. The REAPER series measured through the same class of virtual return and landed on two cycles at the same settings; do not compare the two numbers as DAW-only latencies.

**Gate interpretation:** the tool's numerical A2.3 scorer prints `PASS` for the 64-frame file (`runs=3 worst=1.333 ms < 6.5 ms, xruns=0`) and `FAIL` (no 64-frame rows) for both 128-frame files. It does not validate the route. None qualifies as a [physical A2 or live A5.2 test](../GATES.md).

## Reproduce the software path

All of this ran inside a disposable Debian 12 container; the lab prefix and `HOME` are throwaway. PipeWire 1.4.2 came from bookworm-backports debs unpacked to `lab/pw14root` (`dpkg-deb -x`), because the system 0.3.65 pipewire-jack leaves Bitwig 6.0.11 with a spinning audio engine and a silent monitor path, and the 1.4.2 backports are built for the container's glibc.

Start the private daemon with the prefix on the library path, then build the loopback and the xrun counter:

```sh
export XDG_RUNTIME_DIR=lab/xdg
export LD_LIBRARY_PATH=lab/pw14root/usr/lib/x86_64-linux-gnu/pipewire-0.3/jack:lab/pw14root/usr/lib/x86_64-linux-gnu
export PIPEWIRE_MODULE_DIR=lab/pw14root/usr/lib/x86_64-linux-gnu/pipewire-0.3
export SPA_PLUGIN_DIR=lab/pw14root/usr/lib/x86_64-linux-gnu/spa-0.2
export PIPEWIRE_CONFIG_DIR=lab/pw14root/usr/share/pipewire
pipewire &   # private daemon, no WirePlumber
cc -O2 -o lab/vcable -I/usr/include lab/vcable.c \
  lab/pw14root/usr/lib/x86_64-linux-gnu/pipewire-0.3/jack/libjack.so.0 \
  lab/pw14root/usr/lib/x86_64-linux-gnu/libpipewire-0.3.so.0 -lm
cc -O2 -o lab/xrunc -I/usr/include benchmarks/rtl/xrunc.c \
  lab/pw14root/usr/lib/x86_64-linux-gnu/pipewire-0.3/jack/libjack.so.0 \
  lab/pw14root/usr/lib/x86_64-linux-gnu/libpipewire-0.3.so.0 -lm
```

The loopback client (`lab/vcable.c`) registers `playback_FL/FR` inputs and `monitor_FL/FR` outputs — physical-flagged, so Bitwig's JACK device scan sees them — and copies each input to its output inside one process callback:

```c
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <jack/jack.h>

static jack_port_t *in_p[2], *out_p[2];

static int cb(jack_nframes_t n, void *arg) {
	(void)arg;
	for (int ch = 0; ch < 2; ch++) {
		jack_default_audio_sample_t *i = jack_port_get_buffer(in_p[ch], n);
		jack_default_audio_sample_t *o = jack_port_get_buffer(out_p[ch], n);
		memcpy(o, i, n * sizeof(jack_default_audio_sample_t));
	}
	return 0;
}

int main(void) {
	static const char *in_names[2] = {"playback_FL", "playback_FR"};
	static const char *out_names[2] = {"monitor_FL", "monitor_FR"};
	jack_client_t *c = jack_client_open("vcable", JackNullOption, NULL);
	if (!c) return 1;
	for (int ch = 0; ch < 2; ch++) {
		in_p[ch] = jack_port_register(c, in_names[ch], JACK_DEFAULT_AUDIO_TYPE,
			JackPortIsInput | JackPortIsPhysical, 0);
		out_p[ch] = jack_port_register(c, out_names[ch], JACK_DEFAULT_AUDIO_TYPE,
			JackPortIsOutput | JackPortIsPhysical, 0);
		if (!in_p[ch] || !out_p[ch]) return 2;
	}
	if (jack_set_process_callback(c, cb, NULL)) return 3;
	if (jack_activate(c)) return 4;
	for (;;) pause();
}
```

Present it to Bitwig as a sink node, and launch Bitwig through the same prefix so it links the 1.4.2 pipewire-jack:

```sh
PIPEWIRE_PROPS='{ node.name="TestLoop" node.description="TestLoop" media.class="Audio/Sink" }' \
  LD_LIBRARY_PATH="$LD_LIBRARY_PATH" lab/vcable &
HOME=lab/home DISPLAY=:99 LD_LIBRARY_PATH="$LD_LIBRARY_PATH" /usr/bin/bitwig-studio
```

In the Bitwig GUI: accept EULA, run in demo mode; Settings → Audio → driver **JACK**, device **TestLoop**; select the Audio 2 track, set its input to `TestLoop` → `MONO monitor_FL`, and arm it. Block size stays `auto`. Then force the clock **before each series** — Bitwig's engine resolves `auto` once at startup and a mid-session quantum change leaves it on the old size with a silent loop; relaunch Bitwig for every pair:

```sh
for pair in 48000:128 48000:64 44100:128; do
  rate=${pair%:*}; q=${pair#*:}
  pw-metadata -n settings 0 clock.force-rate "$rate"
  pw-metadata -n settings 0 clock.force-quantum "$q"
  # relaunch Bitwig here, then from the repository root:
  XRUNC=lab/xrunc PATH="lab:$PATH" \
    tools/pipe-audio/daw_rtl.py --out "receipts/pipe-audio/virtual-$rate-$q" \
    --port-out TestLoop:playback_FL --port-in TestLoop:monitor_FL \
    --runs 3 --secs 8 bitwig
done
pw-jack jack_lsp -c
pw-metadata -n settings 0 clock.force-quantum 0
pw-metadata -n settings 0 clock.force-rate 0
```

`PATH` needs a `pw-jack` that points at the prefix (the Debian `pw-jack` hardcodes the system lib path); the system `jack_lsp`/`jack_connect`/`jack_iodelay` binaries resolve through it. Close the disposable session and stop the private daemon afterwards.

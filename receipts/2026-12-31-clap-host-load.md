# 2026-12-31 — CLAP host load and PipeWire latency in Bitwig, REAPER and Ardour

One prompt-generated CLAP, one machine, one PipeWire build, one script, three DAWs. Every DAW
loaded the same gated binary in a live session and changed a 997 Hz tone by what the plugin does on
its own (−27.94 dB).

| DAW | How the `.clap` got in | Load + processing | Round trip at 64 / 128 / 1024 frames, 48 kHz |
| :--- | :--- | :--- | :--- |
| **Bitwig Studio 6.0.11** (demo) | native CLAP, `insertCLAPDevice("org.faust.g20host")` | **PASS** at 1024 (−27.94 dB); 64 and 128 FAIL on dropouts | 2.667 ms (*suspect*) / 5.333 ms / 42.667 ms |
| **REAPER 7.86** | native CLAP, `TrackFX_AddByName("CLAP: g20host")` | **PASS** at 128 (−27.95 dB) and 1024 (−27.94 dB); 64 FAILs on dropouts | 2.667 ms / 5.333 ms / 42.667 ms |
| **Ardour 9.11.0** | **not native**: the same `.clap` behind a patched `clap-wrapper` VST3 | **PASS through the shim** at 128 (−27.94 dB) and 1024 (−27.95 dB); 64 FAILs on dropouts | 3.333 ms / 6.000 ms / 43.333 ms |

What this does **not** show: anything physical. There is no audio interface, cable or speaker in the
path, so it does not close [A2.1, A2.3 or A5.2](../GATES.md), nobody listened to it, and no DAW was
dropout-free at 64 or 128 frames on this machine.

## All nine runs

Times are UTC. *Wet − dry* is the median 100 ms window with the plugin minus the one without.
*Dirty* counts windows more than 0.5 dB off, that is, with an audible gap or click in them.

| DAW / frames | Run started | Plugin measured from | Dry dB | Wet dB | Wet − dry dB | Dirty dry | Dirty wet (60 s) | Dropout-free | RTL per pass (ms) | RTL frames | Load verdict |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | :---: | :--- | ---: | :--- |
| [Bitwig / 1024](2026-12-31-clap-host-load/bitwig-48000-1024.json) | 2026-12-31T08:36:55Z | 2026-12-31T08:40:06Z | −25.05 | −52.99 | -27.94 | 0/50 | 2/600 | no | 42.667 ×3 | 2048.0 | **PASS** |
| [Bitwig / 128](2026-12-31-clap-host-load/bitwig-48000-128.json) | 2026-12-31T08:32:35Z | 2026-12-31T08:35:48Z | −26.71 | −53.46 | -26.75 | 50/50 | 290/600 | no | 5.333 ×3 | 256.0 | FAIL, dropouts |
| [Bitwig / 64](2026-12-31-clap-host-load/bitwig-48000-64.json) | 2026-12-31T08:28:17Z | 2026-12-31T08:31:28Z | −25.67 | −54.64 | -28.97 | 27/50 | 600/600 | no | 2.667 ×3 | one pass *suspect* | FAIL, dropouts |
| [REAPER / 1024](2026-12-31-clap-host-load/reaper-48000-1024.json) | 2026-12-31T08:21:48Z | 2026-12-31T08:22:23Z | −15.05 | −42.99 | -27.94 | 0/50 | 1/600 | no | 42.667 ×3 | 2048.0 | **PASS** |
| [REAPER / 128](2026-12-31-clap-host-load/reaper-48000-128.json) | 2026-12-31T08:20:06Z | 2026-12-31T08:20:42Z | −15.05 | −43.00 | -27.95 | 2/50 | 136/600 | no | 5.333 ×3 | 256.0 | **PASS** |
| [REAPER / 64](2026-12-31-clap-host-load/reaper-48000-64.json) | 2026-12-31T08:18:23Z | 2026-12-31T08:18:59Z | −15.43 | −43.28 | -27.85 | 9/50 | 380/600 | no | 2.667 ×3 | 128.0 | FAIL, dropouts |
| [Ardour / 1024](2026-12-31-clap-host-load/ardour-48000-1024.json) | 2026-12-31T08:43:11Z | 2026-12-31T08:43:48Z | −15.05 | −43.00 | -27.95 | 0/50 | 0/600 | **yes** | 43.333 ×3 | 2080.0 | **PASS** (shim) |
| [Ardour / 128](2026-12-31-clap-host-load/ardour-48000-128.json) | 2026-12-31T08:41:31Z | 2026-12-31T08:42:08Z | −15.06 | −43.00 | -27.94 | 10/50 | 97/600 | no | 6.000 ×3 | 288.0 | **PASS** (shim) |
| [Ardour / 64](2026-12-31-clap-host-load/ardour-48000-64.json) | 2026-12-31T08:23:30Z | 2026-12-31T08:24:08Z | −16.11 | −43.38 | -27.27 | 50/50 | 369/600 | no | 3.333 ×3 | 160.0 | FAIL, dropouts |
| [no DAW / 1024](2026-12-31-clap-host-load/control/48000-1024.json) | 2026-12-31T08:46:57Z | – | −15.05 | – | – | 0/600 | – | – | – | – | control |
| [no DAW / 128](2026-12-31-clap-host-load/control/48000-128.json) | 2026-12-31T08:45:54Z | – | −15.05 | – | – | 3/600 | – | – | – | – | control |
| [no DAW / 64](2026-12-31-clap-host-load/control/48000-64.json) | 2026-12-31T08:44:52Z | – | −15.06 | – | – | 4/600 | – | – | – | – | control |

- **Load verdict** (**PASS**) needs four things: the running DAW (or its plugin host) has
  `~/.clap/g20host.clap` mapped by a process inside the DAW's own process tree (`/proc/PID/maps`;
  `run.sh` writes the tree it started into `maps.txt`, and the scorer refuses a mapping from outside
  it), both passes ran at the requested clock, at most half the windows of each pass are dirty, and
  wet − dry is within 1 dB of the plugin alone. This is the JSON's `clap_load`, and dirty windows
  never disappear into it: the **Dropout-free** column is the separate `dropout_free` field, and only
  Ardour at 1024 frames was clean end to end.
- **Latency.** On this matched route Bitwig and REAPER both return in exactly two quanta and Ardour
  in two quanta plus 32 samples, the same constant as in the
  [earlier series](2026-12-30-pipewire-daw-latency.md). It was measured on the same track just before
  the plugin went in. REAPER and Ardour report 0 samples of plugin latency.
- **Dropouts.** The bare loop is nearly clean at 64 and 128 frames, so most gaps appear only once a
  DAW is in the graph. The machine had 2 vCPUs, no real-time scheduling (`ulimit -r` 0) and a load
  average of 107–140. Treat the small-buffer rows as "this container cannot do it", not as a DAW ranking.
- **`xruns=0` missed them.** `xrunc` reported 0 for every REAPER round trip while the tone had gaps:
  a JACK client's xrun callback does not see another client miss its cycle. The older receipts' zero-xrun
  counts have the same blind spot.
- Bitwig's dry level is 10 dB lower because its default track fader sits at −10 dB.

## Findings that change what a user should do

1. **Bitwig works; only its command line is broken.** The [2026-12-30 matrix](2026-12-30-clap-host-matrix.md)
   had Bitwig as BLOCKED because `BitwigPluginHost test-local` crashes. In the application, the same
   kind of plugin loads by id and processes audio (`comm=BitwigPluginHos` in `maps.txt`).
2. **Bitwig's PipeWire driver takes over the global clock.** It rewrites `clock.force-quantum` with its
   own block size, and "auto" is the default quantum (1024), so a forced 64 or 128 is silently undone.
   Setting `clock.quantum` before launch is what works. Bitwig's JACK driver never completed a cycle
   on PipeWire 1.6.12 here, so all Bitwig rows use the PipeWire driver.
3. **Ardour still has no CLAP support.** `ardour9-lua` has no `PluginType.CLAP` and refused the plugin id
   and the `.clap` path under all eight types it does have (`native_attempt` lines in each Ardour `host.log`).
4. **The stock shim crashes Ardour's scanner.** `ardour-vst3-scanner` activates a VST3 before
   `setupProcessing`; clap-wrapper v0.18.0 then calls `activate()` with a 0-frame minimum, which the Faust
   plugin answers with `std::terminate` ([log](2026-12-31-clap-host-load/ardour-scan-crash-unpatched.log)).
   A [two-line patch](../tools/clap-host-load/clap-wrapper-ardour-scan.patch) fixes it.
5. **Bypassing the plugin in Ardour aborts Ardour, even with the patch.** Ardour deactivates a VST3 from its
   real-time thread and the plugin terminates the process for that
   ([backtrace](2026-12-31-clap-host-load/ardour-bypass-crash.log), captured from 2026-12-31T07:53:09Z).
   Not fixed here. Set `mix` to 0 instead of bypassing.

## Reproduce

On Arch/Omarchy, inside a throwaway `HOME`, with nothing else using audio:

```sh
sudo pacman -S --needed pipewire pipewire-jack wireplumber jack-example-tools reaper ardour \
  faust clap gcc cmake git python rust xorg-server-xvfb xdotool openbox
cargo build --release --manifest-path ear/Cargo.toml
export HOME=$PWD/build/hl/home LAB=$PWD/build/hl XDG_RUNTIME_DIR=$PWD/build/hl/run DISPLAY=:99
mkdir -p "$HOME" "$XDG_RUNTIME_DIR" && chmod 700 "$XDG_RUNTIME_DIR"
Xvfb :99 -screen 0 1600x1000x24 & sleep 1; openbox &
bash benchmarks/rtl/reaper/graph.sh up "$XDG_RUNTIME_DIR"        # private PipeWire + loop sink
export PIPEWIRE_RUNTIME_DIR=$XDG_RUNTIME_DIR

DSPGATE=$PWD/ear/target/release/omarchy-studio-ear bash tools/clap-host-load/build.sh "$LAB"
export HL_CONFIGS="48000:64 48000:128 48000:1024"
bash tools/clap-host-load/run.sh reaper "$LAB" "$LAB/evidence"
bash tools/clap-host-load/run.sh ardour "$LAB" "$LAB/evidence"
bash tools/clap-host-load/run.sh bitwig "$LAB" "$LAB/evidence"   # one-time GUI setup: see bitwig.sh
bash tools/clap-host-load/control.sh    "$LAB" "$LAB/evidence"
```

Bitwig is not in the Arch repositories. Its `.deb` (`ae7aff67…3c4c`) was unpacked to `/opt/bitwig-studio`,
run in demo mode, and needs `xcb-util-wm` and a Vulkan driver (`vulkan-swrast` under Xvfb).

## Environment

| | |
| :--- | :--- |
| Machine | x86_64 LXC container, 2 vCPUs of an AMD EPYC 7443P, kernel `7.0.14-37-pve`, no sound card, no RT priority |
| Userland | unprivileged Arch root (bubblewrap), private PipeWire session, Xvfb |
| PipeWire / WirePlumber | `1.6.12` / `0.5.21` |
| DAWs | Bitwig Studio `6.0.11`, REAPER `7.86-1`, Ardour `9.11-1` (`ardour9-lua`, the same engine without the GUI) |
| Plugin | `synth prompt 'lowpass at 200 hz'` → Faust `2.95.5` → `faust2clap`, B3.2 gate passed ([gate.ok](2026-12-31-clap-host-load/gate.ok)), sha256 `11492a2152b5a05a8ede3ca2bb2f03d190fde326dc38f7709552ba40c5e174c0`; identical when rebuilt in the same directory, different when built in another one, so expect your own hash |
| Shim | `clap-wrapper` v0.18.0 `c3a2531a` plus the patch, sha256 `cc41a938c3b3ac13c1f288413096a6238900ecf7ec1f1fc8447720ee389ab9d4` — reproduced from this exact recipe |
| Repository | `cd89252` plus the scripts added with this receipt; `daw_rtl.py` says `unknown` because the lab had no git metadata |

## How the runs were chosen

- These are the only complete series; no row was re-run for a better number. The first Ardour attempt
  stopped after 64 frames because `run.sh` reused a session directory. That was fixed and only the two
  missing sizes were run, which is why Ardour's rows are 17 minutes apart.
- Short trial runs came first. One of them, Bitwig at 128, failed an earlier all-or-nothing "clean tone"
  rule because of dropouts. The rule was then split into load (median window) and dropouts (dirty
  windows) before this series. The 1024-frame size was added at the same time.
- The changes to `run.sh` after the first runs were the session directory, stopping leftover child
  processes, failing early when a DAW exits, and pinning the `maps.txt` evidence to the DAW: it now
  writes the process tree it started and scores the mapping against that tree. The committed runs
  predate that, so their `maps.txt` has no tree line and the scorer reads them in the older
  whole-`/proc` format. What shows no leftover engine stood in for a DAW in them is that every run
  mapped the plugin in exactly the process that DAW loads plugins in (`reaper`, `luasession`,
  `BitwigPluginHos`) and no pid did so for two runs; the test suite checks both. The re-check below
  is the final script on each DAW. None touches a measurement.

Raw files per run: `dry.json`, `wet.json`, `maps.txt`, `host.log`, `ports.txt` and `rtl/` in
[2026-12-31-clap-host-load/](2026-12-31-clap-host-load/), the re-check's under its `tree-check/`.
`python3 tests/test_clap_host_load.py` re-derives every verdict above from them.

## Re-check with the final `run.sh`

The nine runs above were made before `run.sh` tied `maps.txt` to the DAW it started, so the final
script was run once more per DAW at 1024 frames, the one size all three passed at
(`HL_CONFIGS=48000:1024 bash tools/clap-host-load/run.sh HOST LAB OUT`, same lab, same binary,
load average 106–133). These rows are not part of the series and replace none of its numbers. They
exist to show the fix holds on a live host: every `maps.txt` opens with the tree `run.sh` started,
and the `.clap` is mapped only inside it.

| DAW / frames | Run started | Plugin measured from | Wet − dry dB | Dirty wet (60 s) | Dropout-free | Mapped in | Load verdict |
| :--- | :--- | :--- | ---: | ---: | :---: | :--- | :--- |
| [REAPER / 1024](2026-12-31-clap-host-load/tree-check/reaper-48000-1024.json) | 2026-12-31T10:39:05Z | 2026-12-31T10:39:44Z | -27.94 | 0/600 | **yes** | `reaper`, pid 768350: the whole 1-process tree | **PASS** |
| [Ardour / 1024](2026-12-31-clap-host-load/tree-check/ardour-48000-1024.json) | 2026-12-31T10:40:51Z | 2026-12-31T10:41:28Z | -27.95 | 0/600 | **yes** | `luasession`, pid 769116: the whole 1-process tree | **PASS** (shim) |
| [Bitwig / 1024](2026-12-31-clap-host-load/tree-check/bitwig-48000-1024.json) | 2026-12-31T10:42:31Z | 2026-12-31T10:45:47Z | -27.94 | 3/600 | no | `BitwigPluginHos`, pid 775208: one of 5 processes in the tree | **PASS** |

Bitwig is the case the tree rule exists for: its launcher (`daw_pid`) never maps the plugin, the
plugin host it spawns does, and that host is inside the declared tree.

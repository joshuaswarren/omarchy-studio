# 2026-12-30: REAPER on PipeWire-JACK setup checks: drop-in location, device mode, overdub placement

Three questions the [REAPER workflow guide](../docs/reaper-pro-audio-workflow.md) needed answered
before it could give setup steps. All three were run on a **virtual loop with no audio hardware**.
Nothing here is a physical RTL or closes a gate in [`GATES.md`](../GATES.md).

| Question | Answer |
| :--- | :--- |
| Does the 64-sample drop-in work with REAPER on PipeWire 1.4.2? | **Yes, from `jack.conf.d`**: 64-sample buffer, 64-sample round trip, nothing forced. From `pipewire.conf.d` the same file does nothing (1024). |
| Which `linux_audio_mode` opens JACK in REAPER 7.86? | **`0`**. `2`, which our first-run seeder writes, opens **Dummy Audio**. |
| Where does REAPER put an overdub? | **Late by the loop latency** by default. With the input manual offset set to the loop latency, 6 of 6 takes landed sample-exact. |

## Setup

- Host: x86_64 container, AMD EPYC 7443P, 2 CPUs visible, Debian 12, kernel `7.0.14-37-pve`. No
  `/dev/snd`, real-time priority limit 0. Load average was 122.52 at 22:20 and 170.53 at 22:32 local
  time, either side of the drop-in runs.
- PipeWire and PipeWire-JACK `1.4.2-1~bpo12+1`, WirePlumber `0.5.8-1~bpo12+1`: the versions in the
  [2026-12-27 receipt](2026-12-27-reaper-pipewire-virtual-loopback-rtl.md). They were unpacked and
  overlaid on `/usr` in a private mount namespace (`ns.sh`), so the normal config search paths apply.
- REAPER `7.86/linux-x86_64`, headless, built by `benchmarks/rtl/reaper/headless-setup.sh`. The
  `reaper` binary (sha256 `5a3e7719…0d44482`) and `benchmarks/rtl/reaper_rtl.sh`
  (`8b7689e2…4297e`) match the hashes in that receipt.
- Repository commit `5c72b03370c623fa7172dd22c5e9a848a975b9c8`.
- Loop: `REAPER:out → null sink → sink monitor → REAPER:in`, from `benchmarks/rtl/reaper/graph.sh`.

## 1. Drop-in location

Same file (`51-omarchy-studio-jack-latency.conf`, sha256 `68d6ccea…4261c1`), same harness, a fresh
graph per leg, `PW_FORCE=0` so no quantum was forced. Each leg is three 8 s runs and one 60 s run
per client.

| Drop-in location | Buffer seen by REAPER | REAPER round trip, all 4 runs | `vloop` control | Xruns beside REAPER, 60 s |
| :--- | ---: | :--- | :--- | ---: |
| not installed | 1024 | 1024 samples (21.33 ms) | 1024 | 0 |
| `pipewire/pipewire.conf.d/` | 1024 | 1024 samples (21.33 ms) | 1024 | 0 |
| `pipewire/jack.conf.d/` (where the package installs it) | **64** | **64 samples (1.333 ms)** | 64 | 56 |

`jack.properties` is read by the JACK client library, which loads `jack.conf` and `jack.conf.d`. The
daemon reads `pipewire.conf.d` and ignores that section. The 2026-12-27 receipt tested the drop-in
under `pipewire.conf.d`, so its conclusion that the drop-in "did not move this graph" on PipeWire
1.4.2 came from the location, not from the version.

**The 64-sample leg was not clean.** In the 60 s run REAPER had 56 xruns and 4 bursts that never came
back (status `MISSES`); the plain `vloop` client had 120 xruns and 3 lost bursts. Every burst that
returned read 64 samples. This leg shows which buffer size was negotiated. It is not evidence of
dropout-free operation.

Raw: `dropin-*-results.txt`, `dropin-*-settings.txt`, `dropin-*-xrunc-*.txt`.

## 2. Device mode

The seeder's `reaper.ini` block with only `linux_audio_mode` changed, a fresh REAPER directory each
time, and `GetAudioDeviceInfo()` read after 3 s:

| `linux_audio_mode` | Device REAPER opened | JACK ports |
| ---: | :--- | :--- |
| **0** | **JACK**, 48000 Hz, 64 samples | `REAPER:in1/in2/out1/out2` |
| 1 | none opened | none |
| 2 (seeded by `omarchy-studio-first-run`) | **Dummy Audio** | none |
| 3 | none opened | none |

Modes 1 and 3 had no hardware or PulseAudio server to open here, so this does not identify them.

Raw: `mode-console.txt`.

## 3. Overdub placement

A click at exactly 1.000 s (sample 48000) on track 1 played out through the loop and was recorded on
track 2. Placement is the first sample above 0.1 on each item, read with REAPER's audio accessor.
Quantum forced, three takes per setting, interleaved:

| Quantum | `adjrecmanlatin` | Recorded click late by, takes 1 / 2 / 3 |
| ---: | ---: | :--- |
| 64 | unset | 64 / 64 / 64 samples |
| 128 | unset | 128 / 128 / **256** samples |
| 64 | 64 | **0 / 0 / 0** |
| 128 | 128 | **0 / 0 / 0** |

- REAPER reported 0 samples of input and output latency with the offset unset, so it had nothing to
  compensate with. This confirms by measurement what the 2026-12-27 receipt inferred.
- One uncorrected take at 128 landed two quanta late. The cause was not isolated and xruns were not
  counted during these takes, so check a real take instead of assuming the offset always holds.
- The setting was written to `reaper.ini`, not entered in the preferences window.

Raw: `overdub-console.txt`.

## Reproduce

The scripts expect a lab directory at `/tmp/reaper-guide-lab` with the Debian packages above (plus
`liblua5.4-0`) unpacked in `pw/`, `headless-setup.sh` output in `hl/`, and the scripts from this
directory. From there, with `$REPO` as the checkout:

```sh
unshare --map-root-user --mount --pid --fork --kill-child --mount-proc ./ns.sh bash dropin.sh "$REPO"
unshare --map-root-user --mount --pid --fork --kill-child --mount-proc ./ns.sh bash mode.sh "$REPO"
unshare --map-root-user --mount --pid --fork --kill-child --mount-proc ./ns.sh bash overdub.sh "$REPO"
```

Run `dropin.sh` first: it creates the config directories the other two use. In the committed copy the
checkout path is an argument; in the run it was written into the script. The xrun logs were renamed
from `.log` to `.txt` because the repository ignores `*.log`.

Raw output and scripts: [`2026-12-30-reaper-setup-verification/`](2026-12-30-reaper-setup-verification/).

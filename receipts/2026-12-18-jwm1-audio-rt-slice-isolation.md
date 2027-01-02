# 2026-12-18: jwm1 audio-rt.slice live isolation — measured neutral at 128, two CLI bugs fixed

## Request

Main #14141: implement and verify systemd `audio-rt.slice` CPU-core isolation
for the 128-frame (2.67 ms) Live PipeWire profile on jwm1 (13-inch M1
MacBook Pro), re-run the matched 60 s xrun sweep (morning baseline 141
xruns/60 s without isolation), open a tested PR, report before/after.

## What shipped (PR to `joshuaswarren/omarchy-studio`)

The CLI staged `audio-rt.slice` and cpuset drop-ins but nothing ever moved
the live PipeWire processes into the slice — "core isolation" existed only
on disk. Three bugs found and fixed in `packaging/omarchy-studio-base/omarchy-studio`:

1. **`on` never applied the slice.** User units now also stage into
   `/etc/systemd/user/` (the user manager cannot see
   `/etc/systemd/system` units) plus persistent `pipewire`/`pipewire-pulse`/
   `wireplumber` `Slice=`+`CPUAffinity=` service drop-ins.
2. **`Slice=` cannot change on a running unit** (`systemctl set-property`
   refuses it: "Cannot set property Slice"), and `show -p Slice` reports the
   *definition* after daemon-reload, not the running cgroup — an earlier
   attempt therefore believed it had moved pipewire while
   `/proc/<pid>/cgroup` still read `session.slice`. The apply/restart
   decision now reads `/proc/<pid>/cgroup`.
3. **`off` left the running state pinned** — the drop-in file's removal does
   not touch a running unit, so pipewire kept affinity 4-7 and the slice
   until its next start. `off` now restarts services still inside
   `audio-rt.slice`, symmetric with `on`.

`CPUAffinity=` rides in the service drop-in beside the slice because
`AllowedCPUs` on a user slice only works where the cpuset controller is
delegated to the user manager (on jwm1 the realized slice's
`cpuset.cpus.effective` stays empty — the affinity path is what actually
bites). Local suites: 192/192 CLI (9 new assertions), 23/23 PKGBUILD
contract, 22/22 status.

## Measured result: isolation is NEUTRAL on this workload

All legs: 60 s `xrunc` (JACK client) at `clock.force-quantum=128`, same
graph state (StarTech card in the package's pro-audio profile, webcam-mic
air loop for signal), same desktop load (loadavg ~2.8-3.2). Affinity and
cgroup verified per state (control `0-7`/`session.slice`; iso
`4-7`/`audio.slice/audio-rt.slice`).

| legs | xruns/60 s | mean |
| --- | --- | --- |
| control, no isolation (2 legs) | 1167, 1169 | 1168 |
| isolated: slice + CPUAffinity 4-7 (2 legs) | 1150, 1181 | 1166 |

Delta -0.2%: noise. **Isolation does not fix the live-128 xrun storm on
this host, and does not hurt it.** The morning's 141 xruns/60 s baseline
(the number Main cited) was measured on the *stereo* card profile; the
package's own pro-audio default changes the graph, and under it the same
60 s run produces ~1170 xruns regardless of placement. So the honest
before/after pair for Main's question is 1168 -> 1166: no improvement.

Two secondary observations recorded as evidence, not conclusions:

- ALSA nodes report ERR=0 in `pw-top` through every leg while the client
  counts ~1170 xruns — the deadline misses are client/graph-side, not at
  the ALSA boundary. The pro-audio profile config (4x32 frames,
  disable-batch, per the package's `51-omarchy-studio-proaudio.conf`) on
  the StarTech + 32 kHz webcam-mic resample path is the suspect, and is
  the next thing to tune — gate A3's bar (0 xruns at 64) remains open on
  the same pro-audio graph.
- The air-coupled webcam loop still yields no trustworthy RTL (same
  reflection-latching caveat as the morning receipt). Xrun counts do not
  depend on that.

## Device protocol notes

- `makepkg` on jwm1 needed the `clap` headers package (installed from the
  repos); built and installed with dependency checks skipped
  (`pacman -Udd`) since the full DAW bundle deps are not resolvable there.
- Card profile: after service restarts WirePlumber brought the StarTech up
  as `off`/pro-audio rather than the morning's stereo profile; both A/B
  arms ran on the identical restored pro-audio graph.
- jwm1 restored to its pre-test state: `omarchy-studio off` (affinity
  `0-7`, cgroup `session.slice` verified) and `pacman -Rdd omarchy-studio-base`.
  The clone `~/omarchy-studio` and `benchmarks/rtl/xrunc` remain, as in the
  morning receipt.

## Commands

```sh
# jwm1: matched A/B (identical legs, only isolation differs)
sudo -n env STUDIO_USER=joshuawarren omarchy-studio on   # or off
SIZES=128 PORT_IN="HD Pro Webcam C920:capture_FL" \
PORT_OUT="USB Advanced Audio Device:playback_FL" PW_FORCE=1 \
  bash benchmarks/rtl/loopback.sh pw <tag>
# state readback
taskset -pc $(systemctl --user show pipewire.service -p MainPID --value)
tail -1 /proc/$(systemctl --user show pipewire.service -p MainPID --value)/cgroup
```

Raw logs: `/tmp/wG7-{base1,base2,iso1,iso2,stillIso,ctl1,ctl2,isoA,isoB,afterOff}.log`
on jwm1 (60 s legs) — copied to `benchmarks/rtl/receipts-2026-12-18-jwm1-audio-rt-slice/`
in the PR branch.

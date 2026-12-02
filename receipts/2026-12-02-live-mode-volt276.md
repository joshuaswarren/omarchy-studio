# Receipt — `omarchy-studio-live` live verification, Volt 276

- **Date**: 2026-12-02
- **Host**: Apple Silicon studio box, kernel `7.1.12-aurora-m6usb-ARCH`, PipeWire 1.6.12
- **Interface**: Universal Audio Volt 276, USB class-compliant, 48000 Hz
- **Branch**: `studio-live-mode` (PR #18)

## What was verified

1. `omarchy-studio-live on` — all 12 cpufreq policies `schedutil` →
   `performance`; `pw-metadata -n settings 0 clock.force-quantum` reads `64`.
2. Loopback RTL with live mode active (physical loopback cable, `loopback.sh`
   pw client requesting bufsize=32 — the forced quantum governs the graph):

   ```
   run 1 (8s):  344.841 frames   7.184 ms total roundtrip | xruns=0
   run 2 (8s):  389.383 frames   8.112 ms total roundtrip | xruns=0
   run 3 (8s):  382.064 frames   7.960 ms total roundtrip | xruns=0
   x60 (60s):   407.795 frames   8.496 ms total roundtrip | xruns=0 n=240
   ```

   Consistent with the q64 regime measured in the prior audit (7.9–8.9 ms);
   a real q32 graph would land near 4.7 ms, so the forced 64 governed.
3. `omarchy-studio-live off` — `clock.force-quantum` back to `0`,
   all governors back to `schedutil`, state file removed.
4. Second cycle (baseline `performance`): `on` → `off` round-trips cleanly.

## Interference note

`loopback.sh` sets `clock.force-quantum` itself when `PW_FORCE=1` (default)
and clears it on exit. A detached 60s harness run re-applied `64` between
`off` and a later `status` read — killed it, manual `pw-metadata ... 0`
stuck. Not a defect in the tool; just don't run the harness and the mode
toggle concurrently.

## Commands

```bash
python3 -m omarchy_studio_live.cli on        # quantum 64 + performance
bash loopback.sh pw <slug> 64 <run>          # pw client, bufsize 32 request
python3 -m omarchy_studio_live.cli off       # restores saved values
python3 -m omarchy_studio_live.cli status
```

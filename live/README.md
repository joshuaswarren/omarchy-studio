# omarchy-studio-live

Live low-latency audio mode for Omarchy — the last few milliseconds on a
class-compliant USB interface, per community measurement:

- `pw-metadata -n settings 0 clock.force-quantum 64` — pins the PipeWire
  graph quantum so every node runs 64 frames regardless of what clients
  negotiate
- `scaling_governor = performance` on every cpufreq policy — removes
  frequency-ramp latency from the driver's wakeup path

`on` snapshots the previous values first; `off` writes them back. The
snapshot lives in `$XDG_RUNTIME_DIR` (tmpfs), so a reboot can never leave a
stale saved state — PipeWire's metadata dies with the server and the
governor resets at boot anyway.

## Usage

```bash
omarchy-studio-live on                 # force quantum 64 + performance governor
omarchy-studio-live on --quantum 32    # more aggressive quantum
omarchy-studio-live status             # show current values
omarchy-studio-live off                # restore previous quantum + governors
```

The PipeWire leg must run as the session user. The governor leg writes
cpufreq sysfs directly when permitted and otherwise falls back to
`sudo -n tee` — grant passwordless sudo for that command or run the tool as
root if the policy requires it.

## Verify it took

```bash
pw-metadata -n settings            # clock.force-quantum should read 64
pw-top                             # the QUANTUM column shows 64 on every node
cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor
```

## Tests

```bash
python tests/test_live.py      # or: python -m pytest tests/
```

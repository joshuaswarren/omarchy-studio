# Receipt — eurorack-omarchy sample-patch batch conformance (60 patches, block 128)

- Date: 2026-12-19
- Scope: `benchmarks/eurorack_batch.py`, `tests/test_eurorack_batch.py`; raw data in
  `2026-12-19-eurorack-sample-batch-conformance/`
- Upstream under test: `orderandchaos-mkII/eurorack-omarchy` `65f26b11` (the green head
  `docs/eurorack-interop.md` aligns to), `eurorack-conformance` 0.1.0, manifest schema 1
- Host: x86_64 AMD EPYC 7443P (24 cores), Linux `7.0.14-33-pve`, shared build host,
  **load average about 190 during every run**
- Toolchain: g++ 12.2.0, CMake 3.25.1, Qt 6.4.2, libpipewire 0.3.65 (headers only, no daemon),
  libsndfile 1.2.0. No audio hardware or PipeWire daemon was involved.

## Result

All 60 sample patches render and are bit-for-bit reproducible on this machine:

| Check | Result |
| --- | --- |
| Racks rendered (8 s each, 48 kHz, 128-frame blocks, `core` + `orchestra` plugins) | 60 / 60 `ok`, 46 080 000 Float32 channel samples |
| Record A vs record B, SHA-256 of the Float32 stream, rack by rack | 60 / 60 identical |
| `verify --strict` against record A | `PASS: 60/60 racks passed (60 byte-exact)` |
| Non-finite samples / subnormal samples | 0 / 0 |
| Manifest block / rate / deadline | 128 / 48000 / 2666.67 us (the Live quantum period) |

## What this does not show

The per-block timing in the manifests is **not** a Live-quantum deadline result. The host was
at load ~190, and the legs do not reproduce each other:

| Per-block timing (128 frames, deadline 2666.67 us) | record A | record B |
| --- | --- | --- |
| median of per-rack p50 | 538 us | 554 us |
| median of per-rack p99 | 2992 us | 3110 us |
| racks with p99 over the deadline | 37 / 60 | 36 / 60 |
| blocks over the deadline | 3197 / 179 940 (1.78 %) | 3263 / 179 940 (1.81 %) |
| single longest block | 202 545 us | 232 003 us |

Only 23 racks are over the deadline in both legs (50 in at least one), the per-rack p99
differs between legs by a median of 59 % (worst case more than 10x), and the longest single block is 200 ms:
that is the scheduler preempting the render, not DSP cost. The one DSP-cost fact the data does
carry is the median: the patch with the highest p50 (`30-monolith-in-mist`, 68 modules) has a p50 of
856 us, 32 % of the 2667 us period, and no patch has a p50 above the deadline. That is x86_64
on an EPYC, not Apple Silicon.

No claim is made here about `audio-rt.slice`, the `live` tier, or xruns. Those need a quiet,
pinned Apple Silicon host (see Next).

## Two things the first run taught

1. The first `record` (no `--plugin`) rendered 35 / 60 and failed 25 with
   `Missing required plugin "orchestra"` (`first-attempt-no-plugin-record.txt`). Those 25
   samples need `libeurorack_orchestra.so`. The batch tool now names each failed rack with
   eurorack's own error, and `record`'s non-zero exit is a problem, so this cannot pass silently.
2. Float32 results can change with CPU architecture and compiler (contraction, vectorisation),
   and no aarch64 run exists yet to show whether these hashes carry over. So the tool compares
   **two records made on one machine** and never a committed hash.

## Commands

Build (upstream `65f26b11`, headless targets only):

```
cmake -S eurorack-omarchy -B build -G "Unix Makefiles" -DCMAKE_BUILD_TYPE=Release
cmake --build build --target eurorack-conformance -j8
cmake --build build --target eurorack_orchestra -j8
```

Run (this is the committed tool, `cli-run.txt`; wall time 7 m 8 s on the loaded host):

```
python3 benchmarks/eurorack_batch.py --bin build/eurorack-conformance \
  --samples eurorack-omarchy/samples --plugin build/plugins/libeurorack_orchestra.so --out cli-run
```

Which runs `record --dir ... --duration 8 --rate 48000 --block 128` twice and then
`verify baseline-a.json --strict`. Raw files here: `baseline-a.json`, `baseline-b.json`
(absolute paths scrubbed to `samples/`), `record-a.txt`, `record-b.txt`, `verify-a.txt`.
The ALSA `seq_hw` lines in those logs say `/dev/snd/seq` does not exist in this container; the
run completes and passes with them.

## Tests

`python3 -m pytest tests/test_eurorack_batch.py`: 19 passed, 1 skipped (the real-binary test,
which runs when `EURORACK_CONFORMANCE` and `EURORACK_SAMPLES` are set; run once against the
build above, see Result). The tool's judging rules were mutation-checked: 18 mutants, each
removing one rule (SHA compare, `ok`, non-finite, subnormal, skipped-patch count, rack-set,
`record`/`verify` exit codes, block and deadline checks, budget both ways, `--strict`,
`--plugin` on verify, `--block`, missing binary, exit code, default patch count); the first run
left one alive (the default patch count could be hard-coded), the test for it was added, and
all 18 are killed.

## Next

The Live-tier claim (`audio-rt.slice` + `live on`) needs the same batch on a quiet Apple Silicon
host, twice: baseline and `live on`, at block 128, with `--max-over-deadline-pct` set from the
baseline. On the 13-inch M1 `live on` already measures 0 xruns per 60 s at quantum 128
(`2026-12-19-live-tier-128.md`); that is the audio-callback side. This batch would measure the
DSP-render side of the same quantum. It also needs an aarch64 build of eurorack and a window on
that host; neither was done here.

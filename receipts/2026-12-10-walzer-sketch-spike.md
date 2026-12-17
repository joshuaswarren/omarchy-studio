# Receipt — issue #21: opt-in walzer sketch spike (`omarchy-studio sketch`)

## Evaluation verdict (posted to issue #21)

Gate questions answered against DominikScholz/walzer at HEAD
(2026-12-08): the engine IS headless-reusable (native `music-render`
binary + `npm run render -- --wasm`, score JSON as the boundary) AND
deterministic (stateless MurmurHash3 over (seed, musical time, draw)
tuples; seed carried in the score; `rendering_is_deterministic_and_independent_of_block_size`
test + CI `verify:audio` asserting repeated renders identical and
native/WASM agreement). License surface: MIT own code, CC0-1.0 bundled
samples with per-asset provenance + SHA-256 in THIRD_PARTY_NOTICES;
skip the optional `firewheel` feature (pulls MPL-2.0 triple_buffer).
Bus factor 1 — pin a checkout by SHA.

## What landed

- `omarchy-studio sketch render <song.music.js> [out.wav]` — renders a
  walzer score to WAV. Two configured paths, both opt-in (the package
  never installs walzer):
  - `WALZER_DIR=<checkout>` runs walzer's own
    `npm run render -- <src> --wasm` inside the checkout and copies the
    emitted `artifacts/<stem>-wasm.wav` out.
  - `WALZER_RENDER=<wrapper>` is called as `wrapper <src> <out.wav>` and
    must write out.wav (same fail-closed contract as `SYNTH_RENDER`).
  Each render writes `<out>.sha256` next to the WAV with `song=`,
  `wav=`, `sha256=` and — for the WALZER_DIR path — `walzer=<HEAD sha>`,
  so any sketch WAV carries the inputs needed to reproduce it.
- `omarchy-studio sketch verify <song.music.js>` — renders the same
  score twice into a scratch dir and compares sha256: PASS prints
  bit-identical + the hash, FAIL exits 1 naming both hashes. This turns
  gate question 2 (determinism) into a checkable assertion for any
  walzer version we pin, on any host.
- Scope guard held: nothing on the v0.1 critical path calls this; no
  new package dependency; no walzer code vendored.

## Verified

- `tests/test_studio_cli.sh`: **170/170** (+27 sketch: opt-in refusal,
  render argv/wav/sidecar, missing-song refusal with no render call,
  empty-render fail-closed, verify PASS on a deterministic fake,
  verify FAIL on a varying fake, WALZER_DIR path through a fake
  checkout + fake npm incl. `--wasm` argv and walzer sha pinning,
  non-directory WALZER_DIR refusal, bad-subcommand usage).
- `test_studio_status.sh` 22/22, `test_plugin_floats.sh` 12/12,
  `test_bench_harness.sh` 30/30 unchanged.

## Review follow-up (2026-12-16)

- Real round trip against DominikScholz/walzer `45fb9de` (`npm ci`, the
  committed `public/engine/music-engine.wasm`, Node 22):
  `sketch render` on `examples/kanal-astra.music.js` wrote a 7.8 MB WAV
  with sidecar `walzer=45fb9de2...`; `sketch verify` PASSed, two renders
  bit-identical (sha256 `6bd59be5...`).
- Bug fixed: on the `WALZER_DIR` path a relative song path resolved inside
  the walzer checkout (npm runs there), so a same-named file in the
  checkout rendered silently instead of the user's. Reproduced: an edited
  copy of `examples/dahoam-astra.music.js` rendered walzer's original
  (sha256 `2736379d...`). `render` and `verify` now resolve the song with
  `realpath` once, after the existence check; the same command now renders
  the user's copy (`00c73af9...`) and the sidecar's `song=` is absolute.
- `tests/test_studio_cli.sh` **175/175**: +5 checks run `render` and
  `verify` with a relative path from outside the checkout and assert the
  npm argv and the sidecar carry the absolute path. With the fix removed,
  3 of them fail.
- `sketch verify` removes its scratch dir on every exit (trap), not only on
  PASS. shellcheck: the 5 SC1007 warnings this PR added are gone; the one
  at the `SYNTH_RENDER=` test predates it.
- Rebased onto main after #39: pkgrel 6 → 7, CLI sha256 refreshed; all 17
  PKGBUILD sources match.

## NOT CHECKED

- The native (non-WASM) renderer and a real `WALZER_RENDER` wrapper.
- `makepkg` on Arch.

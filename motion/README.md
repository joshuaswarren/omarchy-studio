# omarchy-studio motion — local-only motion templates, procedural audio, QA gate

`motion/` is a small, dependency-free (Node ≥ 22) motion-template layer for
omarchy-studio. It adopts the *patterns* of
[`heygen-com/hyperframes`](https://github.com/heygen-com/hyperframes)
(Apache-2.0): a registry of reusable pieces, HTML templates whose variables and
timing are editable, and a paused timeline the host seeks frame by frame. It is
a clean-room implementation of those ideas — no HyperFrames code, CLI, cloud
render, Pro features or telemetry are used or needed.

Everything is local and offline: the registry is a file on disk next to the
components it lists, every item is pinned by sha256, templates load no remote
resources, and the procedural audio fallback is synthesised in-process (Web
Audio API in a browser, plain `Float32Array` math here) with no sample library
and no GPU work — so an audio bed never competes with on-device inference for
GPU memory.

## Layout

```
motion/
  cli.mjs                  the CLI (registry / contract / timeline / lint / qa / sfx)
  registry.json            local component + motion manifest (sha256-pinned items)
  components/*.mjs         pure state components  (create(props, ctx) -> { stateAt(t) })
  motions/*.mjs            pure presence curves   (apply(state, p) -> state)
  templates/studio-recap/  an editable template: template.json + composition.html
  lib/                     manifest, contract, timeline, lint, probe/QA, sfx, loudness, wav
  schema/                  JSON Schema documents for the manifest and the template contract
```

## Quickstart

```sh
node motion/cli.mjs registry check
node motion/cli.mjs contract check --template motion/templates/studio-recap
node motion/cli.mjs timeline --template motion/templates/studio-recap --frame 90 --json
node motion/cli.mjs lint motion/templates motion/components motion/motions
node motion/cli.mjs qa --template motion/templates/studio-recap
node motion/cli.mjs sfx verify --template motion/templates/studio-recap
node motion/cli.mjs sfx render --template motion/templates/studio-recap --out studio-recap.wav
```

Every subcommand prints `PASS`/`FAIL` plus details, accepts `--json` for a
machine report, and exits 0 on pass, 1 on a failed gate, 2 on usage errors.

## 1. Local component/motion registry + editable template contract

### Registry manifest (`motion/registry.json`)

```json
{
  "manifest": 1,
  "name": "omarchy-studio-motion",
  "localOnly": true,
  "telemetry": false,
  "items": [
    { "id": "title-card", "kind": "component", "path": "components/title-card.mjs",
      "summary": "...", "props": { "headline": { "type": "string", "default": "omarchy-studio" } },
      "sha256": "…" },
    { "id": "fade-up", "kind": "motion", "path": "motions/fade-up.mjs", "summary": "...", "sha256": "…" }
  ]
}
```

`registry check` enforces: `manifest: 1`, `localOnly: true`, `telemetry: false`,
no `http(s)://` or protocol-relative URL anywhere in the manifest, unique slugs,
`kind` ∈ `{component, motion}`, every `path` relative and inside the registry
root (no `..`, no symlink escape), and every item's `sha256` matching the file
on disk. After editing a component or motion, run `registry lock` to update the
pins — an unpinned or drifted item fails the check.

### Editable template contract (`template.json`)

A template is a directory named after its `id` holding `template.json` and
`composition.html`. `contract check` validates the document:

- `contract: 1`, `id` (slug, must equal the directory name), `canvas`
  `{width, height, fps}` (integers), `frames` (integer ≥ 1, ≤ one hour);
- `timeline: { "paused": true, "driver": "host-seek" }` — the timeline never
  advances itself: the host calls `timeline.evaluateAtFrame(n)` and the frame
  number is the only clock;
- `variables`: typed, editable inputs (`string | number | color | boolean` with
  a matching `default`, optional `label`, `min`/`max` for numbers);
- `tracks`: `{ component, in, out, props, motion? }` where `component` and any
  `motion` id resolve against the local registry, `0 ≤ in < out ≤ frames`, a
  prop is a typed literal or `"$variableName"` (the variable's type must match
  the prop's), and motion windows are `1..(out - in)` frames;
- `audio`: `mode: "procedural"`, `sampleRate` ∈ `{44100, 48000, 96000}`,
  `cuts` (strictly increasing integer frames, each `≤ frames - 2` so the
  one-frame-post-cut transient fits), `targets`
  `{integratedLufs, truePeakDbtp, toleranceLu}`, optional `bed` (`type: "pad"`)
  and `hit` (`type: "hit"`).

`timeline --frame N` builds the paused timeline and evaluates frame `N`:
components receive local time `(N - in) / fps`, in/out motion curves are applied
to the root's presence (`p` goes `0 → 1` across the in window and `1 → 0`
across the out window), and the result is a plain JSON scene state. It is a
pure function of the frame number.

### Deterministic code rules

Inside templates and components, executable code (script bodies, inline
handlers, module source with comments and strings blanked) may not use:

| rule | banned |
| --- | --- |
| `no-wall-clock` | `Date.now`, `new Date`, `Date()`, `performance.now`, `process.hrtime` |
| `no-unseeded-random` | `Math.random` (use `lib/random.mjs`'s seeded `mulberry32`) |
| `no-ambient-timers` | `setTimeout`, `setInterval`, `setImmediate`, `requestAnimationFrame`, `requestIdleCallback` |
| `no-network` | `fetch`, `XMLHttpRequest`, `WebSocket`, `EventSource`, `sendBeacon`, `new Image`, … |
| `no-eval` | `eval`, `new Function`, `Function(` |
| `no-persistent-state` | `localStorage`, `sessionStorage`, `indexedDB` |

and an HTML document may not load remote resources (remote `script src`,
`link href`, `img src`, `video`, `iframe`, CSS `url()`/`@import`). Prose, HTML
comments, JS comments, string literals, template-literal text and JSON data
blocks are not code and are never flagged — only real call sites are.

## 2. Standalone procedural SFX/bed fallback (`motion sfx`)

When a template has no recorded audio, its `audio` section describes a
procedural bed and SFX hits that are rendered on the CPU:

- **bed** (`type: "pad"`): five detuned partials with slow seeded LFOs over the
  whole clip, faded in/out;
- **hit** (`type: "hit"`): a seeded two-partial transient (2 ms attack, 60 ms
  exponential decay), one for every cut;
- **alignment**: a cut at frame `F` places the transient **onset one frame after
  the cut** — sample index `round((F + 1) · sampleRate / fps)`. Under 48 kHz /
  30 fps that is `(F + 1) · 1600`;
- **mastering**: the mix is scaled so its integrated loudness matches
  `targets.integratedLufs` (default **−14 LUFS**, BS.1770-4 K-weighting with
  absolute/relative gating) and true peak stays under `targets.truePeakDbtp`
  (default **−1 dBTP**, 4× oversampled windowed-sinc interpolator).

`sfx verify` renders, masters and *measures* the result — it fails, listing the
exact reason, when integrated loudness is outside `integratedLufs ±
toleranceLu`, when true peak exceeds the ceiling (e.g. a target that forces
over-level), or when the detected transient onsets (first non-zero sample of the
rendered SFX layer) are not exactly `cutFrame + 1`. `sfx render` writes the
mastered mix as a 16-bit stereo PCM WAV (deterministic: same template → same
bytes).

In a browser the same arrays play through the Web Audio API:
`scheduleWebAudio(audioContextOrOfflineContext, { sampleRate, channels })` wraps
them in an `AudioBuffer`, schedules a buffer source through a gain node, and
returns the nodes — or render with `OfflineAudioContext` with no GPU involved.

## 3. Two-pass visual component QA gate (`motion qa`)

`node motion/cli.mjs qa --template <dir>` (or `qa --registry <path>` to gate
every registry component) runs both passes and exits non-zero if either fails.

**Pass 1 — mechanical lint, code-region only.** Lints the template's HTML/JS
and the component/motion modules it references. Only executable code is
grepped (see the rule table above); findings report file, line, column, the
matched text and the rule id. Document-level remote resource loads are reported
with `scope: "document"`, code hits with `scope: "code"`.

**Pass 2 — isolated mount + seek-path invariance.** For every component the
template uses, a fresh Node probe process mounts the component *alone* (own
module instance, no siblings) with the non-deterministic globals poisoned
(`Date.now`, `new Date`/`Date()`, `performance.now`, `Math.random`, timers,
network/storage APIs all throw). At each probe frame the probe then requires:

- identical state from two independent mounts (no shared module state);
- identical state reached by direct seek, by forward stepping from frame 0, by
  backward stepping from the last frame, and by revisiting the frame after a
  far seek (seek-path invariance);
- JSON-serializable, finite numbers only (a NaN transform fails the gate);
- `meta.id` matching the registry id.

Finally the assembled paused timeline is evaluated across probe frames in
ascending, descending and interleaved order; every order must yield the same
scene state for a frame.

## Tests

```sh
python3 tests/test_motion_registry.py
python3 tests/test_motion_lint.py
python3 tests/test_motion_contract.py
python3 tests/test_motion_qa.py
python3 tests/test_motion_sfx.py
```

The tests drive `motion/cli.mjs` through Node (Node ≥ 22 is required), build
their own fixture registries/templates in temporary directories, and cover the
rejection paths: remote/telemetry manifests, drifted hashes, non-paused
timelines, type errors, remote resources, banned APIs in code, prose that looks
like banned APIs (must pass), stateful components, shared module state,
non-finite state, loudness/true-peak failures, and transient alignment measured
both by the verifier and independently from the decoded WAV.

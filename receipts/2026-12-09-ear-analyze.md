# Receipt: ear `analyze` — Music Flamingo / AF3 perceptual leg (issue #5)

Date: 2026-12-09
Head: ear-analyze branch

## Scope

Issue #5's remaining half. The PipeWire tap + Rust DSP telemetry scaffold
already merged via #28 (full meter set) and #29 (Welch tail fix). This
adds the perceptual-analysis leg (GATES.md B1: Music Flamingo / Audio
Flamingo 3 on omarchy-mlx / GPU / omarchy-cluster).

## What landed

- `omarchy-studio-ear analyze <file.wav>` runs the full deterministic
  meter set locally (the same `file_report` JSON as file mode — factored
  out of `main` so both paths share one emitter), then POSTs the WAV to
  an OpenAI-audio-compatible chat endpoint and prints one merged doc:
  `{"telemetry":{...},"perceptual":{"model","endpoint","text"|"error"}}`.
- Endpoint: `--endpoint URL` or `OMARCHY_STUDIO_ANALYZE_URL`
  (default `http://127.0.0.1:8080/v1/chat/completions`);
  `--model` / `OMARCHY_STUDIO_ANALYZE_MODEL` (default `music-flamingo`);
  `--prompt` override.
- `ear/src/analyze.rs` — zero-dep like the rest of the crate: hand-rolled
  base64, JSON string escaping, minimal HTTP/1.1 POST over TcpStream
  (5 s connect / 300 s read — inference is slow), and a tolerant
  `choices[0].message.content` extractor that anchors on `"message"`
  first so a stray earlier `"content"` key can't win.
- Request shape: `{model, temperature, messages:[{role:"user",
  content:[{type:"text"},{type:"input_audio",{data:b64,format:"wav"}}]}]}`
  — the Flamingo/llama.cpp-audio/vLLM convention.
- A dead endpoint still prints the telemetry with an `error` field, then
  exits non-zero — the deterministic leg never depends on the model.

## Verification

- `cargo test`: **34/34 pass** — `analyze_http.rs` adds 5:
  RFC 4648 base64 vectors, request shape + prompt escaping, extractor
  anchoring + non-string rejection, a real-TcpListener end-to-end run
  (stub server captures the request — must contain `input_audio`; merged
  doc carries `-23.0 LUFS` fixture telemetry + the canned critique), and
  the dead-endpoint path (non-zero exit, telemetry still present).
- `cargo build` clean, zero warnings, zero new dependencies.

## NOT CHECKED (needs real hardware / model)

- Actual Music Flamingo / AF3 serving: no endpoint exists on this host.
  The contract is the OpenAI audio-part schema; whichever server lands
  first (omarchy-mlx GPU box or omarchy-cluster) gets pointed at via
  `OMARCHY_STUDIO_ANALYZE_URL`.
- Gate B1's "describe a mix" pass/fail on the studio host — needs the
  model. The wire format and error path are what this PR pins down.
- HTTPS — out of scope; the endpoint is a LAN model server. Plain HTTP/1.1
  only, deliberately.

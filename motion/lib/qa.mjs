// Visual component QA gate — two passes.
//
// Pass 1 (mechanical lint, code-region only): grep the template's HTML/JS and
// the component/motion modules it references for nondeterminism, timers,
// network APIs and remote resource loads. Text content, comments and string
// literals are not code and are never grepped.
//
// Pass 2 (isolated mount + seek-path invariance): mount every component the
// template uses alone in a fresh probe process with non-deterministic globals
// poisoned, seek its probe frames along different paths and require identical
// state, then check the assembled paused timeline evaluates a frame to the
// same scene regardless of the order frames were sought in.
import { spawnSync } from "node:child_process";
import { readdirSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { lintFile } from "./lint.mjs";
import { checkRegistry, findItem } from "./registry.mjs";
import { createTimeline, DEFAULT_REGISTRY, loadTemplate } from "./timeline.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PROBE = path.join(HERE, "probe.mjs");

function probeFrames(length) {
  const set = new Set([0, 1, Math.floor(length / 4), Math.floor(length / 2), Math.floor((3 * length) / 4), length - 1]);
  return [...set].filter((f) => f >= 0 && f < length).sort((a, b) => a - b);
}

function spawnProbe(spec) {
  const res = spawnSync(process.execPath, [PROBE], {
    input: JSON.stringify(spec),
    encoding: "utf8",
    timeout: 30000,
    maxBuffer: 4 * 1024 * 1024,
  });
  if (res.error) {
    return { ok: false, component: spec.componentId, probes: spec.frames.length, failures: [{ kind: "spawn", message: String(res.error.message) }] };
  }
  if (res.status !== 0) {
    return {
      ok: false,
      component: spec.componentId,
      probes: spec.frames.length,
      failures: [{ kind: "spawn", message: `probe exited ${res.status}: ${(res.stderr || "").slice(0, 400)}` }],
    };
  }
  try {
    return JSON.parse(res.stdout);
  } catch (err) {
    return {
      ok: false,
      component: spec.componentId,
      probes: spec.frames.length,
      failures: [{ kind: "probe-output", message: `probe did not print JSON: ${String(err.message)}` }],
    };
  }
}

/** Canonical JSON with a finite-number guard (a NaN transform fails the gate). */
function canon(value, where) {
  return JSON.stringify(value, (key, v) => {
    if (typeof v === "number" && !Number.isFinite(v)) {
      throw new Error(`non-finite number at ${where} (key "${key}")`);
    }
    return v;
  });
}

async function timelineInvariance(template, registry) {
  const timeline = await createTimeline(template, registry);
  const probes = new Set([0, timeline.frames - 1]);
  for (const t of template.tracks) {
    probes.add(t.in);
    probes.add(t.out - 1);
  }
  const step = Math.max(1, Math.floor(timeline.frames / 12));
  for (let f = 0; f < timeline.frames; f += step) probes.add(f);
  const frames = [...probes].filter((f) => f >= 0 && f < timeline.frames).sort((a, b) => a - b);

  const evaluate = (frame) => canon(timeline.evaluateAtFrame(frame), `timeline frame ${frame}`);
  const failures = [];
  try {
    const ascending = new Map();
    for (const f of frames) ascending.set(f, evaluate(f));
    // descending order on the same timeline object
    for (const f of [...frames].reverse()) {
      const again = evaluate(f);
      if (again !== ascending.get(f)) {
        failures.push(`frame ${f} differs when evaluateAtFrame is called in descending order`);
      }
    }
    // interleaved order and a repeated direct call
    for (let i = 0; i < frames.length; i += 2) {
      const f = frames[i];
      const again = evaluate(f);
      if (again !== ascending.get(f)) failures.push(`frame ${f} differs on repeated evaluation`);
    }
  } catch (err) {
    failures.push(`timeline evaluation failed: ${err && err.message ? err.message : String(err)}`);
  }
  return { ok: failures.length === 0, frames: frames.length, failures };
}

/** Run both QA passes for a template directory. */
export async function runTemplateQa({ templateDir, registryPath = DEFAULT_REGISTRY }) {
  const loaded = await loadTemplate(templateDir, { registryPath });
  if (!loaded.ok) {
    return {
      ok: false,
      template: path.basename(path.resolve(templateDir)),
      contract: { ok: false, errors: loaded.errors },
      pass1: null,
      pass2: null,
    };
  }
  const { template, registry } = loaded;

  // ---- Pass 1: mechanical lint over template files + referenced modules ----
  const lintFiles = [];
  const seen = new Set();
  const addFile = (file) => {
    if (seen.has(file)) return;
    seen.add(file);
    lintFiles.push(file);
  };
  // every lintable file inside the template directory
  const walk = (dir) => {
    for (const entry of readdirSync(dir).sort()) {
      const full = path.join(dir, entry);
      if (statSync(full).isDirectory()) walk(full);
      else if ([".html", ".htm", ".mjs", ".js"].includes(path.extname(full).toLowerCase())) addFile(full);
    }
  };
  walk(path.resolve(templateDir));
  for (const track of template.tracks) {
    addFile(findItem(registry, track.component).abs);
    for (const edge of ["in", "out"]) {
      const spec = track.motion?.[edge];
      if (spec) addFile(findItem(registry, spec.id).abs);
    }
  }
  const findings = [];
  for (const file of lintFiles) findings.push(...lintFile(file));
  const pass1 = { name: "mechanical-lint", ok: findings.length === 0, files: lintFiles, findings };

  // ---- Pass 2: isolated mount + seek-path invariance ----
  const cache = new Map();
  const components = [];
  for (const track of template.tracks) {
    const item = findItem(registry, track.component);
    const length = track.out - track.in;
    const key = JSON.stringify([track.component, track.props, length]);
    if (!cache.has(key)) {
      const spec = {
        module: item.abs,
        componentId: track.component,
        props: track.props,
        ctx: {
          fps: template.fps,
          width: template.width,
          height: template.height,
          durationFrames: length,
        },
        frames: probeFrames(length),
      };
      cache.set(key, spawnProbe(spec));
    }
    const res = cache.get(key);
    components.push({
      component: track.component,
      track: track.index,
      ok: res.ok,
      probes: res.probes ?? 0,
      failures: res.failures ?? [],
    });
  }
  const timeline = await timelineInvariance(template, registry);
  const pass2 = {
    name: "isolated-mount-seek-invariance",
    ok: components.every((c) => c.ok) && timeline.ok,
    components,
    timeline,
  };

  return {
    ok: pass1.ok && pass2.ok,
    template: template.id,
    contract: { ok: true, errors: [] },
    pass1,
    pass2,
  };
}

/** Run both passes over every registry item (no template needed). */
export async function runRegistryQa({ registryPath = DEFAULT_REGISTRY }) {
  const registry = checkRegistry(registryPath);
  if (!registry.ok) {
    return {
      ok: false,
      contract: { ok: false, errors: registry.errors.map((e) => ({ code: e.code, where: "registry", message: e.message })) },
      pass1: null,
      pass2: null,
    };
  }
  const files = registry.items.map((it) => it.abs);
  const findings = [];
  for (const file of files) findings.push(...lintFile(file));
  const pass1 = { name: "mechanical-lint", ok: findings.length === 0, files, findings };

  const components = [];
  for (const item of registry.items) {
    if (item.kind !== "component") continue;
    const props = {};
    for (const [name, def] of Object.entries(item.props ?? {})) props[name] = def.default;
    const length = 60;
    const res = spawnProbe({
      module: item.abs,
      componentId: item.id,
      props,
      ctx: { fps: 30, width: 1920, height: 1080, durationFrames: length },
      frames: probeFrames(length),
    });
    components.push({ component: item.id, ok: res.ok, probes: res.probes ?? 0, failures: res.failures ?? [] });
  }
  const pass2 = {
    name: "isolated-mount-seek-invariance",
    ok: components.every((c) => c.ok),
    components,
  };
  return {
    ok: pass1.ok && pass2.ok,
    template: null,
    contract: { ok: true, errors: [] },
    pass1,
    pass2,
  };
}

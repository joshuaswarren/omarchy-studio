// Paused timeline runtime.
//
// The host owns time. It seeks the timeline frame by frame (frames are
// integers, so there is no float drift), and the timeline evaluates every
// active track by handing the local time to the component's stateAt(t) and
// then applying optional in/out motion primitives. evaluateAtFrame() is a pure
// function of its argument: the same frame always produces the same state.
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { validateTemplate } from "./contract.mjs";
import { checkRegistry, findItem } from "./registry.mjs";

export const MOTION_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
export const DEFAULT_REGISTRY = path.join(MOTION_ROOT, "registry.json");

/** Load and validate template.json against the local registry. */
export async function loadTemplate(templateDir, { registryPath = DEFAULT_REGISTRY } = {}) {
  const dir = path.resolve(templateDir);
  const registry = checkRegistry(registryPath);
  if (!registry.ok) {
    return {
      ok: false,
      errors: registry.errors.map((e) => ({ code: e.code, where: "registry", message: e.message })),
      template: null,
      registry,
    };
  }
  let doc;
  try {
    doc = JSON.parse(readFileSync(path.join(dir, "template.json"), "utf8"));
  } catch (err) {
    return {
      ok: false,
      errors: [{ code: "template-json", where: "template.json", message: String(err.message) }],
      template: null,
      registry,
    };
  }
  const result = validateTemplate(doc, { registry, templateDir: dir });
  return { ...result, registry, doc };
}

/** Build the paused timeline from a validated template + registry. */
export async function createTimeline(template, registry) {
  const tracks = [];
  for (const track of template.tracks) {
    const item = findItem(registry, track.component);
    const mod = await import(pathToFileURL(item.abs).href);
    if (typeof mod.create !== "function") {
      throw new Error(`component "${track.component}" does not export create(props, ctx)`);
    }
    const instance = mod.create({ ...track.props }, {
      fps: template.fps,
      width: template.width,
      height: template.height,
      durationFrames: track.out - track.in,
    });
    if (!instance || typeof instance.stateAt !== "function") {
      throw new Error(`component "${track.component}" create() must return { stateAt(t) }`);
    }
    const motions = { in: null, out: null };
    for (const edge of ["in", "out"]) {
      const spec = track.motion?.[edge];
      if (!spec) continue;
      const mitem = findItem(registry, spec.id);
      const mmod = await import(pathToFileURL(mitem.abs).href);
      if (typeof mmod.apply !== "function") {
        throw new Error(`motion "${spec.id}" does not export apply(state, p)`);
      }
      motions[edge] = { id: spec.id, frames: spec.frames, apply: mmod.apply };
    }
    tracks.push({ ...track, instance, motions });
  }

  const { fps, frames } = template;

  function evaluateAtFrame(frame) {
    if (!Number.isInteger(frame) || frame < 0 || frame >= frames) {
      throw new RangeError(`frame must be an integer in [0, ${frames - 1}] (got ${frame})`);
    }
    const active = [];
    for (const track of tracks) {
      if (frame < track.in || frame >= track.out) continue;
      const localFrame = frame - track.in;
      const length = track.out - track.in;
      let state = track.instance.stateAt(localFrame / fps);
      if (track.motions.in) {
        state = track.motions.in.apply(state, Math.min(1, localFrame / track.motions.in.frames));
      }
      if (track.motions.out) {
        state = track.motions.out.apply(state, Math.min(1, (length - 1 - localFrame) / track.motions.out.frames));
      }
      active.push({ index: track.index, component: track.component, localFrame, state });
    }
    return { frame, time: frame / fps, tracks: active };
  }

  return {
    fps,
    frames,
    duration: frames / fps,
    width: template.width,
    height: template.height,
    evaluateAtFrame,
    frameForTime(time) {
      return Math.min(frames - 1, Math.max(0, Math.round(time * fps)));
    },
  };
}

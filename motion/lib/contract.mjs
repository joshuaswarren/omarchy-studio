// Editable template contract.
//
// A template is a JSON document a creator is expected to edit: variables,
// tracks, timing, audio cues. This validator is the contract that keeps those
// edits inside what the host can render deterministically:
//   - the timeline is a paused, host-seeked timeline (no self-advancing clock),
//   - every track references a component from the local registry,
//   - props are typed literals or typed references to declared variables,
//   - audio cues stay inside the clip and declare loudness/true-peak targets.
// The determinism rules themselves are enforced by Pass 1 lint (lib/lint.mjs).
import path from "node:path";
import { COLOR, PROP_TYPES, SLUG, findItem } from "./registry.mjs";

export const CONTRACT = 1;
export const AUDIO_MODES = new Set(["procedural"]);
export const SAMPLE_RATES = new Set([44100, 48000, 96000]);
export const VAR_NAME = /^[A-Za-z][A-Za-z0-9_-]*$/;
export const LAYER_TYPES = { bed: "pad", hit: "hit" };

function isInt(v) {
  return typeof v === "number" && Number.isInteger(v);
}

function valueMatchesType(type, value) {
  if (type === "string") return typeof value === "string";
  if (type === "number") return typeof value === "number" && Number.isFinite(value);
  if (type === "boolean") return typeof value === "boolean";
  if (type === "color") return typeof value === "string" && COLOR.test(value);
  return false;
}

function validateVariables(vars, errors) {
  const out = {};
  if (vars === undefined) return out;
  if (!vars || typeof vars !== "object" || Array.isArray(vars)) {
    errors.push({ code: "template-variables", where: "variables", message: "variables must be an object" });
    return out;
  }
  for (const [name, def] of Object.entries(vars)) {
    const where = `variables.${name}`;
    if (!VAR_NAME.test(name)) {
      errors.push({ code: "template-variable-name", where, message: "variable name must be an identifier (letters, digits, _ or -)" });
      continue;
    }
    if (!def || typeof def !== "object" || Array.isArray(def)) {
      errors.push({ code: "template-variable", where, message: "variable definition must be an object" });
      continue;
    }
    if (!PROP_TYPES.has(def.type)) {
      errors.push({ code: "template-variable-type", where, message: `unknown variable type ${JSON.stringify(def.type)}` });
      continue;
    }
    if (!("default" in def)) {
      errors.push({ code: "template-variable-default", where, message: "variable needs a default" });
      continue;
    }
    if (!valueMatchesType(def.type, def.default)) {
      errors.push({ code: "template-variable-default", where, message: `default does not match type ${def.type}` });
      continue;
    }
    if (def.label !== undefined && typeof def.label !== "string") {
      errors.push({ code: "template-variable-label", where, message: "label must be a string" });
    }
    if (def.type === "number") {
      const min = def.min, max = def.max;
      if ((min !== undefined && (typeof min !== "number" || !Number.isFinite(min))) ||
          (max !== undefined && (typeof max !== "number" || !Number.isFinite(max)))) {
        errors.push({ code: "template-variable-range", where, message: "min/max must be finite numbers" });
        continue;
      }
      if (min !== undefined && max !== undefined && min > max) {
        errors.push({ code: "template-variable-range", where, message: "min must be <= max" });
        continue;
      }
      if ((min !== undefined && def.default < min) || (max !== undefined && def.default > max)) {
        errors.push({ code: "template-variable-range", where, message: "default is outside min/max" });
        continue;
      }
    }
    out[name] = {
      type: def.type,
      label: def.label ?? name,
      default: def.default,
      ...(def.min !== undefined ? { min: def.min } : {}),
      ...(def.max !== undefined ? { max: def.max } : {}),
    };
  }
  return out;
}

function validateTracks(tracks, { registry, variables, frames, errors }) {
  const out = [];
  if (!Array.isArray(tracks) || tracks.length === 0) {
    errors.push({ code: "template-tracks", where: "tracks", message: "tracks must be a non-empty array" });
    return out;
  }
  tracks.forEach((track, index) => {
    const where = `tracks[${index}]`;
    if (!track || typeof track !== "object" || Array.isArray(track)) {
      errors.push({ code: "template-track", where, message: "track must be an object" });
      return;
    }
    if (typeof track.component !== "string" || !SLUG.test(track.component)) {
      errors.push({ code: "template-track-component", where, message: "track.component must be a slug" });
      return;
    }
    const item = findItem(registry, track.component);
    if (!item || item.kind !== "component") {
      errors.push({ code: "template-unknown-component", where, message: `component "${track.component}" is not in the local registry` });
      return;
    }
    if (!isInt(track.in) || !isInt(track.out)) {
      errors.push({ code: "template-track-frames", where, message: "track.in and track.out must be integer frame numbers" });
      return;
    }
    if (track.in < 0 || track.out > frames || track.out <= track.in) {
      errors.push({ code: "template-track-frames", where, message: `track must satisfy 0 <= in < out <= frames (frames=${frames})` });
      return;
    }
    const schema = item.props ?? {};
    const propsIn = track.props ?? {};
    if (!propsIn || typeof propsIn !== "object" || Array.isArray(propsIn)) {
      errors.push({ code: "template-props", where, message: "track.props must be an object" });
      return;
    }
    const resolved = {};
    for (const [name, def] of Object.entries(schema)) resolved[name] = def.default;
    for (const [name, raw] of Object.entries(propsIn)) {
      if (!(name in schema)) {
        errors.push({ code: "template-unknown-prop", where, message: `component "${track.component}" has no prop "${name}"` });
        continue;
      }
      const def = schema[name];
      if (typeof raw === "string" && raw.startsWith("$")) {
        const varName = raw.slice(1);
        if (!(varName in variables)) {
          errors.push({ code: "template-unknown-variable", where, message: `prop "${name}" references unknown variable "${varName}"` });
          continue;
        }
        if (variables[varName].type !== def.type) {
          errors.push({ code: "template-variable-type", where, message: `variable "${varName}" is ${variables[varName].type}, prop "${name}" wants ${def.type}` });
          continue;
        }
        resolved[name] = variables[varName].default;
        continue;
      }
      if (!valueMatchesType(def.type, raw)) {
        errors.push({ code: "template-prop-type", where, message: `prop "${name}" must be ${def.type}` });
        continue;
      }
      resolved[name] = raw;
    }

    let motion = null;
    if (track.motion !== undefined) {
      if (!track.motion || typeof track.motion !== "object" || Array.isArray(track.motion)) {
        errors.push({ code: "template-motion", where, message: "track.motion must be an object" });
      } else {
        motion = {};
        for (const edge of ["in", "out"]) {
          const slot = track.motion[edge];
          if (slot === undefined) continue;
          if (!slot || typeof slot !== "object" || typeof slot.id !== "string" || !SLUG.test(slot.id)) {
            errors.push({ code: "template-motion", where: `${where}.motion.${edge}`, message: "motion entry needs an id" });
            continue;
          }
          const mitem = findItem(registry, slot.id);
          if (!mitem || mitem.kind !== "motion") {
            errors.push({ code: "template-unknown-motion", where: `${where}.motion.${edge}`, message: `motion "${slot.id}" is not in the local registry` });
            continue;
          }
          if (!isInt(slot.frames) || slot.frames < 1 || slot.frames > track.out - track.in) {
            errors.push({ code: "template-motion-frames", where: `${where}.motion.${edge}`, message: "frames must satisfy 1 <= frames <= track length" });
            continue;
          }
          motion[edge] = { id: slot.id, frames: slot.frames };
        }
        for (const extra of Object.keys(track.motion)) {
          if (extra !== "in" && extra !== "out") {
            errors.push({ code: "template-motion", where: `${where}.motion`, message: `unknown motion slot "${extra}"` });
          }
        }
      }
    }

    out.push({
      index,
      component: track.component,
      in: track.in,
      out: track.out,
      props: resolved,
      motion,
    });
  });
  return out;
}

function validateAudio(audio, { frames, errors }) {
  if (audio === undefined) return null;
  const where = "audio";
  if (!audio || typeof audio !== "object" || Array.isArray(audio)) {
    errors.push({ code: "template-audio", where, message: "audio must be an object" });
    return null;
  }
  if (!AUDIO_MODES.has(audio.mode)) {
    errors.push({ code: "template-audio-mode", where: `${where}.mode`, message: `unsupported audio mode ${JSON.stringify(audio.mode)} (only "procedural" is local-only)` });
    return null;
  }
  if (!isInt(audio.sampleRate) || !SAMPLE_RATES.has(audio.sampleRate)) {
    errors.push({ code: "template-audio-sampling", where: `${where}.sampleRate`, message: "sampleRate must be 44100, 48000 or 96000" });
    return null;
  }
  if (!Array.isArray(audio.cuts)) {
    errors.push({ code: "template-audio-cuts", where: `${where}.cuts`, message: "cuts must be an array of frame numbers" });
    return null;
  }
  let last = -1;
  for (const [i, cut] of audio.cuts.entries()) {
    // A cut at frame F places its transient onset one frame later (F + 1), so
    // the cut must leave at least one frame inside the clip.
    if (!isInt(cut) || cut < 0 || cut >= frames - 1) {
      const bound = frames >= 2 ? `[0, ${frames - 2}]` : "none (clip is one frame)";
      errors.push({ code: "template-audio-cuts", where: `${where}.cuts[${i}]`, message: `cut must be an integer frame in ${bound} so its 1-frame-post-cut transient fits` });
      return null;
    }
    if (cut <= last) {
      errors.push({ code: "template-audio-cuts", where: `${where}.cuts[${i}]`, message: "cuts must be strictly increasing" });
      return null;
    }
    last = cut;
  }
  const t = audio.targets;
  if (!t || typeof t !== "object" ||
      typeof t.integratedLufs !== "number" || !Number.isFinite(t.integratedLufs) ||
      typeof t.truePeakDbtp !== "number" || !Number.isFinite(t.truePeakDbtp) ||
      typeof t.toleranceLu !== "number" || !(t.toleranceLu > 0)) {
    errors.push({ code: "template-audio-targets", where: `${where}.targets`, message: "targets need integratedLufs, truePeakDbtp and a positive toleranceLu" });
    return null;
  }
  for (const layer of ["bed", "hit"]) {
    if (audio[layer] === undefined) continue;
    const l = audio[layer];
    if (!l || typeof l !== "object" || l.type !== LAYER_TYPES[layer]) {
      errors.push({ code: "template-audio-layer", where: `${where}.${layer}`, message: `${layer} must be an object with type "${LAYER_TYPES[layer]}"` });
      continue;
    }
    if (!isInt(l.seed)) {
      errors.push({ code: "template-audio-layer", where: `${where}.${layer}.seed`, message: "seeded layers need an integer seed" });
    }
    if (l.gain !== undefined && (typeof l.gain !== "number" || !Number.isFinite(l.gain) || l.gain <= 0)) {
      errors.push({ code: "template-audio-layer", where: `${where}.${layer}.gain`, message: "gain must be a positive number" });
    }
  }
  return {
    mode: "procedural",
    sampleRate: audio.sampleRate,
    cuts: audio.cuts.slice(),
    targets: { integratedLufs: t.integratedLufs, truePeakDbtp: t.truePeakDbtp, toleranceLu: t.toleranceLu },
    bed: audio.bed ?? null,
    hit: audio.hit ?? null,
  };
}

/** Validate an editable template document against the contract. */
export function validateTemplate(doc, { registry, templateDir = null }) {
  const errors = [];
  const err = (code, where, message) => errors.push({ code, where, message });
  if (!doc || typeof doc !== "object" || Array.isArray(doc)) {
    err("template-shape", "$", "template must be a JSON object");
    return { ok: false, errors, template: null };
  }
  if (doc.contract !== CONTRACT) err("template-contract", "contract", `contract must be ${CONTRACT}`);
  if (typeof doc.id !== "string" || !SLUG.test(doc.id)) {
    err("template-id", "id", "id must be a slug");
  } else if (templateDir && path.basename(path.resolve(templateDir)) !== doc.id) {
    err("template-id-dir", "id", `template id "${doc.id}" must match its directory name "${path.basename(path.resolve(templateDir))}"`);
  }
  if (doc.title !== undefined && typeof doc.title !== "string") err("template-title", "title", "title must be a string");

  const canvas = doc.canvas;
  let width = 0, height = 0, fps = 0;
  if (!canvas || typeof canvas !== "object") {
    err("template-canvas", "canvas", "canvas must be an object");
  } else {
    if (!isInt(canvas.width) || canvas.width < 1 || canvas.width > 16384) err("template-canvas", "canvas.width", "width must be an integer in [1, 16384]");
    else width = canvas.width;
    if (!isInt(canvas.height) || canvas.height < 1 || canvas.height > 16384) err("template-canvas", "canvas.height", "height must be an integer in [1, 16384]");
    else height = canvas.height;
    if (!isInt(canvas.fps) || canvas.fps < 1 || canvas.fps > 240) err("template-canvas", "canvas.fps", "fps must be an integer in [1, 240]");
    else fps = canvas.fps;
  }
  const frames = doc.frames;
  if (!isInt(frames) || frames < 1 || (fps > 0 && frames > fps * 3600)) {
    err("template-frames", "frames", "frames must be a positive integer (max one hour)");
  }

  const tl = doc.timeline;
  if (!tl || typeof tl !== "object" || Array.isArray(tl)) {
    err("template-timeline", "timeline", "timeline must be declared: { paused: true, driver: \"host-seek\" }");
  } else {
    if (tl.paused !== true) err("template-timeline-not-paused", "timeline.paused", "the timeline must be paused; the host seeks it frame by frame");
    if (tl.driver !== "host-seek") err("template-timeline-driver", "timeline.driver", "timeline.driver must be \"host-seek\"");
  }

  const variables = validateVariables(doc.variables, errors);
  const tracks = validateTracks(doc.tracks ?? [], { registry, variables, frames: isInt(frames) ? frames : 0, errors });
  const audio = validateAudio(doc.audio, { frames: isInt(frames) ? frames : 0, errors });

  const ok = errors.length === 0;
  const template = ok ? {
    contract: CONTRACT,
    id: doc.id,
    title: doc.title ?? doc.id,
    width, height, fps, frames,
    duration: frames / fps,
    variables, tracks, audio,
  } : null;
  return { ok, errors, template };
}

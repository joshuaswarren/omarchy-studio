// Isolated mount probe: one child process per (component, props) check.
//
// Runs the component alone — its own process, its own module instance, no
// sibling components — with the non-deterministic globals poisoned so that a
// single call to Date.now(), new Date(), performance.now(), Math.random() or a
// timer fails loudly instead of producing a different frame on the next render.
// Then it seeks the same probe frames along different paths (direct, forward
// from 0, backward from the last frame, revisited after a far seek) on fresh
// mounts and reports any drift in the component's state.
//
// Reads a JSON spec on stdin, writes a JSON result on stdout.
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

function installToxins() {
  const restore = [];
  const set = (obj, key, value) => {
    restore.push([obj, key, Object.getOwnPropertyDescriptor(obj, key)]);
    obj[key] = value;
  };
  const refused = (name) => () => {
    throw new Error(`poisoned global: ${name} is banned by the paused-timeline contract`);
  };

  const RealDate = globalThis.Date;
  const PoisonDate = new Proxy(RealDate, {
    construct() {
      throw new Error("poisoned global: new Date() is banned by the paused-timeline contract");
    },
    apply() {
      throw new Error("poisoned global: Date() is banned by the paused-timeline contract");
    },
    get(target, prop, receiver) {
      if (prop === "now") return refused("Date.now");
      return Reflect.get(target, prop, receiver);
    },
  });
  set(globalThis, "Date", PoisonDate);
  set(Math, "random", refused("Math.random"));
  if (globalThis.performance) set(globalThis.performance, "now", refused("performance.now"));
  if (process["hrtime"]) set(process, "hrtime", refused("process.hrtime"));
  for (const name of [
    "setTimeout", "setInterval", "setImmediate", "requestAnimationFrame", "requestIdleCallback",
    "fetch", "XMLHttpRequest", "WebSocket", "EventSource", "localStorage", "sessionStorage", "indexedDB",
  ]) {
    set(globalThis, name, refused(name));
  }

  const consoleCalls = [];
  for (const method of ["log", "info", "warn", "error", "debug"]) {
    set(console, method, (...args) => {
      consoleCalls.push(`${method}: ${args.map(String).join(" ").slice(0, 200)}`);
    });
  }
  return {
    restore: () => {
      for (const [obj, key, desc] of restore.reverse()) {
        if (desc === undefined) delete obj[key];
        else Object.defineProperty(obj, key, desc);
      }
    },
    consoleCalls,
  };
}

/** Canonical JSON snapshot; throws on NaN/Infinity/undefined/function/circular. */
function snapshot(value, where) {
  if (value === undefined) throw new Error(`state is undefined at ${where}`);
  const json = JSON.stringify(value, (key, v) => {
    if (typeof v === "number" && !Number.isFinite(v)) {
      throw new Error(`non-finite number at ${where} (key "${key}")`);
    }
    if (typeof v === "function" || typeof v === "symbol" || typeof v === "bigint") {
      throw new Error(`non-JSON value (${typeof v}) at ${where} (key "${key}")`);
    }
    return v;
  });
  if (json === undefined) throw new Error(`state is not JSON-serializable at ${where}`);
  return json;
}

function mid(a, b) {
  return Math.floor((a + b) / 2);
}

async function main() {
  const spec = JSON.parse(readFileSync(0, "utf8"));
  const { module: modulePath, componentId, props, ctx, frames } = spec;
  const failures = [];
  const result = { ok: false, component: componentId, probes: frames.length, failures, consoleCalls: 0 };
  const toxins = installToxins();
  try {
    const mod = await import(pathToFileURL(modulePath).href);
    if (!mod.meta || mod.meta.id !== componentId) {
      failures.push({ kind: "meta", message: `module meta.id ${JSON.stringify(mod.meta?.id)} does not match registry id "${componentId}"` });
    }
    if (typeof mod.create !== "function") {
      failures.push({ kind: "api", message: "module does not export create(props, ctx)" });
      return result;
    }
    const make = () => {
      const inst = mod.create({ ...props }, { ...ctx });
      if (!inst || typeof inst.stateAt !== "function") {
        throw new Error("create() must return { stateAt(t) }");
      }
      return inst;
    };
    const lastFrame = ctx.durationFrames - 1;
    const mountA = make();
    const mountB = make();

    for (const frame of frames) {
      const t = frame / ctx.fps;
      const directA = snapshot(mountA.stateAt(t), `mountA stateAt(frame ${frame})`);
      const directB = snapshot(mountB.stateAt(t), `mountB stateAt(frame ${frame})`);
      if (directA !== directB) {
        failures.push({
          kind: "repeatability",
          frame,
          message: `two independent mounts disagree at frame ${frame}`,
        });
      }
      // forward path: seek 0 -> mid -> frame on a fresh mount
      const fwd = make();
      const fwdPath = frame === 0 ? [0] : [0, mid(0, frame), frame];
      for (const step of fwdPath) fwd.stateAt(step / ctx.fps);
      const fwdState = snapshot(fwd.stateAt(t), `forward stateAt(frame ${frame})`);
      if (fwdState !== directA) {
        failures.push({
          kind: "seek-path-invariance",
          path: fwdPath,
          frame,
          message: `forward seek path ${JSON.stringify(fwdPath)} differs from direct seek at frame ${frame}`,
        });
      }
      // backward path: last frame -> mid -> frame on a fresh mount
      const bwd = make();
      const bwdPath = frame === lastFrame ? [lastFrame] : [lastFrame, mid(lastFrame, frame), frame];
      for (const step of bwdPath) bwd.stateAt(step / ctx.fps);
      const bwdState = snapshot(bwd.stateAt(t), `backward stateAt(frame ${frame})`);
      if (bwdState !== directA) {
        failures.push({
          kind: "seek-path-invariance",
          path: bwdPath,
          frame,
          message: `backward seek path ${JSON.stringify(bwdPath)} differs from direct seek at frame ${frame}`,
        });
      }
      // revisit: jump to the far end, then back to the frame on the same mount
      mountA.stateAt(lastFrame / ctx.fps);
      const revisit = snapshot(mountA.stateAt(t), `revisit stateAt(frame ${frame})`);
      if (revisit !== directA) {
        failures.push({
          kind: "revisit",
          frame,
          message: `state changed when frame ${frame} was revisited after a far seek`,
        });
      }
    }
    result.ok = failures.length === 0;
    return result;
  } catch (err) {
    failures.push({ kind: "error", message: err && err.message ? err.message : String(err) });
    result.ok = false;
    return result;
  } finally {
    result.consoleCalls = toxins.consoleCalls.length;
    toxins.restore();
  }
}

const out = await main();
process.stdout.write(JSON.stringify(out) + "\n");

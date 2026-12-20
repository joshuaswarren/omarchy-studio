// Local component/motion registry manifest.
//
// The manifest is the whole catalog: it is read from disk next to the motion
// tree it describes, never from a URL. Every item pins the sha256 of its file
// (`registry lock` writes them) so a drifted component is caught before it
// renders. Remote URLs, telemetry switches and shared/remote registries are
// rejected outright.
import { createHash } from "node:crypto";
import { existsSync, readFileSync, realpathSync, statSync, writeFileSync } from "node:fs";
import path from "node:path";

export const SLUG = /^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$/;
export const KINDS = new Set(["component", "motion"]);
export const PROP_TYPES = new Set(["string", "number", "color", "boolean"]);
export const COLOR = /^#[0-9a-fA-F]{6}$/;

export function sha256File(file) {
  return createHash("sha256").update(readFileSync(file)).digest("hex");
}

export function isLocalString(value) {
  return !/(?:https?:\/\/|^\s*\/\/)/i.test(value);
}

/** Every string in a JSON value with its JSON path, for locality sweeps. */
function walkStrings(value, at, out) {
  if (typeof value === "string") {
    out.push([at, value]);
  } else if (Array.isArray(value)) {
    value.forEach((v, i) => walkStrings(v, `${at}[${i}]`, out));
  } else if (value && typeof value === "object") {
    for (const [k, v] of Object.entries(value)) walkStrings(v, `${at}.${k}`, out);
  }
  return out;
}

function safeResolve(rootReal, relPath) {
  if (typeof relPath !== "string" || relPath.length === 0) {
    return { error: "item path must be a non-empty string" };
  }
  if (path.isAbsolute(relPath)) {
    return { error: "item path must be relative to the registry root" };
  }
  const segments = relPath.split(/[\\/]/);
  if (segments.some((s) => s === "..")) {
    return { error: "item path must not escape the registry root" };
  }
  const abs = path.resolve(rootReal, relPath);
  if (!existsSync(abs)) return { error: `item file does not exist: ${relPath}` };
  const real = realpathSync(abs);
  if (real !== rootReal && !real.startsWith(rootReal + path.sep)) {
    return { error: `item file resolves outside the registry root: ${relPath}` };
  }
  if (!statSync(real).isFile()) return { error: `item path is not a file: ${relPath}` };
  return { abs: real };
}

function checkProps(props, where, errors) {
  if (!props || typeof props !== "object" || Array.isArray(props)) {
    errors.push({ code: "registry-props", message: `${where}: props must be an object` });
    return;
  }
  for (const [name, def] of Object.entries(props)) {
    const at = `${where}.props.${name}`;
    if (!SLUG.test(name)) {
      errors.push({ code: "registry-prop-name", message: `${at}: prop name must be a slug` });
      continue;
    }
    if (!def || typeof def !== "object") {
      errors.push({ code: "registry-prop-def", message: `${at}: prop definition must be an object` });
      continue;
    }
    if (!PROP_TYPES.has(def.type)) {
      errors.push({ code: "registry-prop-type", message: `${at}: unknown prop type ${JSON.stringify(def.type)}` });
      continue;
    }
    if (!("default" in def)) {
      errors.push({ code: "registry-prop-default", message: `${at}: prop needs a default` });
      continue;
    }
    const ok =
      def.type === "string" ? typeof def.default === "string" :
      def.type === "number" ? typeof def.default === "number" && Number.isFinite(def.default) :
      def.type === "boolean" ? typeof def.default === "boolean" :
      typeof def.default === "string" && COLOR.test(def.default);
    if (!ok) {
      errors.push({ code: "registry-prop-default", message: `${at}: default does not match type ${def.type}` });
    }
  }
}

/** Check a registry manifest and resolve its items. */
export function checkRegistry(registryPath) {
  const registryAbs = path.resolve(registryPath);
  const root = path.dirname(registryAbs);
  const errors = [];
  let doc;
  try {
    doc = JSON.parse(readFileSync(registryAbs, "utf8"));
  } catch (err) {
    return { ok: false, registry: registryAbs, root, errors: [{ code: "registry-json", message: String(err.message) }], items: [] };
  }
  const rootReal = realpathSync(root);
  if (!doc || typeof doc !== "object" || Array.isArray(doc)) {
    errors.push({ code: "registry-shape", message: "registry manifest must be a JSON object" });
    return { ok: false, registry: registryAbs, root: rootReal, errors, items: [] };
  }
  if (doc.manifest !== 1) errors.push({ code: "registry-version", message: "registry.manifest must be 1" });
  if (doc.localOnly !== true) errors.push({ code: "registry-not-local-only", message: "registry.localOnly must be true (no shared or remote catalogs)" });
  if (doc.telemetry !== false) errors.push({ code: "registry-telemetry", message: "registry.telemetry must be false" });
  if (typeof doc.name !== "string" || doc.name.length === 0) errors.push({ code: "registry-name", message: "registry.name must be a non-empty string" });
  for (const [at, value] of walkStrings(doc, "$", [])) {
    if (!isLocalString(value)) {
      errors.push({ code: "registry-remote-url", message: `${at}: remote URLs are not allowed in a local registry (${value})` });
    }
  }
  const items = [];
  const seen = new Set();
  if (!Array.isArray(doc.items) || doc.items.length === 0) {
    errors.push({ code: "registry-items", message: "registry.items must be a non-empty array" });
  } else {
    doc.items.forEach((item, idx) => {
      const where = `items[${idx}]`;
      if (!item || typeof item !== "object") {
        errors.push({ code: "registry-item", message: `${where}: item must be an object` });
        return;
      }
      const id = item.id;
      if (typeof id !== "string" || !SLUG.test(id)) {
        errors.push({ code: "registry-item-id", message: `${where}: id must be a slug (${JSON.stringify(id)})` });
        return;
      }
      if (seen.has(id)) errors.push({ code: "registry-duplicate-id", message: `${where}: duplicate item id "${id}"` });
      seen.add(id);
      if (!KINDS.has(item.kind)) {
        errors.push({ code: "registry-item-kind", message: `${where} (${id}): kind must be component or motion` });
      }
      if (typeof item.summary !== "string" || item.summary.length === 0) {
        errors.push({ code: "registry-item-summary", message: `${where} (${id}): summary is required` });
      }
      const resolved = safeResolve(rootReal, item.path);
      if (resolved.error) {
        errors.push({ code: "registry-item-path", message: `${where} (${id}): ${resolved.error}` });
      }
      if (item.kind === "component" && item.props !== undefined) checkProps(item.props, `${where} (${id})`, errors);
      if (typeof item.sha256 !== "string" || !/^[0-9a-f]{64}$/.test(item.sha256)) {
        errors.push({ code: "registry-unpinned", message: `${where} (${id}): sha256 missing; run \`motion registry lock\`` });
      } else if (resolved.abs) {
        const actual = sha256File(resolved.abs);
        if (actual !== item.sha256) {
          errors.push({ code: "registry-sha-mismatch", message: `${where} (${id}): sha256 mismatch — ${item.path} changed; run \`motion registry lock\`` });
        }
      }
      if (resolved.abs) {
        items.push({
          id, kind: item.kind, relPath: item.path, abs: resolved.abs,
          summary: item.summary, props: item.props ?? {}, sha256: item.sha256 ?? null,
        });
      }
    });
  }
  return { ok: errors.length === 0, registry: registryAbs, root: rootReal, errors, items, doc };
}

/** Rewrite every item's sha256 from disk; returns the number changed. */
export function lockRegistry(registryPath) {
  const registryAbs = path.resolve(registryPath);
  const rootReal = realpathSync(path.dirname(registryAbs));
  const doc = JSON.parse(readFileSync(registryAbs, "utf8"));
  let changed = 0;
  for (const item of doc.items ?? []) {
    const resolved = safeResolve(rootReal, item.path);
    if (resolved.error) continue;
    const digest = sha256File(resolved.abs);
    if (item.sha256 !== digest) {
      item.sha256 = digest;
      changed++;
    }
  }
  writeFileSync(registryAbs, JSON.stringify(doc, null, 2) + "\n");
  return changed;
}

/** Find a registry item by id. */
export function findItem(registry, id) {
  return registry.items.find((it) => it.id === id) ?? null;
}

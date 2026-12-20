// Pass 1 of the visual component QA gate: mechanical lint, code-region only.
//
// The rules describe the paused-timeline contract: a motion component answers
// stateAt(t) as a pure function of t. It may not read the wall clock, draw an
// unseeded random number, start its own timers, reach the network, persist
// state, or eval. Each rule is grepped only over executable code (script
// bodies, inline handlers, module source with comments and strings blanked) —
// prose, comments and string literals may say "Date.now" freely.
import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import {
  extractCodeRegions,
  lineColAt,
  remoteResourceRefs,
  scrubJs,
} from "./code-regions.mjs";

export const CODE_RULES = [
  {
    id: "no-wall-clock",
    message: "wall-clock reads make a paused timeline non-deterministic; seek t comes from the host",
    pattern:
      /\bDate\s*\.\s*now\b|\bnew\s+Date\b|(?<![.\w$])Date\s*\(|\bperformance\s*\.\s*now\b|\bprocess\s*\.\s*hrtime\b/g,
  },
  {
    id: "no-unseeded-random",
    message: "Math.random() cannot be seeded; use the seeded PRNG in lib/random.mjs",
    pattern: /\bMath\s*\.\s*random\b/g,
  },
  {
    id: "no-ambient-timers",
    message: "the host drives time by seeking; a component must not schedule its own timers",
    pattern:
      /\b(?:setTimeout|setInterval|setImmediate|requestAnimationFrame|requestIdleCallback)\b/g,
  },
  {
    id: "no-network",
    message: "templates and components are local-only: no network calls or beacons",
    pattern:
      /\b(?:fetch|XMLHttpRequest|WebSocket|EventSource|RTCPeerConnection|WebTransport|importScripts)\b|\bsendBeacon\b|\bnew\s+Image\b/g,
  },
  {
    id: "no-eval",
    message: "dynamic code evaluation defeats the deterministic contract",
    pattern: /\beval\s*\(|\bnew\s+Function\b|\bFunction\s*\(/g,
  },
  {
    id: "no-persistent-state",
    message: "browser storage leaks state between renders; the timeline must be pure",
    pattern: /\b(?:localStorage|sessionStorage|indexedDB)\b/g,
  },
];

const REMOTE_URL = /^\s*(?:https?:)?\/\//i;

function scanCode(code, rule, file, toSourceIndex) {
  const findings = [];
  rule.pattern.lastIndex = 0;
  let m;
  while ((m = rule.pattern.exec(code)) !== null) {
    findings.push({
      file,
      index: toSourceIndex(m.index),
      rule: rule.id,
      match: m[0],
      message: rule.message,
      scope: "code",
    });
  }
  return findings;
}

function finalize(source, findings) {
  const out = findings.map((f) => {
    const { line, column } = lineColAt(source, f.index);
    return {
      file: f.file,
      line,
      column,
      rule: f.rule,
      match: f.match,
      message: f.message,
      scope: f.scope,
    };
  });
  out.sort((a, b) => a.line - b.line || a.column - b.column || a.rule.localeCompare(b.rule));
  return out;
}

function dedupe(findings) {
  // Overlapping patterns (e.g. `new Date` also matching `Date(`) collapse to the
  // earliest span so one call site is one finding.
  const sorted = findings.slice().sort((a, b) => a.index - b.index);
  const kept = [];
  for (const f of sorted) {
    const prev = kept[kept.length - 1];
    if (prev && f.index < prev.index + prev.match.length) continue;
    kept.push(f);
  }
  return kept;
}

/** Lint one file. Returns findings sorted by position. */
export function lintFile(file, { text = null } = {}) {
  const source = text ?? readFileSync(file, "utf8");
  const ext = path.extname(file).toLowerCase();
  const raw = [];

  if (ext === ".html" || ext === ".htm") {
    const regions = extractCodeRegions(source);
    for (const region of regions) {
      if (region.kind === "script-src") {
        if (REMOTE_URL.test(region.text)) {
          raw.push({
            file, index: region.start, rule: "no-remote-resource",
            match: region.text, message: "script src must be local: no remote script loads",
            scope: "document",
          });
        }
        continue;
      }
      const scrubbed = scrubJs(region.text);
      for (const rule of CODE_RULES) {
        raw.push(...scanCode(scrubbed, rule, file, (i) => region.start + i));
      }
    }
    for (const ref of remoteResourceRefs(source)) {
      raw.push({
        file, index: ref.start, rule: "no-remote-resource",
        match: ref.text, message: `remote resource load (${ref.attr}); templates are local-only`,
        scope: "document",
      });
    }
  } else if (ext === ".mjs" || ext === ".js") {
    const scrubbed = scrubJs(source);
    for (const rule of CODE_RULES) {
      raw.push(...scanCode(scrubbed, rule, file, (i) => i));
    }
  } else {
    return [];
  }
  return finalize(source, dedupe(raw));
}

/** Recursively expand directories into the lintable files below them. */
export function expandPaths(paths) {
  const out = [];
  for (const p of paths) {
    const st = statSync(p);
    if (!st.isDirectory()) {
      out.push(p);
      continue;
    }
    const stack = [p];
    while (stack.length) {
      const dir = stack.pop();
      for (const entry of readdirSync(dir).sort()) {
        const full = path.join(dir, entry);
        const est = statSync(full);
        if (est.isDirectory()) stack.push(full);
        else if ([".html", ".htm", ".mjs", ".js"].includes(path.extname(full).toLowerCase())) {
          out.push(full);
        }
      }
    }
  }
  return out.sort();
}

/** Lint every file under the given paths. */
export function lintPaths(paths) {
  const findings = [];
  const files = expandPaths(paths);
  for (const file of files) findings.push(...lintFile(file));
  return { ok: findings.length === 0, files: files.length, findings };
}

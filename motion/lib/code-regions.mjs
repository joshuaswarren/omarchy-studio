// Code-region extraction: the mechanical lint only greps CODE, never prose.
//
// A motion template is an editable HTML document plus JS modules. Its text
// content, HTML comments, JS comments and string literals are documentation or
// copy and may legitimately mention "Date.now" or "Math.random"; executable
// code may not call them. This module splits a document into the regions that
// are actually executed (script bodies, inline handlers) and blanks out
// comments and string literals inside JavaScript while keeping template-literal
// `${...}` expressions, so a grep hit is always a real call site.

const SCRIPT_JS_TYPES = new Set([
  "",
  "module",
  "text/javascript",
  "application/javascript",
  "text/ecmascript",
  "application/ecmascript",
]);

/** Blank out JS comments and string-literal text, preserving offsets/newlines. */
export function scrubJs(source) {
  const out = source.split("");
  const n = source.length;
  const blank = (from, to) => {
    for (let k = from; k < to; k++) {
      if (out[k] !== "\n") out[k] = " ";
    }
  };
  // prev: last significant token; regexAllowed() mirrors JS's parser hint.
  let prev = null;
  const templateStack = []; // brace depth of each open `${...}` expression
  let i = 0;

  const regexAllowed = () => {
    if (prev === null) return true;
    if (prev.type === "value") return false;
    if (prev.type === "word") {
      return [
        "return", "typeof", "case", "in", "of", "instanceof", "new", "delete",
        "void", "throw", "else", "do", "await", "yield",
      ].includes(prev.word);
    }
    return true;
  };

  const scanTemplateText = (from) => {
    let j = from;
    while (j < n) {
      if (source[j] === "\\") {
        j += 2;
        continue;
      }
      if (source[j] === "`") break;
      if (source[j] === "$" && source[j + 1] === "{") break;
      j++;
    }
    blank(from, Math.min(n, j));
    return j;
  };

  while (i < n) {
    const ch = source[i];

    if (ch === "/" && source[i + 1] === "/") {
      let j = i + 2;
      while (j < n && source[j] !== "\n") j++;
      blank(i, j);
      i = j;
      continue;
    }
    if (ch === "/" && source[i + 1] === "*") {
      let j = i + 2;
      while (j < n && !(source[j] === "*" && source[j + 1] === "/")) j++;
      j = Math.min(n, j + 2);
      blank(i, j);
      i = j;
      continue;
    }
    if (ch === '"' || ch === "'") {
      let j = i + 1;
      while (j < n && source[j] !== ch && source[j] !== "\n") {
        if (source[j] === "\\") j++;
        j++;
      }
      blank(i + 1, Math.min(n, j));
      i = Math.min(n, j + 1);
      prev = { type: "value" };
      continue;
    }
    if (ch === "`") {
      const j = scanTemplateText(i + 1);
      if (j >= n) {
        i = n;
        break;
      }
      if (source[j] === "`") {
        i = j + 1;
        prev = { type: "value" };
        continue;
      }
      // `${` opens a real expression: keep scanning it as code.
      templateStack.push(0);
      i = j + 2;
      prev = null;
      continue;
    }
    if (templateStack.length > 0 && ch === "}") {
      const depth = templateStack[templateStack.length - 1];
      if (depth === 0) {
        templateStack.pop();
        const j = scanTemplateText(i + 1);
        if (j >= n) {
          i = n;
          break;
        }
        if (source[j] === "`") {
          i = j + 1;
          prev = { type: "value" };
          continue;
        }
        templateStack.push(0);
        i = j + 2;
        prev = null;
        continue;
      }
      templateStack[templateStack.length - 1] = depth - 1;
      prev = { type: "value" };
      i++;
      continue;
    }
    if (templateStack.length > 0 && ch === "{") {
      templateStack[templateStack.length - 1] += 1;
      prev = { type: "op" };
      i++;
      continue;
    }
    if (ch === "/") {
      if (regexAllowed()) {
        let j = i + 1;
        let inClass = false;
        let closed = false;
        while (j < n) {
          const c = source[j];
          if (c === "\\") {
            j += 2;
            continue;
          }
          if (c === "\n") break;
          if (inClass) {
            if (c === "]") inClass = false;
          } else if (c === "[") {
            inClass = true;
          } else if (c === "/") {
            closed = true;
            break;
          }
          j++;
        }
        if (closed) {
          blank(i + 1, j);
          let k = j + 1;
          while (k < n && /[a-z]/i.test(source[k])) k++;
          i = k;
          prev = { type: "value" };
          continue;
        }
      }
      prev = { type: "op" };
      i++;
      continue;
    }
    if (/[A-Za-z_$]/.test(ch)) {
      let j = i;
      while (j < n && /[A-Za-z0-9_$]/.test(source[j])) j++;
      prev = { type: "word", word: source.slice(i, j) };
      i = j;
      continue;
    }
    if (/[0-9]/.test(ch)) {
      let j = i;
      while (j < n && /[0-9a-fA-F_xXoObBn.]/.test(source[j])) j++;
      prev = { type: "value" };
      i = j;
      continue;
    }
    if (ch === ")" || ch === "]" || ch === "}") {
      prev = { type: "value" };
      i++;
      continue;
    }
    if (ch === " " || ch === "\t" || ch === "\r" || ch === "\n") {
      i++;
      continue;
    }
    prev = { type: "op" };
    i++;
  }
  return out.join("");
}

/** 1-based line and column for a character offset. */
export function lineColAt(source, index) {
  let line = 1;
  let last = -1;
  for (let k = 0; k < index && k < source.length; k++) {
    if (source[k] === "\n") {
      line++;
      last = k;
    }
  }
  return { line, column: index - last };
}

function rangesOf(source, re, group = 0) {
  const ranges = [];
  re.lastIndex = 0;
  let m;
  while ((m = re.exec(source)) !== null) {
    const start = group === 0 ? m.index : m.index + m[0].indexOf(m[group]);
    ranges.push([start, start + m[group].length]);
  }
  return ranges;
}

function inRanges(ranges, index) {
  for (const [a, b] of ranges) if (index >= a && index < b) return true;
  return false;
}

function attrValue(attrs, name) {
  const re = new RegExp(`\\b${name}\\s*=\\s*(?:"([^"]*)"|'([^']*)'|([^\\s>]+))`, "i");
  const m = re.exec(attrs);
  if (!m) return null;
  return m[1] ?? m[2] ?? m[3];
}

function attrValueOffset(attrs, name) {
  const re = new RegExp(`\\b${name}\\s*=\\s*(?:"([^"]*)"|'([^']*)'|([^\\s>]+))`, "i");
  const m = re.exec(attrs);
  if (!m) return -1;
  const quote = m[1] !== undefined ? 1 : m[2] !== undefined ? 2 : 3;
  const raw = m[quote];
  return m.index + m[0].indexOf(raw);
}

/**
 * Code regions of an HTML document: executable `<script>` bodies (not JSON /
 * importmap / template scripts) and inline `on*=` handlers. Offsets index into
 * the original document so findings carry exact line numbers.
 */
export function extractCodeRegions(html) {
  const regions = [];
  const scriptRanges = [];
  const commentRanges = rangesOf(html, /<!--[\s\S]*?-->/g);
  const re = /<script\b([^>]*)>([\s\S]*?)<\/script\s*>/gi;
  let m;
  while ((m = re.exec(html)) !== null) {
    if (inRanges(commentRanges, m.index)) continue;
    const attrs = m[1];
    const body = m[2];
    const bodyStart = m.index + m[0].indexOf(">") + 1;
    scriptRanges.push([m.index, m.index + m[0].length]);
    const typeAttr = attrValue(attrs, "type");
    const type = (typeAttr ?? "").trim().toLowerCase();
    const src = attrValue(attrs, "src");
    if (src !== null) {
      const off = m.index + 1 + attrValueOffset(attrs, "src");
      regions.push({ kind: "script-src", text: src, start: off });
    }
    if (!SCRIPT_JS_TYPES.has(type)) continue;
    if (body.trim().length > 0) regions.push({ kind: "script", text: body, start: bodyStart });
  }

  const handlerRe = /\bon[a-z][a-z0-9-]*\s*=\s*(?:"([^"]*)"|'([^']*)')/gi;
  while ((m = handlerRe.exec(html)) !== null) {
    if (inRanges(scriptRanges, m.index) || inRanges(commentRanges, m.index)) continue;
    const value = m[1] !== undefined ? m[1] : m[2];
    const valueStart = m.index + m[0].indexOf(value);
    regions.push({ kind: "handler", text: value, start: valueStart });
  }
  regions.sort((a, b) => a.start - b.start);
  return regions;
}

/**
 * Remote resource loads in an HTML document: loading attributes on elements
 * and url()/@import inside style blocks or inline style attributes. Text
 * content, comments and <a href> navigations are not resource loads.
 */
export function remoteResourceRefs(html) {
  const refs = [];
  const commentRanges = rangesOf(html, /<!--[\s\S]*?-->/g);
  const loading = {
    script: ["src"],
    link: ["href"],
    img: ["src"],
    iframe: ["src"],
    audio: ["src"],
    video: ["src", "poster"],
    source: ["src"],
    track: ["src"],
    embed: ["src"],
    object: ["data"],
    input: ["src"],
  };
  const tagRe = /<([a-zA-Z][a-zA-Z0-9-]*)\b([^>]*)>/g;
  let m;
  while ((m = tagRe.exec(html)) !== null) {
    if (inRanges(commentRanges, m.index)) continue;
    const tag = m[1].toLowerCase();
    const attrs = m[2];
    const attrsStart = m.index + 1 + tag.length;
    for (const name of loading[tag] ?? []) {
      const value = attrValue(attrs, name);
      if (value === null) continue;
      if (/^\s*(https?:)?\/\//i.test(value)) {
        const off = attrsStart + attrValueOffset(attrs, name);
        refs.push({ start: off, text: value, attr: `${tag}[${name}]` });
      }
    }
    // inline style="... url(http..." loads resources too
    const style = attrValue(attrs, "style");
    if (style !== null && /url\(\s*["']?\s*(https?:)?\/\//i.test(style)) {
      const off = attrsStart + attrValueOffset(attrs, "style");
      refs.push({ start: off, text: style, attr: `${tag}[style]` });
    }
  }
  const styleRe = /<style\b[^>]*>([\s\S]*?)<\/style\s*>/gi;
  while ((m = styleRe.exec(html)) !== null) {
    if (inRanges(commentRanges, m.index)) continue;
    const body = m[1];
    const bodyStart = m.index + m[0].indexOf(">") + 1;
    const loadRe = /(?:url\(\s*["']?\s*(?<url>(?:https?:)?\/\/[^"')\s]+))|(?:@import\s+(?:url\(\s*)?["']?(?<imp>(?:https?:)?\/\/[^"')\s;]+))/gi;
    let lm;
    while ((lm = loadRe.exec(body)) !== null) {
      const target = lm.groups?.url ?? lm.groups?.imp ?? lm[0];
      const rel = target.search(/https?:|^\/\//i);
      refs.push({ start: bodyStart + lm.index + Math.max(0, rel), text: target, attr: "style-block" });
    }
  }
  refs.sort((a, b) => a.start - b.start);
  return refs;
}

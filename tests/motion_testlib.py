"""Shared helpers for the motion/* tests (registry, contract, lint, QA, SFX).

Every test drives the real CLI (motion/cli.mjs) through Node, so the suite
exercises the same entry point a creator or a render host runs.
"""
import hashlib
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOTION = ROOT / "motion"
CLI = MOTION / "cli.mjs"
DEFAULT_TEMPLATE = MOTION / "templates" / "studio-recap"
NODE = shutil.which("node")


def require_node():
    if not NODE:
        raise unittest.SkipTest("node is not installed; motion tests need Node >= 22")


def run_cli(*args, timeout=180):
    require_node()
    return subprocess.run(
        [NODE, str(CLI), *[str(a) for a in args]],
        cwd=ROOT, capture_output=True, text=True, timeout=timeout,
    )


def run_json(*args, timeout=180):
    proc = run_cli(*args, "--json", timeout=timeout)
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise AssertionError(
            f"CLI did not print JSON (rc={proc.returncode}):\n"
            f"stdout={proc.stdout[:2000]}\nstderr={proc.stderr[:2000]}"
        )
    return proc.returncode, payload


def write_registry(root, items):
    """Write registry.json with sha256 pinned from the files on disk."""
    root = Path(root)
    out = []
    for item in items:
        item = dict(item)
        item.setdefault("kind", "component")
        item.setdefault("summary", f"{item['id']} fixture")
        f = root / item["path"]
        if f.is_file():
            item["sha256"] = hashlib.sha256(f.read_bytes()).hexdigest()
        else:
            item["sha256"] = "0" * 64
        out.append(item)
    reg = {
        "manifest": 1,
        "name": "motion-fixture",
        "localOnly": True,
        "telemetry": False,
        "items": out,
    }
    reg_path = root / "registry.json"
    reg_path.write_text(json.dumps(reg, indent=2) + "\n")
    return reg_path


def write_module(root, name, source, kind="component", props=None):
    sub = "components" if kind == "component" else "motions"
    d = Path(root) / sub
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.mjs").write_text(source)
    item = {"id": name, "kind": kind, "path": f"{sub}/{name}.mjs"}
    if props:
        item["props"] = props
    return item


GOOD_COMPONENT = """\
export const meta = { id: "%(id)s", kind: "component" };
export function create(props, ctx) {
  return {
    stateAt(t) {
      return {
        elements: {
          root: { opacity: 1, translateY: 0, scale: 1 },
          label: { text: String(props.label ?? ""), opacity: Math.min(1, t) },
        },
      };
    },
  };
}
"""

FADE_MOTION = """\
export const meta = { id: "%(id)s" };
export function apply(state, presence) {
  const p = Math.max(0, Math.min(1, presence));
  return { ...state, elements: { ...state.elements, root: { ...state.elements.root, opacity: (state.elements.root.opacity ?? 1) * p } } };
}
"""


def write_template(root, template_id, doc):
    d = Path(root) / "templates" / template_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "template.json").write_text(json.dumps(doc, indent=2) + "\n")
    return d


def base_template(template_id="tpl", **overrides):
    doc = {
        "contract": 1,
        "id": template_id,
        "title": "fixture",
        "canvas": {"width": 1920, "height": 1080, "fps": 30},
        "frames": 60,
        "timeline": {"paused": True, "driver": "host-seek"},
        "variables": {},
        "tracks": [{"component": "box", "in": 0, "out": 60, "props": {}}],
    }
    doc.update(overrides)
    return doc


def box_tree(tmp, props=None, component_source=None, template_overrides=None):
    """A minimal registry + template rooted in tmp. Returns (root, registry, template_dir)."""
    root = Path(tmp)
    src = component_source or (GOOD_COMPONENT % {"id": "box"})
    item = write_module(root, "box", src, props=props)
    reg = write_registry(root, [item])
    toc = base_template(**{**(template_overrides or {})})
    tdir = write_template(root, toc["id"], toc)
    return root, reg, tdir


def copy_default_template(tmp, mutate=None):
    """Copy studio-recap into tmp (dir name must match the template id)."""
    dest = Path(tmp) / "studio-recap"
    shutil.copytree(DEFAULT_TEMPLATE, dest)
    tpl = dest / "template.json"
    doc = json.loads(tpl.read_text())
    if mutate:
        mutate(doc)
    tpl.write_text(json.dumps(doc, indent=2) + "\n")
    return dest

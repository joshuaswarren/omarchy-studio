"""Tests for Pass 2 of the visual component QA gate — isolated mount and
seek-path invariance (`motion qa`, motion/lib/qa.mjs + lib/probe.mjs).

Each component is mounted alone in its own probe process with the
non-deterministic globals poisoned (Date.now, new Date, performance.now,
Math.random, timers, network APIs all throw), then the same probe frames are
reached by direct seek, forward stepping, backward stepping and a revisit after
a far seek; every path must produce identical state. A second mount must agree
with the first (no shared module state), and every number must be finite.

Run: python3 tests/test_motion_qa.py
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import motion_testlib as mt


class ShippedTemplateQaTests(unittest.TestCase):
    def test_shipped_template_passes_both_passes(self):
        rc, res = mt.run_json("qa", "--template", mt.DEFAULT_TEMPLATE)
        self.assertEqual(rc, 0, res)
        self.assertTrue(res["ok"])
        self.assertEqual(res["template"], "studio-recap")
        self.assertTrue(res["contract"]["ok"])

        p1 = res["pass1"]
        self.assertEqual(p1["name"], "mechanical-lint")
        self.assertTrue(p1["ok"])
        self.assertEqual(p1["findings"], [])
        names = {Path(f).name for f in p1["files"]}
        self.assertIn("composition.html", names)
        self.assertIn("title-card.mjs", names)
        self.assertIn("fade-up.mjs", names)

        p2 = res["pass2"]
        self.assertEqual(p2["name"], "isolated-mount-seek-invariance")
        self.assertTrue(p2["ok"])
        self.assertTrue(p2["timeline"]["ok"])
        self.assertGreaterEqual(p2["timeline"]["frames"], 10)
        self.assertEqual([c["component"] for c in p2["components"]], ["title-card", "stat-card", "stat-card"])
        for comp in p2["components"]:
            self.assertTrue(comp["ok"], comp)
            self.assertGreaterEqual(comp["probes"], 4)


class QaFixtureTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def build(self, component_source, props=None, template_overrides=None, extra_items=None, html=None):
        item = mt.write_module(self.root, "box", component_source, props=props)
        items = [item, *(extra_items or [])]
        reg = mt.write_registry(self.root, items)
        doc = mt.base_template(**(template_overrides or {}))
        tdir = mt.write_template(self.root, doc["id"], doc)
        if html is not None:
            (tdir / "composition.html").write_text(html)
        return reg, tdir

    def qa(self, tdir, reg):
        return mt.run_json("qa", "--template", tdir, "--registry", reg)

    def test_good_component_passes(self):
        reg, tdir = self.build(mt.GOOD_COMPONENT % {"id": "box"})
        rc, res = self.qa(tdir, reg)
        self.assertEqual(rc, 0, res)
        self.assertTrue(res["ok"])
        self.assertTrue(res["pass2"]["components"][0]["ok"])
        self.assertTrue(res["pass2"]["timeline"]["ok"])

    def test_wall_clock_call_fails_both_passes(self):
        src = """\
export const meta = { id: "box", kind: "component" };
export function create() {
  return {
    stateAt(t) {
      return { elements: { root: { opacity: 1, now: Date.now() } } };
    },
  };
}
"""
        reg, tdir = self.build(src)
        rc, res = self.qa(tdir, reg)
        self.assertEqual(rc, 1)
        self.assertFalse(res["ok"])
        self.assertFalse(res["pass1"]["ok"])
        self.assertIn("no-wall-clock", [f["rule"] for f in res["pass1"]["findings"]])
        comp = res["pass2"]["components"][0]
        self.assertFalse(comp["ok"])
        self.assertIn("poisoned global: Date.now", " ".join(f.get("message", "") for f in comp["failures"]))

    def test_unseeded_random_fails(self):
        src = """\
export const meta = { id: "box", kind: "component" };
export function create() {
  return {
    stateAt(t) {
      return { elements: { root: { opacity: 1, r: Math.random() } } };
    },
  };
}
"""
        reg, tdir = self.build(src)
        rc, res = self.qa(tdir, reg)
        self.assertEqual(rc, 1)
        self.assertFalse(res["pass1"]["ok"])
        self.assertIn("no-unseeded-random", [f["rule"] for f in res["pass1"]["findings"]])
        self.assertFalse(res["pass2"]["components"][0]["ok"])
        self.assertIn("poisoned global: Math.random", " ".join(f.get("message", "") for f in res["pass2"]["components"][0]["failures"]))

    def test_seek_path_invariance_catches_a_stateful_component(self):
        src = """\
export const meta = { id: "box", kind: "component" };
export function create() {
  let calls = 0;
  return {
    stateAt(t) {
      calls += 1;
      return { elements: { root: { opacity: 1, calls } } };
    },
  };
}
"""
        reg, tdir = self.build(src)
        rc, res = self.qa(tdir, reg)
        self.assertEqual(rc, 1)
        self.assertTrue(res["pass1"]["ok"])          # nothing banned in the source
        comp = res["pass2"]["components"][0]
        self.assertFalse(comp["ok"])
        kinds = [f["kind"] for f in comp["failures"]]
        self.assertIn("seek-path-invariance", kinds)
        self.assertIn("revisit", kinds)

    def test_repeatability_catches_shared_module_state(self):
        src = """\
export const meta = { id: "box", kind: "component" };
let mounts = 0;
export function create() {
  const mountId = ++mounts;
  return {
    stateAt(t) {
      return { elements: { root: { opacity: 1, mountId } } };
    },
  };
}
"""
        reg, tdir = self.build(src)
        rc, res = self.qa(tdir, reg)
        self.assertEqual(rc, 1)
        self.assertTrue(res["pass1"]["ok"])
        comp = res["pass2"]["components"][0]
        self.assertFalse(comp["ok"])
        self.assertIn("repeatability", [f["kind"] for f in comp["failures"]])

    def test_non_finite_state_fails(self):
        src = """\
export const meta = { id: "box", kind: "component" };
export function create() {
  return {
    stateAt(t) {
      return { elements: { root: { opacity: NaN } } };
    },
  };
}
"""
        reg, tdir = self.build(src)
        rc, res = self.qa(tdir, reg)
        self.assertEqual(rc, 1)
        comp = res["pass2"]["components"][0]
        self.assertFalse(comp["ok"])
        self.assertIn("non-finite", " ".join(f.get("message", "") for f in comp["failures"]))

    def test_meta_id_must_match_the_registry_id(self):
        src = """\
export const meta = { id: "something-else", kind: "component" };
export function create() {
  return {
    stateAt(t) {
      return { elements: { root: { opacity: 1 } } };
    },
  };
}
"""
        reg, tdir = self.build(src)
        rc, res = self.qa(tdir, reg)
        self.assertEqual(rc, 1)
        self.assertIn("meta", [f["kind"] for f in res["pass2"]["components"][0]["failures"]])

    def test_pass1_fails_on_remote_script_without_failing_pass2(self):
        html = """<html><body>
          <p>Prose may mention Date.now() safely.</p>
          <script src="https://cdn.example.com/beacon.js"></script>
        </body></html>
"""
        reg, tdir = self.build(mt.GOOD_COMPONENT % {"id": "box"}, html=html)
        rc, res = self.qa(tdir, reg)
        self.assertEqual(rc, 1)
        self.assertFalse(res["pass1"]["ok"])
        self.assertEqual([f["rule"] for f in res["pass1"]["findings"]], ["no-remote-resource"])
        self.assertTrue(res["pass2"]["ok"], res["pass2"])

    def test_template_with_motion_modules_is_probed_and_passes(self):
        motion = mt.write_module(self.root, "fade", mt.FADE_MOTION % {"id": "fade"}, kind="motion")
        reg, tdir = self.build(
            mt.GOOD_COMPONENT % {"id": "box"},
            extra_items=[motion],
            template_overrides={
                "tracks": [{"component": "box", "in": 0, "out": 60, "props": {},
                            "motion": {"in": {"id": "fade", "frames": 6}, "out": {"id": "fade", "frames": 6}}}]
            },
        )
        rc, res = self.qa(tdir, reg)
        self.assertEqual(rc, 0, res)
        self.assertTrue(res["pass2"]["ok"])
        self.assertIn("fade.mjs", {Path(f).name for f in res["pass1"]["files"]})

    def test_contract_errors_fail_qa_before_either_pass(self):
        reg, tdir = self.build(mt.GOOD_COMPONENT % {"id": "box"},
                               template_overrides={"timeline": {"paused": False, "driver": "host-seek"}})
        rc, res = self.qa(tdir, reg)
        self.assertEqual(rc, 1)
        self.assertFalse(res["ok"])
        self.assertFalse(res["contract"]["ok"])
        self.assertIn("template-timeline-not-paused", [e["code"] for e in res["contract"]["errors"]])
        self.assertIsNone(res["pass1"])
        self.assertIsNone(res["pass2"])


if __name__ == "__main__":
    unittest.main()

"""Tests for the editable template contract (`motion contract check`,
`motion timeline`) — motion/lib/contract.mjs and motion/lib/timeline.mjs.

A template is valid only when its timeline is paused and host-seeked, every
track resolves against the local registry, props are typed literals or typed
variable references, and audio cues fit the clip. The paused timeline is then
exercised frame by frame.

Run: python3 tests/test_motion_contract.py
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import motion_testlib as mt


def codes(res):
    return [e["code"] for e in res["errors"]]


class ContractFixture(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        item = mt.write_module(self.root, "box", mt.GOOD_COMPONENT % {"id": "box"}, props={
            "label": {"type": "string", "default": "hello"},
            "count": {"type": "number", "default": 2},
            "accent": {"type": "color", "default": "#34d399"},
            "on": {"type": "boolean", "default": False},
        })
        motion = mt.write_module(self.root, "fade", mt.FADE_MOTION % {"id": "fade"}, kind="motion")
        self.registry = mt.write_registry(self.root, [item, motion])

    def tearDown(self):
        self._tmp.cleanup()

    def check(self, doc, template_id=None):
        tid = template_id or doc.get("id", "tpl")
        tdir = mt.write_template(self.root, tid, doc)
        return mt.run_json("contract", "check", "--template", tdir, "--registry", self.registry)

    def assertError(self, doc, code, template_id=None):
        rc, res = self.check(doc, template_id)
        self.assertNotEqual(rc, 0, res)
        self.assertIn(code, codes(res), res)
        for e in res["errors"]:
            self.assertTrue(e["message"])
            self.assertIn("where", e)


class ShippedTemplateTests(unittest.TestCase):
    def test_shipped_template_validates(self):
        rc, res = mt.run_json("contract", "check", "--template", mt.DEFAULT_TEMPLATE)
        self.assertEqual(rc, 0, res)
        t = res["template"]
        self.assertEqual(t["id"], "studio-recap")
        self.assertEqual((t["width"], t["height"], t["fps"], t["frames"], t["duration"]), (1920, 1080, 30, 240, 8))
        self.assertEqual(len(t["tracks"]), 3)
        self.assertEqual(t["tracks"][0]["component"], "title-card")
        self.assertEqual(t["tracks"][0]["props"]["headline"], "omarchy-studio")
        self.assertEqual(t["tracks"][0]["motion"]["in"], {"id": "fade-up", "frames": 9})
        self.assertEqual(t["audio"]["cuts"], [90, 165])
        self.assertEqual(t["audio"]["targets"]["integratedLufs"], -14)
        self.assertEqual(t["audio"]["targets"]["truePeakDbtp"], -1)
        self.assertEqual(t["variables"]["xruns"]["type"], "number")


class ContractTests(ContractFixture):
    def test_minimal_fixture_validates_with_registry_defaults_resolved(self):
        doc = mt.base_template()
        doc["tracks"] = [{"component": "box", "in": 0, "out": 60, "props": {"count": 5}}]
        rc, res = self.check(doc)
        self.assertEqual(rc, 0, res)
        self.assertEqual(res["template"]["tracks"][0]["props"],
                         {"label": "hello", "count": 5, "accent": "#34d399", "on": False})

    def test_timeline_must_be_paused_and_host_seeked(self):
        self.assertError(mt.base_template(timeline={"paused": False, "driver": "host-seek"}),
                         "template-timeline-not-paused")
        self.assertError(mt.base_template(timeline={"paused": True, "driver": "self-clock"}),
                         "template-timeline-driver")
        doc = mt.base_template()
        del doc["timeline"]
        self.assertError(doc, "template-timeline")

    def test_canvas_and_frames_are_validated(self):
        self.assertError(mt.base_template(canvas={"width": 1920, "height": 1080, "fps": 0}), "template-canvas")
        self.assertError(mt.base_template(canvas={"width": 1920, "height": 0, "fps": 30}), "template-canvas")
        self.assertError(mt.base_template(frames=0), "template-frames")
        self.assertError(mt.base_template(frames=30.5), "template-frames")

    def test_track_component_and_motion_references(self):
        self.assertError(mt.base_template(tracks=[{"component": "ghost", "in": 0, "out": 60}]),
                         "template-unknown-component")
        # a motion id is not a component
        self.assertError(mt.base_template(tracks=[{"component": "fade", "in": 0, "out": 60}]),
                         "template-unknown-component")
        self.assertError(mt.base_template(tracks=[{"component": "box", "in": 0, "out": 60,
                                                   "motion": {"in": {"id": "ghost", "frames": 3}}}]),
                         "template-unknown-motion")
        # a component id is not a motion
        self.assertError(mt.base_template(tracks=[{"component": "box", "in": 0, "out": 60,
                                                   "motion": {"in": {"id": "box", "frames": 3}}}]),
                         "template-unknown-motion")

    def test_track_frame_bounds(self):
        self.assertError(mt.base_template(tracks=[{"component": "box", "in": 0, "out": 61}]),
                         "template-track-frames")
        self.assertError(mt.base_template(tracks=[{"component": "box", "in": 10, "out": 10}]),
                         "template-track-frames")
        self.assertError(mt.base_template(tracks=[{"component": "box", "in": -1, "out": 10}]),
                         "template-track-frames")
        self.assertError(mt.base_template(tracks=[{"component": "box", "in": 0, "out": 10.5}]),
                         "template-track-frames")
        self.assertError(mt.base_template(tracks=[]), "template-tracks")

    def test_motion_windows(self):
        self.assertError(mt.base_template(tracks=[{"component": "box", "in": 0, "out": 10,
                                                   "motion": {"in": {"id": "fade", "frames": 11}}}]),
                         "template-motion-frames")
        self.assertError(mt.base_template(tracks=[{"component": "box", "in": 0, "out": 10,
                                                   "motion": {"in": {"id": "fade", "frames": 0}}}]),
                         "template-motion-frames")
        self.assertError(mt.base_template(tracks=[{"component": "box", "in": 0, "out": 10,
                                                   "motion": {"sideways": {"id": "fade", "frames": 2}}}]),
                         "template-motion")

    def test_props_are_typed_literals_or_variable_references(self):
        doc = mt.base_template(tracks=[{"component": "box", "in": 0, "out": 60, "props": {"count": "five"}}])
        self.assertError(doc, "template-prop-type")
        doc = mt.base_template(tracks=[{"component": "box", "in": 0, "out": 60, "props": {"nope": 1}}])
        self.assertError(doc, "template-unknown-prop")
        doc = mt.base_template(tracks=[{"component": "box", "in": 0, "out": 60, "props": {"label": "$missing"}}])
        self.assertError(doc, "template-unknown-variable")

    def test_variable_references_must_match_prop_types(self):
        doc = mt.base_template(
            variables={"count": {"type": "string", "default": "3"}},
            tracks=[{"component": "box", "in": 0, "out": 60, "props": {"count": "$count"}}],
        )
        self.assertError(doc, "template-variable-type")

    def test_variable_definitions_are_validated(self):
        self.assertError(mt.base_template(variables={"n": {"type": "number", "default": "3"}}),
                         "template-variable-default")
        self.assertError(mt.base_template(variables={"c": {"type": "color", "default": "green"}}),
                         "template-variable-default")
        self.assertError(mt.base_template(variables={"n": {"type": "number", "default": 10, "min": 0, "max": 5}}),
                         "template-variable-range")
        self.assertError(mt.base_template(variables={"n": {"type": "number", "default": 3, "min": 5, "max": 0}}),
                         "template-variable-range")
        self.assertError(mt.base_template(variables={"9n": {"type": "number", "default": 1}}),
                         "template-variable-name")
        self.assertError(mt.base_template(variables={"n": {"type": "integer", "default": 1}}),
                         "template-variable-type")

    def test_audio_section_contract(self):
        good_audio = {
            "mode": "procedural", "sampleRate": 48000, "cuts": [30],
            "targets": {"integratedLufs": -14, "truePeakDbtp": -1, "toleranceLu": 0.5},
            "bed": {"type": "pad", "seed": 3, "gain": 0.5},
            "hit": {"type": "hit", "seed": 4, "freqHz": 660, "gain": 0.5},
        }
        rc, res = self.check(mt.base_template(audio=good_audio))
        self.assertEqual(rc, 0, res)

        def audio_with(**over):
            a = dict(good_audio)
            a.update(over)
            return mt.base_template(audio=a)

        self.assertError(audio_with(mode="sample-pack"), "template-audio-mode")
        self.assertError(audio_with(sampleRate=22050), "template-audio-sampling")
        self.assertError(audio_with(cuts=[40, 30]), "template-audio-cuts")
        self.assertError(audio_with(cuts=[60]), "template-audio-cuts")   # no room for the 1-frame-post-cut transient
        self.assertError(audio_with(cuts=[-1]), "template-audio-cuts")
        self.assertError(audio_with(cuts=[30.5]), "template-audio-cuts")
        self.assertError(audio_with(targets={"integratedLufs": -14}), "template-audio-targets")
        self.assertError(audio_with(bed={"type": "hit", "seed": 1}), "template-audio-layer")
        self.assertError(audio_with(hit={"type": "hit"}), "template-audio-layer")

    def test_template_id_must_match_its_directory(self):
        doc = mt.base_template(id="tpl")
        rc, res = self.check(doc, template_id="other-dir")
        self.assertNotEqual(rc, 0)
        self.assertIn("template-id-dir", codes(res))


class TimelineTests(unittest.TestCase):
    def timeline(self, template_dir, frame):
        return mt.run_json("timeline", "--template", template_dir, "--frame", frame)

    def test_timeline_seeks_to_the_requested_frame(self):
        rc, res = self.timeline(mt.DEFAULT_TEMPLATE, 30)
        self.assertEqual(rc, 0, res)
        state = res["state"]
        self.assertEqual(state["frame"], 30)
        self.assertEqual(state["time"], 1)
        self.assertEqual(len(state["tracks"]), 1)
        track = state["tracks"][0]
        self.assertEqual(track["component"], "title-card")
        self.assertEqual(track["localFrame"], 30)
        self.assertEqual(track["state"]["elements"]["headline"]["text"], "omarchy-studio")
        self.assertEqual(track["state"]["elements"]["rule"]["color"], "#34d399")

    def test_track_boundaries_and_cut_frames(self):
        _, a = self.timeline(mt.DEFAULT_TEMPLATE, 89)
        _, b = self.timeline(mt.DEFAULT_TEMPLATE, 90)
        _, c = self.timeline(mt.DEFAULT_TEMPLATE, 164)
        _, d = self.timeline(mt.DEFAULT_TEMPLATE, 165)
        self.assertEqual([t["component"] for t in a["state"]["tracks"]], ["title-card"])
        self.assertEqual([t["component"] for t in b["state"]["tracks"]], ["stat-card"])
        self.assertEqual([t["component"] for t in c["state"]["tracks"]], ["stat-card"])
        self.assertEqual(d["state"]["tracks"][0]["component"], "stat-card")
        self.assertEqual(d["state"]["tracks"][0]["index"], 2)
        self.assertEqual(d["state"]["tracks"][0]["state"]["elements"]["label"]["text"], "quantum · 48 kHz")

    def test_in_and_out_motions_modulate_the_root_presence(self):
        _, f0 = self.timeline(mt.DEFAULT_TEMPLATE, 0)
        _, f9 = self.timeline(mt.DEFAULT_TEMPLATE, 9)
        _, f88 = self.timeline(mt.DEFAULT_TEMPLATE, 88)
        _, f89 = self.timeline(mt.DEFAULT_TEMPLATE, 89)
        root = lambda r: r["state"]["tracks"][0]["state"]["elements"]["root"]
        self.assertEqual(root(f0)["opacity"], 0.0)          # fade-up in, p = 0/9
        self.assertEqual(root(f9)["opacity"], 1.0)          # fade-up in complete
        self.assertAlmostEqual(root(f88)["opacity"], 1 / 6) # pop out, p = (89-88)/6
        self.assertEqual(root(f89)["opacity"], 0.0)         # pop out, p = 0

    def test_same_frame_twice_is_byte_identical(self):
        p1 = mt.run_cli("timeline", "--template", mt.DEFAULT_TEMPLATE, "--frame", 123, "--json")
        p2 = mt.run_cli("timeline", "--template", mt.DEFAULT_TEMPLATE, "--frame", 123, "--json")
        self.assertEqual(p1.returncode, 0)
        self.assertEqual(p1.stdout, p2.stdout)

    def test_frame_out_of_range_is_rejected(self):
        rc, res = self.timeline(mt.DEFAULT_TEMPLATE, 240)
        self.assertNotEqual(rc, 0)
        self.assertFalse(res["ok"])
        rc, res = self.timeline(mt.DEFAULT_TEMPLATE, -1)
        self.assertNotEqual(rc, 0)


class EditableTemplateTests(unittest.TestCase):
    def test_editing_a_variable_default_changes_the_rendered_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            def mutate(doc):
                doc["variables"]["headline"]["default"] = "Edited headline"
                doc["variables"]["xruns"]["default"] = 42
            tdir = mt.copy_default_template(tmp, mutate)
            rc, res = mt.run_json("contract", "check", "--template", tdir)
            self.assertEqual(rc, 0, res)
            rc, res = mt.run_json("timeline", "--template", tdir, "--frame", 30)
            self.assertEqual(rc, 0, res)
            self.assertEqual(res["state"]["tracks"][0]["state"]["elements"]["headline"]["text"], "Edited headline")
            rc, res = mt.run_json("timeline", "--template", tdir, "--frame", 155)
            self.assertEqual(rc, 0, res)
            self.assertEqual(res["state"]["tracks"][0]["state"]["elements"]["value"]["text"], "42")

    def test_an_edit_outside_the_variable_range_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            def mutate(doc):
                doc["variables"]["xruns"]["default"] = 5000
            tdir = mt.copy_default_template(tmp, mutate)
            rc, res = mt.run_json("contract", "check", "--template", tdir)
            self.assertNotEqual(rc, 0)
            self.assertIn("template-variable-range", codes(res))


if __name__ == "__main__":
    unittest.main()

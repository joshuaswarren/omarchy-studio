"""Tests for the local component/motion registry manifest (motion/registry.json
and `motion registry check|lock`): every item is a local file pinned by sha256,
and shared/remote/telemetry manifests are rejected.

Run: python3 tests/test_motion_registry.py   (or pytest -q tests/test_motion_registry.py)
"""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import motion_testlib as mt


class DefaultRegistryTests(unittest.TestCase):
    def test_default_registry_is_valid_and_local_only(self):
        rc, res = mt.run_json("registry", "check")
        self.assertEqual(rc, 0, res)
        self.assertTrue(res["ok"])
        kinds = {item["kind"] for item in res["items"]}
        self.assertEqual(kinds, {"component", "motion"})
        ids = [item["id"] for item in res["items"]]
        for expected in ("title-card", "stat-card", "fade-up", "pop"):
            self.assertIn(expected, ids)

    def test_every_item_is_pinned_to_its_file_hash(self):
        rc, res = mt.run_json("registry", "check")
        self.assertEqual(rc, 0)
        self.assertTrue(res["items"])
        for item in res["items"]:
            abs_path = Path(item["abs"])
            self.assertTrue(abs_path.is_file(), item)
            self.assertTrue(str(abs_path).startswith(str(mt.MOTION) + os.sep))
            self.assertEqual(hashlib.sha256(abs_path.read_bytes()).hexdigest(), item["sha256"])

    def test_manifest_declares_local_only_and_no_telemetry(self):
        doc = json.loads((mt.MOTION / "registry.json").read_text())
        self.assertIs(doc["localOnly"], True)
        self.assertIs(doc["telemetry"], False)
        self.assertEqual(doc["manifest"], 1)

    def test_registry_wide_qa_passes(self):
        rc, res = mt.run_json("qa", "--registry", mt.MOTION / "registry.json")
        self.assertEqual(rc, 0, res)
        self.assertTrue(res["pass1"]["ok"], res["pass1"])
        self.assertTrue(res["pass2"]["ok"], res["pass2"])
        names = [c["component"] for c in res["pass2"]["components"]]
        self.assertIn("title-card", names)
        self.assertIn("stat-card", names)


class RegistryFailureTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.mod = mt.write_module(self.root, "box", mt.GOOD_COMPONENT % {"id": "box"})

    def tearDown(self):
        self._tmp.cleanup()

    def _check(self, items, mutate=None):
        reg = mt.write_registry(self.root, items)
        if mutate:
            doc = json.loads(reg.read_text())
            mutate(doc)
            reg.write_text(json.dumps(doc, indent=2))
        return mt.run_json("registry", "check", "--registry", reg)

    def test_valid_fixture_passes(self):
        rc, res = self._check([self.mod])
        self.assertEqual(rc, 0, res)
        self.assertTrue(res["ok"])

    def test_duplicate_id_fails(self):
        rc, res = self._check([self.mod, dict(self.mod)])
        self.assertNotEqual(rc, 0)
        self.assertIn("registry-duplicate-id", [e["code"] for e in res["errors"]])

    def test_unknown_kind_fails(self):
        bad = dict(self.mod, kind="plugin", id="box2", path=self.mod["path"])
        rc, res = self._check([bad])
        self.assertNotEqual(rc, 0)
        self.assertIn("registry-item-kind", [e["code"] for e in res["errors"]])

    def test_unknown_kind_case_is_rejected(self):
        bad = dict(self.mod, kind="Component")
        rc, res = self._check([bad])
        self.assertNotEqual(rc, 0)
        self.assertIn("registry-item-kind", [e["code"] for e in res["errors"]])

    def test_missing_file_fails(self):
        bad = dict(self.mod, path="components/missing.mjs")
        rc, res = self._check([bad])
        self.assertNotEqual(rc, 0)
        self.assertIn("registry-item-path", [e["code"] for e in res["errors"]])

    def test_path_escape_fails(self):
        outside = self.root.parent / "outside-motion-fixture.mjs"
        outside.write_text("export const meta = { id: 'out' };\n")
        try:
            bad = dict(self.mod, path="../outside-motion-fixture.mjs")
            rc, res = self._check([bad])
            self.assertNotEqual(rc, 0)
            self.assertIn("registry-item-path", [e["code"] for e in res["errors"]])
        finally:
            outside.unlink()

    def test_absolute_path_fails(self):
        bad = dict(self.mod, path=str(self.root / "components" / "box.mjs"))
        rc, res = self._check([bad])
        self.assertNotEqual(rc, 0)
        self.assertIn("registry-item-path", [e["code"] for e in res["errors"]])

    def test_remote_url_in_manifest_fails(self):
        def mutate(doc):
            doc["description"] = "fetched from https://raw.githubusercontent.com/example/registry"
        rc, res = self._check([self.mod], mutate)
        self.assertNotEqual(rc, 0)
        self.assertIn("registry-remote-url", [e["code"] for e in res["errors"]])

    def test_protocol_relative_url_in_item_fails(self):
        def mutate(doc):
            doc["items"][0]["summary"] = "//cdn.example.com/registry"
        rc, res = self._check([self.mod], mutate)
        self.assertNotEqual(rc, 0)
        self.assertIn("registry-remote-url", [e["code"] for e in res["errors"]])

    def test_shared_or_telemetry_manifest_fails(self):
        for field, value, code in (("localOnly", False, "registry-not-local-only"),
                                   ("telemetry", True, "registry-telemetry")):
            with self.subTest(field=field):
                rc, res = self._check([self.mod], lambda doc: doc.__setitem__(field, value))
                self.assertNotEqual(rc, 0)
                self.assertIn(code, [e["code"] for e in res["errors"]])

    def test_unpinned_item_fails(self):
        def mutate(doc):
            doc["items"][0].pop("sha256")
        rc, res = self._check([self.mod], mutate)
        self.assertNotEqual(rc, 0)
        self.assertIn("registry-unpinned", [e["code"] for e in res["errors"]])

    def test_tampered_component_fails_until_lock_rewrites_it(self):
        rc, res = self._check([self.mod])
        self.assertEqual(rc, 0)
        reg = self.root / "registry.json"
        mod = self.root / "components" / "box.mjs"
        mod.write_text(mod.read_text() + "\n// edited after lock\nexport const extra = 1;\n")
        rc, res = mt.run_json("registry", "check", "--registry", reg)
        self.assertNotEqual(rc, 0)
        self.assertIn("registry-sha-mismatch", [e["code"] for e in res["errors"]])
        rc, locked = mt.run_json("registry", "lock", "--registry", reg)
        self.assertEqual(rc, 0)
        self.assertEqual(locked["changed"], 1)
        rc, res = mt.run_json("registry", "check", "--registry", reg)
        self.assertEqual(rc, 0, res)
        self.assertEqual(json.loads(reg.read_text())["items"][0]["sha256"],
                         hashlib.sha256(mod.read_bytes()).hexdigest())

    def test_invalid_json_reports_error(self):
        reg = self.root / "registry.json"
        reg.write_text("{not json")
        rc, res = mt.run_json("registry", "check", "--registry", reg)
        self.assertNotEqual(rc, 0)
        self.assertIn("registry-json", [e["code"] for e in res["errors"]])

    def test_prop_default_type_mismatch_fails(self):
        item = mt.write_module(self.root, "box2", mt.GOOD_COMPONENT % {"id": "box2"},
                               props={"label": {"type": "number", "default": "nope"}})
        rc, res = self._check([item])
        self.assertNotEqual(rc, 0)
        self.assertIn("registry-prop-default", [e["code"] for e in res["errors"]])


class SchemaDocTests(unittest.TestCase):
    def test_schema_documents_parse_and_cover_the_shipped_files(self):
        reg_schema = json.loads((mt.MOTION / "schema" / "registry.schema.json").read_text())
        tpl_schema = json.loads((mt.MOTION / "schema" / "template.schema.json").read_text())
        self.assertIn("$schema", reg_schema)
        self.assertIn("$schema", tpl_schema)
        registry = json.loads((mt.MOTION / "registry.json").read_text())
        template = json.loads((mt.DEFAULT_TEMPLATE / "template.json").read_text())
        for key in reg_schema["required"]:
            self.assertIn(key, registry)
        for key in tpl_schema["required"]:
            self.assertIn(key, template)
        item_required = reg_schema["properties"]["items"]["items"]["required"]
        for item in registry["items"]:
            for key in item_required:
                self.assertIn(key, item)


if __name__ == "__main__":
    unittest.main()

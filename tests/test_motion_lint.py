"""Tests for Pass 1 of the visual component QA gate — the code-region-only
mechanical lint (`motion lint` / lib/lint.mjs + lib/code-regions.mjs).

The lint greps only executable code: <script> bodies (JS types only), inline
on* handlers and .mjs/.js modules with comments and string literals blanked.
Prose, HTML comments, JS comments, string literals and JSON data blocks may
mention Date.now and Math.random freely.

Run: python3 tests/test_motion_lint.py
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import motion_testlib as mt


def rules_of(res):
    return [f["rule"] for f in res["findings"]]


class ShippedTreeTests(unittest.TestCase):
    def test_shipped_template_components_and_motions_are_clean(self):
        rc, res = mt.run_json("lint", mt.MOTION / "templates", mt.MOTION / "components", mt.MOTION / "motions")
        self.assertEqual(rc, 0, res["findings"])
        self.assertTrue(res["ok"])
        self.assertEqual(res["findings"], [])
        self.assertEqual(res["files"], 5)

    def test_shipped_template_html_is_linted_as_a_document(self):
        rc, res = mt.run_json("lint", mt.DEFAULT_TEMPLATE)
        self.assertEqual(rc, 0, res["findings"])
        self.assertEqual(res["files"], 1)

    def test_whole_motion_tree_lints_clean(self):
        rc, res = mt.run_json("lint", mt.MOTION)
        self.assertEqual(rc, 0, res["findings"])
        self.assertGreaterEqual(res["files"], 15)


class CodeRegionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def lint(self, name, content):
        path = self.root / name
        path.write_text(content)
        return mt.run_json("lint", path)

    def test_prose_comments_and_strings_are_not_code(self):
        html = """<!doctype html>
<html><body>
<p>We never call Date.now() or Math.random() here, and never setTimeout either.</p>
<!-- Date.now(); Math.random(); fetch("https://example.com/beacon") -->
<script>
  // Date.now() in a comment must not trip the gate.
  /* Math.random() too */
  const label = "Date.now() is banned";
  const other = 'Math.random()';
  const ok = 1 + 1;
</script>
</body></html>
"""
        rc, res = self.lint("page.html", html)
        self.assertEqual(rc, 0, res["findings"])
        self.assertEqual(res["findings"], [])

    def test_script_body_is_code(self):
        rc, res = self.lint("page.html", "<html><body><script>const t = Date.now();</script></body></html>")
        self.assertEqual(rc, 1)
        self.assertEqual(rules_of(res), ["no-wall-clock"])
        self.assertEqual(res["findings"][0]["scope"], "code")
        self.assertEqual(res["findings"][0]["match"], "Date.now")

    def test_inline_handler_is_code(self):
        rc, res = self.lint("page.html", '<button onclick="Math.random()">go</button>')
        self.assertEqual(rc, 1)
        self.assertEqual(rules_of(res), ["no-unseeded-random"])
        self.assertEqual(res["findings"][0]["scope"], "code")

    def test_template_literal_expression_is_code_but_its_text_is_not(self):
        rc, res = self.lint("expr.mjs", "export const s = `at ${Date.now()} ms`;\n")
        self.assertEqual(rc, 1)
        self.assertEqual(rules_of(res), ["no-wall-clock"])
        rc, res = self.lint("text.mjs", "export const s = `Date.now() in prose`;\n")
        self.assertEqual(rc, 0, res["findings"])

    def test_json_script_blocks_are_data_not_code(self):
        html = '<html><head><script type="application/json">{"note": "Date.now() and Math.random()"}</script></head><body></body></html>'
        rc, res = self.lint("data.html", html)
        self.assertEqual(rc, 0, res["findings"])

    def test_module_script_type_is_code(self):
        html = '<html><body><script type="module">const t = performance.now();</script></body></html>'
        rc, res = self.lint("mod.html", html)
        self.assertEqual(rc, 1)
        self.assertEqual(rules_of(res), ["no-wall-clock"])

    def test_banned_api_table(self):
        cases = [
            ("const t = Date.now();", "no-wall-clock"),
            ("const d = new Date();", "no-wall-clock"),
            ("const d = Date();", "no-wall-clock"),
            ("const t = performance.now();", "no-wall-clock"),
            ("const t = process.hrtime();", "no-wall-clock"),
            ("const r = Math.random();", "no-unseeded-random"),
            ("setTimeout(fn, 10);", "no-ambient-timers"),
            ("setInterval(fn, 10);", "no-ambient-timers"),
            ("requestAnimationFrame(fn);", "no-ambient-timers"),
            ('fetch("/api/telemetry");', "no-network"),
            ('navigator.sendBeacon("/beacon", body);', "no-network"),
            ("const ws = new WebSocket(url);", "no-network"),
            ("const x = new XMLHttpRequest();", "no-network"),
            ("const img = new Image();", "no-network"),
            ("eval(code);", "no-eval"),
            ("localStorage.setItem('k', 'v');", "no-persistent-state"),
        ]
        paths = []
        for idx, (snippet, _rule) in enumerate(cases):
            p = self.root / f"case-{idx}.mjs"
            p.write_text(f"export function f() {{ {snippet} }}\n")
            paths.append(p)
        rc, res = mt.run_json("lint", *paths)
        self.assertEqual(rc, 1)
        by_file = {}
        for f in res["findings"]:
            by_file.setdefault(Path(f["file"]).name, []).append(f["rule"])
        for idx, (snippet, rule) in enumerate(cases):
            with self.subTest(snippet=snippet):
                self.assertIn(rule, by_file.get(f"case-{idx}.mjs", []), res["findings"])

    def test_overlapping_patterns_collapse_to_one_finding(self):
        rc, res = self.lint("one.mjs", "export const t = new Date();\n")
        self.assertEqual(rc, 1)
        self.assertEqual(len(res["findings"]), 1)

    def test_regex_literal_and_division_are_not_code_hits(self):
        src = "export const re = /Date\\.now/;\nexport const x = 10 / 2;\nexport const y = Date.now();\n"
        rc, res = self.lint("mix.mjs", src)
        self.assertEqual(rc, 1)
        self.assertEqual(rules_of(res), ["no-wall-clock"])
        self.assertEqual(res["findings"][0]["line"], 3)

    def test_remote_resource_loads_are_flagged(self):
        cases = [
            '<script src="https://cdn.example.com/app.js"></script>',
            '<img src="https://example.com/pixel.png">',
            '<link rel="stylesheet" href="https://fonts.example.com/css">',
            '<video src="//cdn.example.com/clip.mp4"></video>',
            '<style>@import url("https://fonts.example.com/f.css");</style>',
            '<div style="background-image: url(https://example.com/bg.png)"></div>',
        ]
        paths = []
        for idx, html in enumerate(cases):
            p = self.root / f"remote-{idx}.html"
            p.write_text(f"<html><body>{html}</body></html>")
            paths.append(p)
        rc, res = mt.run_json("lint", *paths)
        self.assertEqual(rc, 1)
        by_file = {}
        for f in res["findings"]:
            by_file.setdefault(Path(f["file"]).name, []).append(f)
        for idx, html in enumerate(cases):
            with self.subTest(html=html):
                found = by_file.get(f"remote-{idx}.html", [])
                self.assertTrue(found, html)
                self.assertEqual(found[0]["rule"], "no-remote-resource")
                self.assertEqual(found[0]["scope"], "document")

    def test_local_resources_and_anchor_links_are_allowed(self):
        html = """<html><body>
          <a href="https://example.com/docs">docs</a>
          <script src="./main.mjs"></script>
          <img src="./frame.png">
          <p>https://example.com in prose is not a resource load</p>
          <!-- <script src="https://cdn.example.com/commented.js"></script> -->
        </body></html>
        """
        rc, res = self.lint("local.html", html)
        self.assertEqual(rc, 0, res["findings"])

    def test_line_and_column_point_at_the_call_site(self):
        html = "<html>\n<body>\n<script>\nconst a = 1;\nconst t = Date.now();\n</script>\n</body>\n</html>\n"
        rc, res = self.lint("lines.html", html)
        self.assertEqual(rc, 1)
        f = res["findings"][0]
        self.assertEqual(f["line"], 5)
        self.assertEqual(f["column"], 11)
        self.assertEqual(Path(f["file"]).name, "lines.html")


if __name__ == "__main__":
    unittest.main()

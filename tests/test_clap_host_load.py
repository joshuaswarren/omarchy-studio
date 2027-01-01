"""The live CLAP host-load verdict, and the committed evidence that rests on it.

The DAWs cannot run in CI, so this checks the scoring that turned their runs into
a verdict (it has to refuse every way a run can look good without the plugin) and
that every committed row still follows from the raw files beside it.
"""
import importlib.util
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "receipts/2026-12-31-clap-host-load"
RECEIPT = ROOT / "receipts/2026-12-31-clap-host-load.md"
TREE_CHECK = EVIDENCE / "tree-check"
HOSTS = ("bitwig", "reaper", "ardour")

spec = importlib.util.spec_from_file_location("verdict", ROOT / "tools/clap-host-load/verdict.py")
assert spec is not None and spec.loader is not None
verdict = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verdict)

MAPS = "# 2026-12-31T00:00:00Z pid=1 comm=daw\n0-1 r-xp 0 0:0 1 /lab/home/.clap/g20host.clap\n"
# what run.sh now writes first: the DAW process tree the mapping must come from
TREE_MAPS = f"# 2026-12-31T09:00:00Z host=reaper daw_pid=1 tree=1,7,8,9\n{MAPS}"


def tone(level, dirty=0, rate=48000, quantum=128, xruns=0):
    return {"rate": rate, "quantum": quantum, "tone_rms_db": level, "windows": 50,
            "dirty_windows": dirty, "probe_xruns": xruns}


class Score(unittest.TestCase):
    def score(self, dry, wet, maps=MAPS):
        return verdict.score(dry, wet, maps, -27.94, 48000, 128)

    def test_a_loaded_plugin_passes(self):
        self.assertEqual(self.score(tone(-15.2), tone(-43.1)), [])

    def test_lookalikes_are_refused(self):
        good = tone(-15.2)
        for name, dry, wet, maps in (
            ("plugin missing, audio dry", good, tone(-15.2), MAPS),
            ("silence", good, tone(-240.0), MAPS),
            ("muted before and after", tone(-240.0), tone(-240.0), MAPS),
            ("right level, .clap never mapped", good, tone(-43.1), "# only the shim: g20host.vst3\n"),
            ("DAW moved the clock", good, tone(-43.1, quantum=1024), MAPS),
            ("mostly gaps", good, tone(-43.1, dirty=26), MAPS),
        ):
            with self.subTest(name):
                self.assertTrue(self.score(dry, wet, maps))

    def test_dropouts_are_reported_apart_from_loading(self):
        gappy = tone(-43.1, dirty=3)
        self.assertEqual(self.score(tone(-15.2), gappy), [])
        self.assertFalse(verdict.dropout_free(tone(-15.2), gappy))
        self.assertFalse(verdict.dropout_free(tone(-15.2, xruns=1)))
        self.assertTrue(verdict.dropout_free(tone(-15.2), tone(-43.1)))

    def test_a_mapping_inside_the_declared_daw_tree_passes(self):
        self.assertEqual(self.score(tone(-15.2), tone(-43.1), maps=TREE_MAPS), [])
        self.assertEqual(verdict.daw_tree(TREE_MAPS), ("reaper", {1, 7, 8, 9}))
        self.assertEqual(verdict.mapped_by(TREE_MAPS), {1: "daw"})

    def test_a_mapping_outside_the_declared_daw_tree_is_refused(self):
        stray = TREE_MAPS.replace("pid=1 comm=daw", "pid=99 comm=leftover").replace("tree=1,7,8,9", "tree=1,7,8")
        why = self.score(tone(-15.2), tone(-43.1), maps=stray)
        self.assertTrue(any("outside the reaper process tree" in w for w in why), why)
        # the same mapping counts once the run declares that process part of its tree
        declared = stray.replace("tree=1,7,8", "tree=1,7,8,99")
        self.assertEqual(self.score(tone(-15.2), tone(-43.1), maps=declared), [])

    def test_a_declared_tree_without_a_mapping_is_refused(self):
        empty = "# 2026-12-31T09:00:00Z host=bitwig daw_pid=5 tree=5,6\n"
        why = self.score(tone(-15.2), tone(-43.1), maps=empty)
        self.assertTrue(any("not mapped" in w for w in why), why)

    def test_an_unreadable_tree_declaration_is_refused_rather_than_read_as_legacy(self):
        # run.sh always writes host=, so a declaration TREE_ROW cannot read is a broken run,
        # not the 2026-12-31 format; scoring it as mapped-by-anyone would reopen the hole
        broken = TREE_MAPS.replace("daw_pid=1 tree=1,7,8,9", "daw_pid= tree=")
        self.assertIsNone(verdict.daw_tree(broken))
        why = self.score(tone(-15.2), tone(-43.1), maps=broken)
        self.assertTrue(any("cannot be read" in w for w in why), why)


class CommittedEvidence(unittest.TestCase):
    rows = {p.stem: json.loads(p.read_text()) for p in sorted(EVIDENCE.glob("*-*-*.json"))}

    def test_every_daw_has_a_passing_timestamped_load(self):
        for host in HOSTS:
            good = [r for r in self.rows.values() if r["host"] == host and r["clap_load"] == "PASS"]
            self.assertTrue(good, host)
            for row in good:
                for key in ("started", "wet_started"):
                    self.assertRegex(row[key], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
                self.assertTrue(row["clap_mapped_by"], host)
                self.assertTrue(row["version"], host)

    def test_rows_follow_from_their_raw_files(self):
        for name, row in self.rows.items():
            with self.subTest(name):
                raw = EVIDENCE / name
                dry, wet = (json.loads((raw / f"{n}.json").read_text()) for n in ("dry", "wet"))
                why = verdict.score(dry, wet, (raw / "maps.txt").read_text(), row["plugin_alone_db"],
                                    row["rate"], int(name.rsplit("-", 1)[1]))
                self.assertEqual(row["clap_load"], "FAIL" if why else "PASS")
                self.assertEqual(row["why"], why)
                self.assertEqual(row["dropout_free"], verdict.dropout_free(dry, wet))

    def test_all_hosts_loaded_the_same_gated_binary(self):
        hashes = {r["clap_sha256"] for r in self.rows.values()}
        self.assertEqual(len(hashes), 1)
        self.assertIn(f"build_sha256={hashes.pop()}", (EVIDENCE / "gate.ok").read_text())

    def test_receipt_states_what_was_measured(self):
        text = RECEIPT.read_text()
        for row in self.rows.values():
            self.assertIn(row["wet_started"], text)
            self.assertIn(f"{row['wet_minus_dry_db']:.2f}", text)
        for host in HOSTS:
            self.assertIn(f"tools/clap-host-load/run.sh {host}", text)

    # the one process each DAW loads plugins in, as the 2026-12-31 runs recorded it
    LOADED_IN = {"reaper": "reaper", "ardour": "luasession", "bitwig": "BitwigPluginHos"}

    def test_committed_evidence_predates_the_daw_tree_line(self):
        # the 2026-12-31 runs scanned all of /proc; the scorer must keep reading them
        for name in self.rows:
            maps = (EVIDENCE / name / "maps.txt").read_text()
            self.assertIsNone(verdict.daw_tree(maps), name)
            self.assertTrue(verdict.mapped_by(maps), name)

    def test_each_run_mapped_the_plugin_in_its_own_daw_process(self):
        # Those runs were scanned whole-/proc, so what shows no leftover engine stood in
        # for a DAW is that every run mapped the plugin in exactly the process that DAW
        # loads plugins in, and no process did so for two runs.
        seen = {}
        for name, row in sorted(self.rows.items()):
            mapped = verdict.mapped_by((EVIDENCE / name / "maps.txt").read_text())
            self.assertEqual(set(mapped.values()), {self.LOADED_IN[row["host"]]}, name)
            for pid in mapped:
                self.assertNotIn(pid, seen, f"{name}: pid {pid} already mapped it for {seen.get(pid)}")
                seen[pid] = name

    def test_no_private_paths_or_names(self):
        for path in [RECEIPT, *EVIDENCE.rglob("*")]:
            if path.is_file():
                self.assertIsNone(re.search(r"/home/\w|worker-|/tmp/g20lab|\b(?:10|192\.168|100)\.\d+\.\d+\.\d+\b",
                                            path.read_text(errors="replace")), path)


class TreeCheck(unittest.TestCase):
    """The final, tree-scoped run.sh run once per DAW after the series, at the one size all
    three passed at: the fix is shown on live hosts, not only on synthetic maps.txt."""
    rows = {p.stem: json.loads(p.read_text()) for p in sorted(TREE_CHECK.glob("*-*-*.json"))}

    def test_every_daw_ran_once_and_mapped_inside_the_tree_it_declared(self):
        series = {r["clap_sha256"] for r in CommittedEvidence.rows.values()}
        self.assertEqual({r["host"] for r in self.rows.values()}, set(HOSTS))
        self.assertEqual(len(self.rows), len(HOSTS))
        for name, row in self.rows.items():
            with self.subTest(name):
                maps = (TREE_CHECK / name / "maps.txt").read_text()
                host, tree = verdict.daw_tree(maps)
                self.assertEqual(host, row["host"])
                mapped = verdict.mapped_by(maps)
                self.assertTrue(mapped, "no mapping row")
                self.assertTrue(set(mapped) <= tree, (mapped, sorted(tree)))
                self.assertEqual(set(mapped.values()), {CommittedEvidence.LOADED_IN[host]})
                self.assertEqual({row["clap_sha256"]}, series)

    def test_rows_follow_from_their_raw_files(self):
        for name, row in self.rows.items():
            with self.subTest(name):
                raw = TREE_CHECK / name
                dry, wet = (json.loads((raw / f"{n}.json").read_text()) for n in ("dry", "wet"))
                why = verdict.score(dry, wet, (raw / "maps.txt").read_text(), row["plugin_alone_db"],
                                    row["rate"], row["quantum"])
                self.assertEqual(row["clap_load"], "FAIL" if why else "PASS")
                self.assertEqual(row["why"], why)
                self.assertEqual(row["dropout_free"], verdict.dropout_free(dry, wet))

    def test_the_check_is_kept_apart_from_the_series_and_stated_in_the_receipt(self):
        text = RECEIPT.read_text()
        for row in self.rows.values():
            self.assertIn(row["wet_started"], text)
        # the series is still exactly its nine runs, scored in the older format
        self.assertEqual(len(list(EVIDENCE.glob("*-*-*.json"))), 9)
        self.assertEqual(len(CommittedEvidence.rows), 9)


if __name__ == "__main__":
    unittest.main()

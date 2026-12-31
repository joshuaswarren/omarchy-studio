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
HOSTS = ("bitwig", "reaper", "ardour")

spec = importlib.util.spec_from_file_location("verdict", ROOT / "tools/clap-host-load/verdict.py")
assert spec is not None and spec.loader is not None
verdict = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verdict)

MAPS = "# 2026-12-31T00:00:00Z pid=1 comm=daw\n0-1 r-xp 0 0:0 1 /lab/home/.clap/g20host.clap\n"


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

    def test_no_private_paths_or_names(self):
        for path in [RECEIPT, *EVIDENCE.rglob("*")]:
            if path.is_file():
                self.assertIsNone(re.search(r"/home/\w|worker-|/tmp/g20lab|\b(?:10|192\.168|100)\.\d+\.\d+\.\d+\b",
                                            path.read_text(errors="replace")), path)


if __name__ == "__main__":
    unittest.main()

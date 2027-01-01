"""Contract test for the REAPER PipeWire low-latency receipt (goal G20).

The measurement itself needs a live PipeWire graph (benchmarks/rtl/reaper_rtl.sh
against the private instance from benchmarks/rtl/reaper/graph.sh), so CI cannot
re-run it. What CI can and must check is that the committed evidence still says
what the receipt claims: REAPER's PipeWire buffer and quantum settings are
recorded, the measured round trip at the 64-sample/48 kHz setting is one
quantum and strictly below the Track-A 6.5 ms budget, and the pass/fail rule
rejects the ways a run could look low-latency without being one.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "receipts/2027-01-01-reaper-pipewire-low-latency"
RESULTS = EVIDENCE / "results.txt"
SETTINGS_BEFORE = EVIDENCE / "quantum-settings-before.txt"
SETTINGS_FORCED = EVIDENCE / "quantum-settings-forced-64.txt"
REAPER_INI = EVIDENCE / "reaper.ini"
GATES = ROOT / "GATES.md"
RECEIPT_DOC = ROOT / "docs/pro-audio/reaper-pipewire-receipt.md"
MATRIX_DOC = ROOT / "docs/pro-audio/verification-matrix.md"

# The Track A target, read back from GATES.md so the test and the gate cannot
# drift apart silently: "< 6.5 ms RTL at 64 samples" (gate A2.3).
def _gates_threshold_ms():
    text = GATES.read_text()
    match = re.search(r"<\s*([\d.]+)\s*ms RTL at 64 samples", text)
    if not match:
        raise AssertionError("GATES.md no longer states the '<N ms RTL at 64 samples' target")
    return float(match.group(1))


THRESHOLD_MS = _gates_threshold_ms()


# --- evidence parsing -------------------------------------------------------

ROW = re.compile(
    r"^(?P<client>\S+) buf=(?P<buf>\d+) run=(?P<run>\S+) secs=(?P<secs>\d+) "
    r"quantum=(?P<quantum>\d+|NA) bsize=(?P<bsize>\d+|NA) srate=(?P<srate>\d+|NA) "
    r"\| (?P<status>\S+) \| rtl_last=(?P<last>\d+|NA) rtl_min=(?P<min>\d+|NA) "
    r"rtl_max=(?P<max>\d+|NA) hits=(?P<hits>\d+|NA) miss=(?P<miss>\d+|NA) \| "
    r"xruns=(?P<xruns>\S+) xrunc=(?P<xrunc>\S+) pw_err=(?P<pwerr>\d+) links=(?P<links>\d+)\s*$"
)


def parse_results(text):
    rows = []
    for line in text.splitlines():
        m = ROW.match(line)
        if m:
            rows.append({k: (v if k == "client" else int(v) if v.isdigit() else v)
                         for k, v in m.groupdict().items()})
    return rows


def metadata_value(text, key):
    """pw-metadata output: update: id:0 key:'clock.quantum' value:'64' type:''."""
    m = re.findall(r"key:'%s' value:'([^']*)'" % re.escape(key), text)
    return m[-1] if m else None


def samples_to_ms(samples, srate):
    return samples * 1000.0 / srate


# --- the low-latency gate ---------------------------------------------------

def evaluate_receipt(results_text, settings_before_text, settings_forced_text,
                     reaper_ini_text, threshold_ms=THRESHOLD_MS):
    """The software-path low-latency rule the receipt claims, over the raw rows.

    Returns the list of violations; an empty list is a pass. A pass requires:
      - REAPER rows at the 64-sample quantum whose client-visible buffer is
        also 64 frames at 48 kHz, each an exact one-quantum reading
        (min == max) strictly below the Track-A budget;
      - the standalone JACK control (vloop) through the same loop reads the
        same one quantum, so the number is the loop's floor, not REAPER's;
      - the PipeWire quantum settings are recorded: the graph defaults before
        the run and the forced-64 dump that set the quantum under test;
      - REAPER's device side is recorded: reaper.ini selects the PipeWire JACK
        shim (linux_audio_mode=0), so REAPER's buffer is the graph quantum;
      - no run reports the client in a different buffer than the graph ran.
    Xrun counts are carried as evidence for the loaded-host context but are not
    part of this software-path latency rule (see the receipt's gates section).
    """
    failures = []
    rows = parse_results(results_text)
    if not rows:
        return ["no parsable result rows in results.txt"]

    reaper64 = [r for r in rows if r["client"] == "reaper" and r["quantum"] == 64]
    if not reaper64:
        failures.append("no REAPER run at the 64-sample quantum")
    ok64 = [r for r in reaper64 if r["status"] == "ok"]
    if not ok64:
        failures.append("no ok REAPER run at the 64-sample quantum")
    for r in ok64:
        tag = f"reaper buf={r['buf']} run={r['run']}"
        if r["bsize"] != 64:
            failures.append(f"{tag}: client buffer {r['bsize']} is not the 64-frame setting")
        if r["srate"] != 48000:
            failures.append(f"{tag}: sample rate {r['srate']} is not the 48 kHz setting")
        if r["min"] == "NA" or r["min"] != r["max"]:
            failures.append(f"{tag}: reading is not exact (rtl_min={r['min']} rtl_max={r['max']})")
            continue
        ms = samples_to_ms(r["max"], 48000)
        if not ms < threshold_ms:
            failures.append(f"{tag}: measured RTL {ms:.3f} ms is not below the "
                            f"{threshold_ms} ms budget")
    vloop64 = [r for r in rows if r["client"] == "vloop" and r["quantum"] == 64
               and r["status"] == "ok" and r["min"] != "NA"]
    if not vloop64 or any(r["min"] != 64 or r["max"] != 64 for r in vloop64):
        failures.append("the vloop control at 64 does not read exactly one quantum; "
                        "the REAPER number would not be the loop floor")
    for r in rows:
        if r["quantum"] not in ("NA",) and r["bsize"] not in ("NA",) \
                and r["quantum"] != r["bsize"]:
            failures.append(f"{r['client']} buf={r['buf']} run={r['run']}: client saw "
                            f"bsize={r['bsize']} while the graph ran quantum={r['quantum']}")

    if metadata_value(settings_before_text, "clock.rate") != "48000":
        failures.append("quantum-settings-before.txt does not record clock.rate 48000")
    if metadata_value(settings_before_text, "clock.force-quantum") is None:
        failures.append("quantum-settings-before.txt does not record clock.force-quantum")
    if metadata_value(settings_before_text, "clock.quantum") is None:
        failures.append("quantum-settings-before.txt does not record the graph quantum")
    if metadata_value(settings_forced_text, "clock.force-quantum") != "64":
        failures.append("quantum-settings-forced-64.txt does not record the forced "
                        "64-sample quantum")
    if "linux_audio_mode=0" not in reaper_ini_text:
        failures.append("reaper.ini does not record REAPER's PipeWire JACK device "
                        "(linux_audio_mode=0)")
    return failures


# --- tests ------------------------------------------------------------------

class CommittedReceiptPasses(unittest.TestCase):
    """The committed 2027-01-01 evidence must pass the low-latency rule."""

    def test_evidence_files_exist(self):
        for path in (RESULTS, SETTINGS_BEFORE, SETTINGS_FORCED, REAPER_INI):
            self.assertTrue(path.is_file(), f"missing receipt evidence: {path}")

    def test_receipt_passes_the_low_latency_gate(self):
        failures = evaluate_receipt(
            RESULTS.read_text(), SETTINGS_BEFORE.read_text(),
            SETTINGS_FORCED.read_text(), REAPER_INI.read_text())
        self.assertEqual(failures, [], "committed receipt fails the low-latency rule")

    def test_reaper_64_frame_reading_is_one_quantum(self):
        rows = [r for r in parse_results(RESULTS.read_text())
                if r["client"] == "reaper" and r["quantum"] == 64 and r["status"] == "ok"]
        self.assertTrue(rows, "no ok REAPER 64-sample run in the committed evidence")
        for r in rows:
            self.assertEqual((r["min"], r["max"]), (64, 64))
            self.assertAlmostEqual(samples_to_ms(64, 48000), 1.333, places=3)

    def test_reported_latency_is_recorded_next_to_the_measured_rtl(self):
        text = (EVIDENCE / "reported-latency.txt").read_text()
        self.assertIn("input_samples=0", text)
        self.assertIn("output_samples=0", text)

    def test_receipt_doc_records_settings_and_measured_value(self):
        doc = RECEIPT_DOC.read_text()
        self.assertIn("## Buffer and quantum settings", doc)
        self.assertIn("2027-01-01-reaper-pipewire-low-latency", doc)
        self.assertIn(f"{samples_to_ms(64, 48000):.3f} ms", doc)
        self.assertIn("clock.force-quantum", doc)
        self.assertIn("linux_audio_mode=0", doc)

    def test_matrix_row_carries_the_re_verification(self):
        self.assertIn("2027-01-01-reaper-pipewire-low-latency", MATRIX_DOC.read_text())


class GateRejectsBadEvidence(unittest.TestCase):
    """Mutants of the committed evidence must fail: the rule is not vacuous.
    The mutants are built from the committed rows themselves, so the checks
    track the real evidence instead of a copy of one line."""

    def setUp(self):
        self.results = RESULTS.read_text()
        self.before = SETTINGS_BEFORE.read_text()
        self.forced = SETTINGS_FORCED.read_text()
        self.ini = REAPER_INI.read_text()
        # an ok REAPER 64-sample row from the committed pass
        rows = [r for r in parse_results(self.results)
                if r["client"] == "reaper" and r["quantum"] == 64 and r["status"] == "ok"]
        self.assertTrue(rows, "committed evidence has no ok REAPER 64-sample row")
        self.row64 = self.results.splitlines()[self._index(rows[0])]

    def _index(self, row):
        marker = (f"{row['client']} buf={row['buf']} run={row['run']} secs={row['secs']} "
                  f"quantum={row['quantum']} bsize={row['bsize']} srate={row['srate']} | "
                  f"{row['status']} | rtl_last={row['last']}")
        for i, line in enumerate(self.results.splitlines()):
            if line.startswith(marker):
                return i
        raise AssertionError("row vanished from the committed results")

    def eval(self, results=None, before=None, forced=None, ini=None):
        return evaluate_receipt(
            self.results if results is None else results,
            self.before if before is None else before,
            self.forced if forced is None else forced,
            self.ini if ini is None else ini)

    def test_slower_than_budget_fails(self):
        mutant = self.results.replace(self.row64,
                                      self.row64.replace("rtl_last=64 rtl_min=64 rtl_max=64",
                                                         "rtl_last=512 rtl_min=512 rtl_max=512"))
        self.assertNotEqual(mutant, self.results)
        self.assertTrue(self.eval(results=mutant))

    def test_unstable_reading_fails(self):
        mutant = self.results.replace(self.row64,
                                      self.row64.replace("rtl_max=64", "rtl_max=128"))
        self.assertNotEqual(mutant, self.results)
        self.assertTrue(self.eval(results=mutant))

    def test_missing_settings_dumps_fail(self):
        self.assertTrue(self.eval(before=""))
        self.assertTrue(self.eval(forced="clock.force-quantum' value:'0'"))

    def test_wrong_device_mode_fails(self):
        self.assertTrue(self.eval(ini=self.ini.replace("linux_audio_mode=0",
                                                       "linux_audio_mode=2")))

    def test_untouched_evidence_still_passes_here(self):
        self.assertEqual(self.eval(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)

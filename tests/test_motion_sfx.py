"""Tests for the procedural SFX/bed fallback and its verification gate
(`motion sfx verify|render`, motion/lib/sfx.mjs, loudness.mjs, wav.mjs).

What is checked:
  - the rendered mix hits the template's integrated loudness target
    (-14 LUFS by default) within its LU tolerance;
  - true peak (4x oversampled, BS.1770-4 style) is at or below the ceiling
    (-1 dBTP by default);
  - every SFX transient starts exactly one frame after its cut
    (onset sample = round((cutFrame + 1) * sampleRate / fps)), measured both
    by the JS verifier and, independently, on the decoded WAV in Python;
  - rendering is deterministic and produces a valid 16-bit stereo PCM WAV.

Run: python3 tests/test_motion_sfx.py
"""
import json
import math
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import motion_testlib as mt


def parse_wav(path):
    data = Path(path).read_bytes()
    assert data[:4] == b"RIFF" and data[8:12] == b"WAVE", "not RIFF/WAVE"
    fmt = struct.unpack_from("<HHIIHH", data, 20)
    assert data[12:16] == b"fmt " and struct.unpack_from("<I", data, 16)[0] == 16
    assert data[36:40] == b"data"
    size = struct.unpack_from("<I", data, 40)[0]
    frames = size // (fmt[1] * fmt[5] // 8)
    samples = struct.unpack_from("<%dh" % (frames * fmt[1]), data, 44)
    left = [samples[i * fmt[1]] / 32767.0 for i in range(frames)]
    return {
        "format": fmt[0], "channels": fmt[1], "sample_rate": fmt[2],
        "bits": fmt[5], "data_bytes": size, "frames": frames,
        "bytes": len(data), "left": left,
    }


def detect_onsets_from_wav(left, sample_rate, fps, cuts):
    """Independent onset detector: second difference (emphasises transients over
    the low pad) with a threshold baseline taken from the bed-only pre-roll."""
    d2 = [0.0] * len(left)
    for i in range(1, len(left) - 1):
        d2[i] = left[i + 1] - 2 * left[i] + left[i - 1]
    pre_roll_end = cuts[0] * round(sample_rate / fps) - 4000
    baseline = max(abs(d2[i]) for i in range(0, max(1, pre_roll_end)))
    threshold = 5 * baseline
    onsets = []
    for cut in cuts:
        expected = round((cut + 1) * sample_rate / fps)
        first = next(i for i in range(expected - 1600, expected + 1600) if abs(d2[i]) > threshold)
        # d2[i] straddles samples i-1..i+1, so a step landing on `expected`
        # shows up first at i = expected - 1.
        onsets.append(first + 1)
    return onsets


class ShippedTemplateSfxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.wav = Path(cls._tmp.name) / "studio-recap.wav"
        rc, cls.report = mt.run_json("sfx", "verify", "--template", mt.DEFAULT_TEMPLATE)
        cls.rc = rc
        render = mt.run_cli("sfx", "render", "--template", mt.DEFAULT_TEMPLATE, "--out", cls.wav, "--json")
        assert render.returncode == 0, render.stderr
        cls.render_report = json.loads(render.stdout)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_verify_passes_on_the_shipped_template(self):
        self.assertEqual(self.rc, 0, self.report)
        self.assertTrue(self.report["ok"])
        self.assertEqual(self.report["failures"], [])
        checks = self.report["checks"]
        self.assertTrue(checks["loudness"]["ok"])
        self.assertTrue(checks["truePeak"]["ok"])
        self.assertTrue(checks["transientAlignment"]["ok"])

    def test_loudness_hits_minus_14_lufs_within_tolerance(self):
        c = self.report["checks"]["loudness"]
        self.assertEqual(c["targetLufs"], -14)
        self.assertLessEqual(abs(c["lufs"] - (-14)), 0.01)
        self.assertLessEqual(abs(c["lufs"] - c["targetLufs"]), c["toleranceLu"])
        self.assertGreaterEqual(c["blocks"]["gated"], 10)

    def test_true_peak_is_at_or_below_minus_1_dbtp(self):
        c = self.report["checks"]["truePeak"]
        self.assertEqual(c["ceilingDbtp"], -1)
        self.assertLessEqual(c["dbtp"], -1.0)
        self.assertLessEqual(c["dbtp"], c["ceilingDbtp"])
        self.assertLessEqual(c["samplePeakDbtp"], c["dbtp"])

    def test_every_transient_onset_is_exactly_one_frame_after_its_cut(self):
        cuts = self.report["checks"]["transientAlignment"]["cuts"]
        self.assertEqual([c["cutFrame"] for c in cuts], [90, 165])
        for c in cuts:
            self.assertTrue(c["ok"], c)
            self.assertEqual(c["expectedOnsetFrame"], c["cutFrame"] + 1)
            self.assertEqual(c["offsetFrames"], 1)
            self.assertEqual(c["expectedOnsetSample"], (c["cutFrame"] + 1) * 1600)  # 48000 / 30
            self.assertEqual(c["detectedOnsetSample"], c["expectedOnsetSample"])

    def test_render_metadata_matches_the_wav(self):
        r = self.report["render"]
        self.assertEqual((r["sampleRate"], r["fps"], r["frames"], r["totalSamples"]), (48000, 30, 240, 384000))
        wav = parse_wav(self.wav)
        self.assertEqual((wav["format"], wav["channels"], wav["sample_rate"], wav["bits"]), (1, 2, 48000, 16))
        self.assertEqual(wav["frames"], r["totalSamples"])
        self.assertEqual(wav["bytes"], 44 + r["totalSamples"] * 2 * 2)
        self.assertEqual(wav["bytes"], r["wavBytes"])

    def test_rendered_wav_peaks_at_the_reported_level(self):
        wav = parse_wav(self.wav)
        peak = max(abs(v) for v in wav["left"])
        dbtp = 20 * math.log10(peak)
        self.assertLessEqual(abs(dbtp - self.report["checks"]["truePeak"]["samplePeakDbtp"]), 0.1)
        self.assertLessEqual(dbtp, -1.0)

    def test_render_is_deterministic_and_sha256_matches(self):
        again = Path(self._tmp.name) / "again.wav"
        proc = mt.run_cli("sfx", "render", "--template", mt.DEFAULT_TEMPLATE, "--out", again, "--json")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(again.read_bytes(), self.wav.read_bytes())
        import hashlib
        self.assertEqual(hashlib.sha256(self.wav.read_bytes()).hexdigest(), self.report["render"]["wavSha256"])
        self.assertEqual(self.render_report["render"]["wavSha256"], self.report["render"]["wavSha256"])

    def test_independent_python_detector_finds_the_same_onsets_on_the_wav(self):
        wav = parse_wav(self.wav)
        onsets = detect_onsets_from_wav(wav["left"], 48000, 30, [90, 165])
        self.assertEqual(onsets, [91 * 1600, 166 * 1600])


class EditedTemplateSfxTests(unittest.TestCase):
    def test_onsets_follow_edited_cut_frames(self):
        with tempfile.TemporaryDirectory() as tmp:
            def mutate(doc):
                doc["audio"]["cuts"] = [30, 120]
            tdir = mt.copy_default_template(tmp, mutate)
            rc, report = mt.run_json("sfx", "verify", "--template", tdir)
            self.assertEqual(rc, 0, report)
            cuts = report["checks"]["transientAlignment"]["cuts"]
            self.assertEqual([c["cutFrame"] for c in cuts], [30, 120])
            for c in cuts:
                self.assertEqual(c["offsetFrames"], 1)
                self.assertEqual(c["detectedOnsetSample"], (c["cutFrame"] + 1) * 1600)
            wav_path = Path(tmp) / "edited.wav"
            proc = mt.run_cli("sfx", "render", "--template", tdir, "--out", wav_path, "--json")
            self.assertEqual(proc.returncode, 0)
            wav = parse_wav(wav_path)
            self.assertEqual(detect_onsets_from_wav(wav["left"], 48000, 30, [30, 120]),
                             [31 * 1600, 121 * 1600])

    def test_a_target_that_breaks_the_true_peak_ceiling_fails_the_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            def mutate(doc):
                doc["audio"]["targets"]["integratedLufs"] = -4
            tdir = mt.copy_default_template(tmp, mutate)
            rc, report = mt.run_json("sfx", "verify", "--template", tdir)
            self.assertEqual(rc, 1)
            self.assertFalse(report["ok"])
            self.assertTrue(report["checks"]["loudness"]["ok"])   # -4 LUFS is reached...
            self.assertFalse(report["checks"]["truePeak"]["ok"])  # ...by overshooting -1 dBTP
            self.assertGreater(report["checks"]["truePeak"]["dbtp"], -1.0)
            self.assertTrue(any("true peak" in f for f in report["failures"]))

    def test_cut_at_the_last_frame_is_rejected_by_the_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            def mutate(doc):
                doc["audio"]["cuts"] = [239]
            tdir = mt.copy_default_template(tmp, mutate)
            rc, report = mt.run_json("sfx", "verify", "--template", tdir)
            self.assertEqual(rc, 1)
            self.assertFalse(report["ok"])
            self.assertIn("template-audio-cuts", [e["code"] for e in report["errors"]])

    def test_cut_one_frame_before_the_end_still_verifies(self):
        with tempfile.TemporaryDirectory() as tmp:
            def mutate(doc):
                doc["audio"]["cuts"] = [238]
            tdir = mt.copy_default_template(tmp, mutate)
            rc, report = mt.run_json("sfx", "verify", "--template", tdir)
            self.assertEqual(rc, 0, report)
            cut = report["checks"]["transientAlignment"]["cuts"][0]
            self.assertEqual(cut["detectedOnsetSample"], 239 * 1600)
            self.assertEqual(cut["offsetFrames"], 1)


class MeterUnitTests(unittest.TestCase):
    """Direct checks of the BS.1770 meter and true-peak interpolator."""

    SCRIPT = r"""
import { integratedLufs, truePeak, kWeightingCoefficients } from "./motion/lib/loudness.mjs";
const sr = 48000;
function sine(freq, amp, secs, phase = 0, n = Math.round(sr * secs)) {
  const x = new Float32Array(n);
  for (let i = 0; i < n; i++) x[i] = amp * Math.sin((2 * Math.PI * freq * i) / sr + phase);
  return x;
}
const out = {};
out.coeffs = kWeightingCoefficients(48000);
const mono = sine(1000, 0.1, 5);
out.lufsMono = integratedLufs([mono], sr).lufs;
out.lufsStereo = integratedLufs([mono, mono], sr).lufs;
const fs4 = sine(12000, 1.0, 0.5, Math.PI / 4);
out.fs4 = truePeak([fs4], sr);
const half = sine(1000, 0.5, 0.5);
out.half = truePeak([half], sr);
let shortError = null;
try { integratedLufs([sine(1000, 0.1, 0.2)], sr); } catch (err) { shortError = err.message; }
out.shortError = shortError;
let silence = null;
try { silence = integratedLufs([new Float32Array(sr)], sr); } catch (err) { out.silenceError = err.message; }
if (silence) out.silence = Number.isFinite(silence.lufs) ? silence.lufs : String(silence.lufs);
console.log(JSON.stringify(out));
"""

    @classmethod
    def setUpClass(cls):
        mt.require_node()
        proc = subprocess.run([mt.NODE, "--input-type=module", "-e", cls.SCRIPT],
                              cwd=mt.ROOT, capture_output=True, text=True, timeout=120)
        assert proc.returncode == 0, proc.stderr
        cls.out = json.loads(proc.stdout)

    def test_48k_k_weighting_matches_bs1770_table(self):
        c = self.out["coeffs"]
        # BS.1770-4 Stage 1 (high-shelf pre-filter) at 48 kHz.
        for key, want in (("b0", 1.53512485958697), ("b1", -2.69169618940638),
                          ("b2", 1.19839281085285), ("a1", -1.69065929318241),
                          ("a2", 0.73248077421585)):
            self.assertAlmostEqual(c["shelf"][key], want, places=9)
        # Stage 2 (RLB high-pass) denominator coefficients at 48 kHz.
        self.assertAlmostEqual(c["hp"]["a1"], -1.99004745483398, places=9)
        self.assertAlmostEqual(c["hp"]["a2"], 0.99007225036621, places=9)
        # A high-pass has zero DC gain, so its numerator sums to zero.
        self.assertAlmostEqual(c["hp"]["b0"] + c["hp"]["b1"] + c["hp"]["b2"], 0.0, places=12)

    @staticmethod
    def _biquad_gain_db(coeffs, freq_hz, sample_rate=48000):
        import cmath
        w = 2 * math.pi * freq_hz / sample_rate
        z = cmath.exp(-1j * w)
        num = coeffs["b0"] + coeffs["b1"] * z + coeffs["b2"] * z * z
        den = 1 + coeffs["a1"] * z + coeffs["a2"] * z * z
        return 20 * math.log10(abs(num / den))

    def test_tone_loudness_matches_the_bs1770_formula(self):
        # 1 kHz stereo sine, amplitude 0.1: L = -0.691 + 10 log10(sum_ch K-weighted mean square)
        c = self.out["coeffs"]
        k_gain_db = self._biquad_gain_db(c["shelf"], 1000) + self._biquad_gain_db(c["hp"], 1000)
        self.assertAlmostEqual(k_gain_db, 0.6544, delta=0.01)
        expected_stereo = -0.691 + 10 * math.log10(2 * (0.1 ** 2 / 2)) + k_gain_db
        self.assertAlmostEqual(self.out["lufsStereo"], expected_stereo, delta=0.01)
        self.assertAlmostEqual(self.out["lufsMono"], expected_stereo - 10 * math.log10(2), delta=0.01)

    def test_true_peak_sees_inter_sample_overshoot(self):
        fs4 = self.out["fs4"]
        self.assertGreater(fs4["dbtp"], fs4["samplePeakDbtp"] + 2.5)
        self.assertAlmostEqual(fs4["dbtp"], 0.13, delta=0.35)   # true peak of a full-scale fs/4 sine is ~0 dBTP
        half = self.out["half"]
        self.assertAlmostEqual(half["dbtp"], -6.0206, delta=0.02)

    def test_gating_needs_a_full_400ms_block_and_handles_silence(self):
        self.assertIn("400 ms", self.out["shortError"] or "")
        self.assertEqual(self.out.get("silence"), "-Infinity")


def _wav_bytes(channels, data):
    """Minimal PCM16 RIFF/WAVE with a caller-chosen channel count."""
    block_align = channels * 2
    byte_rate = 48000 * block_align
    fmt = struct.pack("<HHIIHH", 1, channels, 48000, byte_rate, block_align, 16)
    body = b"fmt " + struct.pack("<I", 16) + fmt + b"data" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", 4 + len(body)) + b"WAVE" + body


class WavDecodeGuardTests(unittest.TestCase):
    """decodeWav16 must reject malformed headers with a prompt error.

    Regression for the wB CHANGES finding on #69: a PCM16 fmt chunk with
    channels=0 made frames = data.length / 0 = Infinity, so the outer
    decode loop never terminated (the inner channel loop did nothing).
    The subprocess timeout is the guard: before the fix this case hung.
    """

    def _decode(self, wav):
        mt.require_node()
        wav_path = Path(tempfile.mkdtemp()) / "case.wav"
        wav_path.write_bytes(wav)
        lib_uri = (mt.MOTION / "lib" / "wav.mjs").resolve().as_uri()
        script = (
            'import { readFileSync } from "node:fs";'
            f'import {{ decodeWav16 }} from "{lib_uri}";'
            "try { decodeWav16(readFileSync(process.argv[1])); console.log(\"DECODED\"); }"
            "catch (e) { console.log(\"ERR:\" + e.message); }"
        )
        return subprocess.run(
            [mt.NODE, "--input-type=module", "-e", script, str(wav_path)],
            capture_output=True, text=True, timeout=10)

    def test_zero_channel_fmt_is_rejected_not_hung(self):
        proc = self._decode(_wav_bytes(0, b"\x00\x00" * 8))
        self.assertIn("0 channels", proc.stdout, proc.stderr)

    def test_partial_frame_data_is_rejected(self):
        # 2 channels x 16-bit = 4 bytes per frame; 6 bytes is not whole.
        proc = self._decode(_wav_bytes(2, b"\x00" * 6))
        self.assertIn("whole number", proc.stdout, proc.stderr)

    def test_valid_stereo_still_decodes(self):
        proc = self._decode(_wav_bytes(2, struct.pack("<hhhh", 0, 1000, -1000, 0)))
        self.assertIn("DECODED", proc.stdout, proc.stderr)


if __name__ == "__main__":
    unittest.main()

"""Contract tests for the CLAP host-compatibility matrix and its tone tool.

The DAW probes live in tests/test_clap_host_matrix.sh and the Arch CI job because
they need real/proprietary host binaries. These tests keep the committed matrix
honest in every CI environment: a PASS needs a committed receipt, an unsupported
host must not be presented as a CLAP host, and the tone measurement helper really
measures the WAV it writes.
"""
import base64
import importlib.util
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RECALL = ROOT / "tests/test_reaper_saved_recall.sh"
RECALL_CREATE = ROOT / "tests/fixtures/reaper/saved_recall_create.lua"
RECALL_VERIFY = ROOT / "tests/fixtures/reaper/saved_recall_verify.lua"
DOC = ROOT / "docs/pro-audio/clap-host-compatibility.md"
GUIDE = ROOT / "docs/prompt-to-clap-pipeline.md"
RESULTS = ROOT / "docs/pro-audio/clap-host-compatibility.json"
WORKFLOW = ROOT / ".github/workflows/synth-pipeline.yml"

spec = importlib.util.spec_from_file_location("clap_tone", ROOT / "tools/clap_tone.py")
assert spec is not None and spec.loader is not None
clap_tone = importlib.util.module_from_spec(spec)
spec.loader.exec_module(clap_tone)

spec = importlib.util.spec_from_file_location("clap_drive_check", ROOT / "tools/clap_drive_check.py")
assert spec is not None and spec.loader is not None
clap_drive_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(clap_drive_check)

FIXTURE = ROOT / "tests/fixtures/prompts/drive-effect.txt"
FIXTURE_BROKEN = ROOT / "tests/fixtures/prompts/drive-effect-broken.dsp"
HARNESS = ROOT / "tests/test_clap_host_matrix.sh"


def _write_int16_wav(path, samples, rate=48000):
    import struct
    import wave
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b"".join(
            struct.pack("<hh", round(s * 32767), round(s * 32767)) for s in samples))


def _write_float32_wav(path, samples, rate=48000):
    import struct
    raw = b"".join(struct.pack("<f", s) for s in samples for _ in range(2))
    Path(path).write_bytes(
        b"RIFF" + struct.pack("<I", 36 + len(raw)) + b"WAVE"
        + b"fmt " + struct.pack("<IHHIIHH", 16, 3, 2, rate, rate * 8, 8, 32)
        + b"data" + struct.pack("<I", len(raw)) + raw)


def _drive_input(frames=48000, amplitude=0.7):
    import math
    return [amplitude * math.sin(2.0 * math.pi * 997.0 * i / 48000) for i in range(frames)]


def _drive_output(samples, drive=65):
    """A synthetic odd-harmonic waveshape standing in for the drive fixture's
    render: the same input with cubic distortion energy on top (Faust's
    ef.cubicnl curves differently — pregain, clip, soft clip — but any
    audible, finite, DC-free departure exercises the same checks)."""
    return [s + (drive / 200.0) * s ** 3 for s in samples]


class DriveCheckTool(unittest.TestCase):
    """tools/clap_drive_check.py must reject every way a run can look good
    without the drive plugin: dry (missing), muted, DC-biased, non-finite."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.td = Path(self._td.name)
        self.addCleanup(self._td.cleanup)
        self.input = _drive_input()
        self.dry = self.td / "dry.wav"
        _write_int16_wav(self.dry, self.input)

    def check(self, wet, *extra):
        return subprocess.run(
            [sys.executable, str(ROOT / "tools/clap_drive_check.py"), str(self.dry), str(wet), *extra],
            capture_output=True, text=True, check=False,
        )

    def test_a_real_drive_render_passes(self):
        wet = self.td / "wet.wav"
        _write_float32_wav(wet, _drive_output(self.input))
        result = self.check(wet)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        scored = json.loads(result.stdout)
        self.assertTrue(scored["passed"])
        self.assertAlmostEqual(scored["rms_delta_db"], 0.99, delta=0.1)
        self.assertAlmostEqual(scored["wet"]["peak"], 0.811, delta=0.01)
        self.assertFalse(scored["violations"])

    def test_a_missing_plugin_is_rejected_not_vacuously_passed(self):
        # A host renders dry when the plugin cannot load; that must never pass.
        missing = self.td / "missing.wav"
        _write_float32_wav(missing, self.input)
        result = self.check(missing)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("missing plugin", result.stdout)
        # As a negative control the same render is expected to be rejected.
        control = self.check(missing, "--expect-broken")
        self.assertEqual(control.returncode, 0, control.stdout)
        self.assertEqual(json.loads(control.stdout)["expect_broken"], "rejected")

    def test_a_silent_render_is_rejected(self):
        silent = self.td / "silent.wav"
        _write_float32_wav(silent, [0.0] * len(self.input))
        self.assertEqual(self.check(silent).returncode, 1)

    def test_the_deliberately_broken_dc_bias_fixture_is_rejected(self):
        # The defect class committed as tests/fixtures/prompts/drive-effect-broken.dsp
        broken = self.td / "broken.wav"
        _write_float32_wav(broken, [s + 0.05 for s in self.input])
        result = self.check(broken)
        self.assertEqual(result.returncode, 1, result.stdout)
        scored = json.loads(result.stdout)
        self.assertFalse(scored["checks"]["dc_offset"])
        self.assertIn("DC offset", " ".join(scored["violations"]))
        self.assertEqual(self.check(broken, "--expect-broken").returncode, 0)

    def test_nan_and_inf_renders_are_rejected(self):
        for name, bad in (("nan.wav", float("nan")), ("inf.wav", float("inf"))):
            with self.subTest(name=name):
                wet = self.td / name
                samples = _drive_output(self.input)
                samples[len(samples) // 2] = bad
                _write_float32_wav(wet, samples)
                self.assertEqual(self.check(wet).returncode, 1)

    def test_expect_broken_fails_on_wrong_paths_and_corrupt_renders(self):
        # --expect-broken must never pass vacuously: an unreadable wet file fails.
        for wet in (self.td / "absent.wav", self.td / "garbage.wav"):
            with self.subTest(wet=wet.name):
                wet.write_bytes(b"RIFFgarbage")
                result = self.check(wet, "--expect-broken")
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("clap_drive_check:", result.stderr)

    def test_a_truncated_render_is_rejected(self):
        wet = self.td / "short.wav"
        _write_float32_wav(wet, _drive_output(self.input[:100]))
        result = self.check(wet)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("frame count", json.loads(result.stdout)["violations"][0])


class DriveFixtureContract(unittest.TestCase):
    """The host probe must run the committed drive prompt fixture through the
    real prompt grammar, with its two broken siblings kept broken."""

    def test_prompt_fixture_compiles_through_the_real_grammar(self):
        with tempfile.TemporaryDirectory() as td:
            dsp = Path(td) / "drive-effect.dsp"
            run = subprocess.run(
                ["bash", str(ROOT / "packaging/omarchy-studio-base/omarchy-studio"),
                 "synth", "prompt", FIXTURE.read_text().strip(), str(dsp)],
                env={**os.environ, "HOME": td, "OMARCHY_STUDIO_ROOT": str(Path(td) / "root")},
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            dsp_text = dsp.read_text()
        self.assertIn('drive = hslider("drive", 65, 0, 100, 1);', dsp_text)
        self.assertIn("ef.cubicnl(drive / 200, 0)", dsp_text)
        self.assertIn('mix = hslider("mix", 1, 0, 1, 0.01);', dsp_text)
        self.assertIn("process = drywet, drywet;", dsp_text)

    def test_broken_siblings_stay_broken(self):
        broken = FIXTURE_BROKEN.read_text()
        self.assertIn(" : +(0.05)", broken)  # the DC-bias defect the probe must catch
        self.assertIn("Do not", broken)
        inverted = (ROOT / "tests/fixtures/prompts/drive-effect-inverted.dsp").read_text()
        self.assertIn("(100 - drive) / 200", inverted)  # inverted control mapping

    def test_the_harness_wires_the_drive_probe_and_its_controls(self):
        harness = HARNESS.read_text()
        for required in (
            "tests/fixtures/prompts/drive-effect.txt",
            "drive-effect-broken.dsp",
            "tools/clap_drive_check.py",
            "--expect-broken",
            "empty-clap",  # the missing-plugin control render
            'row drive_effect "drive-effect fixture" pass',
        ):
            self.assertIn(required, harness)
        self.assertIn('drive["status"] != "pass"', harness)  # REQUIRE_REAPER covers it

    def test_the_harness_wires_the_reverb_probe_and_its_control(self):
        harness = HARNESS.read_text()
        for required in (
            "tests/fixtures/prompts/reverb-effect.txt",
            "tools/clap_reverb_check.py",
            "clap_fxchain_bypassed",
            "BYPASS 1 0 0",  # what REAPER saves for a bypassed FX
            "--expect-broken",
            'row reverb_effect "reverb-effect fixture" pass',
        ):
            self.assertIn(required, harness)
        self.assertIn('reverb["status"] != "pass"', harness)  # REQUIRE_REAPER covers it


class ReverbCheckTool(unittest.TestCase):
    """tools/clap_reverb_check.py must accept a finite, decaying reverb tail
    and reject every way a run can pass without the reverb: a bypassed (dry)
    render, a flat non-decaying tail, silence, or non-finite samples."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.td = Path(self._td.name)
        self.addCleanup(self._td.cleanup)
        self.impulse = self.td / "impulse.wav"
        write = subprocess.run(
            [sys.executable, str(ROOT / "tools/clap_reverb_check.py"), "write",
             str(self.impulse)],
            capture_output=True, text=True, check=False)
        self.assertEqual(write.returncode, 0, write.stderr)

    def check(self, wet, *extra):
        return subprocess.run(
            [sys.executable, str(ROOT / "tools/clap_reverb_check.py"), "check",
             str(self.impulse), str(wet), *extra],
            capture_output=True, text=True, check=False,
        )

    def test_write_emits_one_click_frame(self):
        import struct
        import wave
        with wave.open(str(self.impulse)) as wav:
            self.assertEqual(wav.getframerate(), 48000)
            self.assertEqual(wav.getnchannels(), 2)
            n = wav.getnframes()
            samples = struct.unpack(f"<{n * 2}h", wav.readframes(n))
        self.assertEqual([i for i, v in enumerate(samples) if v != 0], [0, 1])

    def test_a_real_reverb_render_passes(self):
        import math
        frames = 48000
        wet = self.td / "wet.wav"
        tail = [0.5 if i == 0 else
                0.2 * math.exp(-i / 48000 / 0.15) * math.sin(2 * math.pi * 440 * i / 48000)
                for i in range(frames)]
        _write_int16_wav(wet, tail)
        result = self.check(wet)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        scored = json.loads(result.stdout)
        self.assertTrue(scored["passed"])
        self.assertEqual(scored["checks"]["tail"], "pass")
        self.assertEqual(scored["checks"]["decay"], "pass")

    def test_a_bypassed_render_is_rejected_not_vacuously_passed(self):
        # A bypassed FX chain renders the bare click; that must never pass.
        bypassed = self.td / "bypassed.wav"
        _write_int16_wav(bypassed, [0.5] + [0.0] * 47999)
        result = self.check(bypassed)
        self.assertNotEqual(result.returncode, 0)
        scored = json.loads(result.stdout)
        self.assertFalse(scored["passed"])
        self.assertEqual(scored["checks"]["tail"], "fail")
        # ...and as a negative control the same render is expected to be rejected.
        control = self.check(bypassed, "--expect-broken")
        self.assertEqual(control.returncode, 0, control.stdout)
        self.assertEqual(json.loads(control.stdout)["expect_broken"], "rejected")

    def test_a_flat_non_decaying_tail_is_rejected(self):
        import random
        rng = random.Random(7)
        wet = self.td / "flat.wav"
        _write_int16_wav(wet, [0.5] + [rng.uniform(-0.3, 0.3) for _ in range(47999)])
        result = self.check(wet)
        self.assertNotEqual(result.returncode, 0)
        scored = json.loads(result.stdout)
        self.assertEqual(scored["checks"]["tail"], "pass")
        self.assertEqual(scored["checks"]["decay"], "fail")

    def test_nan_and_inf_renders_are_rejected(self):
        for bad in (float("nan"), float("inf")):
            with self.subTest(bad=bad):
                wet = self.td / "nonfinite.wav"
                samples = [0.5] + [0.0] * 47999
                samples[1000] = bad
                _write_float32_wav(wet, samples)
                result = self.check(wet)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(json.loads(result.stdout)["checks"]["finite"], "fail")

    def test_silence_is_rejected(self):
        wet = self.td / "silence.wav"
        _write_int16_wav(wet, [0.0] * 48000)
        result = self.check(wet)
        self.assertNotEqual(result.returncode, 0)
        scored = json.loads(result.stdout)
        self.assertFalse(scored["passed"])

    def test_expect_broken_fails_on_wrong_paths_and_corrupt_renders(self):
        missing = self.td / "missing.wav"
        result = self.check(missing, "--expect-broken")
        self.assertNotEqual(result.returncode, 0)
        corrupt = self.td / "corrupt.wav"
        corrupt.write_bytes(b"not a wav")
        result = self.check(corrupt, "--expect-broken")
        self.assertNotEqual(result.returncode, 0)


class ToneTool(unittest.TestCase):
    def test_write_then_analyze_tone(self):
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "tone.wav"
            clap_tone.write_tone(wav, frequency=997.0, seconds=0.25, amplitude=0.25, rate=48000)
            m = clap_tone.analyze_wav(wav)
            self.assertEqual(m["channels"], 2)
            self.assertEqual(m["rate"], 48000)
            self.assertEqual(m["frames"], 12000)
            self.assertAlmostEqual(m["peak"], 0.25, delta=0.0002)
            self.assertAlmostEqual(m["frequency"], 997.0, delta=2.0)
            self.assertGreater(m["rms_db"], -15.2)
            self.assertLess(m["rms_db"], -14.8)

    def test_cli_analyze_outputs_json(self):
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "tone.wav"
            clap_tone.write_tone(wav, frequency=440.0, seconds=0.1, amplitude=0.5, rate=48000)
            out = subprocess.check_output(
                [sys.executable, str(ROOT / "tools/clap_tone.py"), "analyze", str(wav)],
                text=True,
            )
            m = json.loads(out)
            self.assertEqual(m["frames"], 4800)
            self.assertAlmostEqual(m["frequency"], 440.0, delta=2.0)

    def test_attenuation_check_rejects_dry_or_silent_renders(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            ref = td / "in.wav"
            wet = td / "wet.wav"
            dry = td / "dry.wav"
            silent = td / "silent.wav"
            clap_tone.write_tone(ref, frequency=997.0, seconds=0.25, amplitude=0.25, rate=48000)
            clap_tone.write_tone(wet, frequency=997.0, seconds=0.25, amplitude=0.01, rate=48000)
            clap_tone.write_tone(dry, frequency=997.0, seconds=0.25, amplitude=0.25, rate=48000)
            clap_tone.write_tone(silent, frequency=997.0, seconds=0.25, amplitude=0.0, rate=48000)

            def check(rendered):
                return subprocess.run(
                    [sys.executable, str(ROOT / "tools/clap_tone.py"), "check-attenuation", str(ref), str(rendered)],
                    capture_output=True, text=True, check=False,
                )

            wet_result = check(wet)
            self.assertEqual(wet_result.returncode, 0, wet_result.stderr)
            self.assertEqual(check(dry).returncode, 1)
            self.assertEqual(check(silent).returncode, 1)

    def test_sample_match_uses_the_stated_tolerance(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            ref = td / "ref.wav"
            same = td / "same.wav"
            different = td / "different.wav"
            clap_tone.write_tone(ref, frequency=440.0, seconds=0.1, amplitude=0.25, rate=48000)
            clap_tone.write_tone(same, frequency=440.0, seconds=0.1, amplitude=0.25, rate=48000)
            clap_tone.write_tone(different, frequency=440.0, seconds=0.1, amplitude=0.5, rate=48000)

            def match(rendered, tolerance):
                return subprocess.run(
                    [sys.executable, str(ROOT / "tools/clap_tone.py"), "check-match",
                     str(ref), str(rendered), "--max-abs-diff", str(tolerance)],
                    capture_output=True, text=True, check=False,
                )

            exact = match(same, 0.0)
            self.assertEqual(exact.returncode, 0, exact.stderr)
            self.assertEqual(json.loads(exact.stdout)["max_abs_diff"], 0.0)
            self.assertEqual(match(different, 1e-6).returncode, 1)
            self.assertEqual(match(different, 0.5).returncode, 0)


class MatrixContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = json.loads(RESULTS.read_text())["hosts"]
        cls.doc = DOC.read_text()

    def test_exactly_the_three_requested_hosts_are_matrixed(self):
        self.assertEqual({"bitwig", "reaper", "ardour"}, set(self.rows))

    def test_every_pass_claim_has_committed_evidence(self):
        for host, row in self.rows.items():
            if row["status"] == "pass":
                self.assertIn("receipt", row, host)
                receipt = ROOT / row["receipt"]
                self.assertTrue(receipt.is_file(), f"{host}: missing {row['receipt']}")
                self.assertIn("prompt-generated CLAP", receipt.read_text())

    def test_ardour_is_explicitly_not_a_native_clap_host(self):
        ardour = self.rows["ardour"]
        self.assertEqual(ardour["status"], "unsupported")
        self.assertFalse(ardour["native_clap_host"])
        self.assertIn("no CLAP plugin type", ardour["reason"])

    def test_ardour_shim_result_is_kept_apart_from_the_host_status(self):
        shim = self.rows["ardour"]["vst3_shim"]
        self.assertEqual(shim["status"], "pass")
        self.assertTrue((ROOT / shim["receipt"]).is_file())
        self.assertIn("aborts Ardour", shim["limits"])
        self.assertIn("aborts Ardour", self.doc)

    def test_ardour_shim_ci_gate_is_wired_and_honest(self):
        # Post-G20 follow-up: the headless Ardour shim gate runs for real on the
        # default lane, and it must never read as native Ardour CLAP support.
        gate = self.rows["ardour"]["vst3_shim"]["ci_gate"]
        self.assertEqual(gate["status"], "pass")
        gate_script = ROOT / gate["gate"]
        self.assertTrue(gate_script.is_file(), gate["gate"])
        gate_text = gate_script.read_text()
        for marker in (
            "REQUIRE_ARDOUR",
            "clap-wrapper-ardour-scan.patch",
            "MisbehaviourHandler::Terminate",
            "ardour-host-load.json",
            "maps_clap",
        ):
            self.assertIn(marker, gate_text)
        # the live leg reads the live lua's /proc/self/maps verdict
        self.assertIn("LIVE_MAPS_CLAP", gate_text)
        receipt = ROOT / gate["receipt"]
        self.assertTrue(receipt.is_file(), gate["receipt"])
        receipt_text = receipt.read_text()
        self.assertIn("prompt-generated", receipt_text)
        self.assertIn("not native Ardour CLAP support", receipt_text)
        self.assertIn("MisbehaviourHandler::Terminate", receipt_text)
        self.assertIn(gate["gate"], self.doc)
        self.assertIn("PASS VIA SHIM (not native CLAP support)", self.doc)
        workflow = WORKFLOW.read_text()
        self.assertIn(
            "REQUIRE_ARDOUR=1 NEGATIVE_CONTROL=1 bash tests/test_clap_ardour_host_load.sh",
            workflow,
        )
        self.assertIn("name: ardour-host-load", workflow)
        self.assertIn("ardour pipewire pipewire-jack", workflow)
        self.assertIn("build/ardour-host-load.json", workflow)
        # the job must fail when the negative control did not reject the
        # deliberately broken plugin/shim, not just when the gate exits 0
        self.assertIn("negative control: rejected", workflow)
        self.assertIn("NEGATIVE_CONTROL", gate_text)
        self.assertIn("negative_control", gate_text)
        # the Ardour 9.11 LuaBridge segfault on a nil RouteGroup argument:
        # both helpers must hand new_audio_track a real group object on 9.x
        # (pcall'd so 7.x, which binds a raw pointer and has no constructor,
        # still gets nil).
        for helper in ("render.lua", "live.lua"):
            text = (ROOT / "tests/ardour-host-load" / helper).read_text()
            self.assertIn("pcall(ARDOUR.RouteGroup)", text)
            self.assertNotIn("new_audio_track(2, 2, nil", text)

    def test_ardour_live_leg_cannot_pass_without_both_counters_or_the_lab_sink(self):
        # Review finding on PR #149: the header promises "Ardour's xrun counter
        # AND the repo's xrunc must both read 0", the lab sink is what the JACK
        # backend connects to, and the Arch CI image has no jack_lsp. None of
        # those may be silently optional in CI.
        gate_text = (ROOT / "tests/test_clap_ardour_host_load.sh").read_text()
        self.assertIn("repo xrunc client did not build", gate_text)
        self.assertIn("xrunc printed no xruns= line", gate_text)
        self.assertIn("PipeWire lab sink TestLoop is missing", gate_text)
        self.assertIn("pw-link -o", gate_text)
        self.assertIn("pw-link -i", gate_text)
        # the negative control must not count a completed render as rejected
        self.assertIn("RENDER_DONE", gate_text)

    def test_shell_gate_skips_without_a_host(self):
        env = dict(os.environ)
        env.update(
            {
                "ARDOUR_LUA": "/nonexistent/ardour-lua",
                "ARDOUR_NEW_SESSION": "/nonexistent/ardour-new_session",
                "ARDOUR_VST3_SCANNER": "/nonexistent/scanner",
                "ARDOUR_HOST_OUT": str(ROOT / "build/ardour-host-load.json"),
            }
        )
        gate = "tests/test_clap_ardour_host_load.sh"
        run = subprocess.run(["bash", str(ROOT / gate)],
                             env=env, capture_output=True, text=True, check=False)
        self.assertEqual(run.returncode, 0, run.stderr)
        report = json.loads((ROOT / "build/ardour-host-load.json").read_text())
        self.assertEqual(report["ardour"]["status"], "skipped")
        (ROOT / "build/ardour-host-load.json").unlink()
        env["REQUIRE_ARDOUR"] = "1"
        run = subprocess.run(["bash", str(ROOT / gate)], env=env, capture_output=True, text=True, check=False)
        self.assertEqual(run.returncode, 1, run.stderr)

    def test_shim_tone_analyzer_rejects_dry_copies_and_silence(self):
        # The gate's wet/dry referee must refuse every way a render can look
        # loaded without the plugin changing anything.
        import math
        import struct
        import wave

        analyzer = ROOT / "tests/ardour-host-load/analyze_tone.py"
        self.assertTrue(analyzer.is_file())

        def sine(amp, harmonics=()):
            return [
                amp * math.sin(2 * math.pi * 997.0 * i / 48000)
                + sum(level * amp * math.sin(2 * math.pi * 997.0 * m * i / 48000) for level, m in harmonics)
                for i in range(int(2.0 * 48000))
            ]

        def write(path, samples):
            with wave.open(str(path), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(48000)
                w.writeframes(b"".join(struct.pack("<h", max(-32768, min(32767, int(s * 32767)))) for s in samples))

        def run(wet, dry):
            return subprocess.run(
                [sys.executable, str(analyzer), str(wet), str(dry)],
                capture_output=True, text=True, check=False,
            )

        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            dry = td / "dry.wav"
            write(dry, sine(0.25))
            wet = td / "wet.wav"
            write(wet, sine(0.55, harmonics=((0.35, 3),)))  # cubic-shaper-like: same 997 Hz, strong 3rd
            same = td / "same.wav"
            write(same, sine(0.25))
            silent = td / "silent.wav"
            write(silent, [0.0] * len(sine(0.25)))
            ok = run(wet, dry)
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            self.assertIn("TONE_VERDICT pass", ok.stdout)
            self.assertEqual(run(same, dry).returncode, 1, "a dry copy must fail the delta gate")
            self.assertEqual(run(silent, dry).returncode, 1, "silence must fail")

    def test_bitwig_pluginhost_cli_blocker_is_explicit(self):
        # The application passes; its command line does not, and CI only has the latter.
        cli = self.rows["bitwig"]["headless_cli"]
        self.assertEqual(cli["status"], "blocked")
        self.assertIn("empty plugin id", cli["reason"])
        self.assertIn("before process()", cli["reason"])
        self.assertIn("BLOCKED", self.doc)

    def test_markdown_matches_machine_rows_and_links_receipts(self):
        for row in self.rows.values():
            self.assertIn(row["name"], self.doc)
            self.assertIn(row["status"].upper(), self.doc)
            if "receipt" in row:
                self.assertIn(row["receipt"], self.doc)
        self.assertIn("not a CLAP host", self.doc)
        self.assertIn("Do not mark this matrix green", self.doc)

    def test_arch_ci_runs_the_host_integration_script(self):
        workflow = WORKFLOW.read_text()
        self.assertIn("python3 tests/test_clap_host_matrix.py", workflow)
        self.assertIn("REQUIRE_REAPER=1 bash tests/test_clap_host_matrix.sh", workflow)
        self.assertIn("reaper", workflow)
        self.assertIn("xvfb", workflow)

    def test_missing_reaper_is_optional_locally_but_fails_ci(self):
        with tempfile.TemporaryDirectory() as td:
            report = Path(td) / "results.json"
            missing = str(Path(td) / "missing")
            for strict, expected in (("0", 0), ("1", 1)):
                with self.subTest(strict=strict):
                    env = dict(os.environ, CLAP=missing, REAPER=missing, REQUIRE_REAPER=strict,
                               HOST_MATRIX_OUT=str(report))
                    run = subprocess.run(["bash", str(ROOT / "tests/test_clap_host_matrix.sh")],
                                         env=env, capture_output=True, text=True, check=False)
                    self.assertEqual(run.returncode, expected, run.stderr)
                    rows = json.loads(report.read_text())
                    self.assertEqual(rows["hosts"]["reaper"]["status"], "skipped")
                    # A skipped run is reported as skipped, never as a pass.
                    self.assertEqual(rows["drive_effect"]["status"], "skipped")
                    report.unlink()

    def test_end_to_end_runbook_keeps_exact_argv_and_host_boundaries(self):
        guide = GUIDE.read_text()
        for required in (
            "faust2clap --no-install",
            "xruns=0 in 60 s",
            "REAPER 7",
            "Bitwig Studio 6",
            "Ardour 9",
            "no native CLAP plugin type",
            "clap-wrapper",
            "not native Ardour CLAP support",
        ):
            self.assertIn(required, guide)
        self.assertIn("../prompt-to-clap-pipeline.md", self.doc)

    def test_gate_triggers_on_every_source_it_runs(self):
        workflow = WORKFLOW.read_text()
        saved_recall = self.rows["ardour"]["vst3_shim"]["saved_recall"]
        required = {
            "packaging/omarchy-studio-base/**", "ear/**", "synth/**", "tests/**",
            "tools/ci-synth-suites.sh", "tools/clap_tone.py", "tools/clap_drive_check.py",
            "tools/clap-host-load/**",
            "receipts/2026-12-31-clap-host-load/**",
            saved_recall["receipt"],
            *(p.relative_to(ROOT).as_posix() for p in (WORKFLOW, GUIDE, DOC, RESULTS)),
            *(row["receipt"] for row in self.rows.values() if row["status"] == "pass"),
        }
        # Check each event's own paths, not two occurrences anywhere in the file.
        for event in ("push", "pull_request"):
            with self.subTest(event=event):
                branches = "    branches: [main]\n" if event == "push" else ""
                header = f"  {event}:\n{branches}    paths:\n"
                block = re.search(re.escape(header) + r'((?:      - "[^"\n]+"\n)+)', workflow)
                self.assertIsNotNone(block, header)
                paths = set(re.findall(r'"([^"]+)"', block.group(1)))
                self.assertEqual(paths, required)


class SavedRecallHarness(unittest.TestCase):
    """The headless REAPER save/reopen recall test stays honest without a host.

    Every environment without REAPER must print SKIP — the "missing binary is
    never PASS" rule is executable, so this suite runs the shell harness with a
    binary that cannot exist and reads its output. The other checks pin the
    harness contract: prompt-built fixtures, per-parameter tolerances, an audio
    tolerance, a negative control, and render-before-save ordering.
    """

    def run_harness(self, extra_env=None):
        env = os.environ.copy()
        env.update({"REAPER": str(ROOT / "build/no-such-reaper"), "REAPER_DIR": ""})
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            ["bash", str(RECALL)], capture_output=True, text=True, check=False, env=env
        )

    def test_missing_reaper_binary_reports_skip_never_pass(self):
        result = self.run_harness()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("SKIP - REAPER binary missing", result.stdout)
        self.assertNotIn("PASS", result.stdout + result.stderr)

    def test_missing_xvfb_with_a_stock_reaper_reports_skip(self):
        # /bin/true is a real executable REAPER stand-in: the harness passes the
        # binary check and must still skip, not launch, without xvfb-run. The
        # PATH is hermetic: only the coreutils the harness needs before the
        # skip, so a host that does or does not ship xvfb-run cannot flip it.
        with tempfile.TemporaryDirectory() as td:
            bindir = Path(td)
            for tool in ("dirname", "mktemp", "rm"):
                source = shutil.which(tool)
                self.assertIsNotNone(source, tool)
                (bindir / tool).symlink_to(source)
            env = os.environ.copy()
            env.update({"REAPER": "/bin/true", "REAPER_DIR": "", "PATH": str(bindir)})
            env.pop("REAPER_DIRECT", None)
            result = subprocess.run(
                [shutil.which("bash"), str(RECALL)], capture_output=True, text=True,
                check=False, env=env,
            )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("SKIP - xvfb-run missing", result.stdout)
        self.assertNotIn("PASS", result.stdout + result.stderr)

    def test_harness_uses_both_prompt_fixtures_with_non_default_targets(self):
        sh = RECALL.read_text()
        self.assertIn("build_fixture drive-effect", sh)
        self.assertIn("build_fixture reverb-effect", sh)
        # The canonical committed prompt fixtures, not ad-hoc prompts.
        self.assertIn("tests/fixtures/prompts/$1.txt", sh)
        self.assertIn("check_fixture drive-effect 'drive=38;mix=0.47'", sh)
        self.assertIn("check_fixture reverb-effect 'mix=0.72'", sh)
        # The targets differ from the prompt defaults: "warm tape drive 65%" ->
        # drive 65, mix 1; "cathedral reverb, mix 35%" -> mix 0.35.
        self.assertIn("65", (ROOT / "tests/fixtures/prompts/drive-effect.txt").read_text())
        self.assertIn("35%", (ROOT / "tests/fixtures/prompts/reverb-effect.txt").read_text())
        self.assertIn("synth prompt", sh)

    def test_harness_states_its_tolerances_and_negative_control(self):
        sh = RECALL.read_text()
        self.assertIn("PARAM_TOL=${PARAM_TOL:-1e-5}", sh)
        self.assertIn("AUDIO_TOL=${AUDIO_TOL:-1e-6}", sh)
        self.assertIn("check-match", sh)
        self.assertIn("negative control unexpectedly PASSED", sh)
        self.assertIn("drop_state", sh)
        self.assertIn("NEGATIVE_CONTROL_EXPECTED_FAIL", sh)

    def test_render_happens_before_the_project_is_saved(self):
        create = RECALL_CREATE.read_text()
        render_at = create.find("Main_OnCommand(41824")
        save_at = create.find("Main_SaveProjectEx")
        self.assertGreater(render_at, -1, "create script never renders")
        self.assertLess(render_at, save_at, "create script must render before saving")

    def test_verify_script_asserts_every_parameter_within_tolerance(self):
        verify = RECALL_VERIFY.read_text()
        self.assertIn("count == #expected", verify)
        self.assertIn("math.abs(value - e.value) <= tol", verify)
        self.assertIn("PARAMETERS_MATCH", verify)
        self.assertIn("VERIFY_DONE", verify)
        self.assertIn("VERIFY_FAIL", verify)

    def test_arch_ci_runs_the_saved_recall_harness(self):
        workflow = WORKFLOW.read_text()
        self.assertIn("bash tests/test_reaper_saved_recall.sh", workflow)
        # In CI a SKIP hides a broken toolchain, so the job must actually run.
        self.assertIn("grep -q 'SKIP - ' recall.log", workflow)


class ArdourSavedRecallHarness(unittest.TestCase):
    """Saved-session parameter recall for the drive-effect CLAP in headless Ardour.

    Ardour is not a native CLAP host, so the recall goes through the same
    clap-wrapper VST3 shim route as the host-load gate. The harness probes a
    heavy toolchain (faust + faust2clap + cmake + the VST3 SDK + Ardour), so an
    environment without Ardour must report skip, never pass — and the Arch CI
    job must actually execute the harness, never skip it.
    """

    SCRIPT = ROOT / "tests/test_clap_ardour_saved_recall.sh"
    CREATE = ROOT / "tests/ardour-host-load/recall_create.lua"
    VERIFY = ROOT / "tests/ardour-host-load/recall_verify.lua"
    ALTER = ROOT / "tests/ardour-host-load/alter_saved_recall.py"
    ANALYZE = ROOT / "tests/ardour-host-load/analyze_recall.py"
    PATCH = ROOT / "tests/ardour-host-load/clap-arch-param-preserve.patch"

    @classmethod
    def setUpClass(cls):
        # One throwaway dir for every report this class writes: the harness's
        # real CI artifact lives at build/ardour-saved-recall.json and a unit
        # test must not clobber it (or litter /tmp per call).
        cls._tmp = tempfile.mkdtemp(prefix="recall-contract-")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def run_harness(self, extra_env=None, out=None):
        env = os.environ.copy()
        # A throwaway output path: the harness's real CI artifact lives at
        # build/ardour-saved-recall.json and a unit test must not clobber it.
        out = out or Path(self._tmp) / "report.json"
        env.update({
            "ARDOUR_LUA": "/nonexistent/ardour-lua",
            "ARDOUR_NEW_SESSION": "/nonexistent/ardour-new_session",
            "ARDOUR_VST3_SCANNER": "/nonexistent/scanner",
            "ARDOUR_RECALL_OUT": str(out),
        })
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            ["bash", str(self.SCRIPT)], capture_output=True, text=True, check=False, env=env
        )

    def test_missing_ardour_reports_skip_never_pass(self):
        out = Path(self._tmp) / "skip-report.json"
        result = self.run_harness(out=out)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("SKIPPED", result.stdout)
        self.assertNotIn("test_clap_ardour_saved_recall: PASS", result.stdout + result.stderr)
        report = json.loads(out.read_text())
        self.assertEqual(report["ardour"]["status"], "skipped")
        # Legs that never ran must be honest in the JSON too: exit null, not a
        # fabricated 0 (review round 2).
        self.assertIsNone(report["ardour"]["negative_control"]["exit"])
        self.assertIsNone(report["ardour"]["negative_arch_control"]["exit"])
        self.assertEqual(report["ardour"]["saved_state"]["status"], "not-run")
        # REQUIRE_RECALL=1 turns the same silent environment into a failure.
        result = self.run_harness({"REQUIRE_RECALL": "1"})
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)

    def test_harness_loads_the_drive_effect_clap_through_the_shim_path(self):
        sh = self.SCRIPT.read_text()
        # The committed prompt fixture, built through the real synth prompt, not
        # an ad-hoc DSP string.
        self.assertIn("tests/fixtures/prompts/drive-effect.txt", sh)
        self.assertIn("synth prompt", sh)
        self.assertIn("synth compile", sh)
        # The same shim as the host-load gate: patched clap-wrapper VST3 plus
        # the vendored arch handler flip, scanned with the stock scanner.
        self.assertIn("clap-wrapper", sh)
        self.assertIn("MisbehaviourHandler::Terminate", sh)
        self.assertIn("clap-wrapper-ardour-scan.patch", sh)
        self.assertIn("ardour-vst3-scanner", sh)
        # The new vendor patch for the activate()-resets-parameters finding.
        self.assertIn("clap-arch-param-preserve.patch", sh)
        patch = self.PATCH.read_text()
        self.assertIn("fParamStateHeld", patch)
        self.assertIn("fDSP->init(sampleRate)", patch)

    def test_harness_sets_a_non_default_value_and_states_tolerance(self):
        sh = self.SCRIPT.read_text()
        self.assertIn("PARAM_TOL=${PARAM_TOL:-1e-5}", sh)
        # Targets are keyed by the DSP's own hslider names/defaults.
        self.assertIn("SET_PARAMS_SPEC=${SET_PARAMS_SPEC:-'drive=0.38;mix=0.47'}", sh)
        # A target that is not actually non-default is refused, and every DSP
        # parameter must have a target before the harness continues.
        self.assertIn("is not non-default", sh)
        self.assertIn("no non-default target supplied", sh)
        self.assertIn("hslider", sh)
        # The drive-effect fixture declares drive init 65 / mix init 1, so
        # 0.38 / 0.47 are non-default normalized targets.
        self.assertIn("65", FIXTURE.read_text())
        # The count and the defaults come from the compiled DSP source; the
        # plugin's read defaults must match, which pins the index mapping.
        create = self.CREATE.read_text()
        self.assertIn("DSP_DEFAULTS", create)
        self.assertIn("DSP_DEFAULTS", sh)
        self.assertIn("the DSP declares its default as", create)
        # Ardour 9.x through the VST3 shim enumerates the wrapper's MIDI
        # pseudo-parameters too, so "every parameter" must mean every DSP
        # parameter, not every automatable entry Ardour lists.
        self.assertIn("automatable", create)
        self.assertIn("plugin exposes %d automatable parameters, the DSP declares %d", create)

    def test_harness_saves_and_reopens_in_a_new_process(self):
        sh = self.SCRIPT.read_text()
        # Two separate luasession invocations: the verify leg cannot reuse any
        # state of the create process.
        self.assertIn("recall_create.lua", sh)
        self.assertIn("recall_verify.lua", sh)
        verify = self.VERIFY.read_text()
        self.assertIn("load_session(dir, snapshot)", verify)
        create = self.CREATE.read_text()
        self.assertIn('s:save_state("")', create)
        # The verify leg exports post-save.wav from the reopened session.
        self.assertIn('export("post-save")', verify)

    def test_verify_script_asserts_every_parameter_within_tolerance(self):
        verify = self.VERIFY.read_text()
        # The recalled value must be read from the loaded plugin and compared
        # against the value captured before the save, per-parameter tolerance.
        self.assertIn("get_processor_param(proc, row.index)", verify)
        self.assertIn("math.abs(value - row.value) > tol", verify)
        self.assertIn("PARAMETERS_MATCH", verify)
        self.assertIn("VERIFY_DONE", verify)
        self.assertIn("differs after reopen", verify)
        self.assertIn("drive processor not found", verify)
        # Binding by "last match wins" would silently assert against the wrong
        # processor if a second track ever carried a drive-named plugin.
        self.assertIn("drive processor is ambiguous", verify)
        # And processor enumeration must terminate, not silently truncate at
        # the loop cap.
        self.assertIn("did not end within 256 entries", verify)
        # The defaults reference render must actually have reset the
        # parameters: a silently refused set would otherwise fail the
        # separation gate for the wrong reason.
        self.assertIn("refused for the defaults render", verify)
        self.assertIn("default did not stick", verify)

    def test_negative_control_alters_a_saved_value_and_must_fail(self):
        sh = self.SCRIPT.read_text()
        self.assertIn("alter_saved_recall.py", sh)
        # The negative control must fail the verify, not just run.
        self.assertIn("negative control PASSED (an altered saved value was accepted)", sh)
        self.assertIn("negative control: rejected", sh)
        self.assertIn("negative control failed for the wrong reason", sh)
        alter = self.ALTER.read_text()
        # The altered value lives inside the serialized CLAP state chunk, and
        # the helper verifies it parsed the expected values before altering.
        self.assertIn("refusing to edit an unparsed state", alter)
        self.assertIn("no component state chunk", alter)
        self.assertIn("base64", alter)
        self.assertIn("ALTERED index=", alter)
        # The negative control also alters the <Port> value: otherwise it
        # silently rests on the chunk being the host's sole authority.
        self.assertIn("<Port", alter)

    def test_alter_helper_edits_a_synthetic_saved_session(self):
        # Executable contract: build a synthetic vst3-state XML around a Comp
        # chunk carrying two CLAP floats, then halve the first and require the
        # same arithmetic back out of the rewritten file.
        import importlib.util as imp
        spec = imp.spec_from_file_location("alter_saved_recall", self.ALTER)
        module = imp.module_from_spec(spec)
        spec.loader.exec_module(module)
        count, a, b = 2, 38.0, 0.47
        comp = struct.pack("<I", count) + struct.pack("<ff", a, b)
        # VST3StreamAdapter wire layout: header at 0, the "List" chunk list at
        # the offset recorded at byte 40, then the Comp component state.
        stream = bytearray(88 + len(comp))
        stream[0:4] = b"VST3"
        struct.pack_into("<q", stream, 40, 48)
        stream[48:52] = b"List"
        struct.pack_into("<i", stream, 52, 1)
        stream[56:60] = b"Comp"
        struct.pack_into("<q", stream, 60, 88)
        struct.pack_into("<q", stream, 68, len(comp))
        stream[88:88 + len(comp)] = comp
        chunk = base64.b64encode(bytes(stream)).decode()
        xml = ("<Session><Plugins><Processor id=\"9\" type=\"vst3\">"
               "<Controllable name=\"drive\" parameter=\"0\"/>"
               f"<vst3><Port id=\"0\" value=\"0.379999995\"/><chunk>{chunk}</chunk>"
               "<Port id=\"1\" value=\"0.469999999\"/></vst3></Processor></Plugins></Session>")
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "src.ardour"
            out = Path(td) / "out.ardour"
            src.write_text(xml)
            tsv = Path(td) / "plain.tsv"
            tsv.write_text(f"0\t{a}\n1\t{b}\n")
            argv = ["x", str(src), str(out), str(tsv), "0"]
            self.assertEqual(module.main(argv), 0)
            written = out.read_text()
            self.assertNotEqual(written, xml)
            back = re.search(r"<chunk>([^<]+)</chunk>", written).group(1)
            payload = base64.b64decode(back)
            off = struct.unpack_from("<q", payload, 40)[0]
            i = off + 4 + 4
            cid = payload[i:i + 4]
            self.assertEqual(cid, b"Comp")
            comp_off = struct.unpack_from("<q", payload, i + 4)[0]
            vals = struct.unpack_from("<2f", payload, comp_off + 4)
            self.assertAlmostEqual(vals[0], a * 0.5, places=4)
            self.assertAlmostEqual(vals[1], b, places=6)
            # The matching <Port> value must be halved as well, so the control
            # cannot pass on a host that restores parameters from <Port>.
            ports = dict(re.findall(r'<Port id="(\d+)" value="([^"]+)"', written))
            self.assertAlmostEqual(float(ports["0"]), 0.379999995 * 0.5, places=6)
            self.assertAlmostEqual(float(ports["1"]), 0.469999999, places=6)
            # An out-of-range index must refuse, not corrupt the stream.
            argv = ["x", str(src), str(out), str(tsv), "7"]
            with self.assertRaises(SystemExit):
                module.main(argv)
            src.write_text(xml)
            with tempfile.NamedTemporaryFile(suffix=".tsv", delete=False) as fh:
                fh.write(f"0\t{a}\n1\t{b}\n".encode())
                plain7 = fh.name
            argv = ["x", str(src), str(out), plain7, "7"]
            with self.assertRaises(SystemExit):
                module.main(argv)
            # A session without the <Port> entry must refuse loudly: silently
            # altering only the chunk would weaken the negative control
            # (review round 2: the skip used to be silent).
            no_port = ('<Session><Plugins><Processor id="9" type="vst3">'
                       f"<vst3><chunk>{chunk}</chunk></vst3></Processor></Plugins></Session>")
            src.write_text(no_port)
            out.unlink()
            with self.assertRaises(SystemExit):
                module.main(argv)
            self.assertFalse(out.exists())
            # And so must an unexpected serialization (attributes reordered):
            # the control may not guess, it must fail the harness.
            src.write_text(xml.replace('<Port id="0" value="0.379999995"/>',
                                       '<Port value="0.379999995" id="0"/>'))
            with self.assertRaises(SystemExit):
                module.main(argv)

    def test_audio_comparison_is_phase_invariant_and_non_vacuous(self):
        sh = self.SCRIPT.read_text()
        # Sample-exact comparison cannot hold across two processes (the stock
        # Lua SinGen keeps its phase), so the audio evidence is spectral and
        # must also differ from the plugin's defaults render.
        self.assertNotIn("check-match", sh)
        self.assertIn("analyze_recall.py", sh)
        self.assertIn("defaults.wav", sh)
        analyze = self.ANALYZE.read_text()
        self.assertIn("goertzel", analyze)
        self.assertIn("h3_ratio_agrees", analyze)
        self.assertIn("distinct_from_defaults", analyze)
        self.assertIn("RECALL_AUDIO_VERDICT", analyze)
        # The pre-save render is a gate too: a broken pre-save render must not
        # become the reference a green post-save is compared against.
        self.assertIn("pre_tone", analyze)
        # The verify leg must render the defaults reference after post-save.
        verify = self.VERIFY.read_text()
        self.assertLess(verify.find('export("post-save")'), verify.find('export("defaults")'))
        self.assertIn("DEFAULTS", verify)

    def test_arch_ci_runs_the_ardour_saved_recall_harness(self):
        workflow = WORKFLOW.read_text()
        self.assertIn(
            "REQUIRE_RECALL=1 NEGATIVE_ARCH=1 bash tests/test_clap_ardour_saved_recall.sh",
            workflow)
        self.assertIn("name: ardour-saved-recall", workflow)
        # In CI a SKIP hides a broken toolchain, so the job must fail on it.
        self.assertIn("grep -q 'SKIPPED' ardour-recall.log", workflow)
        # and the job must fail when the negative control did not reject.
        self.assertIn("negative control did not reject", workflow)
        # The negative arch control re-proves the patch is load-bearing on
        # every CI run: a CLAP built without it must fail the reopen check.
        self.assertIn("negative arch control did not reject", workflow)
        self.assertIn("build/ardour-saved-recall.json", workflow)

    def test_negative_arch_control_rebuilds_without_the_patch(self):
        sh = self.SCRIPT.read_text()
        # A harness that patches the arch unconditionally cannot prove the
        # patch is load-bearing: CI rebuilds with the patch reversed and the
        # reopen check must reject that build.
        self.assertIn("NEGATIVE_ARCH", sh)
        self.assertIn("patch -p1 -R", sh)
        self.assertIn("negative arch control: rejected", sh)
        self.assertIn("the preserve patch is no longer load-bearing", sh)
        self.assertIn("negative arch control failed for the wrong reason", sh)

    def test_prebuilt_clap_provenance_is_honest(self):
        sh = self.SCRIPT.read_text()
        # With a caller-supplied CLAP the harness did not apply the patch, so
        # it must not claim "not-needed" (review round 1, finding HIGH):
        # provenance is unknown and the note carries a caveat.
        self.assertIn('param_patch=unknown-prebuilt', sh)
        self.assertIn("PROVENANCE CAVEAT", sh)
        # and the negative arch control is meaningless for a prebuilt CLAP.
        self.assertIn("negative arch control: not run (CLAP= given", sh)

    def test_ci_artifact_upload_fails_when_files_are_missing(self):
        workflow = WORKFLOW.read_text()
        # "warn" would let a broken run upload nothing and still look green
        # apart from a missing artifact (review round 2).
        block = re.search(
            r"name: ardour-saved-recall\n.*?if-no-files-found: (\w+)",
            workflow, re.DOTALL)
        self.assertIsNotNone(block)
        self.assertEqual(block.group(1), "error")

    def test_matrix_json_saved_recall_block_is_wired(self):
        rows = json.loads(RESULTS.read_text())["hosts"]
        block = rows["ardour"]["vst3_shim"]["saved_recall"]
        self.assertEqual(block["status"], "pass")
        self.assertEqual(block["param_tolerance"], 1e-5)
        self.assertTrue((ROOT / block["gate"]).is_file(), block["gate"])
        receipt = ROOT / block["receipt"]
        self.assertTrue(receipt.is_file(), block["receipt"])
        receipt_text = receipt.read_text()
        # The receipt must keep the "shim, not native CLAP" boundary and carry
        # the activation-reset finding with its measured reproduction.
        self.assertIn("not native Ardour CLAP support", receipt_text)
        self.assertIn("instanceResetUserInterface", receipt_text)
        self.assertIn("UNPATCHED saved CLAP state", receipt_text)
        self.assertIn("VERIFY_FAIL parameter 0 differs after reopen", receipt_text)
        self.assertIn("instanceResetUserInterface", self.PATCH.read_text())
        # the compatibility doc must tell the same story
        doc = DOC.read_text()
        self.assertIn("tests/test_clap_ardour_saved_recall.sh", doc)
        self.assertIn(block["gate"], doc)
        self.assertIn("saved-session parameter recall", doc.lower())
        self.assertIn(block["receipt"].split("/")[-1], doc)
        # and the runbook section
        guide = GUIDE.read_text()
        self.assertIn("### 6.1 Saved-session parameter recall", guide)
        self.assertIn("PARAM_TOL=1e-5", guide)
        self.assertIn("clap-arch-param-preserve.patch", guide)


if __name__ == "__main__":
    unittest.main(verbosity=1)

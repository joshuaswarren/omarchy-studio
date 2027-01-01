"""Contract tests for the CLAP host-compatibility matrix and its tone tool.

The DAW probes live in tests/test_clap_host_matrix.sh and the Arch CI job because
they need real/proprietary host binaries. These tests keep the committed matrix
honest in every CI environment: a PASS needs a committed receipt, an unsupported
host must not be presented as a CLAP host, and the tone measurement helper really
measures the WAV it writes.
"""
import importlib.util
import json
import os
import re
import shutil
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
        required = {
            "packaging/omarchy-studio-base/**", "ear/**", "synth/**", "tests/**",
            "tools/ci-synth-suites.sh", "tools/clap_tone.py", "tools/clap_drive_check.py",
            "tools/clap-host-load/**",
            "receipts/2026-12-31-clap-host-load/**",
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


if __name__ == "__main__":
    unittest.main(verbosity=1)

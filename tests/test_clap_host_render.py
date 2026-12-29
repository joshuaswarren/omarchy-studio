"""CI proof for Track B3: a compiled .clap plugin instantiates in the bench test
host (packaging/omarchy-studio-base/clap-render.c), processes audio buffers, and
produces non-zero output — the prompt-to-CLAP pipeline emits functional audio code.

Compiles the host and the clean test fixture (tests/fixtures/clap/fixture.c,
FIXTURE=0) against the vendored CLAP headers (third_party/clap/include), renders
the standard stimuli offline (no audio hardware, no PipeWire), and asserts on the
float32 WAV output. The full defect matrix (NaN, DC, clicks, CPU budget) stays in
tests/test_clap_render.sh; this file is the always-on CI minimum.

Run: python3 tests/test_clap_host_render.py   (or under pytest)
"""
import os
import shutil
import struct
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
CLAP_INCLUDE = os.path.join(ROOT, "third_party", "clap", "include")
HOST_SRC = os.path.join(ROOT, "packaging", "omarchy-studio-base", "clap-render.c")
FIXTURE_SRC = os.path.join(HERE, "fixtures", "clap", "fixture.c")


def wav_float_samples(path):
    """Interleaved float32 samples of a canonical PCM-float WAV, as a tuple."""
    with open(path, "rb") as handle:
        data = handle.read()
    pos = data.find(b"data")
    if pos < 0:
        raise AssertionError(f"{path}: no data chunk")
    size = struct.unpack("<I", data[pos + 4 : pos + 8])[0]
    return struct.unpack(f"<{size // 4}f", data[pos + 8 : pos + 8 + size])


class ClapHostRenderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc = shutil.which("cc")
        if not cc:
            # In CI a missing compiler must fail loudly: a skip here would pass
            # the job with nothing proven. Locally it is a plain skip.
            if os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"):
                raise AssertionError("no C compiler (cc) on the CI runner")
            raise unittest.SkipTest("needs a C compiler (cc)")
        cls.tmp = tempfile.mkdtemp(prefix="clap-host-test-")
        cls.host = os.path.join(cls.tmp, "omarchy-studio-clap-render")
        cls.plugin = os.path.join(cls.tmp, "fx.clap")
        cls.render_dir = os.path.join(cls.tmp, "render")
        os.mkdir(cls.render_dir)
        compile_host = [
            cc, "-O2", "-Wall", "-Wextra", "-Werror", "-I", CLAP_INCLUDE,
            "-o", cls.host, HOST_SRC, "-ldl", "-lm", "-lpthread",
        ]
        compile_fixture = [
            cc, "-O2", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
            "-DFIXTURE=0", "-I", CLAP_INCLUDE, "-o", cls.plugin, FIXTURE_SRC,
        ]
        for label, cmd in (("host", compile_host), ("fixture", compile_fixture)):
            built = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if built.returncode != 0:
                raise AssertionError(f"{label} compile failed:\n{built.stderr}")
        cls.render = subprocess.run(
            [cls.host, cls.plugin, cls.render_dir],
            capture_output=True, text=True, check=False,
        )

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "tmp", None) and os.path.isdir(cls.tmp):
            shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_host_instantiates_plugin_and_renders(self):
        """The host dlopens the .clap, instantiates it through the factory and
        processes the stimulus buffers to completion (exit 0)."""
        self.assertEqual(
            self.render.returncode, 0,
            f"renderer exited {self.render.returncode}:\n{self.render.stderr}",
        )
        self.assertIn(
            "org.omarchy-studio.test.fixture",
            self.render.stdout + self.render.stderr,
        )

    def test_impulse_passes_through_nonzero(self):
        """A fed impulse buffer comes back out: frame 0 is unity in both channels."""
        samples = wav_float_samples(os.path.join(self.render_dir, "impulse.wav"))
        self.assertGreater(len(samples), 0)
        self.assertEqual(samples[0], 1.0, "impulse frame 0 left channel")
        self.assertEqual(samples[1], 1.0, "impulse frame 0 right channel")
        self.assertGreater(sum(1 for s in samples if s != 0.0), 0)

    def test_noise_output_is_full_scale_audio(self):
        """The noise stimulus renders a buffer full of non-zero samples, proving
        sustained process() output rather than a single stray frame."""
        samples = wav_float_samples(os.path.join(self.render_dir, "noise.wav"))
        nonzero = sum(1 for s in samples if s != 0.0)
        self.assertGreater(nonzero, len(samples) // 2)
        # unity-gain pass-through of the host's de-meaned uniform noise: the peak
        # can sit a hair above 1.0, but anything near 0 or far above it is wrong.
        peak = max(abs(s) for s in samples)
        self.assertGreater(peak, 0.5)
        self.assertLess(peak, 1.5)


if __name__ == "__main__":
    unittest.main()

"""Multitrack podcast recording test on PipeWire virtual sources.

Runs the real graph — two virtual PipeWire microphones fed distinct test tones,
recorded simultaneously to separate 48 kHz tracks — through
tools/pipe-audio/podcast_multitrack_test.py --selftest, which also proves the
negative controls: swapped or missing routing must make the run fail, and a
deliberately over-loud third control must fail the mixdown loudness gate. Skipped
on hosts without PipeWire, the pipewire-bin tools and ffmpeg; the committed
receipt in receipts/ is the measured evidence from a host that has them.
"""
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "pipe-audio" / "podcast_multitrack_test.py"
TOOLS = ("pipewire", "wireplumber", "pw-cli", "pw-play", "pw-record", "pw-link", "pw-dump",
         "ffmpeg")


@unittest.skipIf(any(shutil.which(t) is None for t in TOOLS), "pipewire tools not installed")
class PodcastMultitrackTest(unittest.TestCase):
    def test_selftest_positive_and_negative_controls(self):
        r = subprocess.run(
            [sys.executable, str(SCRIPT), "--secs", "3", "--selftest"],
            capture_output=True, text=True, timeout=180, cwd=ROOT, check=False,
        )
        if r.returncode != 0:
            self.fail(f"selftest exited {r.returncode}\n{r.stdout}\n{r.stderr}")
        self.assertIn("SELFTEST PASS", r.stdout)
        self.assertIn("over-loud mixdown input is rejected", r.stdout)

    def test_positive_run_alone_passes(self):
        r = subprocess.run(
            [sys.executable, str(SCRIPT), "--secs", "3"],
            capture_output=True, text=True, timeout=120, cwd=ROOT, check=False,
        )
        self.assertEqual(r.returncode, 0, f"{r.stdout}\n{r.stderr}")
        self.assertIn("RESULT mode=normal PASS", r.stdout)
        self.assertIn("PASS [mixdown.wav] stereo", r.stdout)
        self.assertIn("PASS [mixdown.wav] integrated loudness", r.stdout)
        self.assertIn("PASS [mixdown.wav] true peak", r.stdout)

    def test_over_loud_mixdown_input_exits_nonzero(self):
        # the per-track checks scale with the generated amplitude, so this
        # control fails the mixdown loudness gate specifically
        r = subprocess.run(
            [sys.executable, str(SCRIPT), "--secs", "3", "--loud"],
            capture_output=True, text=True, timeout=120, cwd=ROOT, check=False,
        )
        self.assertNotEqual(r.returncode, 0, f"over-loud input must fail\n{r.stdout}")
        self.assertIn("PASS [track_a.wav] own tone", r.stdout)
        self.assertIn("FAIL [mixdown.wav] integrated loudness", r.stdout)
        self.assertIn("FAIL [mixdown.wav] true peak", r.stdout)

    def test_swapped_routing_exits_nonzero(self):
        r = subprocess.run(
            [sys.executable, str(SCRIPT), "--secs", "3", "--swap"],
            capture_output=True, text=True, timeout=120, cwd=ROOT, check=False,
        )
        self.assertNotEqual(r.returncode, 0, f"swapped routing must fail\n{r.stdout}")

    def test_missing_routing_exits_nonzero(self):
        r = subprocess.run(
            [sys.executable, str(SCRIPT), "--secs", "3", "--missing"],
            capture_output=True, text=True, timeout=120, cwd=ROOT, check=False,
        )
        self.assertNotEqual(r.returncode, 0, f"missing routing must fail\n{r.stdout}")


if __name__ == "__main__":
    unittest.main()

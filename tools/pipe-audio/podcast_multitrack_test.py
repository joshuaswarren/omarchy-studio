#!/usr/bin/env python3
"""Headless multitrack podcast recording test on PipeWire virtual sources.

Two virtual microphones — PipeWire `Audio/Source/Virtual` null-audio nodes — are
each fed a distinct test tone (mic A 440 Hz, mic B 997 Hz, both 48 kHz mono) and
recorded at the same time to separate 48 kHz mono WAV tracks, the way a podcast
host records each guest's mic to its own track. Every link in the graph is made
explicitly with pw-link port IDs, so the test proves the routing it claims:

  tone A -> pw-play -> podcast_mic_a:input   podcast_mic_a:capture -> pw-record -> track_a.wav
  tone B -> pw-play -> podcast_mic_b:input   podcast_mic_b:capture -> pw-record -> track_b.wav

Each track is then checked for:
  - 48 kHz mono WAV with the expected duration,
  - a non-silent signal whose dominant content is its own tone at the generated
    amplitude,
  - the other mic's tone below the crosstalk threshold,
  - spectral purity: once the own-tone projection is removed, little is left.

The two tracks are then mixed down to one stereo master with a fixed command —
guest hard left, host hard right, join applies no gain — and the mixdown itself
is gated, the Mix discipline from docs/music-podcast-workflow.md (measured, not
trusted):

  ffmpeg -nostdin -y -i track_a.wav -i track_b.wav \
    -filter_complex '[0:a][1:a]join=inputs=2:channel_layout=stereo[out]' \
    -map '[out]' -c:a pcm_s16le -ar 48000 mixdown.wav
  ffmpeg -nostdin -i mixdown.wav -af ebur128=peak=true -f null -   # LUFS I, true peak

The mixdown must be a 48 kHz stereo WAV carrying the expected content duration,
sit inside the integrated-loudness window and stay under the true-peak ceiling
documented in docs/music-podcast-workflow.md (the nominal two-tone master
measures about -6.4 LUFS integrated and -5.3 dBTP true peak).

The whole graph runs on a private PipeWire daemon (its own PIPEWIRE_RUNTIME_DIR)
that the script starts and stops itself, so it is safe to run headless next to a
desktop session — it never touches the user's real audio graph. No session
manager, no D-Bus, no Pulse compatibility layer: only `pipewire` plus the
pw-cli/pw-play/pw-record/pw-link/pw-dump tools from pipewire-bin.

Negative controls:
  --swap     recorders are wired to the wrong microphones; the crosstalk checks
             must fail and the script must exit non-zero.
  --missing  mic B's capture is never linked to its recorder; the silence check
             must fail and the script must exit non-zero.
  --loud     the tones are generated 5.6 dB hot: the per-track checks still pass
             (their amplitude window scales with the generated amplitude) but the
             mixdown loudness gate must fail and the script must exit non-zero.
  --selftest runs the positive run plus all three negative controls in fresh
             private instances and exits 0 only when the positive passes and
             every negative exits non-zero.

Usage: podcast_multitrack_test.py [--secs S] [--out DIR] [--swap|--missing|--loud|--selftest]

Exit codes: 0 pass, 1 a check failed, 2 setup error, 77 tools missing.

The per-track analysis is dependency-free pure Python; mixing and metering the
mixdown additionally need ffmpeg from the PATH.
"""
import argparse
import json
import math
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
import wave

RATE = 48000
FREQ_A = 440.0
FREQ_B = 997.0
AMP = 0.5              # nominal tone amplitude, both mics
AMP_LOUD = 0.95        # --loud negative control: +5.6 dB over the nominal 0.5
AMP_MIN_RATIO = 0.40   # own-tone amplitude must sit inside [0.4, 1.3] x the
AMP_MAX_RATIO = 1.30   # generated amplitude (0.20..0.65 at the nominal 0.5)
DUR_TOL = 0.5          # seconds of recording-length slack
EDGE = 0.3             # seconds trimmed from each end before analysis
XTALK_MAX = 0.02       # other-tone amplitude ceiling (-28 dB below the tone)
RESIDUAL_MAX = 0.30    # residual rms / signal rms after the own tone is removed
TONE_PAD = 2.0         # tone files are this much longer than the recording
SETTLE = 0.8           # pause between playback start and recording start

# Mixdown loudness gate; the limits are documented (with the full mixdown
# command) in docs/music-podcast-workflow.md. Each amp-0.5 tone sits alone in
# its own stereo channel and EBU R128 sums channel energies, so the nominal
# mixdown measures about -6.4 LUFS integrated with a true peak near -5.3 dBTP
# (the 997 Hz tone's interpolated overshoot sits ~0.7 dB over its -6 dBFS
# sample peak); the +5.6 dB-hot --loud master reads about -0.8 LUFS / +0.3 dBTP
# and must be rejected. Production masters target -16 LUFS stereo with a
# -1 dBTP ceiling; the same ebur128 command meters those too.
MIXDOWN = "mixdown.wav"
LUFS_MIN = -8.0
LUFS_MAX = -5.0
TP_MAX = -4.0          # dBTP ceiling for the test master

REQUIRED_TOOLS = (
    "pipewire", "wireplumber", "pw-cli", "pw-play", "pw-record", "pw-link", "pw-dump",
    "ffmpeg",  # mixdown + ebur128 metering
)


def bail(msg):
    print(f"podcast-multitrack: {msg}", file=sys.stderr)
    sys.exit(2)


def need_tools():
    missing = [t for t in REQUIRED_TOOLS if shutil.which(t) is None]
    if missing:
        print(f"podcast-multitrack: SKIP (missing tools: {', '.join(missing)})", file=sys.stderr)
        sys.exit(77)


def run_pw(args, env, timeout=15, check=True):
    r = subprocess.run(args, capture_output=True, text=True, timeout=timeout, env=env, check=False)
    if check and r.returncode:
        raise RuntimeError(f"{' '.join(args)} failed ({r.returncode}): {r.stderr.strip()}")
    return r


def tone_file(path, freq, secs, amp=AMP):
    n = int(secs * RATE)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        step = 2.0 * math.pi * freq / RATE
        frames = b"".join(
            struct.pack("<h", int(amp * 32767 * math.sin(step * i))) for i in range(n)
        )
        w.writeframes(frames)


def pw_dump(env):
    r = run_pw(["pw-dump"], env)
    return json.loads(r.stdout)


def find_node(dump, name):
    for obj in dump:
        if obj.get("type") == "PipeWire:Interface:Node" and obj["info"]["props"].get("node.name") == name:
            return obj["id"], obj["info"]["props"]
    return None, None


def node_ports(dump, node_id):
    """{(direction, port.name): port.id} for one node."""
    out = {}
    for obj in dump:
        if obj.get("type") != "PipeWire:Interface:Port":
            continue
        p = obj["info"]["props"]
        if p.get("node.id") == node_id:
            out[(p.get("port.direction"), p.get("port.name"))] = obj["id"]
    return out


def dump_links(env):
    """Set of (output-port-id, input-port-id) the daemon currently holds."""
    links = set()
    for obj in pw_dump(env):
        if obj.get("type") != "PipeWire:Interface:Link":
            continue
        info = obj.get("info") or {}
        out_id = info.get("output-port-id")
        in_id = info.get("input-port-id")
        if out_id is None or in_id is None:
            props = info.get("props") or {}
            out_id = props.get("link.output.port")
            in_id = props.get("link.input.port")
        try:
            links.add((int(out_id), int(in_id)))
        except (TypeError, ValueError):
            continue
    return links


def project(samples, freq):
    """Single-frequency correlation of `samples` with a sine at exactly `freq`.

    Returns (amplitude, cos-part, sin-part) where amplitude is scaled so a pure
    sine of amplitude A reads A, and the best-fit reconstruction of the tone in
    the window is (2/N) * (cos-part * cos(wt) + sin-part * sin(wt)). Exact-frequency
    correlation needs no DFT binning, and the other test tone — hundreds of Hz
    away over a multi-second window — is suppressed far below the crosstalk floor.
    """
    n = len(samples)
    step = 2.0 * math.pi * freq / RATE
    acc_re = 0.0
    acc_im = 0.0
    cosv = math.cos(0.0)
    sinv = math.sin(0.0)
    cstep = math.cos(step)
    sstep = math.sin(step)
    for i, x in enumerate(samples):
        acc_re += x * cosv
        acc_im += x * sinv
        cosv, sinv = cosv * cstep - sinv * sstep, sinv * cstep + cosv * sstep
        if i % 4096 == 4095:  # periodic renormalisation against fp drift
            scale = math.hypot(cosv, sinv)
            cosv /= scale
            sinv /= scale
    mag = 2.0 * math.hypot(acc_re, acc_im) / n
    return mag, acc_re, acc_im


def analyze(path, own_freq, other_freq, expect_secs, expect_amp=AMP):
    """Check one recorded track. Returns (ok, list-of-result-lines)."""
    lines = []

    def res(name, ok, detail):
        lines.append((name, ok, detail))
        return ok

    try:
        with wave.open(str(path), "rb") as w:
            rate = w.getframerate()
            ch = w.getnchannels()
            frames = w.getnframes()
            raw = w.readframes(frames)
    except (wave.Error, EOFError, OSError) as exc:
        res("wav readable", False, f"{path}: {exc}")
        return False, lines

    ok = True
    ok &= res("sample rate 48000", rate == RATE, f"rate={rate}")
    ok &= res("mono", ch == 1, f"channels={ch}")
    if rate != RATE or frames == 0:
        res("tone-bearing content present", False, "empty or wrong-rate stream")
        return False, lines

    count = frames // ch if ch else 0
    samples = [v / 32768.0 for v in struct.unpack(f"<{count * ch}h", raw[: count * ch * 2])]
    if ch > 1:
        samples = samples[::ch]

    # The file leads with a fraction of a second of silence while the record
    # links are made, so measure the tone-bearing content span itself: the
    # first-to-last sample above the noise floor is what must match the
    # recording length, not the raw file.
    floor = 0.05
    first = next((i for i, v in enumerate(samples) if abs(v) > floor), None)
    last = next((i for i in range(len(samples) - 1, -1, -1) if abs(samples[i]) > floor), None)
    if first is None or last is None or last - first < RATE // 2:
        res("tone-bearing content present", False, f"file duration {frames/rate:.3f}s, no steady tone")
        return False, lines
    content_dur = (last - first) / RATE
    ok &= res(
        f"content duration within +/-{DUR_TOL}s of {expect_secs}s",
        abs(content_dur - expect_secs) <= DUR_TOL,
        f"content={content_dur:.3f}s (file {frames/rate:.3f}s incl. wiring lead-in)",
    )

    edge = int(EDGE * RATE)
    x = samples[first + edge: last - edge]
    if len(x) < RATE // 2:
        res("enough steady-state audio", False, f"only {len(x)/RATE:.3f}s inside the content span")
        return False, lines

    rms = math.sqrt(sum(v * v for v in x) / len(x))
    ok &= res("non-silent", rms >= 0.02, f"rms={rms:.4f}")

    amp_min = AMP_MIN_RATIO * expect_amp
    amp_max = AMP_MAX_RATIO * expect_amp
    amp_own, own_re, own_im = project(x, own_freq)
    amp_other, _, _ = project(x, other_freq)
    ok &= res(
        f"own tone ({own_freq:.0f} Hz) at the generated amplitude",
        amp_min <= amp_own <= amp_max,
        f"amplitude={amp_own:.3f} (generated {expect_amp})",
    )
    ok &= res(
        f"other tone ({other_freq:.0f} Hz) below crosstalk",
        amp_other <= XTALK_MAX,
        f"amplitude={amp_other:.4f} (ceiling {XTALK_MAX})",
    )

    # subtract the best-fit own tone; what is left should be small
    n = len(x)
    step = 2.0 * math.pi * own_freq / RATE
    cosv = 1.0
    sinv = 0.0
    cstep = math.cos(step)
    sstep = math.sin(step)
    rsq = 0.0
    for i, v in enumerate(x):
        fit = (2.0 / n) * (own_re * cosv + own_im * sinv)
        d = v - fit
        rsq += d * d
        cosv, sinv = cosv * cstep - sinv * sstep, sinv * cstep + cosv * sstep
        if i % 4096 == 4095:
            scale = math.hypot(cosv, sinv)
            cosv /= scale
            sinv /= scale
    rrms = math.sqrt(rsq / n)
    ratio = rrms / rms if rms else 1.0
    ok &= res(
        "spectral purity (residual after own-tone removal)",
        ratio <= RESIDUAL_MAX,
        f"residual/rms={ratio:.3f} (ceiling {RESIDUAL_MAX})",
    )
    return ok, lines


def ebur128(wav):
    """ffmpeg's ebur128 summary for one file: (integrated LUFS, true peak dBTP).

    Same parse as omarchy-audio-mcp's pipewire_measure: split off the Summary
    block, then read the I and Peak values (peak=true makes Peak the 4x
    oversampled true peak, i.e. dBTP despite ffmpeg's dBFS label).
    """
    r = subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-i", wav,
         "-af", "ebur128=peak=true", "-f", "null", "-"],
        capture_output=True, text=True, timeout=60, check=False,
    )
    if r.returncode:
        raise RuntimeError(f"ffmpeg ebur128 failed ({r.returncode}): {r.stderr.strip()[-400:]}")
    summary = r.stderr.rsplit("Summary:", 1)[-1]
    loudness = re.search(r"\bI:\s+(-?[\d.]+) LUFS", summary)
    peak = re.search(r"Peak:\s+(-?[\d.]+|-inf) dBFS", summary)
    if loudness is None or peak is None:
        raise RuntimeError("ffmpeg did not report integrated loudness and true peak")
    return float(loudness[1]), float(peak[1]) if peak[1] != "-inf" else float("-inf")


def mixdown_checks(path, expect_secs):
    """Gate the stereo mixdown master: format, duration, loudness, true peak."""
    lines = []

    def res(name, ok, detail):
        lines.append((name, ok, detail))
        return ok

    try:
        with wave.open(str(path), "rb") as w:
            rate = w.getframerate()
            ch = w.getnchannels()
            frames = w.getnframes()
            raw = w.readframes(frames)
    except (wave.Error, EOFError, OSError) as exc:
        res("wav readable", False, f"{path}: {exc}")
        return False, lines

    ok = True
    ok &= res("sample rate 48000", rate == RATE, f"rate={rate}")
    ok &= res("stereo", ch == 2, f"channels={ch}")
    if rate != RATE or ch != 2 or frames == 0:
        res("tone-bearing content present", False, "empty or wrong-format stream")
        return False, lines

    # same content-span rule as the tracks: the lead-in while the record links
    # are made is not content, so measure first-to-last frame above the floor
    count = frames * ch
    s = struct.unpack(f"<{count}h", raw[: count * 2])
    floor = 0.05
    first = None
    last = None
    for i in range(frames):
        if max(abs(s[2 * i]), abs(s[2 * i + 1])) / 32768.0 > floor:
            if first is None:
                first = i
            last = i
    if first is None or last is None or last - first < RATE // 2:
        res("tone-bearing content present", False, f"file duration {frames/rate:.3f}s, no steady tone")
        return False, lines
    content_dur = (last - first) / RATE
    ok &= res(
        f"content duration within +/-{DUR_TOL}s of {expect_secs}s",
        abs(content_dur - expect_secs) <= DUR_TOL,
        f"content={content_dur:.3f}s (file {frames/rate:.3f}s incl. wiring lead-in)",
    )

    lufs, tp = ebur128(path)
    ok &= res(
        "integrated loudness within the documented window",
        LUFS_MIN <= lufs <= LUFS_MAX,
        f"I={lufs:.2f} LUFS (window {LUFS_MIN:.1f}..{LUFS_MAX:.1f})",
    )
    ok &= res(
        "true peak under the documented ceiling",
        tp <= TP_MAX,
        f"true peak={tp:.2f} dBTP (ceiling {TP_MAX:.1f})",
    )
    return ok, lines


class Graph:
    """A private PipeWire daemon plus the virtual-mic graph, cleaned up on close."""

    def __init__(self, workdir):
        self.workdir = workdir
        self.runtime = tempfile.mkdtemp(prefix="pwrt-", dir=workdir)
        os.chmod(self.runtime, 0o700)
        self.env = dict(
            os.environ,
            PIPEWIRE_RUNTIME_DIR=self.runtime,
            XDG_RUNTIME_DIR=self.runtime,
            DBUS_SESSION_BUS_ADDRESS="/dev/null",
        )
        self.daemon = None
        self.procs = []

    def start(self):
        log = open(os.path.join(self.workdir, "pipewire-daemon.log"), "w")
        self.daemon = subprocess.Popen(
            ["pipewire"], stdout=log, stderr=subprocess.STDOUT, env=self.env
        )
        sock = os.path.join(self.runtime, "pipewire-0")
        for _ in range(50):
            if os.path.exists(sock):
                break
            if self.daemon.poll() is not None:
                bail(f"private pipewire exited at startup; see {log.name}")
            time.sleep(0.1)
        else:
            bail("private pipewire socket never appeared")
        # a session manager is required: without one the null-audio adapter
        # nodes never grow their ports. All stream linking is still explicit —
        # every stream is created with --target 0, so wireplumber only activates
        # the virtual devices and never wires a stream for us.
        wlog = open(os.path.join(self.workdir, "wireplumber.log"), "w")
        self.manager = subprocess.Popen(
            ["wireplumber"], stdout=wlog, stderr=subprocess.STDOUT, env=self.env
        )
        time.sleep(1.0)

    def spawn(self, args):
        p = subprocess.Popen(
            args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=self.env
        )
        self.procs.append(p)
        return p

    def close(self):
        for p in self.procs:
            if p.poll() is None:
                p.terminate()
        for p in self.procs:
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
        if getattr(self, "manager", None) is not None:
            self.manager.terminate()
            try:
                self.manager.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.manager.kill()
        if self.daemon is not None:
            self.daemon.terminate()
            try:
                self.daemon.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.daemon.kill()
        shutil.rmtree(self.runtime, ignore_errors=True)


def one_run(secs, outdir, mode):
    """Run the multitrack recording once. Returns (passed, report-text)."""
    report = []

    def log(msg):
        report.append(msg)
        print(msg)

    os.makedirs(outdir, exist_ok=True)
    graph = Graph(outdir)
    env = graph.env
    recs = []
    try:
        graph.start()
        log(f"private pipewire up (runtime {graph.runtime})")

        # two virtual mono microphones
        for name, desc in (("podcast_mic_a", "Podcast Mic A"), ("podcast_mic_b", "Podcast Mic B")):
            run_pw(
                [
                    "pw-cli", "create-node", "adapter",
                    "{ factory.name=support.null-audio-sink"
                    f" node.name={name} node.description=\"{desc}\""
                    " media.class=Audio/Source/Virtual object.linger=true"
                    " audio.channels=1 audio.position=[ MONO ] }",
                ],
                env,
            )
        time.sleep(0.5)

        amp = AMP_LOUD if mode == "loud" else AMP
        tone_a = os.path.join(outdir, "tone_a.wav")
        tone_b = os.path.join(outdir, "tone_b.wav")
        tone_file(tone_a, FREQ_A, secs + TONE_PAD, amp)
        tone_file(tone_b, FREQ_B, secs + TONE_PAD, amp)

        def port_of(dump, node, direction, token):
            node_id, _ = find_node(dump, node)
            if node_id is None:
                raise RuntimeError(f"stream/node {node} missing from the graph")
            for (d, pname), pid in node_ports(dump, node_id).items():
                if d == direction and pname and pname.startswith(token):
                    return pid
            raise RuntimeError(f"{node}: no {direction} port starting with {token}")

        def wire(env, wanted, label):
            for src, dst in sorted(wanted):
                run_pw(["pw-link", str(src), str(dst)], env)
            missing = wanted - dump_links(env)
            if missing:
                raise RuntimeError(f"{label}: links the daemon does not hold: {sorted(missing)}")

        # players first, none of them autolinked (--target 0); wire the tones
        # into the virtual mics explicitly by port ID
        graph.spawn(["pw-play", "--target", "0", "-P", "{ node.name = play_a }", tone_a])
        graph.spawn(["pw-play", "--target", "0", "-P", "{ node.name = play_b }", tone_b])
        time.sleep(0.6)
        dump = pw_dump(env)
        wire(env, {
            (port_of(dump, "play_a", "out", "output"), port_of(dump, "podcast_mic_a", "in", "input")),
            (port_of(dump, "play_b", "out", "output"), port_of(dump, "podcast_mic_b", "in", "input")),
        }, "playback routing")
        log("tones feeding the virtual mics; settling before the recorders open")

        # settle, then open both recorders at the same time and wire the mic
        # captures explicitly — this is the routing the test proves
        time.sleep(SETTLE)
        rec_a_path = os.path.join(outdir, "track_a.wav")
        rec_b_path = os.path.join(outdir, "track_b.wav")
        rec_a = graph.spawn(
            ["pw-record", "--target", "0", "-P", "{ node.name = rec_a }",
             "--rate", str(RATE), "--channels", "1", "--format", "s16", rec_a_path]
        )
        rec_b = graph.spawn(
            ["pw-record", "--target", "0", "-P", "{ node.name = rec_b }",
             "--rate", str(RATE), "--channels", "1", "--format", "s16", rec_b_path]
        )
        recs = [rec_a, rec_b]
        time.sleep(0.5)
        dump = pw_dump(env)
        mic_a_out = port_of(dump, "podcast_mic_a", "out", "capture")
        mic_b_out = port_of(dump, "podcast_mic_b", "out", "capture")
        rec_a_in = port_of(dump, "rec_a", "in", "input")
        rec_b_in = port_of(dump, "rec_b", "in", "input")
        if mode == "swap":
            wanted = {(mic_a_out, rec_b_in), (mic_b_out, rec_a_in)}
        elif mode == "missing":
            wanted = {(mic_a_out, rec_a_in)}  # mic_b capture deliberately never linked
        else:
            wanted = {(mic_a_out, rec_a_in), (mic_b_out, rec_b_in)}
        for src, dst in sorted(wanted):
            run_pw(["pw-link", str(src), str(dst)], env)
        links = dump_links(env)
        unmade = wanted - links
        if unmade and mode != "missing":
            raise RuntimeError(f"record routing: links the daemon does not hold: {sorted(unmade)}")
        log(f"record routing wired explicitly ({len(wanted)} links, mode={mode})")

        log(f"recording both tracks simultaneously for {secs}s ...")
        time.sleep(secs)
        for r in recs:
            if r.poll() is None:
                r.send_signal(signal.SIGINT)
        for r in recs:
            try:
                r.wait(timeout=5)
            except subprocess.TimeoutExpired:
                r.kill()

        expect = {"track_a.wav": (FREQ_A, FREQ_B), "track_b.wav": (FREQ_B, FREQ_A)}
        passed = True
        for wav, (own, other) in sorted(expect.items()):
            ok, lines = analyze(os.path.join(outdir, wav), own, other, secs, expect_amp=amp)
            passed &= ok
            for name, good, detail in lines:
                log(f"  {'PASS' if good else 'FAIL'} [{wav}] {name}: {detail}")

        # mixdown: the two recorded tracks to one stereo master (guest hard
        # left, host hard right, join applies no gain), then the loudness gate
        # documented in docs/music-podcast-workflow.md
        mix_path = os.path.join(outdir, MIXDOWN)
        r = subprocess.run(
            ["ffmpeg", "-nostdin", "-y",
             "-i", rec_a_path, "-i", rec_b_path,
             "-filter_complex",
             "[0:a][1:a]join=inputs=2:channel_layout=stereo[out]",
             "-map", "[out]", "-c:a", "pcm_s16le", "-ar", str(RATE), mix_path],
            capture_output=True, text=True, timeout=60, check=False,
        )
        if r.returncode != 0:
            log(f"  FAIL [mixdown.wav] ffmpeg mixdown exited {r.returncode}: {r.stderr.strip()[-300:]}")
            passed = False
        else:
            ok, lines = mixdown_checks(mix_path, secs)
            passed &= ok
            for name, good, detail in lines:
                log(f"  {'PASS' if good else 'FAIL'} [mixdown.wav] {name}: {detail}")

        log(f"RESULT mode={mode} {'PASS' if passed else 'FAIL'}")
        return passed, "\n".join(report)
    except (RuntimeError, subprocess.SubprocessError, OSError) as exc:
        log(f"RESULT mode={mode} ERROR: {exc}")
        return False, "\n".join(report)
    finally:
        graph.close()


def selftest(secs, outdir):
    print("== selftest: positive run (correct routing) ==")
    pos_ok, _ = one_run(secs, os.path.join(outdir, "positive"), "normal")
    print("== selftest: negative control (swapped routing) ==")
    swap_ok, _ = one_run(secs, os.path.join(outdir, "negative-swap"), "swap")
    print("== selftest: negative control (missing routing) ==")
    miss_ok, _ = one_run(secs, os.path.join(outdir, "negative-missing"), "missing")
    print("== selftest: negative control (over-loud mixdown input) ==")
    loud_ok, loud_report = one_run(secs, os.path.join(outdir, "negative-loud"), "loud")

    results = []
    results.append(("positive run passes", pos_ok))
    results.append(("swapped routing is rejected (exit non-zero)", not swap_ok))
    results.append(("missing routing is rejected (exit non-zero)", not miss_ok))
    results.append(("over-loud mixdown input is rejected (exit non-zero)", not loud_ok))
    results.append((
        "over-loud input trips the mixdown loudness gate specifically",
        "FAIL [mixdown.wav] integrated loudness" in loud_report
        and "FAIL [mixdown.wav] true peak" in loud_report,
    ))
    print("== selftest summary ==")
    allok = True
    for name, good in results:
        allok &= good
        print(f"  {'PASS' if good else 'FAIL'} {name}")
    print(f"SELFTEST {'PASS' if allok else 'FAIL'}")
    return allok


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--secs", type=float, default=3.0, help="recording length per track (default 3)")
    ap.add_argument("--out", default=None, help="output directory (default a temp dir)")
    ctl = ap.add_mutually_exclusive_group()
    ctl.add_argument("--swap", action="store_true", help="negative control: swap the recorder wiring")
    ctl.add_argument("--missing", action="store_true", help="negative control: never link mic B's capture")
    ctl.add_argument("--loud", action="store_true", help="negative control: generate the tones over-loud")
    ctl.add_argument("--selftest", action="store_true", help="positive run plus all three negative controls")
    args = ap.parse_args()

    need_tools()
    outdir = args.out or tempfile.mkdtemp(prefix="podcast-multitrack-")
    os.makedirs(outdir, exist_ok=True)

    if args.selftest:
        ok = selftest(args.secs, outdir)
    else:
        mode = ("swap" if args.swap else "missing" if args.missing
                else "loud" if args.loud else "normal")
        ok, _report = one_run(args.secs, outdir, mode)
    print(f"artifacts in {outdir}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

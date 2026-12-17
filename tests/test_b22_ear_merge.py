"""Teeth probe: pipewire_measure must merge ear telemetry onto the ebur128 core.

Runs against fakes for pw-record/ffprobe/ffmpeg and a fake ear binary, so the
merge branch (OMARCHY_STUDIO_EAR_BIN / PATH lookup) is proven without PipeWire.
Run: python3 tools/test_b22_ear_merge.py  (exit 0 = merge proven)
"""
import json
import os
import subprocess
import sys
import tempfile
import wave


def main():
    d = tempfile.mkdtemp(prefix="b22-probe-")
    ear = os.path.join(d, "omarchy-studio-ear")
    with open(ear, "w") as f:
        f.write('#!/bin/sh\n'
                'echo \'{"masking_pairs":["1kHz>2kHz"],"spectrum_db":[1,2],'
                '"crest_db":3.5,"extra":true}\'\n')
    os.chmod(ear, 0o755)
    os.environ["OMARCHY_STUDIO_EAR_BIN"] = ear
    os.environ["PATH"] = d + os.pathsep + os.environ["PATH"]

    # The mcp package is not a test dependency; FastMCP is only a decorator
    # container here, so a minimal stub keeps this probe dependency-free.
    import types

    mcp_stub = types.ModuleType("mcp")
    server_stub = types.ModuleType("mcp.server")
    fastmcp_stub = types.ModuleType("mcp.server.fastmcp")

    class _FakeMCP:
        def __init__(self, *a, **k):
            self.registered = {}

        def tool(self, *a, **k):
            def deco(fn):
                self.registered[fn.__name__] = fn
                return fn
            return deco

    fastmcp_stub.FastMCP = _FakeMCP
    mcp_stub.server = server_stub
    server_stub.fastmcp = fastmcp_stub
    sys.modules["mcp"] = mcp_stub
    sys.modules["mcp.server"] = server_stub
    sys.modules["mcp.server.fastmcp"] = fastmcp_stub

    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "audio-mcp"))
    from omarchy_audio_mcp import pipewire as pw

    app = _FakeMCP()
    pw.register(app)
    pipewire_measure = app.registered["pipewire_measure"]

    graph = [{"type": "PipeWire:Interface:Node",
              "info": {"props": {"object.serial": "31",
                                 "media.class": "Audio/Sink",
                                 "node.name": "probe"}}}]
    pw.pipewire_graph = lambda: graph

    def fake_ffprobe(argv, **kw):
        return subprocess.CompletedProcess(argv, 0, "", str(3 * 48000))

    def fake_ffmpeg(argv, **kw):
        err = "Summary:\nI: -20.0 LUFS\nPeak: -10.0 dBFS"
        return subprocess.CompletedProcess(argv, 0, "", err)

    # Real ear shape: dict masking_pairs, and true_peak_dbtp present so the
    # merge must NOT overwrite the ffmpeg core's value.
    ear_json = json.dumps({
        "masking_pairs": [{"masker_hz": 1000.0, "masked_hz": 2000.0, "depth_db": 4.5}],
        "spectrum_db": [1, 2], "crest_db": 3.5, "true_peak_dbtp": -0.5, "extra": True,
    })

    def fake_ear(argv, **kw):
        return subprocess.CompletedProcess(argv, 0, ear_json, "")

    orig_run = subprocess.run

    def patched(argv, capture_output=False, text=False, timeout=None, **kw):
        env = os.environ
        if not argv:
            return subprocess.CompletedProcess([], 0, "", "")
        head = argv[0]
        if head == "pw-record":
            path = argv[-1]
            with wave.open(path, "wb") as w:
                w.setnchannels(2)
                w.setsampwidth(4)
                w.setframerate(48000)
                w.writeframes(b"\x00" * 8 * 3 * 48000)
            return subprocess.CompletedProcess(argv, 0, "", "")
        if head == "ffprobe":
            return fake_ffprobe(argv)
        if head == "ffmpeg":
            return fake_ffmpeg(argv)
        if head == ear or head.endswith("omarchy-studio-ear"):
            if env.get("EAR_MODE") == "crash":
                return subprocess.CompletedProcess(argv, 3, "", "boom")
            if env.get("EAR_MODE") == "timeout":
                raise subprocess.TimeoutExpired(argv, 15)
            return fake_ear(argv)
        return orig_run(argv, capture_output=capture_output, text=text)

    def fake_run(*args, capture_output=False, text=True, timeout=None, **kw):
        argv = args[0] if args and isinstance(args[0], list) else list(args)
        head = argv[0] if argv else ""
        if head == "pw-dump":
            return json.dumps(graph)
        if head == "ffprobe":
            return str(3 * 48000)
        if head == "ffmpeg":
            return ""  # stderr goes through capture_output=False here; unused
        raise AssertionError(f"unexpected host command {head}")

    pw.run = fake_run

    class _FakeSubprocess:
        """Stands in for the stdlib module inside pipewire_measure only."""

        run = staticmethod(patched)

    pw.subprocess = _FakeSubprocess()

    m = pipewire_measure(31, seconds=3)
    print(json.dumps(m))
    # Core keys win: ffmpeg's true peak must survive ear's own true_peak_dbtp.
    assert m["integrated_lufs"] == -20.0, m
    assert m["true_peak_dbtp"] == -10.0, m
    assert m["masking_pairs"] == [
        {"masker_hz": 1000.0, "masked_hz": 2000.0, "depth_db": 4.5}], m
    assert m["spectrum_db"] == [1, 2], m
    assert m["crest_db"] == 3.5, m
    assert m["extra"] is True, m
    print("TEETH OK: ear telemetry merged, ffmpeg core keys untouched")

    # Bad paths must all fall back to the intact ebur128 core.
    for mode, label in (("crash", "crashing ear"), ("timeout", "hung ear")):
        os.environ["EAR_MODE"] = mode
        try:
            m2 = pipewire_measure(31, seconds=3)
            assert m2["integrated_lufs"] == -20.0, (label, m2)
            assert m2["true_peak_dbtp"] == -10.0, (label, m2)
            assert "masking_pairs" not in m2, (label, m2)
            print(f"FALLBACK OK: {label} keeps the ebur128 core")
        finally:
            os.environ.pop("EAR_MODE")

    # A mistyped binary path (FileNotFoundError) also falls back.
    real_bin = os.environ["OMARCHY_STUDIO_EAR_BIN"]
    os.environ["OMARCHY_STUDIO_EAR_BIN"] = "/nonexistent/omarchy-studio-ear-typo"
    try:
        m3 = pipewire_measure(31, seconds=3)
        assert m3["integrated_lufs"] == -20.0, m3
        assert m3["true_peak_dbtp"] == -10.0, m3
        assert "masking_pairs" not in m3, m3
        print("FALLBACK OK: missing binary keeps the ebur128 core")
    finally:
        os.environ["OMARCHY_STUDIO_EAR_BIN"] = real_bin


if __name__ == "__main__":
    main()

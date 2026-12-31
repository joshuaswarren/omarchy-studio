//! The PipeWire tap end to end against the REAL CLI binary: a stub
//! pw-record on PATH validates its arguments (--raw --format f32
//! --rate 48000 --channels 2 - and --target ear-stub-source) and only then
//! cats the pre-written EBU Tech 3341 test-1 frames as raw f32 LE;
//! `omarchy-studio-ear tap --node ear-stub-source` runs as a subprocess and
//! its meter lines must read -23.0 +- 0.1. The stub failing its arg check
//! fails the test.

use std::process::Command;
use std::sync::{Mutex, MutexGuard};

/// Every test here holds this for its whole body. Tests run on parallel
/// threads: a child forked while another thread has its stub open for writing
/// inherits that descriptor until it execs, and running the stub meanwhile
/// fails with "Text file busy".
static STUB_AND_SPAWN: Mutex<()> = Mutex::new(());

fn serialized() -> MutexGuard<'static, ()> {
    // A failed test poisons the lock; the others must still report their own result.
    STUB_AND_SPAWN.lock().unwrap_or_else(|e| e.into_inner())
}

#[test]
fn the_pipewire_tap_meters_a_stub_recorder_headless() {
    let _guard = serialized();
    let dir = std::env::temp_dir().join(format!("ear-tap-live-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let stub = dir.join("pw-record");
    std::fs::write(
        &stub,
        "#!/bin/sh\nraw=no\nformat=\nrate=\nchannels=\ntarget=\nwhile [ $# -gt 0 ]; do\n  case \"$1\" in\n    --raw) raw=yes;;\n    --format) format=\"$2\"; shift;;\n    --rate) rate=\"$2\"; shift;;\n    --channels) channels=\"$2\"; shift;;\n    --target) target=\"$2\"; shift;;\n  esac\n  shift\ndone\n[ \"$raw\" = yes ] || { echo \"missing --raw\" >&2; exit 1; }\n[ \"$format\" = f32 ] || { echo \"missing --format f32\" >&2; exit 1; }\n[ \"$rate\" = 48000 ] || { echo \"missing --rate 48000\" >&2; exit 1; }\n[ \"$channels\" = 2 ] || { echo \"missing --channels 2\" >&2; exit 1; }\n[ \"$target\" = ear-stub-source ] || { echo \"missing --target ear-stub-source\" >&2; exit 1; }\n[ -s /tmp/ear-tap-live-frames.f32 ] || { echo \"empty frames file\" >&2; exit 1; }\ncat /tmp/ear-tap-live-frames.f32\n",
    )
    .unwrap();
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        std::fs::set_permissions(&stub, std::fs::Permissions::from_mode(0o755)).unwrap();
    }
    let fs = 48_000.0f64;
    let amp = 10f64.powf(-23.0 / 20.0);
    let n = fs as usize;
    let mut frames = Vec::with_capacity(n * 8);
    for i in 0..n {
        let v = (amp * (2.0 * std::f64::consts::PI * 997.0 * i as f64 / fs).sin()) as f32;
        frames.extend_from_slice(&v.to_le_bytes());
        frames.extend_from_slice(&v.to_le_bytes());
    }
    std::fs::write("/tmp/ear-tap-live-frames.f32", &frames).unwrap();

    let exe = env!("CARGO_BIN_EXE_omarchy-studio-ear");
    // PATH goes on the child, not the process: cargo runs tests on
    // parallel threads, and a process-global set_var races (w7J review).
    let out = Command::new(exe)
        .args([
            "tap",
            "--node",
            "ear-stub-source",
            "--rate",
            "48000",
            "--channels",
            "2",
        ])
        .env("PATH", format!("{}:{}", dir.display(), std::env::var("PATH").unwrap()))
        .output()
        .expect("the tap CLI must run");
    std::fs::remove_file("/tmp/ear-tap-live-frames.f32").ok();

    let stdout_len = out.stdout.len();
    let stderr_text = String::from_utf8_lossy(&out.stderr).into_owned();
    let status_code = out.status.code();
    let text = String::from_utf8(out.stdout).unwrap();
    let lines: Vec<&str> = text.lines().collect();
    assert!(
        out.status.success(),
        "tap exited {:?}: {}",
        out.status.code(),
        String::from_utf8_lossy(&out.stderr)
    );
    assert!(
        lines.len() >= 2,
        "{lines} lines; stderr: {stderr_text}; status: {status_code:?}; stdout bytes: {stdout_len}",
        lines = lines.len()
    );
    let last = lines.last().unwrap();
    let momentary: f64 = last
        .split("\"momentary_lufs\":")
        .nth(1)
        .unwrap()
        .split(',')
        .next()
        .unwrap()
        .parse()
        .unwrap();
    assert!((momentary - (-23.0)).abs() < 0.1, "got {momentary}");
    // The meter line is a valid JSON object: braces balanced, no orphan
    // suffix after the closing brace (the #22-class broken suffix).
    assert!(last.starts_with('{') && last.ends_with('}'), "{last}");
    assert!(!last.contains(",}") && !last.contains("},\""), "{last}");
}

#[test]
fn the_pipewire_tap_forwards_a_low_quantum_latency_profile() {
    let _guard = serialized();
    // `ear tap --latency 64/48000` must reach the recorder as the
    // PIPEWIRE_LATENCY env eurorack-omarchy also honors: the stub echoes its
    // environment back on stderr (inherited by the tap) and emits silence.
    let dir = std::env::temp_dir().join(format!("ear-tap-latency-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let stub = dir.join("pw-record");
    std::fs::write(
        &stub,
        "#!/bin/sh\necho \"latency=$PIPEWIRE_LATENCY\" >&2\nhead -c 3840 /dev/zero\n",
    )
    .unwrap();
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        std::fs::set_permissions(&stub, std::fs::Permissions::from_mode(0o755)).unwrap();
    }

    let exe = env!("CARGO_BIN_EXE_omarchy-studio-ear");
    let out = Command::new(exe)
        .args(["tap", "--latency", "64/48000"])
        .env("PATH", format!("{}:{}", dir.display(), std::env::var("PATH").unwrap()))
        .output()
        .expect("the tap CLI must run");

    assert!(
        out.status.success(),
        "tap exited {:?}: {}",
        out.status.code(),
        String::from_utf8_lossy(&out.stderr)
    );
    let stderr = String::from_utf8(out.stderr).unwrap();
    assert!(
        stderr.contains("latency=64/48000"),
        "PIPEWIRE_LATENCY did not reach the recorder: {stderr}"
    );
}

#[test]
fn the_pipewire_tap_leaves_the_latency_env_untouched_without_the_flag() {
    let _guard = serialized();
    let dir = std::env::temp_dir().join(format!("ear-tap-nolat-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let stub = dir.join("pw-record");
    std::fs::write(
        &stub,
        "#!/bin/sh\necho \"latency=${PIPEWIRE_LATENCY-unset}\" >&2\nhead -c 3840 /dev/zero\n",
    )
    .unwrap();
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        std::fs::set_permissions(&stub, std::fs::Permissions::from_mode(0o755)).unwrap();
    }

    let exe = env!("CARGO_BIN_EXE_omarchy-studio-ear");
    let out = Command::new(exe)
        .args(["tap"])
        .env_remove("PIPEWIRE_LATENCY")
        .env("PATH", format!("{}:{}", dir.display(), std::env::var("PATH").unwrap()))
        .output()
        .expect("the tap CLI must run");

    assert!(out.status.success());
    let stderr = String::from_utf8(out.stderr).unwrap();
    assert!(
        stderr.contains("latency=unset"),
        "no flag must not invent a latency: {stderr}"
    );
}

#[test]
fn tap_rejects_a_malformed_latency_before_spawning_the_recorder() {
    let _guard = serialized();
    let exe = env!("CARGO_BIN_EXE_omarchy-studio-ear");
    for bad in ["64", "64/", "/48000", "0/48000", "64/0", "x/48000", "64/48000/2", "64ms"] {
        let out = Command::new(exe)
            .args(["tap", "--latency", bad])
            .output()
            .expect("the tap CLI must run");
        assert!(
            !out.status.success(),
            "--latency {bad} must be refused, not passed to pw-record"
        );
        assert!(
            String::from_utf8_lossy(&out.stderr).contains("frames/rate"),
            "--latency {bad}: {}",
            String::from_utf8_lossy(&out.stderr)
        );
    }
}

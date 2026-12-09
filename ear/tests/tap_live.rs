//! The PipeWire tap end to end against the REAL CLI binary: a stub
//! pw-record on PATH validates its arguments (--raw --format f32
//! --rate 48000 --channels 2 -) and only then cats the pre-written EBU
//! test-1 frames as raw f32 LE; `omarchy-studio-ear tap` runs as a
//! subprocess and its meter lines must read -23.0 +- 0.1. The stub failing
//! its arg check fails the test.

use std::process::Command;

#[test]
fn the_pipewire_tap_meters_a_stub_recorder_headless() {
    let dir = std::env::temp_dir().join(format!("ear-stub-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let stub = dir.join("pw-record");
    std::fs::write(
        &stub,
        "#!/bin/sh\nraw=no\ntarget=\nwhile [ $# -gt 0 ]; do\n  case \"$1\" in\n    --raw) raw=yes;;\n    --target) target=\"$2\"; shift;;\n  esac\n  shift\ndone\n[ \"$raw\" = yes ] || { echo \"missing --raw\" >&2; exit 1; }\n[ \"$target\" = ear-stub-source ] || { echo \"missing --target ear-stub-source\" >&2; exit 1; }\n[ -s /tmp/ear-stub-frames.f32 ] || { echo \"empty frames file\" >&2; exit 1; }\nexec cat /tmp/ear-stub-frames.f32\n",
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
    std::fs::write("/tmp/ear-stub-frames.f32", &frames).unwrap();

    let frames_size = std::fs::metadata("/tmp/ear-stub-frames.f32").unwrap().len();
    assert_eq!(
        frames_size,
        frames.len() as u64,
        "the frames file must survive to the spawn"
    );

    let exe = env!("CARGO_BIN_EXE_omarchy-studio-ear");
    let old_path = std::env::var("PATH").unwrap();
    std::env::set_var("PATH", format!("{}:{old_path}", dir.display()));
    let out = std::process::Command::new(exe)
        .args([
            "tap",
            "--node",
            "ear-stub-source",
            "--rate",
            "48000",
            "--channels",
            "2",
        ])
        .stderr(std::process::Stdio::inherit())
        .output()
        .expect("the tap CLI must run");
    std::env::set_var("PATH", old_path);
    std::fs::remove_file("/tmp/ear-stub-frames.f32").ok();

    assert!(
        out.status.success(),
        "tap exited {:?}: {}",
        out.status.code(),
        String::from_utf8_lossy(&out.stderr)
    );
    let stdout_len = out.stdout.len();
    let stderr_text = String::from_utf8_lossy(&out.stderr).into_owned();
    let status_code = out.status.code();
    let text = String::from_utf8(out.stdout).unwrap();
    let lines: Vec<&str> = text.lines().collect();
    assert!(
        lines.len() >= 2,
        "{} lines; stderr: {stderr_text}; status: {status_code:?}; stdout bytes: {stdout_len}",
        lines.len()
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

//! The analyze mode end to end: a stub HTTP endpoint on a real TcpListener
//! captures the request the real CLI binary sends (must carry the WAV as
//! base64 `input_audio`), replies a canned chat-completion, and the merged
//! document must contain both the deterministic telemetry and the model's
//! text. Unit checks cover the request shape, base64, and the tolerant
//! content extractor.

use omarchy_studio_ear::analyze::{b64_encode, build_request, extract_message_content};
use std::io::{Read, Write};
use std::net::TcpListener;
use std::process::Command;

#[test]
fn base64_matches_rfc4648_vectors() {
    assert_eq!(b64_encode(b""), "");
    assert_eq!(b64_encode(b"f"), "Zg==");
    assert_eq!(b64_encode(b"fo"), "Zm8=");
    assert_eq!(b64_encode(b"foo"), "Zm9v");
    assert_eq!(b64_encode(b"foob"), "Zm9vYg==");
    assert_eq!(b64_encode(b"fooba"), "Zm9vYmE=");
    assert_eq!(b64_encode(b"foobar"), "Zm9vYmFy");
}

#[test]
fn the_request_carries_model_prompt_and_wav() {
    let body = build_request("music-flamingo", "say \"wide\"", b"RIFFdata");
    assert!(body.contains("\"model\":\"music-flamingo\""), "{body}");
    assert!(
        body.contains("\"type\":\"input_audio\""),
        "missing input_audio part: {body}"
    );
    assert!(
        body.contains("\"data\":\"UklGRmRhdGE=\",\"format\":\"wav\""),
        "wav payload wrong: {body}"
    );
    // Quotes inside the prompt are escaped, not breaking the JSON.
    assert!(body.contains("say \\\"wide\\\""), "prompt unescaped: {body}");
}

#[test]
fn the_extractor_reads_message_content_not_other_fields() {
    // "content" appears earlier in the request-echo noise; the extractor
    // must anchor on "message" first.
    let resp = r#"{"content":"trap","choices":[{"message":{"role":"assistant","content":"the real\nanswer \"here\""}}]}"#;
    assert_eq!(
        extract_message_content(resp).as_deref(),
        Some("the real\nanswer \"here\"")
    );
    assert_eq!(extract_message_content("{}"), None);
    assert_eq!(
        extract_message_content(r#"{"message":{"content":42}}"#),
        None
    );
}

#[test]
fn analyze_merges_telemetry_and_model_text() {
    // A canned chat-completion server on an ephemeral port.
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port();
    let request_file = std::env::temp_dir().join(format!("ear-analyze-req-{port}.txt"));
    let req_path = request_file.clone();
    let server = std::thread::spawn(move || {
        let (mut sock, _) = listener.accept().unwrap();
        let mut buf = Vec::new();
        let mut chunk = [0u8; 65536];
        // Read until headers+body are complete per Content-Length.
        loop {
            let n = sock.read(&mut chunk).unwrap();
            if n == 0 {
                break;
            }
            buf.extend_from_slice(&chunk[..n]);
            let text = String::from_utf8_lossy(&buf);
            if let Some((head, body)) = text.split_once("\r\n\r\n") {
                let len: usize = head
                    .lines()
                    .find_map(|l| l.strip_prefix("Content-Length: "))
                    .and_then(|v| v.trim().parse().ok())
                    .unwrap_or(0);
                if body.len() >= len {
                    break;
                }
            }
        }
        std::fs::write(&req_path, &buf).unwrap();
        let body = r#"{"choices":[{"message":{"role":"assistant","content":"wide, vocal-forward, slightly boomy 200 Hz"}}]}"#;
        write!(
            sock,
            "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
            body.len(),
            body
        )
        .unwrap();
    });

    let exe = env!("CARGO_BIN_EXE_omarchy-studio-ear");
    let wav = concat!(env!("CARGO_MANIFEST_DIR"), "/tests/data/ebu_tech_3341_test1_48k.wav");
    let out = Command::new(exe)
        .args([
            "analyze",
            wav,
            "--endpoint",
            &format!("http://127.0.0.1:{port}/v1/chat/completions"),
            "--model",
            "music-flamingo",
        ])
        .output()
        .expect("the analyze CLI must run");
    server.join().unwrap();
    let request = std::fs::read_to_string(&request_file).unwrap();
    std::fs::remove_file(&request_file).ok();

    assert!(
        out.status.success(),
        "analyze exited {:?}: {}",
        out.status.code(),
        String::from_utf8_lossy(&out.stderr)
    );
    let doc = String::from_utf8(out.stdout).unwrap();
    assert!(doc.contains("\"lufs_i\":-23.0"), "telemetry missing: {doc}");
    assert!(
        doc.contains("wide, vocal-forward, slightly boomy 200 Hz"),
        "model text missing: {doc}"
    );
    assert!(doc.contains("\"model\":\"music-flamingo\""), "{doc}");
    assert!(
        request.contains("\"type\":\"input_audio\""),
        "endpoint never saw the audio part: {} bytes",
        request.len()
    );
}

#[test]
fn a_dead_endpoint_still_reports_telemetry_and_fails() {
    // Nothing listens on this port.
    let exe = env!("CARGO_BIN_EXE_omarchy-studio-ear");
    let wav = concat!(env!("CARGO_MANIFEST_DIR"), "/tests/data/ebu_tech_3341_test1_48k.wav");
    let out = Command::new(exe)
        .args([
            "analyze",
            wav,
            "--endpoint",
            "http://127.0.0.1:1/v1/chat/completions",
        ])
        .output()
        .expect("the analyze CLI must run");
    assert!(!out.status.success(), "dead endpoint must exit non-zero");
    let doc = String::from_utf8(out.stdout).unwrap();
    assert!(doc.contains("\"lufs_i\":-23.0"), "telemetry missing: {doc}");
    assert!(doc.contains("\"error\""), "error field missing: {doc}");
}

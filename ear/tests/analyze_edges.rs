//! The analyze client against awkward replies: a stub endpoint sends raw bytes, and `post_json` must
//! return a clear error (never panic, never hand back framing) for each broken one, plus the chunked
//! and status rules it accepts, and the edges of the tolerant content extractor.

use omarchy_studio_ear::analyze::{extract_message_content, post_json};
use std::io::{Read, Write};
use std::net::TcpListener;

/// Serve `reply` to one request on a free port, then close. Returns the URL.
fn serve_once(reply: Vec<u8>) -> (String, std::thread::JoinHandle<()>) {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port();
    let handle = std::thread::spawn(move || {
        let (mut sock, _) = listener.accept().unwrap();
        sock.set_read_timeout(Some(std::time::Duration::from_secs(5)))
            .unwrap();
        let mut seen = Vec::new();
        let mut buf = [0u8; 4096];
        // The body is "{}": read until the blank line plus two bytes arrived.
        while !seen.windows(4).any(|w| w == b"\r\n\r\n") || !seen.ends_with(b"{}") {
            // A client that never finishes its request ends the stub after 5 s: the test then fails.
            let n = sock.read(&mut buf).unwrap_or(0);
            if n == 0 {
                break;
            }
            seen.extend_from_slice(&buf[..n]);
        }
        let _ = sock.write_all(&reply);
    });
    (
        format!("http://127.0.0.1:{port}/v1/chat/completions"),
        handle,
    )
}

fn ask(reply: &str) -> Result<String, String> {
    let (url, server) = serve_once(reply.as_bytes().to_vec());
    let result = post_json(&url, "{}");
    server.join().unwrap();
    result
}

fn chunked(body: &str) -> String {
    format!("HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n{body}")
}

#[test]
fn a_huge_chunk_size_is_an_error_not_a_panic() {
    // usize::MAX and near it would overflow "start + size + 2".
    for size in [
        "ffffffffffffffff",
        "fffffffffffffffe",
        "fffffffffffffffd",
        "7fffffffffffffff",
    ] {
        let err = ask(&chunked(&format!("{size}\r\nabc\r\n0\r\n\r\n"))).expect_err(size);
        assert!(err.contains("truncated"), "{size}: {err}");
    }
    // More hex digits than a usize holds is a bad size, still an error.
    let err = ask(&chunked("10000000000000000\r\nabc\r\n0\r\n\r\n")).unwrap_err();
    assert!(err.contains("bad size"), "{err}");
}

#[test]
fn chunked_bodies_accept_extensions_uppercase_hex_trailers_and_an_empty_body() {
    assert_eq!(ask(&chunked("0\r\n\r\n")).unwrap(), "");
    assert_eq!(
        ask(&chunked("A\r\n0123456789\r\n0\r\n\r\n")).unwrap(),
        "0123456789"
    );
    assert_eq!(
        ask(&chunked("5;name=value\r\nhello\r\n0\r\n\r\n")).unwrap(),
        "hello"
    );
    assert_eq!(
        ask(&chunked(" 3 \r\nabc\r\n0\r\nTrailer: x\r\n\r\n")).unwrap(),
        "abc"
    );
    assert_eq!(
        ask(&chunked("2\r\nab\r\n1\r\nc\r\n0\r\n\r\n")).unwrap(),
        "abc"
    );
    // The data may itself hold a CRLF.
    assert_eq!(ask(&chunked("4\r\na\r\nb\r\n0\r\n\r\n")).unwrap(), "a\r\nb");
}

#[test]
fn broken_chunked_bodies_name_the_fault() {
    let err = ask(&chunked("3\r\nabc\r\n")).unwrap_err();
    assert!(
        err.contains("missing size line"),
        "no terminating chunk: {err}"
    );
    let err = ask(&chunked("3\r\nabcXY0\r\n\r\n")).unwrap_err();
    assert!(
        err.contains("truncated"),
        "data not followed by CRLF: {err}"
    );
    let err = ask(&chunked("3\r\nab")).unwrap_err();
    assert!(err.contains("truncated"), "short data: {err}");
    for cut in ["3\r\nabc", "3\r\nabc\r"] {
        let err = ask(&chunked(cut)).unwrap_err();
        assert!(
            err.contains("truncated"),
            "{cut:?} ends inside the closing CRLF: {err}"
        );
    }
    let err = ask(&chunked("zz\r\nabc\r\n0\r\n\r\n")).unwrap_err();
    assert!(err.contains("bad size"), "non-hex size: {err}");
    let err = ask(&chunked("\r\nabc\r\n0\r\n\r\n")).unwrap_err();
    assert!(err.contains("bad size"), "empty size: {err}");
    let err = ask(&chunked("3")).unwrap_err();
    assert!(err.contains("missing size line"), "no CRLF at all: {err}");
}

#[test]
fn only_a_transfer_encoding_header_that_lists_chunked_turns_on_deframing() {
    let plain = "5\r\nhello\r\n0\r\n\r\n";
    // Another header that mentions "chunked" does not.
    let body = ask(&format!(
        "HTTP/1.1 200 OK\r\nX-Note: chunked\r\n\r\n{plain}"
    ))
    .unwrap();
    assert_eq!(body, plain);
    let body = ask(&format!(
        "HTTP/1.1 200 OK\r\nTransfer-Encoding: identity\r\n\r\n{plain}"
    ))
    .unwrap();
    assert_eq!(body, plain);
    // A list that includes chunked does, in any case and with padding.
    for header in [
        "Transfer-Encoding: gzip, chunked",
        "transfer-encoding:  CHUNKED ",
        "TRANSFER-ENCODING: chunked",
    ] {
        let body = ask(&format!("HTTP/1.1 200 OK\r\n{header}\r\n\r\n{plain}")).unwrap();
        assert_eq!(body, "hello", "{header}");
    }
    // No transfer encoding: the body is returned as sent, up to the close.
    assert_eq!(
        ask("HTTP/1.1 200 OK\r\n\r\n{\"a\":1}").unwrap(),
        "{\"a\":1}"
    );
}

#[test]
fn status_codes_two_hundred_to_two_ninety_nine_are_ok_and_the_rest_are_errors() {
    for code in [200, 201, 204, 299] {
        assert!(
            ask(&format!("HTTP/1.1 {code} X\r\n\r\nok")).is_ok(),
            "{code}"
        );
    }
    for code in [199, 300, 301, 400, 404, 500, 503] {
        let err = ask(&format!("HTTP/1.1 {code} X\r\n\r\nno")).unwrap_err();
        assert!(
            err.contains("endpoint error") && err.contains(&code.to_string()),
            "{code}: {err}"
        );
    }
    let err = ask("HTTP/1.1 OK\r\n\r\nx").unwrap_err();
    assert!(err.contains("malformed HTTP status"), "{err}");
    let err = ask("garbage").unwrap_err();
    assert!(err.contains("malformed HTTP response"), "{err}");
    let err = ask("HTTP/1.1 200 OK\r\nContent-Type: x\r\n").unwrap_err();
    assert!(
        err.contains("malformed HTTP response"),
        "no blank line: {err}"
    );
}

fn content(json: &str) -> Option<String> {
    extract_message_content(json)
}

#[test]
fn the_extractor_handles_every_json_string_escape() {
    let json = r#"{"message":{"content":"a\nb\tc\rd\be\ff \"q\" \\ \/ \u00e9\u00E9 \u2603"}}"#;
    assert_eq!(
        content(json).as_deref(),
        Some("a\nb\tc\rd\u{8}e\u{c}f \"q\" \\ / \u{e9}\u{e9} \u{2603}")
    );
    // A lone low surrogate and a high surrogate at the end become the replacement character.
    assert_eq!(
        content(r#"{"message":{"content":"x\udc00y"}}"#).as_deref(),
        Some("x\u{fffd}y")
    );
    assert_eq!(
        content(r#"{"message":{"content":"x\ud83d"}}"#).as_deref(),
        Some("x\u{fffd}")
    );
    // A high surrogate followed by a non-surrogate escape keeps the next character.
    assert_eq!(
        content(r#"{"message":{"content":"\ud83d\u0041"}}"#).as_deref(),
        Some("\u{fffd}A")
    );
    // Non-ASCII text passes through untouched.
    assert_eq!(
        content("{\"message\":{\"content\":\"caf\u{e9} \u{1f525}\"}}").as_deref(),
        Some("caf\u{e9} \u{1f525}")
    );
    assert_eq!(
        content(r#"{"message":{"content":""}}"#).as_deref(),
        Some("")
    );
}

#[test]
fn the_extractor_returns_none_for_every_malformed_shape_without_panicking() {
    for json in [
        "",
        "{}",
        r#"{"content":"no message key"}"#,
        r#"{"message":{"role":"assistant"}}"#,
        r#"{"message":{"content"#,
        r#"{"message":{"content""#,
        r#"{"message":{"content":"#,
        r#"{"message":{"content": "#,
        r#"{"message":{"content":null}}"#,
        r#"{"message":{"content":42}}"#,
        r#"{"message":{"content":"unterminated"#,
        r#"{"message":{"content":"ends in a backslash\"#,
        r#"{"message":{"content":"bad \x escape"}}"#,
        r#"{"message":{"content":"short \u12"#,
        r#"{"message":{"content":"bad hex \uZZZZ"}}"#,
        r#"{"message":{"content":"split \u00"}}"#,
    ] {
        assert_eq!(content(json), None, "{json}");
    }
}

#[test]
fn the_extractor_allows_spaces_around_the_colon_and_takes_the_first_content_after_message() {
    assert_eq!(
        content(r#"{"message" : { "content" :   "spaced" }}"#).as_deref(),
        Some("spaced")
    );
    assert_eq!(
        content("{\"message\":{\"content\"\n:\t\"tabbed\"}}").as_deref(),
        Some("tabbed")
    );
    // A "content" before "message" is not the answer; text inside the answer that looks like a key is not either.
    let json = r#"{"content":"early","choices":[{"message":{"role":"assistant","content":"the \"message\" and \"content\" words"}}]}"#;
    assert_eq!(
        content(json).as_deref(),
        Some("the \"message\" and \"content\" words")
    );
    // The answer ends at the first unescaped quote.
    assert_eq!(
        content(r#"{"message":{"content":"one","tool":"two"}}"#).as_deref(),
        Some("one")
    );
}

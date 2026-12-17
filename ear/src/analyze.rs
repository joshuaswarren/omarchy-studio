//! The perceptual-analysis leg of issue #5: ships a WAV to an
//! OpenAI-audio-compatible chat endpoint (Music Flamingo / Audio Flamingo
//! 3 served on omarchy-mlx, a GPU box, or omarchy-cluster) and extracts
//! the reply. Zero dependencies like the rest of the crate: hand-rolled
//! base64, JSON string escaping, a minimal HTTP/1.1 POST, and a tolerant
//! `"content"` field extractor for the response.

use std::io::{Read, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::time::Duration;

/// The default critique prompt. It asks for the perceptual descriptors
/// Flamingo-class models produce well; callers substitute their own via
/// `--prompt`.
pub const DEFAULT_PROMPT: &str =
    "Analyze this mix. Report: mood and genre; instrumentation you can hear; \
     vocal presence and intelligibility; low-end balance; stereo width; \
     any masking between instruments you can hear; three concrete mix moves, \
     most impactful first.";

const B64: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

pub fn b64_encode(bytes: &[u8]) -> String {
    let mut out = String::with_capacity(bytes.len() / 3 * 4 + 4);
    for chunk in bytes.chunks(3) {
        let b = [
            chunk[0],
            *chunk.get(1).unwrap_or(&0),
            *chunk.get(2).unwrap_or(&0),
        ];
        let n = (b[0] as u32) << 16 | (b[1] as u32) << 8 | b[2] as u32;
        out.push(B64[(n >> 18) as usize & 63] as char);
        out.push(B64[(n >> 12) as usize & 63] as char);
        out.push(if chunk.len() > 1 {
            B64[(n >> 6) as usize & 63] as char
        } else {
            '='
        });
        out.push(if chunk.len() > 2 {
            B64[n as usize & 63] as char
        } else {
            '='
        });
    }
    out
}

pub fn json_escape(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 8);
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out
}

/// The OpenAI-audio chat-completions body: one user message with a text
/// part and an `input_audio` part carrying the WAV as base64. Served by
/// llama.cpp's audio builds, vLLM, and the Flamingo reference server.
pub fn build_request(model: &str, prompt: &str, wav: &[u8]) -> String {
    format!(
        "{{\"model\":\"{}\",\"temperature\":0.2,\"messages\":[{{\"role\":\"user\",\"content\":[{{\"type\":\"text\",\"text\":\"{}\"}},{{\"type\":\"input_audio\",\"input_audio\":{{\"data\":\"{}\",\"format\":\"wav\"}}}}]}}]}}",
        json_escape(model),
        json_escape(prompt),
        b64_encode(wav)
    )
}

struct Endpoint {
    host: String,
    port: u16,
    path: String,
}

fn parse_endpoint(url: &str) -> Result<Endpoint, String> {
    let rest = url
        .strip_prefix("http://")
        .ok_or_else(|| format!("endpoint must start with http:// (got {url})"))?;
    let (authority, path) = match rest.find('/') {
        Some(i) => (&rest[..i], &rest[i..]),
        None => (rest, "/"),
    };
    let (host, port) = match authority.rfind(':') {
        Some(i) => (
            &authority[..i],
            authority[i + 1..]
                .parse::<u16>()
                .map_err(|e| format!("endpoint port: {e}"))?,
        ),
        None => (authority, 80),
    };
    if host.is_empty() {
        return Err(format!("endpoint has no host: {url}"));
    }
    Ok(Endpoint {
        host: host.to_string(),
        port,
        path: path.to_string(),
    })
}

/// POST `body` as application/json and return the response body. Plain
/// HTTP/1.1 with `Connection: close` — the endpoint is a LAN model server,
/// not the internet; https is deliberately out of scope.
pub fn post_json(url: &str, body: &str) -> Result<String, String> {
    let ep = parse_endpoint(url)?;
    // ToSocketAddrs resolves names (localhost, LAN hosts); SocketAddr::parse
    // only accepts literals. Try each resolved address, keep the last error.
    let addrs: Vec<_> = (ep.host.as_str(), ep.port)
        .to_socket_addrs()
        .map_err(|e| format!("resolve {}:{}: {e}", ep.host, ep.port))?
        .collect();
    let mut last_err = String::from("no addresses");
    let mut stream = None;
    for addr in &addrs {
        match TcpStream::connect_timeout(addr, Duration::from_secs(5)) {
            Ok(s) => {
                stream = Some(s);
                break;
            }
            Err(e) => last_err = e.to_string(),
        }
    }
    let mut stream =
        stream.ok_or_else(|| format!("connect {}:{}: {last_err}", ep.host, ep.port))?;
    // Model inference is slow; reads wait, connects and writes don't.
    stream
        .set_read_timeout(Some(Duration::from_secs(300)))
        .and_then(|_| stream.set_write_timeout(Some(Duration::from_secs(30))))
        .map_err(|e| format!("timeout: {e}"))?;
    let head = format!(
        "POST {} HTTP/1.1\r\nHost: {}:{}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
        ep.path,
        ep.host,
        ep.port,
        body.len()
    );
    stream
        .write_all(head.as_bytes())
        .and_then(|_| stream.write_all(body.as_bytes()))
        .map_err(|e| format!("send: {e}"))?;
    let mut resp = String::new();
    stream
        .read_to_string(&mut resp)
        .map_err(|e| format!("read response: {e}"))?;
    let (head, body) = resp
        .split_once("\r\n\r\n")
        .ok_or_else(|| "malformed HTTP response".to_string())?;
    let status_line = head.lines().next().unwrap_or("");
    let code: u16 = status_line
        .split_whitespace()
        .nth(1)
        .and_then(|c| c.parse().ok())
        .ok_or_else(|| format!("malformed HTTP status: {status_line}"))?;
    if !(200..300).contains(&code) {
        return Err(format!("endpoint error: {status_line}"));
    }
    if head.lines().any(|l| {
        l.split_once(':').is_some_and(|(name, value)| {
            name.trim().eq_ignore_ascii_case("transfer-encoding")
                && value
                    .split(',')
                    .any(|v| v.trim().eq_ignore_ascii_case("chunked"))
        })
    }) {
        return dechunk(body);
    }
    Ok(body.to_string())
}

// Chunked bodies can split inside the JSON; de-frame before parsing.
fn dechunk(raw: &str) -> Result<String, String> {
    let bytes = raw.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut at = 0usize;
    loop {
        let eol = bytes[at..]
            .windows(2)
            .position(|w| w == b"\r\n")
            .ok_or("chunked body: missing size line")?
            + at;
        let size_str =
            std::str::from_utf8(&bytes[at..eol]).map_err(|_| "chunked body: bad size line")?;
        let size = usize::from_str_radix(size_str.split(';').next().unwrap_or("").trim(), 16)
            .map_err(|e| format!("chunked body: bad size {size_str}: {e}"))?;
        at = eol + 2;
        if size == 0 {
            break;
        }
        // Data plus its trailing CRLF must fit; a short body must error,
        // not leave `at` past the end for the next size-line scan. The size
        // comes off the wire, so the sum is checked: usize::MAX overflows.
        let end = at
            .checked_add(size)
            .and_then(|e| e.checked_add(2))
            .filter(|&e| e <= bytes.len())
            .ok_or("chunked body: truncated chunk")?;
        if &bytes[end - 2..end] != b"\r\n" {
            return Err("chunked body: truncated chunk".into());
        }
        out.extend_from_slice(&bytes[at..end - 2]);
        at = end;
    }
    String::from_utf8(out).map_err(|e| format!("chunked body not utf-8: {e}"))
}

/// Pull `choices[0].message.content` out of a chat-completions response
/// without a JSON parser: find `"message"`, then the first `"content"`
/// string field after it, and unescape it. Returns None when the shape
/// isn't there.
pub fn extract_message_content(response: &str) -> Option<String> {
    let msg_at = response.find("\"message\"")?;
    let key_at = response[msg_at..].find("\"content\"")? + msg_at;
    let mut i = key_at + "\"content\"".len();
    let bytes = response.as_bytes();
    while i < bytes.len() && (bytes[i] == b':' || bytes[i].is_ascii_whitespace()) {
        i += 1;
    }
    if i >= bytes.len() || bytes[i] != b'"' {
        return None;
    }
    i += 1;
    let mut out = String::new();
    while i < bytes.len() {
        match bytes[i] {
            b'"' => return Some(out),
            b'\\' => {
                i += 1;
                if i >= bytes.len() {
                    return None;
                }
                match bytes[i] {
                    b'n' => out.push('\n'),
                    b'r' => out.push('\r'),
                    b't' => out.push('\t'),
                    b'b' => out.push('\u{8}'),
                    b'f' => out.push('\u{c}'),
                    b'"' => out.push('"'),
                    b'\\' => out.push('\\'),
                    b'/' => out.push('/'),
                    b'u' => {
                        let hex = response.get(i + 1..i + 5)?;
                        let cp = u32::from_str_radix(hex, 16).ok()?;
                        if (0xd800..0xdc00).contains(&cp) {
                            // High surrogate: combine with the low surrogate
                            // that must follow, else emit the replacement char.
                            let lo = response
                                .get(i + 5..i + 11)
                                .and_then(|s| s.strip_prefix("\\u"))
                                .and_then(|h| u32::from_str_radix(h, 16).ok());
                            match lo {
                                Some(lo) if (0xdc00..0xe000).contains(&lo) => {
                                    let combined = 0x10000 + ((cp - 0xd800) << 10) + (lo - 0xdc00);
                                    out.push(char::from_u32(combined).unwrap_or('\u{fffd}'));
                                    i += 10;
                                }
                                _ => {
                                    out.push('\u{fffd}');
                                    i += 4;
                                }
                            }
                        } else {
                            out.push(char::from_u32(cp).unwrap_or('\u{fffd}'));
                            i += 4;
                        }
                    }
                    _ => return None,
                }
                i += 1;
            }
            b => {
                // Copy full UTF-8 sequences, not single bytes.
                let len = utf8_len(b);
                out.push_str(response.get(i..i + len)?);
                i += len;
            }
        }
    }
    None
}

fn utf8_len(first: u8) -> usize {
    match first {
        0x00..=0x7f => 1,
        0xc0..=0xdf => 2,
        0xe0..=0xef => 3,
        _ => 4,
    }
}

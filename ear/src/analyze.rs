//! The perceptual-analysis leg of issue #5: ships a WAV to an
//! OpenAI-audio-compatible chat endpoint (Music Flamingo / Audio Flamingo
//! 3 served on omarchy-mlx, a GPU box, or omarchy-cluster) and extracts
//! the reply. Zero dependencies like the rest of the crate: hand-rolled
//! base64, JSON string escaping, a minimal HTTP/1.1 POST, and a tolerant
//! `"content"` field extractor for the response.

use std::io::{Read, Write};
use std::net::TcpStream;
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
        let b = [chunk[0], *chunk.get(1).unwrap_or(&0), *chunk.get(2).unwrap_or(&0)];
        let n = (b[0] as u32) << 16 | (b[1] as u32) << 8 | b[2] as u32;
        out.push(B64[(n >> 18) as usize & 63] as char);
        out.push(B64[(n >> 12) as usize & 63] as char);
        out.push(if chunk.len() > 1 { B64[(n >> 6) as usize & 63] as char } else { '=' });
        out.push(if chunk.len() > 2 { B64[n as usize & 63] as char } else { '=' });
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
    let mut stream = TcpStream::connect_timeout(
        &format!("{}:{}", ep.host, ep.port)
            .parse()
            .map_err(|e| format!("endpoint address: {e}"))?,
        Duration::from_secs(5),
    )
    .map_err(|e| format!("connect {}:{}: {e}", ep.host, ep.port))?;
    // Model inference is slow; reads wait, connects don't.
    stream
        .set_read_timeout(Some(Duration::from_secs(300)))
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
    let (status, body) = resp
        .split_once("\r\n\r\n")
        .ok_or_else(|| "malformed HTTP response".to_string())?;
    if !status.starts_with("HTTP/") || !status.contains(" 2") {
        return Err(format!("endpoint error: {}", status.lines().next().unwrap_or(status)));
    }
    Ok(body.to_string())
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
                        out.push(char::from_u32(cp).unwrap_or('\u{fffd}'));
                        i += 4;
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

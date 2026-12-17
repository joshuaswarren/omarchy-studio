//! WAV (RIFF) parsing: 16-bit PCM, 24-bit PCM and 32-bit IEEE float, mono or
//! stereo, plain `data` chunks. Anything else is refused with a nameable
//! error rather than guessed at.

#[derive(Debug)]
pub struct Wav {
    pub sample_rate: f64,
    /// Deinterleaved channels, samples in [-1.0, 1.0).
    pub channels: Vec<Vec<f64>>,
    pub seconds: f64,
}

fn u16le(b: &[u8], at: usize) -> u16 {
    u16::from_le_bytes([b[at], b[at + 1]])
}

fn u32le(b: &[u8], at: usize) -> u32 {
    u32::from_le_bytes([b[at], b[at + 1], b[at + 2], b[at + 3]])
}

pub fn parse_wav(bytes: &[u8]) -> Result<Wav, String> {
    if bytes.len() < 44 || &bytes[0..4] != b"RIFF" || &bytes[8..12] != b"WAVE" {
        return Err("not a RIFF/WAVE file".into());
    }
    let (mut fmt, mut data): (Option<&[u8]>, Option<&[u8]>) = (None, None);
    let mut at = 12usize;
    while at + 8 <= bytes.len() {
        let id = &bytes[at..at + 4];
        let size = u32le(bytes, at + 4) as usize;
        let body = bytes.get(at + 8..at + 8 + size).ok_or("truncated chunk")?;
        match id {
            b"fmt " => fmt = Some(body),
            b"data" => data = Some(body),
            _ => {}
        }
        at += 8 + size + (size & 1); // chunks word-align
    }
    let fmt = fmt.ok_or("no fmt chunk")?;
    if fmt.len() < 16 {
        return Err("fmt chunk too short".into());
    }
    let data = data.ok_or("no data chunk")?;
    let format = u16le(fmt, 0);
    let channels = u16le(fmt, 2) as usize;
    let sample_rate = u32le(fmt, 4) as f64;
    let bits = u16le(fmt, 14) as usize;
    if sample_rate == 0.0 {
        return Err("zero sample rate".into());
    }
    if channels == 0 || channels > 2 {
        return Err("only mono and stereo are supported".into());
    }
    if !matches!((format, bits), (1, 16) | (1, 24) | (3, 32)) {
        return Err(format!("unsupported WAV format {format} at {bits} bits"));
    }
    let bytes_per_sample = bits / 8;
    let frame_width = bytes_per_sample * channels;
    if data.len() % frame_width != 0 {
        return Err("data length does not align to the frame width".into());
    }
    let frames = data.len() / frame_width;
    let mut out: Vec<Vec<f64>> = vec![Vec::with_capacity(frames); channels];
    let mut at = 0usize;
    for _ in 0..frames {
        for ch in out.iter_mut().take(channels) {
            let value = match (format, bits) {
                (1, 16) => i16::from_le_bytes([data[at], data[at + 1]]) as f64 / 32768.0,
                (1, 24) => {
                    let raw = (data[at] as i32)
                        | ((data[at + 1] as i32) << 8)
                        | ((data[at + 2] as i32) << 16);
                    (if raw & 0x800000 != 0 {
                        raw | !0xFFFFFF
                    } else {
                        raw
                    }) as f64
                        / 8388608.0
                }
                // (3, 32): the only other pair that passed the check above.
                _ => {
                    f32::from_le_bytes([data[at], data[at + 1], data[at + 2], data[at + 3]]) as f64
                }
            };
            ch.push(value);
            at += bytes_per_sample;
        }
    }
    let seconds = frames as f64 / sample_rate;
    Ok(Wav {
        sample_rate,
        channels: out,
        seconds,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn riff(fmt_body: &[u8], data_body: &[u8]) -> Vec<u8> {
        let mut b = Vec::new();
        b.extend_from_slice(b"RIFF");
        let riff_size = (4 + 8 + fmt_body.len() + 8 + data_body.len()) as u32;
        b.extend_from_slice(&riff_size.to_le_bytes());
        b.extend_from_slice(b"WAVEfmt ");
        b.extend_from_slice(&(fmt_body.len() as u32).to_le_bytes());
        b.extend_from_slice(fmt_body);
        b.extend_from_slice(b"data");
        b.extend_from_slice(&(data_body.len() as u32).to_le_bytes());
        b.extend_from_slice(data_body);
        b
    }

    #[test]
    fn parses_16bit_stereo() {
        let mut fmt = Vec::new();
        fmt.extend_from_slice(&1u16.to_le_bytes()); // PCM
        fmt.extend_from_slice(&2u16.to_le_bytes());
        fmt.extend_from_slice(&48000u32.to_le_bytes());
        fmt.extend_from_slice(&96000u32.to_le_bytes());
        fmt.extend_from_slice(&4u16.to_le_bytes());
        fmt.extend_from_slice(&16u16.to_le_bytes());
        let mut data = Vec::new();
        data.extend_from_slice(&0i16.to_le_bytes());
        data.extend_from_slice(&16384i16.to_le_bytes());
        data.extend_from_slice(&(-32768i16).to_le_bytes());
        data.extend_from_slice(&8192i16.to_le_bytes());
        let wav = parse_wav(&riff(&fmt, &data)).unwrap();
        assert_eq!(wav.sample_rate, 48000.0);
        assert_eq!(wav.channels.len(), 2);
        assert_eq!(wav.channels[0], vec![0.0, -1.0]);
        assert_eq!(wav.channels[1], vec![0.5, 0.25]);
        assert_eq!(wav.seconds, 2.0 / 48000.0);
    }

    #[test]
    fn parses_32bit_float() {
        let mut fmt = Vec::new();
        fmt.extend_from_slice(&3u16.to_le_bytes());
        fmt.extend_from_slice(&1u16.to_le_bytes());
        fmt.extend_from_slice(&48000u32.to_le_bytes());
        fmt.extend_from_slice(&192000u32.to_le_bytes());
        fmt.extend_from_slice(&4u16.to_le_bytes());
        fmt.extend_from_slice(&32u16.to_le_bytes());
        let data = 0.25f32.to_le_bytes();
        let wav = parse_wav(&riff(&fmt, &data)).unwrap();
        assert_eq!(wav.channels[0], vec![0.25]);
    }

    #[test]
    fn refuses_garbage() {
        assert!(parse_wav(b"not a wav at all").is_err());
    }
}

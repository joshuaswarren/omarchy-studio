//! The WAV reader, through its public function, on hand-built files: sample scaling and byte order for
//! each supported format, channel order, how chunks are walked (order, padding, extra chunks), and every
//! refusal with the words it uses. The reader feeds the gates, so a file it misreads must fail loudly.

use omarchy_studio_ear::wav::parse_wav;

fn fmt_chunk(format: u16, channels: u16, rate: u32, bits: u16) -> Vec<u8> {
    let block = channels * (bits / 8);
    let mut f = Vec::new();
    f.extend_from_slice(&format.to_le_bytes());
    f.extend_from_slice(&channels.to_le_bytes());
    f.extend_from_slice(&rate.to_le_bytes());
    f.extend_from_slice(&(rate * u32::from(block)).to_le_bytes());
    f.extend_from_slice(&block.to_le_bytes());
    f.extend_from_slice(&bits.to_le_bytes());
    f
}

fn chunk(id: &[u8; 4], body: &[u8]) -> Vec<u8> {
    let mut c = id.to_vec();
    c.extend_from_slice(&(body.len() as u32).to_le_bytes());
    c.extend_from_slice(body);
    if body.len() % 2 == 1 {
        c.push(0);
    }
    c
}

fn riff(chunks: &[Vec<u8>]) -> Vec<u8> {
    let body: Vec<u8> = chunks.iter().flatten().copied().collect();
    let mut b = b"RIFF".to_vec();
    b.extend_from_slice(&(4 + body.len() as u32).to_le_bytes());
    b.extend_from_slice(b"WAVE");
    b.extend_from_slice(&body);
    b
}

fn wav(format: u16, channels: u16, rate: u32, bits: u16, data: &[u8]) -> Vec<u8> {
    riff(&[
        chunk(b"fmt ", &fmt_chunk(format, channels, rate, bits)),
        chunk(b"data", data),
    ])
}

fn err(bytes: &[u8]) -> String {
    parse_wav(bytes).expect_err("this file must be refused")
}

#[test]
fn sixteen_bit_scales_by_32768_and_reads_little_endian() {
    let samples: [i16; 5] = [0, 1, -1, i16::MAX, i16::MIN];
    let data: Vec<u8> = samples.iter().flat_map(|s| s.to_le_bytes()).collect();
    let w = parse_wav(&wav(1, 1, 44_100, 16, &data)).unwrap();
    assert_eq!(w.sample_rate, 44_100.0);
    assert_eq!(w.channels.len(), 1);
    assert_eq!(
        w.channels[0],
        vec![0.0, 1.0 / 32768.0, -1.0 / 32768.0, 32767.0 / 32768.0, -1.0]
    );
    assert_eq!(w.seconds, 5.0 / 44_100.0);
}

#[test]
fn stereo_is_deinterleaved_left_then_right() {
    let samples: [i16; 6] = [100, -100, 200, -200, 300, -300];
    let data: Vec<u8> = samples.iter().flat_map(|s| s.to_le_bytes()).collect();
    let w = parse_wav(&wav(1, 2, 48_000, 16, &data)).unwrap();
    let scale = |v: i16| f64::from(v) / 32768.0;
    assert_eq!(w.channels[0], vec![scale(100), scale(200), scale(300)]);
    assert_eq!(w.channels[1], vec![scale(-100), scale(-200), scale(-300)]);
    assert_eq!(w.seconds, 3.0 / 48_000.0);
}

#[test]
fn twenty_four_bit_extends_the_sign_and_reads_little_endian() {
    // 0x7FFFFF max, 0x800000 min, 0xFFFFFF = -1, 0x010203 checks the byte order, 0x000000 zero.
    let data: [u8; 15] = [
        0xFF, 0xFF, 0x7F, //
        0x00, 0x00, 0x80, //
        0xFF, 0xFF, 0xFF, //
        0x03, 0x02, 0x01, //
        0x00, 0x00, 0x00,
    ];
    let w = parse_wav(&wav(1, 1, 48_000, 24, &data)).unwrap();
    assert_eq!(
        w.channels[0],
        vec![
            8_388_607.0 / 8_388_608.0,
            -1.0,
            -1.0 / 8_388_608.0,
            66_051.0 / 8_388_608.0,
            0.0
        ]
    );
}

#[test]
fn twenty_four_bit_stereo_keeps_channel_order() {
    let data: [u8; 12] = [
        0x00, 0x00, 0x40, 0x00, 0x00, 0xC0, 0x00, 0x00, 0x20, 0x00, 0x00, 0xE0,
    ];
    let w = parse_wav(&wav(1, 2, 48_000, 24, &data)).unwrap();
    assert_eq!(w.channels[0], vec![0.5, 0.25]);
    assert_eq!(w.channels[1], vec![-0.5, -0.25]);
}

#[test]
fn thirty_two_bit_float_passes_through_unscaled() {
    let samples: [f32; 4] = [0.25, -0.5, 1.5, -2.0];
    let data: Vec<u8> = samples.iter().flat_map(|s| s.to_le_bytes()).collect();
    let w = parse_wav(&wav(3, 2, 96_000, 32, &data)).unwrap();
    assert_eq!(w.sample_rate, 96_000.0);
    assert_eq!(w.channels[0], vec![0.25, 1.5]);
    assert_eq!(w.channels[1], vec![-0.5, -2.0]);
}

#[test]
fn an_empty_data_chunk_is_a_valid_zero_length_file() {
    let w = parse_wav(&wav(1, 2, 48_000, 16, &[])).unwrap();
    assert_eq!(w.channels.len(), 2);
    assert!(w.channels.iter().all(Vec::is_empty));
    assert_eq!(w.seconds, 0.0);
}

#[test]
fn extra_chunks_before_between_and_after_are_skipped() {
    let data: Vec<u8> = [1000i16, -1000]
        .iter()
        .flat_map(|s| s.to_le_bytes())
        .collect();
    let bytes = riff(&[
        chunk(b"LIST", b"INFOISFT\x05\x00\x00\x00test\x00\x00"),
        chunk(b"fmt ", &fmt_chunk(1, 1, 48_000, 16)),
        chunk(b"fact", &[1, 2, 3, 4]),
        chunk(b"data", &data),
        chunk(b"id3 ", b"tag"),
    ]);
    let w = parse_wav(&bytes).unwrap();
    assert_eq!(w.channels[0], vec![1000.0 / 32768.0, -1000.0 / 32768.0]);
}

#[test]
fn an_odd_sized_chunk_is_followed_by_one_pad_byte() {
    // "odd" is 3 bytes plus a pad byte: the walk must land on "fmt " exactly.
    let data = 2000i16.to_le_bytes();
    let bytes = riff(&[
        chunk(b"odd ", &[7, 8, 9]),
        chunk(b"fmt ", &fmt_chunk(1, 1, 48_000, 16)),
        chunk(b"data", &data),
    ]);
    assert_eq!(
        parse_wav(&bytes).unwrap().channels[0],
        vec![2000.0 / 32768.0]
    );
}

#[test]
fn data_may_come_before_fmt() {
    let data = 4096i16.to_le_bytes();
    let bytes = riff(&[
        chunk(b"data", &data),
        chunk(b"fmt ", &fmt_chunk(1, 1, 48_000, 16)),
    ]);
    assert_eq!(parse_wav(&bytes).unwrap().channels[0], vec![0.125]);
}

#[test]
fn an_odd_sized_last_chunk_without_its_pad_byte_is_accepted() {
    let mut bytes = wav(1, 1, 48_000, 16, &1i16.to_le_bytes());
    bytes.extend_from_slice(b"tail");
    bytes.extend_from_slice(&1u32.to_le_bytes());
    bytes.push(9);
    assert_eq!(parse_wav(&bytes).unwrap().channels[0].len(), 1);
}

#[test]
fn fewer_than_eight_trailing_bytes_are_ignored() {
    let mut bytes = wav(1, 1, 48_000, 16, &1i16.to_le_bytes());
    bytes.extend_from_slice(&[1, 2, 3, 4, 5, 6, 7]);
    assert_eq!(parse_wav(&bytes).unwrap().channels[0].len(), 1);
}

#[test]
fn the_riff_size_field_is_not_trusted() {
    let mut bytes = wav(1, 1, 48_000, 16, &1i16.to_le_bytes());
    bytes[4..8].copy_from_slice(&0u32.to_le_bytes());
    assert_eq!(parse_wav(&bytes).unwrap().channels[0].len(), 1);
}

#[test]
fn a_file_that_is_not_riff_wave_is_refused() {
    let good = wav(1, 1, 48_000, 16, &[0, 0]);
    assert_eq!(
        err(b"not a wav at all, but long enough to pass the size check....."),
        "not a RIFF/WAVE file"
    );
    assert_eq!(err(&good[..43]), "not a RIFF/WAVE file");
    let mut bad_riff = good.clone();
    bad_riff[0..4].copy_from_slice(b"RIFX");
    assert_eq!(err(&bad_riff), "not a RIFF/WAVE file");
    let mut bad_wave = good;
    bad_wave[8..12].copy_from_slice(b"AVI ");
    assert_eq!(err(&bad_wave), "not a RIFF/WAVE file");
}

#[test]
fn a_missing_fmt_or_data_chunk_is_named() {
    let data = chunk(b"data", &[0, 0, 0, 0]);
    let fmt = chunk(b"fmt ", &fmt_chunk(1, 1, 48_000, 16));
    let pad = chunk(b"junk", &[0; 16]);
    assert_eq!(err(&riff(&[data, pad.clone()])), "no fmt chunk");
    assert_eq!(err(&riff(&[fmt, pad])), "no data chunk");
}

#[test]
fn a_chunk_longer_than_the_file_is_refused() {
    let mut bytes = wav(1, 1, 48_000, 16, &[0, 0, 0, 0]);
    let at = bytes.len() - 4 - 4;
    bytes[at..at + 4].copy_from_slice(&1000u32.to_le_bytes());
    assert_eq!(err(&bytes), "truncated chunk");
    // A streamed file with the data size left at its maximum is refused the same way.
    bytes[at..at + 4].copy_from_slice(&u32::MAX.to_le_bytes());
    assert_eq!(err(&bytes), "truncated chunk");
}

#[test]
fn a_fmt_chunk_under_sixteen_bytes_is_refused() {
    let bytes = riff(&[
        chunk(b"fmt ", &fmt_chunk(1, 1, 48_000, 16)[..14]),
        chunk(b"data", &[0; 8]),
    ]);
    assert_eq!(err(&bytes), "fmt chunk too short");
    let bytes = riff(&[
        chunk(b"fmt ", &fmt_chunk(1, 1, 48_000, 16)[..15]),
        chunk(b"data", &[0; 8]),
    ]);
    assert_eq!(err(&bytes), "fmt chunk too short");
    // Sixteen is enough; an extended fmt chunk is read from its first sixteen bytes.
    let mut long_fmt = fmt_chunk(1, 1, 48_000, 16);
    long_fmt.extend_from_slice(&[0, 0]);
    let bytes = riff(&[chunk(b"fmt ", &long_fmt), chunk(b"data", &[0; 8])]);
    assert_eq!(parse_wav(&bytes).unwrap().channels[0].len(), 4);
}

#[test]
fn a_zero_sample_rate_is_refused() {
    assert_eq!(err(&wav(1, 1, 0, 16, &[0; 8])), "zero sample rate");
}

#[test]
fn only_one_or_two_channels_are_accepted() {
    assert_eq!(
        err(&wav(1, 0, 48_000, 16, &[0; 8])),
        "only mono and stereo are supported"
    );
    assert_eq!(
        err(&wav(1, 3, 48_000, 16, &[0; 12])),
        "only mono and stereo are supported"
    );
    assert_eq!(
        err(&wav(1, 6, 48_000, 24, &[0; 36])),
        "only mono and stereo are supported"
    );
}

#[test]
fn an_unsupported_format_is_named_with_its_code_and_depth() {
    assert_eq!(
        err(&wav(1, 1, 48_000, 8, &[0; 8])),
        "unsupported WAV format 1 at 8 bits"
    );
    assert_eq!(
        err(&wav(1, 1, 48_000, 32, &[0; 8])),
        "unsupported WAV format 1 at 32 bits"
    );
    assert_eq!(
        err(&wav(3, 1, 48_000, 64, &[0; 8])),
        "unsupported WAV format 3 at 64 bits"
    );
    assert_eq!(
        err(&wav(3, 1, 48_000, 16, &[0; 8])),
        "unsupported WAV format 3 at 16 bits"
    );
    assert_eq!(
        err(&wav(0xFFFE, 2, 48_000, 24, &[0; 12])),
        "unsupported WAV format 65534 at 24 bits"
    );
    assert_eq!(
        err(&wav(2, 1, 48_000, 4, &[0; 8])),
        "unsupported WAV format 2 at 4 bits"
    );
}

#[test]
fn an_unsupported_format_is_refused_even_with_no_samples() {
    assert_eq!(
        err(&wav(2, 1, 48_000, 4, &[])),
        "unsupported WAV format 2 at 4 bits"
    );
    assert_eq!(
        err(&wav(0xFFFE, 2, 48_000, 24, &[])),
        "unsupported WAV format 65534 at 24 bits"
    );
    assert_eq!(
        err(&wav(1, 1, 48_000, 0, &[])),
        "unsupported WAV format 1 at 0 bits"
    );
}

#[test]
fn data_that_stops_inside_a_frame_is_refused() {
    // Stereo 16-bit has a 4-byte frame: 6 bytes is a frame and a half.
    assert_eq!(
        err(&wav(1, 2, 48_000, 16, &[0; 6])),
        "data length does not align to the frame width"
    );
    // Mono 16-bit has a 2-byte frame: 3 bytes is a frame and a half.
    assert_eq!(
        err(&wav(1, 1, 48_000, 16, &[0; 3])),
        "data length does not align to the frame width"
    );
    assert_eq!(
        err(&wav(1, 2, 48_000, 24, &[0; 9])),
        "data length does not align to the frame width"
    );
    assert_eq!(
        err(&wav(3, 2, 48_000, 32, &[0; 12])),
        "data length does not align to the frame width"
    );
}

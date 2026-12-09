//! End-to-end: the EBU Tech 3341 test-1 WAV (stereo, 997 Hz, -23 dBFS peak
//! per channel, 48 kHz - the fixture wFK supplied for PR #22 review) reads
//! -23.0 LUFS within 0.1 through the whole path: WAV parse, K-weighting,
//! blocks, gates.

use omarchy_studio_ear::loudness::integrated_lufs;
use omarchy_studio_ear::wav::parse_wav;

#[test]
fn the_ebu_test1_wav_reads_minus23() {
    let bytes = include_bytes!("data/ebu_tech_3341_test1_48k.wav");
    let wav = parse_wav(bytes).unwrap();
    assert_eq!(wav.sample_rate, 48000.0);
    let lufs = integrated_lufs(&wav.channels, wav.sample_rate).unwrap();
    assert!((lufs - (-23.0)).abs() < 0.1, "got {lufs}");
}

#[test]
fn a_truncated_fmt_chunk_is_refused_not_panicked() {
    // A RIFF header whose fmt chunk is cut off inside its fields.
    let mut bytes = include_bytes!("data/ebu_tech_3341_test1_48k.wav").to_vec();
    bytes.truncate(40);
    assert!(parse_wav(&bytes).is_err());
}

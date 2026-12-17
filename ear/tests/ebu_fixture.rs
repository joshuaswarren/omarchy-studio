//! End-to-end: the EBU Tech 3341 test-1 WAV (stereo, 997 Hz, -23 dBFS peak
//! per channel, 48 kHz - the fixture supplied for PR #22 review) reads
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

#[test]
fn true_peak_sees_a_transient_in_the_fir_tail() {
    // One full-scale sample at the very end of the stream: its whole 4x-grid
    // response lives in the FIR tail, past the input range the pre-fix loop
    // scanned (review measured that loop cutting it to -45.10 dBTP).
    let n = 48000usize;
    let mut ch = vec![0.0f64; n];
    ch[n - 1] = 1.0;
    let tp = omarchy_studio_ear::peak::true_peak_dbtp(&[ch]);
    // The review's exact repro: with the old input-range bound the last sample's
    // response is cut to -45.10 dBTP; the fixed bound renders its full 0.0.
    assert!(
        tp > -0.01,
        "the last sample's true peak must be exact: got {tp} dBTP"
    );
}

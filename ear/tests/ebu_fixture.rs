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

#[test]
fn true_peak_sees_a_transient_in_the_fir_tail() {
    // One full-scale sample sitting TAPS/2 frames before the end of the
    // stream: its 4x-grid response lives entirely in the FIR tail. The
    // pre-fix loop (input range only) reported nothing there.
    let taps = 49usize;
    let n = 48000usize;
    let mut ch = vec![0.0f64; n];
    ch[n - taps / 2 - 1] = 1.0;
    let tp = omarchy_studio_ear::peak::true_peak_dbtp(&[ch]);
    // Pre-fix the peak stayed 0.0 -> -inf (the transient was never seen);
    // post-fix the FIR response to the impulse is finite and substantial.
    assert!(tp.is_finite() && tp > -40.0, "the tail transient must surface: got {tp} dBTP");
}

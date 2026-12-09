//! The ear CLI: `omarchy-studio-ear <file.wav>` reads one WAV (16/24-bit PCM
//! or 32-bit float, mono or stereo) and prints one JSON line with the gated
//! integrated loudness and the 4x true peak. The same input produces the same
//! bytes on every run.

fn main() -> Result<(), String> {
    let path = std::env::args().nth(1).ok_or("usage: omarchy-studio-ear <file.wav>")?;
    let bytes = std::fs::read(&path).map_err(|e| format!("{}: {e}", path))?;
    let wav = omarchy_studio_ear::wav::parse_wav(&bytes)?;
    let lufs = omarchy_studio_ear::loudness::integrated_lufs(&wav.channels, wav.sample_rate);
    let tp = omarchy_studio_ear::peak::true_peak_dbtp(&wav.channels);
    let lufs = match lufs {
        Ok(v) => format!("{v:.2}"),
        Err(_) => "null".into(),
    };
    let tp = if tp.is_finite() { format!("{tp:.2}") } else { "-inf".into() };
    println!(
        "{{\"file\":{:?},\"lufs_i\":{},\"true_peak_dbtp\":{},\"seconds\":{:.3},\"sample_rate\":{},\"channels\":{}}}",
        path, lufs, tp, wav.seconds, wav.sample_rate, wav.channels.len()
    );
    Ok(())
}

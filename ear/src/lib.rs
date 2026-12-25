//! The library surface: loudness (BS.1770-4 LUFS-I), true peak (dBTP), the
//! 31-band third-octave spectrum, stereo correlation, crest factor, the
//! masking pairs derived from the spectrum, and the WAV reader that feeds
//! them. No dependencies; the same input renders bit-identical output on
//! every run and platform.

pub mod alloc;
pub mod analyze;
pub mod controls;
pub mod dspgate;
pub mod sha256;
pub mod feed;
pub mod loudness;
pub mod measures;
pub mod peak;
pub mod resonance;
pub mod snapshot;
pub mod spectrum;
pub mod tap;
pub mod wav;

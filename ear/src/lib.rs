//! The library surface: loudness (BS.1770-4 LUFS-I), true peak (dBTP), and
//! the WAV reader that feeds both. No dependencies; the same input renders
//! bit-identical output on every run and platform.

pub mod feed;
pub mod loudness;
pub mod peak;
pub mod tap;
pub mod wav;

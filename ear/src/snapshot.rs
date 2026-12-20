//! Snapshot regression (`quality.snap`): a set of named measurements compared
//! against a checked-in snapshot file. A change in any number is a change in
//! how the ear hears, and the test fails until the snapshot is re-recorded on
//! purpose:
//!
//! ```text
//! OMARCHY_STUDIO_UPDATE_SNAPSHOTS=1 cargo test -p omarchy-studio-ear --test quality
//! ```
//!
//! Pattern from SuperDuper DSP's `sdsp-test-kit` snapshot suite
//! (fortunto2/superduper-dsp, MIT). Probes are measured with `record`, the
//! file is written sorted, and `finish` fails with a one-line diff per probe
//! that moved beyond its tolerance, appeared, or disappeared.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

/// Set this to re-record every snapshot the tests touch.
pub const UPDATE_ENV: &str = "OMARCHY_STUDIO_UPDATE_SNAPSHOTS";

/// A set of named measurements compared against a stored snapshot.
pub struct Suite {
    name: String,
    path: PathBuf,
    measured: BTreeMap<String, f64>,
    /// Absolute tolerance per key, in the unit of that measurement.
    tolerance: BTreeMap<String, f64>,
    default_tolerance: f64,
}

impl Suite {
    /// `path` is usually `concat!(env!("CARGO_MANIFEST_DIR"), "/tests/quality.snap")`.
    pub fn new(name: impl Into<String>, path: impl AsRef<Path>) -> Self {
        Self {
            name: name.into(),
            path: path.as_ref().to_path_buf(),
            measured: BTreeMap::new(),
            tolerance: BTreeMap::new(),
            default_tolerance: 0.5,
        }
    }

    /// Deterministic meters reproduce exactly; widen a key only where a probe
    /// is deliberately fuzzy, rather than loosening the whole file.
    pub fn default_tolerance(mut self, db: f64) -> Self {
        self.default_tolerance = db;
        self
    }

    pub fn tolerate(mut self, key: &str, amount: f64) -> Self {
        self.tolerance.insert(key.to_string(), amount);
        self
    }

    pub fn record(&mut self, key: impl Into<String>, value: f64) {
        self.measured.insert(key.into(), value);
    }

    /// The probe names the snapshot would be missing, and the one-line drift
    /// per probe that moved beyond tolerance. Empty when the run matches.
    pub fn check(&self, stored_text: &str) -> Vec<String> {
        let stored: BTreeMap<String, f64> = stored_text
            .lines()
            .filter(|l| !l.trim_start().starts_with('#') && l.contains('='))
            .filter_map(|l| {
                let (k, v) = l.split_once('=')?;
                Some((k.trim().to_string(), v.trim().parse().ok()?))
            })
            .collect();

        let mut drifted = Vec::new();
        for (key, now) in &self.measured {
            let Some(then) = stored.get(key) else {
                drifted.push(format!("  {key}: new probe, measured {now:.2} (not in snapshot)"));
                continue;
            };
            let tol = self
                .tolerance
                .get(key)
                .copied()
                .unwrap_or(self.default_tolerance);
            let delta = now - then;
            if delta.abs() > tol {
                drifted.push(format!(
                    "  {key}: {then:.2} → {now:.2}  ({delta:+.2}, tolerance ±{tol:.2})"
                ));
            }
        }
        for key in stored.keys() {
            if !self.measured.contains_key(key) {
                drifted.push(format!("  {key}: probe disappeared (was {:.2})", stored[key]));
            }
        }
        drifted
    }

    /// Compare against the snapshot — or write it with `UPDATE_ENV` set.
    pub fn finish(self) {
        let updating = std::env::var(UPDATE_ENV).is_ok();
        let existing = std::fs::read_to_string(&self.path).ok();

        if updating || existing.is_none() {
            let body = self
                .measured
                .iter()
                .map(|(k, v)| format!("{k} = {v:.3}"))
                .collect::<Vec<_>>()
                .join("\n");
            let header = format!(
                "# Snapshot for {} (tonal regression probes). Regenerate deliberately:\n\
                 #   {}=1 cargo test -p omarchy-studio-ear --test quality\n\
                 # A change here is a change in how the ear hears.\n",
                self.name, UPDATE_ENV
            );
            if let Some(parent) = self.path.parent() {
                let _ = std::fs::create_dir_all(parent);
            }
            std::fs::write(&self.path, format!("{header}{body}\n")).expect("write snapshot");
            if existing.is_none() && !updating {
                eprintln!(
                    "note: {} had no snapshot; wrote one with {} probes. \
                     Review it — it is now the definition of 'correct'.",
                    self.name,
                    self.measured.len()
                );
            }
            return;
        }

        let drifted = self.check(&existing.unwrap());
        assert!(
            drifted.is_empty(),
            "{} reads differently than its snapshot:\n{}\n\n\
             If the change is intended, re-record with:\n  \
             {}=1 cargo test -p omarchy-studio-ear --test quality",
            self.name,
            drifted.join("\n"),
            UPDATE_ENV
        );
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn temp_suite(name: &str) -> (Suite, PathBuf) {
        let path = std::env::temp_dir().join(format!(
            "ear-snap-test-{name}-{}.snap",
            std::process::id()
        ));
        let suite = Suite::new(name, &path);
        (suite, path)
    }

    #[test]
    fn a_drifting_probe_is_named_and_a_new_probe_is_flagged() {
        let text = "# header comment\nband = -26.010\nextra = 1.000\n";
        let (mut s, path) = temp_suite("drift");
        s.record("band", -26.02); // within 0.5 default tolerance
        s.record("gone_probe", 3.0); // new probe
        let drifted = s.check(text);
        assert_eq!(drifted.len(), 2, "{drifted:?}");
        assert!(drifted[0].contains("gone_probe: new probe"), "{drifted:?}");
        assert!(drifted[1].contains("extra: probe disappeared"), "{drifted:?}");

        let (mut s, _) = temp_suite("drift2");
        s.record("band", -20.0);
        let drifted = s.check(text);
        assert_eq!(drifted.len(), 2, "{drifted:?}");
        assert!(
            drifted[0].contains("band: -26.01 → -20.00"),
            "{drifted:?}"
        );
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn a_per_key_tolerance_and_comments_are_honored() {
        let text = "# comment line\nband = -26.010\n";
        let (s, path) = temp_suite("tol");
        let mut s = s.tolerate("band", 10.0);
        s.record("band", -36.0); // way out, but tolerated for this key
        assert!(s.check(text).is_empty(), "tolerated key drifted: {:?}", s.check(text));
        let _ = std::fs::remove_file(path);
    }
}

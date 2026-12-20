//! Snapshot regression (`quality.snap`): a set of named measurements compared
//! against a checked-in snapshot file. A change in any number is a change in
//! how the ear hears, and the test fails until the snapshot is re-recorded on
//! purpose. A missing or unreadable snapshot also fails, and non-finite
//! measurements (NaN/inf) are rejected rather than compared as "within
//! tolerance":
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
            // NaN/inf fail closed: `abs(NaN) > tol` is false, which would let a
            // broken meter sail through as "within tolerance".
            if !now.is_finite() {
                drifted.push(format!("  {key}: measured {now} is not a finite number"));
                continue;
            }
            let Some(then) = stored.get(key) else {
                drifted.push(format!("  {key}: new probe, measured {now:.2} (not in snapshot)"));
                continue;
            };
            if !then.is_finite() {
                drifted.push(format!(
                    "  {key}: snapshot value {then} is not a finite number"
                ));
                continue;
            }
            let tol = self
                .tolerance
                .get(key)
                .copied()
                .unwrap_or(self.default_tolerance);
            let delta = now - then;
            // `!(delta.abs() <= tol)` (not `> tol`) so a NaN tolerance also fails
            // closed, and the explicit finiteness check catches overflow to inf.
            if !delta.is_finite() || !(delta.abs() <= tol) {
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

    /// Compare against the snapshot — or write it only under `UPDATE_ENV=1`.
    ///
    /// Fails closed: a missing or unreadable snapshot is an error unless update
    /// mode is explicitly on, so a deleted baseline cannot silently re-create
    /// itself as the definition of "correct" (wB review).
    pub fn finish(self) {
        let updating = update_requested(std::env::var(UPDATE_ENV).ok().as_deref());
        self.finish_with(updating);
    }

    fn finish_with(self, updating: bool) {
        if updating {
            self.write();
            return;
        }
        let existing = match std::fs::read_to_string(&self.path) {
            Ok(text) => text,
            Err(error) => panic!(
                "{} has no readable snapshot at {}: {error}\n\
                 Record it deliberately (only then is it the definition of 'correct'):\n  \
                 {}=1 cargo test -p omarchy-studio-ear --test quality",
                self.name,
                self.path.display(),
                UPDATE_ENV
            ),
        };

        let drifted = self.check(&existing);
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

    fn write(&self) {
        if let Some((key, value)) = self.measured.iter().find(|(_, v)| !v.is_finite()) {
            panic!(
                "{} measured {key} = {value}, which is not finite; \
                 refusing to record it as the snapshot",
                self.name
            );
        }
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
    }
}

/// Update mode is opt-in and exact: only `OMARCHY_STUDIO_UPDATE_SNAPSHOTS=1`
/// (whitespace tolerated) re-records a snapshot; unset, `0`, `true` and any
/// other value leave the baseline read-only.
fn update_requested(value: Option<&str>) -> bool {
    matches!(value.map(str::trim), Some("1"))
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

    #[test]
    fn a_missing_baseline_fails_closed_without_update_mode() {
        let (mut s, path) = temp_suite("missing");
        let _ = std::fs::remove_file(&path);
        s.record("band", -26.0);

        let outcome = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            s.finish_with(false)
        }));
        assert!(outcome.is_err(), "a missing baseline must fail closed");
        assert!(!path.exists(), "a normal run must not write the snapshot");

        // Update mode is explicit: only then is the file created.
        let (mut u, _) = temp_suite("missing");
        u.record("band", -26.0);
        u.finish_with(true);
        assert!(path.exists(), "update mode writes the snapshot");

        // ...and a normal run then compares against what update mode wrote.
        let (mut c, _) = temp_suite("missing");
        c.record("band", -26.0);
        c.finish_with(false);
        let _ = std::fs::remove_file(&path);
    }

    #[test]
    fn an_unreadable_baseline_fails_closed_without_update_mode() {
        let (mut s, path) = temp_suite("unreadable");
        let _ = std::fs::remove_file(&path);
        std::fs::create_dir_all(&path).expect("directory at snapshot path");
        s.record("band", -26.0);

        let outcome = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            s.finish_with(false)
        }));
        assert!(outcome.is_err(), "an unreadable baseline must fail closed");
        let _ = std::fs::remove_dir(&path);
    }

    #[test]
    fn update_mode_requires_an_explicit_one() {
        assert!(update_requested(Some("1")));
        assert!(update_requested(Some(" 1 ")));
        assert!(!update_requested(None));
        assert!(!update_requested(Some("")));
        assert!(!update_requested(Some("0")));
        assert!(!update_requested(Some("true")));
        assert!(!update_requested(Some("2")));
    }

    #[test]
    fn nonfinite_measurements_and_snapshot_values_are_rejected() {
        let (mut nan_now, _) = temp_suite("nan-now");
        nan_now.record("band", f64::NAN);
        let drifted = nan_now.check("band = -26.000\n");
        assert_eq!(drifted.len(), 1, "{drifted:?}");
        assert!(
            drifted[0].contains("band") && drifted[0].contains("not a finite"),
            "{drifted:?}"
        );

        let (mut inf_now, _) = temp_suite("inf-now");
        inf_now.record("band", f64::INFINITY);
        let drifted = inf_now.check("band = -26.000\n");
        assert_eq!(drifted.len(), 1, "{drifted:?}");
        assert!(drifted[0].contains("not a finite"), "{drifted:?}");

        let (mut nan_then, _) = temp_suite("nan-then");
        nan_then.record("band", -26.0);
        let drifted = nan_then.check("band = NaN\n");
        assert_eq!(drifted.len(), 1, "{drifted:?}");
        assert!(drifted[0].contains("not a finite"), "{drifted:?}");

        // A NaN tolerance fails closed too instead of accepting every delta.
        let (mut nan_tol, _) = temp_suite("nan-tol");
        let mut nan_tol = nan_tol.tolerate("band", f64::NAN);
        nan_tol.record("band", -26.0);
        assert_eq!(nan_tol.check("band = -26.000\n").len(), 1);

        // A finite, in-tolerance pair stays clean.
        let (mut finite_ok, _) = temp_suite("finite-ok");
        finite_ok.record("band", -26.02);
        assert!(finite_ok.check("band = -26.010\n").is_empty());
    }

    #[test]
    fn update_mode_refuses_to_record_a_nonfinite_measurement() {
        let (mut s, path) = temp_suite("nan-write");
        let _ = std::fs::remove_file(&path);
        s.record("band", f64::NAN);

        let outcome = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            s.finish_with(true)
        }));
        assert!(outcome.is_err(), "a NaN probe must not be written as the baseline");
        assert!(!path.exists(), "the refused snapshot was not created");
    }
}

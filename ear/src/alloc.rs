//! An allocator that counts what happens inside the audio path.
//!
//! The real-time claims in this crate ("the audio callback's push: one
//! interleaved frame, no allocation", tap.rs) are prose today. This one counts
//! for real: the audio path is bracketed by `enter_rt` / `exit_rt`, and every
//! allocation, reallocation and free in between is tallied. Meter-side work
//! outside the bracket is not counted.
//!
//! Pattern from SuperDuper DSP's `sdsp-test-kit` counting allocator
//! (fortunto2/superduper-dsp, MIT).
//!
//! Each test binary opts in:
//!
//! ```ignore
//! #[global_allocator]
//! static ALLOC: omarchy_studio_ear::alloc::CountingAllocator =
//!     omarchy_studio_ear::alloc::CountingAllocator;
//! ```
//!
//! Without that line the counters stay at zero and the check silently passes,
//! so `assert_rt_clean` also fails when it sees no activity at all where some
//! was expected (`TOTAL_SEEN`).

use std::alloc::{GlobalAlloc, Layout, System};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};

// Thread-local, not global: cargo runs the tests in a binary concurrently, so
// a global flag made this count allocations belonging to whichever other test
// happened to be running — 16 phantom allocations for a callback that makes
// none.
thread_local! {
    static IN_RT: std::cell::Cell<bool> = const { std::cell::Cell::new(false) };
}
static ALLOCS: AtomicUsize = AtomicUsize::new(0);
static FREES: AtomicUsize = AtomicUsize::new(0);
static BYTES: AtomicUsize = AtomicUsize::new(0);
/// Proves the allocator is actually installed — see the note above.
static TOTAL_SEEN: AtomicUsize = AtomicUsize::new(0);
/// Print a backtrace for the first few RT allocations — call `set_trace(true)`.
static TRACE: AtomicBool = AtomicBool::new(false);

/// Turn backtraces on while hunting an allocation in the audio path.
pub fn set_trace(on: bool) {
    TRACE.store(on, Ordering::Relaxed);
}

pub struct CountingAllocator;

unsafe impl GlobalAlloc for CountingAllocator {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        TOTAL_SEEN.fetch_add(1, Ordering::Relaxed);
        if IN_RT.with(|f| f.get()) {
            ALLOCS.fetch_add(1, Ordering::Relaxed);
            BYTES.fetch_add(layout.size(), Ordering::Relaxed);
            // Printing allocates, so the flag is cleared around it — otherwise
            // the allocator recurses into itself. A plain AtomicBool, not an
            // env lookup: std::env::var_os allocates, so checking it here
            // re-entered the allocator.
            if TRACE.load(Ordering::Relaxed) && ALLOCS.load(Ordering::Relaxed) <= 3 {
                IN_RT.with(|f| f.set(false));
                eprintln!(
                    "\n=== allocation of {} bytes inside the audio path ===\n{}",
                    layout.size(),
                    std::backtrace::Backtrace::force_capture()
                );
                IN_RT.with(|f| f.set(true));
            }
        }
        unsafe { System.alloc(layout) }
    }

    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        if IN_RT.with(|f| f.get()) {
            FREES.fetch_add(1, Ordering::Relaxed);
        }
        unsafe { System.dealloc(ptr, layout) }
    }

    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, new_size: usize) -> *mut u8 {
        TOTAL_SEEN.fetch_add(1, Ordering::Relaxed);
        if IN_RT.with(|f| f.get()) {
            ALLOCS.fetch_add(1, Ordering::Relaxed);
            BYTES.fetch_add(new_size, Ordering::Relaxed);
        }
        unsafe { System.realloc(ptr, layout, new_size) }
    }
}

/// Start counting. Called by the harness around the audio-callback call.
pub fn enter_rt() {
    IN_RT.with(|f| f.set(true));
}

pub fn exit_rt() {
    IN_RT.with(|f| f.set(false));
}

pub fn reset() {
    ALLOCS.store(0, Ordering::SeqCst);
    FREES.store(0, Ordering::SeqCst);
    BYTES.store(0, Ordering::SeqCst);
}

/// How many allocations the installed allocator has seen at all — the
/// non-vacuity sentinel for `assert_rt_clean`.
pub fn total_seen() -> usize {
    TOTAL_SEEN.load(Ordering::SeqCst)
}

/// (allocations, frees, bytes) seen inside the audio path since the last
/// reset.
pub fn counts() -> (usize, usize, usize) {
    (
        ALLOCS.load(Ordering::SeqCst),
        FREES.load(Ordering::SeqCst),
        BYTES.load(Ordering::SeqCst),
    )
}

/// `Some(failure)` when the bracketed audio path is not allocation-clean, or
/// when the counter saw no activity at all (`total_seen == 0`: the
/// `#[global_allocator]` line is missing, so a clean zero would be vacuous).
pub fn clean_verdict(
    what: &str,
    blocks: usize,
    total_seen: usize,
    counts: (usize, usize, usize),
) -> Result<(), String> {
    let (allocs, frees, bytes) = counts;
    if total_seen == 0 {
        return Err(format!(
            "{what}: the counting allocator never saw a single allocation, which means it is \
             not installed. Add to this test file:\n\n    #[global_allocator]\n    static \
             ALLOC: omarchy_studio_ear::alloc::CountingAllocator = \
             omarchy_studio_ear::alloc::CountingAllocator;\n"
        ));
    }
    if allocs != 0 || frees != 0 {
        return Err(format!(
            "{what} allocated on the audio thread: {allocs} allocations ({bytes} bytes) and \
             {frees} frees across {blocks} calls.\n\
             Pre-allocate in MeterFeed::new / Ring::new instead."
        ));
    }
    Ok(())
}

/// Fail if the bracketed audio path allocated on the real-time thread.
///
/// `blocks` is only used for the message — "12 allocations over 40 pushes" is
/// easier to act on than a bare count.
pub fn assert_rt_clean(what: &str, blocks: usize) {
    if let Err(msg) = clean_verdict(what, blocks, total_seen(), counts()) {
        panic!("{msg}");
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_verdict_refuses_zero_total_seen() {
        let err = clean_verdict("probe", 1, 0, (0, 0, 0)).unwrap_err();
        assert!(err.contains("not installed"), "{err}");
        assert!(err.contains("#[global_allocator]"), "{err}");
    }

    #[test]
    fn the_verdict_names_the_allocation() {
        let err = clean_verdict("probe", 40, 100, (2, 1, 96)).unwrap_err();
        assert!(err.contains("2 allocations (96 bytes)"), "{err}");
        assert!(err.contains("40 calls"), "{err}");
    }

    #[test]
    fn the_verdict_passes_when_clean_and_active() {
        assert_eq!(clean_verdict("probe", 40, 1, (0, 0, 0)), Ok(()));
    }
}

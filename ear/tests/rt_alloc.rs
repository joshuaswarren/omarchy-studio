//! RT hygiene by counting allocator: the audio-callback path (`Ring::push_frame`
//! / `pop_frame`) and the reader's drain loop must not allocate once warm, and
//! the counting allocator itself must be non-vacuous — it has to have seen an
//! allocation somewhere in the binary, or a clean zero proves nothing.
//! Pattern from SuperDuper DSP's sdsp-test-kit.

#[global_allocator]
static ALLOC: omarchy_studio_ear::alloc::CountingAllocator =
    omarchy_studio_ear::alloc::CountingAllocator;

use omarchy_studio_ear::alloc;
use omarchy_studio_ear::feed::drain_frames;
use omarchy_studio_ear::tap::Ring;
use std::sync::Mutex;

/// The counters are global; cargo runs this binary's tests concurrently, so
/// the bracketed tests take this lock one at a time.
static ONE_AT_A_TIME: Mutex<()> = Mutex::new(());

#[test]
fn ring_push_and_pop_do_not_allocate() {
    let _guard = ONE_AT_A_TIME.lock().unwrap_or_else(|e| e.into_inner());
    let ring = Ring::new(2, 4096);
    let frame = [0.25f32, -0.25];
    let mut out = [0.0f32; 2];
    alloc::reset();
    alloc::enter_rt();
    for i in 0..8192 {
        ring.push_frame(&frame);
        if i % 2 == 0 {
            ring.pop_frame(&mut out);
        }
    }
    alloc::exit_rt();
    alloc::assert_rt_clean("omarchy-studio-ear ring push/pop", 8192);
    assert_eq!(alloc::counts(), (0, 0, 0));
    // Non-vacuity sentinel: the allocator saw this binary's own allocations,
    // so the clean zero above is a measured zero, not a missed measurement.
    assert!(alloc::total_seen() > 0);
}

#[test]
fn drain_frames_into_the_ring_does_not_allocate_after_warmup() {
    let _guard = ONE_AT_A_TIME.lock().unwrap_or_else(|e| e.into_inner());
    let ring = Ring::new(2, 1024);
    let mut carry = Vec::new();
    let mut frame = [0.0f32; 2];
    let bytes: Vec<u8> = (0..512u32)
        .flat_map(|i| (i as f32 / 1600.0).sin().to_le_bytes())
        .collect();
    // Warm-up: the first read grows `carry`; after that its capacity holds and
    // the per-read path claims to be allocation-free (feed.rs).
    drain_frames(&mut carry, &bytes, &mut frame, |f| {
        ring.push_frame(f);
    });
    alloc::reset();
    alloc::enter_rt();
    for _ in 0..64 {
        drain_frames(&mut carry, &bytes, &mut frame, |f| {
            ring.push_frame(f);
        });
    }
    alloc::exit_rt();
    alloc::assert_rt_clean("omarchy-studio-ear drain_frames", 64);
}

#[test]
fn another_threads_allocations_are_not_counted() {
    let _guard = ONE_AT_A_TIME.lock().unwrap_or_else(|e| e.into_inner());
    let go = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
    let done = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
    // The flag is thread-local, not global: a concurrent thread's allocations
    // are not this callback's problem (the phantom-count bug the pattern
    // fixed upstream). The other thread is parked on atomics, so nothing in
    // the bracket allocates on the RT thread itself.
    std::thread::scope(|s| {
        let (go_thread, done_thread) = (go.clone(), done.clone());
        s.spawn(move || {
            while !go_thread.load(std::sync::atomic::Ordering::SeqCst) {}
            let v = vec![1u8; 4096];
            std::hint::black_box(&v);
            done_thread.store(true, std::sync::atomic::Ordering::SeqCst);
        });
        let ring = Ring::new(2, 256);
        let frame = [0.5f32; 2];
        alloc::reset();
        alloc::enter_rt();
        go.store(true, std::sync::atomic::Ordering::SeqCst);
        while !done.load(std::sync::atomic::Ordering::SeqCst) {}
        for _ in 0..256 {
            ring.push_frame(&frame);
        }
        alloc::exit_rt();
        alloc::assert_rt_clean("thread-local isolation", 256);
    });
}

#[test]
fn an_allocation_inside_the_bracket_is_caught() {
    let _guard = ONE_AT_A_TIME.lock().unwrap_or_else(|e| e.into_inner());
    alloc::reset();
    alloc::enter_rt();
    let v = vec![1u8; 256];
    std::hint::black_box(&v);
    drop(v);
    alloc::exit_rt();
    let (allocs, frees, bytes) = alloc::counts();
    assert!(
        allocs >= 1 && frees >= 1 && bytes >= 256,
        "the counter saw nothing: {allocs} allocations, {frees} frees, {bytes} bytes"
    );
}

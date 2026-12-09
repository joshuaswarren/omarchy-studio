// wFK review probes for omarchy-studio#24 (not part of the PR).
use omarchy_studio_ear::feed::MeterFeed;
use omarchy_studio_ear::tap::{meter_ring, stop_flag, Ring};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;

#[test]
fn wfk_drain_after_stop_meters_every_frame() {
    // 19200 frames = exactly one 400 ms window at 48 kHz; stop is set before the meter runs.
    let ring = Ring::new(2, 32768);
    for i in 0..19200u32 {
        let v = ((i as f64) * 0.001).sin() as f32 * 0.1;
        ring.push_frame(&[v, v]);
    }
    let stop = stop_flag();
    stop.store(true, Ordering::SeqCst);
    let mut feed = MeterFeed::new(48_000.0, 2);
    let mut out = Vec::new();
    let lines = meter_ring(&ring, &mut feed, &stop, &mut out).unwrap();
    println!("WFK drain: lines {lines}");
    assert_eq!(
        lines, 1,
        "19200 queued frames must close one window after stop"
    );
}

#[test]
fn wfk_dropped_frames_line_is_json() {
    // A 65536-frame ring takes 70000 pushes (4464 dropped); after stop the meter drains it and closes at least one
    // 400 ms window, whose line carries dropped_frames. Every such line must be one JSON object.
    let ring = Ring::new(2, 65536);
    for i in 0..70000u32 {
        let v = ((i as f64) * 0.001).sin() as f32 * 0.1;
        ring.push_frame(&[v, v]);
    }
    let stop = stop_flag();
    stop.store(true, Ordering::SeqCst);
    let mut feed = MeterFeed::new(48_000.0, 2);
    let mut out = Vec::new();
    meter_ring(&ring, &mut feed, &stop, &mut out).unwrap();
    let text = String::from_utf8(out).unwrap();
    let with_drop: Vec<&str> = text
        .lines()
        .filter(|l| l.contains("dropped_frames"))
        .collect();
    println!(
        "WFK dropped lines: {} first: {:?}",
        with_drop.len(),
        with_drop.first()
    );
    for l in &with_drop {
        assert!(!l.contains("},\""), "not a JSON object: {l}");
    }
}

#[test]
fn wfk_spsc_overwrite_race() {
    // Producer pushes frames [n, n] as fast as possible into a tiny ring; the consumer pops concurrently.
    // A sound SPSC ring delivers untorn frames (ch0 == ch1) in strictly increasing order.
    let ring = Arc::new(Ring::new(2, 8));
    let done = Arc::new(AtomicBool::new(false));
    let (rp, dp) = (Arc::clone(&ring), Arc::clone(&done));
    let n_push: u32 = 4_000_000;
    let prod = std::thread::spawn(move || {
        for n in 1..=n_push {
            let v = n as f32;
            rp.push_frame(&[v, v]);
        }
        dp.store(true, Ordering::SeqCst);
    });
    let mut out = [0.0f32; 2];
    let (mut popped, mut torn, mut backward, mut last) = (0u64, 0u64, 0u64, 0.0f32);
    loop {
        let fin = done.load(Ordering::SeqCst);
        if ring.pop_frame(&mut out) {
            popped += 1;
            if out[0] != out[1] {
                torn += 1;
            }
            if out[0] <= last {
                backward += 1;
            }
            last = out[0];
        } else if fin {
            break;
        }
    }
    prod.join().unwrap();
    let dropped = ring.dropped() as u64;
    println!(
        "WFK race: pushed {n_push} popped {popped} dropped {dropped} (sum {}) torn {torn} non-increasing {backward}",
        popped + dropped
    );
    assert!(torn == 0 && backward == 0 && popped + dropped == n_push as u64);
}

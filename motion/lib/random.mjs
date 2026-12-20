// Deterministic seeded PRNG for motion modules and procedural audio.
//
// Templates run on a paused timeline: the host calls stateAt(t) and expects the
// same answer every time. Math.random() cannot be seeded, so the motion gate
// bans it outright (see lib/lint.mjs) and seeded content calls this instead.

/** mulberry32: 32-bit state, one uniform float in [0, 1) per call. */
export function mulberry32(seed) {
  let a = seed >>> 0;
  return function next() {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Seeded uniform float in [lo, hi). */
export function seededRange(rng, lo, hi) {
  return lo + (hi - lo) * rng();
}

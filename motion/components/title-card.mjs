// title-card component: headline, accent rule and subline revealed in a
// staggered ease-out. stateAt(t) is a pure function of the local time t in
// seconds; the host supplies t from the paused timeline.
export const meta = { id: "title-card", kind: "component" };

function clamp01(v) {
  return v < 0 ? 0 : v > 1 ? 1 : v;
}

function easeOutCubic(p) {
  const q = 1 - p;
  return 1 - q * q * q;
}

export function create(props, ctx) {
  const headline = String(props.headline ?? "");
  const subline = String(props.subline ?? "");
  const accent = String(props.accent ?? "#34d399");
  void ctx;
  return {
    stateAt(t) {
      const e1 = easeOutCubic(clamp01(t / 0.6));
      const e2 = easeOutCubic(clamp01((t - 0.25) / 0.5));
      const e3 = easeOutCubic(clamp01((t - 0.45) / 0.6));
      return {
        elements: {
          root: { opacity: 1, translateY: 0, scale: 1 },
          headline: {
            text: headline,
            opacity: e1,
            translateY: (1 - e1) * 42,
            color: "#f4f6f9",
            fontSize: 132,
          },
          rule: {
            opacity: e1,
            scaleX: 0.2 + 0.8 * e2,
            color: accent,
            height: 6,
          },
          subline: {
            text: subline,
            opacity: e3,
            translateY: (1 - e3) * 18,
            color: "#94a3b8",
            fontSize: 44,
          },
        },
      };
    },
  };
}

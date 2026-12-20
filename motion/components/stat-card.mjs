// stat-card component: a numeric value counted up to its target over the
// first part of the track, with a label underneath. stateAt(t) is a pure
// function of the local time t in seconds.
export const meta = { id: "stat-card", kind: "component" };

function clamp01(v) {
  return v < 0 ? 0 : v > 1 ? 1 : v;
}

function easeOutCubic(p) {
  const q = 1 - p;
  return 1 - q * q * q;
}

export function create(props, ctx) {
  const value = Number(props.value ?? 0);
  const label = String(props.label ?? "");
  const suffix = String(props.suffix ?? "");
  const accent = String(props.accent ?? "#34d399");
  const fps = ctx.fps >= 1 ? ctx.fps : 30;
  const duration = Math.max(1 / fps, (ctx.durationFrames ?? fps) / fps);
  const countSeconds = Math.max(0.2, duration * 0.55);
  return {
    stateAt(t) {
      const e = easeOutCubic(clamp01(t / countSeconds));
      const display = Math.round(value * e);
      return {
        elements: {
          root: { opacity: 1, translateY: 0, scale: 1 },
          value: {
            text: `${display}${suffix}`,
            opacity: 0.35 + 0.65 * e,
            scale: 0.9 + 0.1 * e,
            color: accent,
            fontSize: 220,
          },
          label: {
            text: label,
            opacity: e,
            translateY: (1 - e) * 12,
            color: "#94a3b8",
            fontSize: 48,
          },
        },
      };
    },
  };
}

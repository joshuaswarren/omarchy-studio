// pop motion primitive: at presence p < 1 the element is slightly smaller and
// more transparent; p = 1 leaves the state untouched. Pure function of p.
export const meta = { id: "pop" };

export function apply(state, presence, options = {}) {
  const p = Math.max(0, Math.min(1, presence));
  const floor = options.floor ?? 0.92;
  const elements = state?.elements ?? {};
  const root = elements.root ?? {};
  return {
    ...state,
    elements: {
      ...elements,
      root: {
        ...root,
        opacity: (root.opacity ?? 1) * p,
        scale: (root.scale ?? 1) * (floor + (1 - floor) * p),
      },
    },
  };
}

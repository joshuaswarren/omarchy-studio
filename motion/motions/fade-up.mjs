// fade-up motion primitive: at presence p < 1 the element sits lower and is
// more transparent; p = 1 leaves the state untouched. Pure function of p.
export const meta = { id: "fade-up" };

export function apply(state, presence, options = {}) {
  const p = Math.max(0, Math.min(1, presence));
  const distance = options.distance ?? 24;
  const elements = state?.elements ?? {};
  const root = elements.root ?? {};
  return {
    ...state,
    elements: {
      ...elements,
      root: {
        ...root,
        opacity: (root.opacity ?? 1) * p,
        translateY: (root.translateY ?? 0) + (1 - p) * distance,
      },
    },
  };
}

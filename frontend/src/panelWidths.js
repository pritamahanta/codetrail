export const PANEL_WIDTHS = {
  left: { min: 190, max: 400, initial: 234 },
  right: { min: 350, max: 720, initial: 420 },
};
export const DIVIDER_SIZE = 28;
export const MIN_CHAT_WIDTH = 340;

function clamp(value, min, max) {
  return Math.min(max, Math.max(min, Math.round(value)));
}

export function normalizePanelWidths(value) {
  return Object.fromEntries(Object.entries(PANEL_WIDTHS).map(([side, limits]) => [
    side, Number.isFinite(value?.[side])
      ? clamp(value[side], limits.min, limits.max) : limits.initial,
  ]));
}

// Fit the saved preferences to the viewport, without overwriting them on resize.
export function fitPanelWidths(viewport, preferred, showLeft, showRight, railCount = Number(showLeft) + Number(showRight)) {
  const widths = normalizePanelWidths(preferred);
  const budget = viewport - MIN_CHAT_WIDTH - DIVIDER_SIZE * railCount;
  const limit = (side, other) => Math.max(PANEL_WIDTHS[side].min, Math.min(PANEL_WIDTHS[side].max, budget - other));
  const left = showLeft ? clamp(widths.left, PANEL_WIDTHS.left.min, limit('left', showRight ? PANEL_WIDTHS.right.min : 0)) : 0;
  const right = showRight ? clamp(widths.right, PANEL_WIDTHS.right.min, limit('right', left)) : 0;
  return { left, right, leftMax: limit('left', right), rightMax: limit('right', left) };
}

export function resizePanel(viewport, preferred, showLeft, showRight, side, requested, railCount = Number(showLeft) + Number(showRight)) {
  const fitted = fitPanelWidths(viewport, preferred, showLeft, showRight, railCount);
  const next = normalizePanelWidths(preferred);
  // Freeze the other visible panel at its effective width so only the chat and
  // the dragged panel change, even after a narrower viewport constrained a width.
  const other = side === 'left' ? 'right' : 'left';
  if (fitted[other]) next[other] = fitted[other];
  next[side] = clamp(requested, PANEL_WIDTHS[side].min, fitted[`${side}Max`]);
  return next;
}

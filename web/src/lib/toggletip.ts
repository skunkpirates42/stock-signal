export interface ToggletipState {
  open: boolean;
  pinned: boolean;
}

export type ToggletipEvent = "hover" | "unhover" | "focus" | "blur" | "toggle" | "dismiss";

export const CLOSED: ToggletipState = { open: false, pinned: false };

export function nextToggletipState(state: ToggletipState, event: ToggletipEvent): ToggletipState {
  switch (event) {
    case "hover":
    case "focus":
      return { open: true, pinned: state.pinned };
    case "unhover":
      return state.pinned ? state : CLOSED;
    case "toggle":
      return state.pinned ? CLOSED : { open: true, pinned: true };
    case "blur":
    case "dismiss":
      return CLOSED;
  }
}

const VIEWPORT_GUTTER = 16;

export function toggletipPosition(
  anchor: { top: number; bottom: number; left: number; right: number },
  panel: { width: number; height: number },
  viewport: { width: number; height: number },
) {
  const lowestTop = viewport.height - VIEWPORT_GUTTER - panel.height;
  const rightmostLeft = viewport.width - VIEWPORT_GUTTER - panel.width;
  const fitsBelow = anchor.bottom <= lowestTop;
  if (!fitsBelow && anchor.top < panel.height) {
    // Beside the label rather than over it: a tap has to reach the label.
    const beside = [anchor.right, anchor.left - panel.width].find(
      (left) => left >= VIEWPORT_GUTTER && left <= rightmostLeft,
    );
    if (beside !== undefined)
      return { top: Math.max(0, Math.min(anchor.top, lowestTop)), left: beside };
  }
  const top = fitsBelow ? anchor.bottom : anchor.top - panel.height;
  const left = Math.max(VIEWPORT_GUTTER, Math.min(anchor.left, rightmostLeft));
  return { top, left };
}

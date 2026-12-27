"use client";

import {
  useEffect,
  useId,
  useLayoutEffect,
  useReducer,
  useRef,
  type KeyboardEvent as ReactKeyboardEvent,
} from "react";
import type { MetricDefinition } from "@/lib/metricDefinitions";
import { CLOSED, nextToggletipState, toggletipPosition } from "@/lib/toggletip";

const VIEWPORT_GUTTER = 16;
const MIN_PANEL_HEIGHT = 80;
const ARROW_SCROLL: Record<string, number> = { ArrowDown: 40, ArrowUp: -40 };

function positionDefinition(button: HTMLButtonElement, panel: HTMLSpanElement) {
  const anchor = button.getBoundingClientRect();
  const viewport = { width: window.innerWidth, height: window.innerHeight };
  const place = () => toggletipPosition(anchor, panel.getBoundingClientRect(), viewport);
  panel.style.maxHeight = "";
  panel.style.overflowY = "";
  let { top, left } = place();
  const fits = top >= 0 && top + panel.getBoundingClientRect().height <= viewport.height;
  // The panel of a focused label that was scrolled away leaves the screen with it.
  const isLabelVisible = anchor.bottom > 0 && anchor.top < viewport.height;
  if (!fits && isLabelVisible) {
    // No side has room for all of it, so it scrolls in the larger space above or below.
    const below = viewport.height - VIEWPORT_GUTTER - anchor.bottom;
    panel.style.maxHeight = `${Math.max(MIN_PANEL_HEIGHT, anchor.top, below)}px`;
    panel.style.overflowY = "auto";
    ({ top, left } = place());
    top = Math.max(0, top);
  }
  panel.style.top = `${top}px`;
  panel.style.left = `${left}px`;
}

export default function MetricTerm({ term, meaning, formula }: MetricDefinition) {
  const [state, dispatch] = useReducer(nextToggletipState, CLOSED);
  const wrapperRef = useRef<HTMLSpanElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLSpanElement>(null);
  const panelId = useId();

  useLayoutEffect(() => {
    const button = buttonRef.current;
    const panel = panelRef.current;
    if (!button || !panel) return;
    const isShown = panel.matches(":popover-open");
    if (!state.open) {
      if (isShown) panel.hidePopover();
      return;
    }
    if (!isShown) panel.showPopover();
    positionDefinition(button, panel);
  }, [state.open]);

  useEffect(() => {
    if (!state.open) return;
    const dismiss = () => dispatch("dismiss");
    const dismissOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") dismiss();
    };
    const dismissOnOutsidePointer = (event: PointerEvent) => {
      if (!wrapperRef.current?.contains(event.target as Node)) dismiss();
    };
    const keepFocusedDefinitionVisible = (event: Event) => {
      const button = buttonRef.current;
      const panel = panelRef.current;
      if (event.target === panel) return;
      if (button && panel && document.activeElement === button) positionDefinition(button, panel);
      else dismiss();
    };
    document.addEventListener("keydown", dismissOnEscape);
    document.addEventListener("pointerdown", dismissOnOutsidePointer);
    window.addEventListener("scroll", keepFocusedDefinitionVisible, {
      capture: true,
      passive: true,
    });
    window.addEventListener("resize", keepFocusedDefinitionVisible);
    return () => {
      document.removeEventListener("keydown", dismissOnEscape);
      document.removeEventListener("pointerdown", dismissOnOutsidePointer);
      window.removeEventListener("scroll", keepFocusedDefinitionVisible, { capture: true });
      window.removeEventListener("resize", keepFocusedDefinitionVisible);
    };
  }, [state.open]);

  function scrollDefinition(event: ReactKeyboardEvent) {
    const panel = panelRef.current;
    const distance = ARROW_SCROLL[event.key];
    if (!panel || !distance || !state.open || panel.style.overflowY !== "auto") return;
    event.preventDefault();
    panel.scrollTop = Math.max(0, panel.scrollTop + distance);
  }

  return (
    <span
      ref={wrapperRef}
      className="metric-term"
      onPointerEnter={() => dispatch("hover")}
      onPointerLeave={() => dispatch("unhover")}
    >
      <button
        ref={buttonRef}
        type="button"
        className="metric-term-trigger"
        aria-expanded={state.open}
        aria-controls={panelId}
        onFocus={() => dispatch("focus")}
        onBlur={() => dispatch("blur")}
        onClick={() => dispatch("toggle")}
        onKeyDown={scrollDefinition}
      >
        {term}
      </button>
      <span
        ref={panelRef}
        id={panelId}
        popover="manual"
        className="metric-term-popover"
        // A panel that scrolls would otherwise take the focus from the label, which closes it.
        tabIndex={-1}
        style={{ overscrollBehavior: "contain" }}
        onMouseDown={(event) => event.preventDefault()}
      >
        <span className="metric-term-panel">
          <span className="metric-term-meaning">{meaning}</span>
          <span className="metric-term-formula num">{formula}</span>
        </span>
      </span>
    </span>
  );
}

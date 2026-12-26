// @vitest-environment jsdom

import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import MetricTerm from "./MetricTerm";
import { METRIC_DEFINITIONS } from "@/lib/metricDefinitions";

const TEXT_HEIGHT = 242;
const START = { top: 100, bottom: 120, left: 200, right: 440 };
let label = START;

// jsdom has neither popovers nor layout: the panel is as high as its text or its height limit.
beforeEach(() => {
  let shown = false;
  label = START;
  vi.stubGlobal("innerWidth", 640);
  vi.stubGlobal("innerHeight", 320);
  Object.assign(HTMLElement.prototype, {
    showPopover: () => (shown = true),
    hidePopover: () => (shown = false),
  });
  const matches = Element.prototype.matches;
  vi.spyOn(Element.prototype, "matches").mockImplementation(function (this: Element, selector) {
    return selector === ":popover-open" ? shown : matches.call(this, selector);
  });
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
    if (this.tagName === "BUTTON") return label as DOMRect;
    const limit = parseFloat((this as HTMLElement).style.maxHeight);
    return { width: 280, height: Math.min(TEXT_HEIGHT, limit || Infinity) } as DOMRect;
  });
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  Reflect.deleteProperty(HTMLElement.prototype, "showPopover");
  Reflect.deleteProperty(HTMLElement.prototype, "hidePopover");
});

describe("a metric explanation higher than the room around its label", () => {
  const open = () => {
    render(<MetricTerm {...METRIC_DEFINITIONS.profitFactor} />);
    const button = screen.getByRole("button");
    fireEvent.pointerEnter(button.parentElement!);
    return { button, panel: document.getElementById(button.getAttribute("aria-controls")!)! };
  };

  it("stays on the screen beside its label, and scrolls", () => {
    const { panel } = open();
    const top = parseFloat(panel.style.top);
    const bottom = top + panel.getBoundingClientRect().height;
    expect(top).toBeGreaterThanOrEqual(0);
    expect(bottom).toBeLessThanOrEqual(320);
    expect(bottom <= label.top || top >= label.bottom).toBe(true);
    expect(panel.style.overflowY).toBe("auto");
  });

  it("stays open and in place while its own text is scrolled, and closes when the page is", () => {
    const { button, panel } = open();
    panel.scrollTop = 40;
    act(() => void panel.dispatchEvent(new Event("scroll")));
    expect(button.getAttribute("aria-expanded")).toBe("true");
    expect(panel.scrollTop).toBe(40);
    act(() => void document.dispatchEvent(new Event("scroll")));
    expect(button.getAttribute("aria-expanded")).toBe("false");
  });

  it("leaves the screen with a focused label instead of covering the page", () => {
    const { button, panel } = open();
    act(() => button.focus());
    label = { ...START, top: -400, bottom: -380 };
    act(() => void document.dispatchEvent(new Event("scroll")));
    const bottom = parseFloat(panel.style.top) + panel.getBoundingClientRect().height;
    expect(bottom).toBeLessThanOrEqual(0);
  });

  it("scrolls with the arrow keys, because focus stays on the label", () => {
    const { button, panel } = open();
    fireEvent.keyDown(button, { key: "ArrowDown" });
    expect(panel.scrollTop).toBeGreaterThan(0);
    fireEvent.keyDown(button, { key: "ArrowUp" });
    expect(panel.scrollTop).toBe(0);
  });
});

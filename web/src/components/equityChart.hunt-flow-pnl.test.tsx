// @vitest-environment jsdom

import { act, cleanup, fireEvent, render } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import EquityChart from "./EquityChart";

beforeEach(() => {
  const size = { width: 800, height: 260 };
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(private report: (entries: { contentRect: typeof size }[]) => void) {}
      observe() {
        this.report([{ contentRect: size }]);
      }
      unobserve() {}
      disconnect() {}
    },
  );
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue(
    new DOMRect(0, 0, size.width, size.height),
  );
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("reads out the equity after each trade when several close at the same moment", async () => {
  const close = "2026-03-10T19:55:00";
  const { container } = render(
    <EquityChart
      points={[
        { label: "start", equity: 100000, pnl: 0 },
        { label: close, equity: 100300, pnl: 300 },
        { label: close, equity: 100200, pnl: -100 },
      ]}
    />,
  );
  const chart = container.querySelector("svg.recharts-surface");
  if (!chart) throw new Error("the chart did not render");
  const readings: (string | null | undefined)[] = [];
  act(() => fireEvent.focus(chart));
  for (let step = 0; step < 3; step += 1) {
    if (step > 0) act(() => fireEvent.keyDown(chart, { key: "ArrowRight" }));
    await act(() => new Promise((resolve) => setTimeout(resolve, 50)));
    readings.push(container.querySelector(".recharts-tooltip-wrapper")?.textContent);
  }
  expect(readings).toEqual([
    "startequity : $100,000.00",
    "2026-03-10equity : $100,300.00",
    "2026-03-10equity : $100,200.00",
  ]);
});

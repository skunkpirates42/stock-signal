// @vitest-environment jsdom

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { renderToString } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { parseSignalQuery, type SignalQuery } from "@/lib/signalSearch";
import DateRangeFilter from "./DateRangeFilter";
import SignalList from "./SignalList";

const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("@/lib/actions", () => ({ explainSignal: vi.fn() }));
// Navigation to the address already shown changes nothing, as in the real router.
vi.mock("next/link", () => ({
  default: ({
    href,
    onNavigate,
    children,
  }: {
    href: string;
    onNavigate?: () => void;
    children: ReactNode;
  }) => (
    <a
      href={href}
      onClick={(event) => {
        event.preventDefault();
        onNavigate?.();
      }}
    >
      {children}
    </a>
  ),
}));

afterEach(() => {
  cleanup();
  document.body.innerHTML = "";
  push.mockClear();
});

const noSignals = {
  items: [],
  total: 0,
  scope_total: 0,
  hidden_wait_count: 0,
  tickers: ["SPY"],
  page: 1,
  page_size: 50,
  total_pages: 1,
  snapshot_id: 0,
};

describe("filters that were changed but not applied", () => {
  const query: SignalQuery = { source: "live", page: 1, minConfidence: 0, hideWait: true };

  it("are cleared by Reset filters, even if the address is already the default one", () => {
    render(<SignalList query={query} result={noSignals} />);
    const ticker = screen.getByLabelText<HTMLSelectElement>("Ticker");
    const from = screen.getByLabelText<HTMLInputElement>("From (UTC, inclusive)");
    fireEvent.change(ticker, { target: { value: "SPY" } });
    fireEvent.change(from, { target: { value: "2026-06-10" } });
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByText("Reset filters"));
    expect(ticker.value).toBe("");
    expect(from.value).toBe("");
    expect(screen.getByRole<HTMLInputElement>("checkbox").checked).toBe(false);
  });

  it.each([
    { change: "the start is cleared", before: { from: "2026-01-01" }, scope: "live" as const },
    { change: "the end is cleared", before: { to: "2026-01-01" }, scope: "live" as const },
    { change: "only the scope changes", before: {}, scope: "all" as const },
  ])("do not stay in the Overview date fields when $change", ({ before, scope }) => {
    const { rerender } = render(<DateRangeFilter range={before} scope="live" />);
    fireEvent.change(screen.getByLabelText("Closed from"), { target: { value: "2026-02-02" } });
    rerender(<DateRangeFilter range={{}} scope={scope} />);
    expect(screen.getByLabelText<HTMLInputElement>("Closed from").value).toBe("");
  });

  function hydrate(shown: SignalQuery, change: () => void) {
    const list = <SignalList query={shown} result={noSignals} />;
    const container = document.body.appendChild(document.createElement("div"));
    container.innerHTML = renderToString(list);
    change();
    render(list, { container, hydrate: true });
  }

  it("are applied when they were made before the page became interactive", () => {
    hydrate(query, () => {
      screen.getByLabelText<HTMLSelectElement>("Ticker").value = "SPY";
      screen.getByLabelText<HTMLInputElement>("From (UTC, inclusive)").value = "2026-06-10";
      screen.getByLabelText<HTMLInputElement>(/^Min confidence/).value = "0.7";
      screen.getByRole<HTMLInputElement>("checkbox").checked = true;
    });
    fireEvent.click(screen.getByText("Apply filters"));
    expect(push.mock.lastCall?.[0]).toBe(
      "/signals?ticker=SPY&min_confidence=0.7&include_wait=true&from=2026-06-10",
    );
  });

  it.each([
    { exact: 0.625, slider: "0.63" },
    { exact: 0.145, slider: "0.15" },
  ])("are not invented when the slider shows $exact as $slider", ({ exact, slider }) => {
    hydrate({ ...query, direction: "LONG", minConfidence: exact, hideWait: false }, () => {
      // A real slider rounds to its step, which jsdom does not do.
      screen.getByLabelText<HTMLInputElement>(/^Min confidence/).value = slider;
    });
    fireEvent.submit(document.querySelector("form")!);
    expect(push.mock.lastCall?.[0]).toBe(
      `/signals?direction=LONG&min_confidence=${exact}&include_wait=true`,
    );
  });

  it("reach the search even when the form is sent before the page is interactive", () => {
    hydrate({ ...query, source: "all", direction: "SHORT" }, () => {
      screen.getByLabelText<HTMLSelectElement>("Ticker").value = "SPY";
      const sent = new FormData(document.querySelector("form")!);
      const params = Object.fromEntries([...sent].map(([name, value]) => [name, String(value)]));
      expect(parseSignalQuery(params)).toMatchObject({
        source: "all",
        ticker: "SPY",
        direction: "SHORT",
        minConfidence: 0,
        hideWait: true,
      });
    });
  });

  it("are not brought back by the browser above the results of another address", () => {
    render(<DateRangeFilter range={{}} scope="live" />);
    render(<SignalList query={query} result={noSignals} />);
    // Browsers restore the fields of a form on Back unless it asks them not to.
    expect([...document.forms].map((form) => form.getAttribute("autocomplete"))).toEqual([
      "off",
      "off",
    ]);
  });
});

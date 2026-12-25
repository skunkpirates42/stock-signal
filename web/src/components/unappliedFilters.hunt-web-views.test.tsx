// @vitest-environment jsdom

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SignalQuery } from "@/lib/signalSearch";
import DateRangeFilter from "./DateRangeFilter";
import SignalList from "./SignalList";

vi.mock("next/navigation", () => ({ useRouter: () => ({}) }));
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

afterEach(cleanup);

describe("filters that were changed but not applied", () => {
  const query: SignalQuery = { source: "live", page: 1, minConfidence: 0, hideWait: true };

  it("are cleared by Reset filters, even if the address is already the default one", () => {
    render(
      <SignalList
        query={query}
        result={{
          items: [],
          total: 0,
          scope_total: 0,
          hidden_wait_count: 0,
          tickers: ["SPY"],
          page: 1,
          page_size: 50,
          total_pages: 1,
          snapshot_id: 0,
        }}
      />,
    );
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
});

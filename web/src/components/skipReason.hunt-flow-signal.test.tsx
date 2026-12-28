// @vitest-environment jsdom

import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { readSignalSearchResult } from "@/lib/types";
import SignalRow from "./SignalRow";

vi.mock("next/navigation", () => ({ useRouter: () => ({}) }));
vi.mock("@/lib/actions", () => ({ explainSignal: vi.fn() }));

afterEach(cleanup);

// One row as `GET /api/signals/search` answers it: all columns of the journal, plus the outcome.
const row = {
  id: 7,
  ticker: "SPY",
  direction: "LONG",
  confidence: 0.6667,
  entry: 100,
  stop: 98,
  target: 104,
  rr: 2,
  bar_timestamp: "2026-06-10 14:00:00+00:00",
  decision_at: "2026-06-10T14:05:00+00:00",
  created_at: "2026-06-10T14:05:36+00:00",
  regime: "BULL",
  source: "live",
  backend: "local",
  account: "local",
  run_id: null,
  gate_json: null,
  skip_reason: null,
  synthesis_source: "template",
  reasoning: "Recorded text.",
  indicators_json: JSON.stringify({ votes: { rsi: "bull" }, values: {} }),
  outcome: null,
};

function expandedText(changes: Record<string, unknown>) {
  const [signal] = readSignalSearchResult(
    {
      items: [{ ...row, ...changes }],
      total: 1,
      scope_total: 1,
      hidden_wait_count: 0,
      tickers: ["SPY"],
      page: 1,
      page_size: 50,
      total_pages: 1,
      snapshot_id: 7,
    },
    "search",
  ).items;
  return render(<SignalRow signal={signal} outcome={signal.outcome} expanded onToggle={() => {}} />)
    .container.textContent;
}

describe("a LONG or SHORT signal without a trade", () => {
  it("says why the engine did not trade it", () => {
    const text = expandedText({ skip_reason: "position_or_order_open" });
    expect(text).toMatch(/not traded.*already had an open position or order/i);
  });

  it("shows a reason it does not know instead of hiding it", () => {
    expect(expandedText({ skip_reason: "some_new_rule" })).toMatch(/not traded.*some new rule/i);
  });

  it("does not claim a reason when the journal has none", () => {
    const live = expandedText({ skip_reason: null });
    expect(live).toMatch(/no trade is linked.*either.*not filled yet, or it was dropped/i);
    expect(live).not.toMatch(/not traded/i);
    // A finished replay has no entry that could still fill.
    const replay = expandedText({ skip_reason: null, source: "backtest" });
    expect(replay).toMatch(/no trade is linked/i);
    expect(replay).not.toMatch(/not filled yet/i);
  });

  it("adds nothing when a trade is linked", () => {
    const text = expandedText({ outcome: "WIN" });
    expect(text).not.toMatch(/no trade is linked|not traded/i);
  });

  it("does not explain a WAIT with the state of the portfolio", () => {
    const text = expandedText({
      direction: "WAIT",
      stop: null,
      target: null,
      rr: null,
      skip_reason: "position_or_order_open",
    });
    expect(text).toContain("fell short of the threshold");
    expect(text).not.toMatch(/not traded|no trade is linked/i);
  });
});

it("shows the recorded source and account with the missing-data reason", () => {
  const text = expandedText({
    backend: "alpaca",
    account: "paper-a",
    skip_reason: "incomplete_data",
  });
  expect(text).toContain("live · alpaca · account paper-a");
  expect(text).toContain("market data needed for entry was incomplete");
});
it("leaves legacy signal provenance unknown", () => {
  expect(expandedText({ source: null, backend: null, account: null })).toContain(
    "unknown source · unknown backend · unknown account",
  );
});

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import type { Trade } from "@/lib/types";
import FillsTable from "./FillsTable";

function closedTrade(id: number, ticker: string, exit_at: string | null): Trade {
  return {
    id,
    ticker,
    exit_at,
    signal_id: null,
    direction: "LONG",
    entry: 100,
    stop: 95,
    target: 110,
    shares: 10,
    exit_price: 110,
    outcome: "WIN",
    pnl: 100,
    entry_bar: null,
    exit_bar: null,
    bars_held: null,
    created_at: "2026-03-10T13:00:00+00:00",
    closed_at: null,
    source: "live",
  };
}

// A journal time without a zone is UTC, whatever the zone of the browser.
process.env.TZ = "America/New_York";

it("lists the newest exit first when local and Alpaca exits write their time differently", () => {
  const html = renderToStaticMarkup(
    createElement(FillsTable, {
      trades: [
        closedTrade(1, "UNDATED", null),
        closedTrade(2, "LOCAL14", "2026-03-10T14:00:00+00:00"),
        closedTrade(3, "ALPACA15", "2026-03-10 15:00:00+00:00"),
        closedTrade(4, "NAIVE1530", "2026-03-10 15:30:00"),
        closedTrade(5, "LOCAL16", "2026-03-10T16:00:00.123456+00:00"),
      ],
    }),
  );
  expect(html.match(/UNDATED|LOCAL\d+|ALPACA15|NAIVE1530/g)).toEqual([
    "LOCAL16",
    "NAIVE1530",
    "ALPACA15",
    "LOCAL14",
    "UNDATED",
  ]);
});

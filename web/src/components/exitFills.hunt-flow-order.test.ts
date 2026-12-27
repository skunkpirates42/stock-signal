import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import ExitFills from "@/components/ExitFills";
import { readPositionState } from "@/lib/execution";

function shown(filledAt: string | null) {
  const answer = {
    fetched_at: "2026-03-10T19:00:05+00:00",
    stale_seconds: 30,
    accounts: [],
    positions: [],
    pending_entries: [],
    closed_trades: [],
    exit_fills: [
      {
        id: "leg-target",
        state: "partially_filled",
        requested_qty: 100,
        filled_qty: 40,
        fill_price: 104,
        updated_at: "2026-03-10T19:00:01+00:00",
        ticker: "NVDA",
        purpose: "exit",
        account: "paper-a",
        reason: "target",
        filled_at: filledAt,
      },
    ],
  };
  const { exit_fills } = readPositionState(answer, "/api/position-state");
  return renderToStaticMarkup(createElement(ExitFills, { fills: exit_fills }));
}

it("shows when a partial exit filled, not when the engine last looked at the order", () => {
  expect(shown("2026-03-10T15:20:00+00:00")).toContain("2026-03-10 15:20 UTC");
  for (const filledAt of ["2026-03-10T15:20:00+00:00", null])
    expect(shown(filledAt)).not.toContain("19:00");
});

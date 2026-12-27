import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { describeStatus, type OperationalStatus } from "@/lib/health";
import StatusLine from "./StatusLine";

it.each(["blocked", "stopped", "unresolved", "incomplete"])(
  "shows %s in the collapsed summary even with a fresh heartbeat",
  (status) => {
    const checkedAt = "2026-06-10T14:00:00Z";
    const summary = describeStatus({
      source: "live",
      apiFailed: false,
      checkedAt,
      status: {
        latest_bar: null,
        unresolved_orders: [],
        runtime: [
          {
            scope: "live:local:paper",
            status,
            updated_at: checkedAt,
            data_at: null,
            detail: "ValueError: forced failure; failed batch not retried",
          },
        ],
      },
    });
    const html = renderToStaticMarkup(createElement(StatusLine, { summary, error: null }));
    const collapsed = html.match(/<summary>(.*?)<\/summary>/)?.[1];
    expect(collapsed).toContain("Heartbeat fresh");
    expect(collapsed).toContain(`live:local:paper: ${status}`);
    expect(collapsed).toContain('class="status-attention"');
    expect(html).toContain("ValueError: forced failure; failed batch not retried");
  },
);

it("dates the state of an engine that no longer beats", () => {
  const row = { status: "blocked", data_at: null, detail: "Reconciliation unavailable" };
  const summary = describeStatus({
    source: "live",
    apiFailed: false,
    checkedAt: "2026-06-10T14:00:00Z",
    status: {
      latest_bar: null,
      unresolved_orders: [],
      runtime: [
        { ...row, scope: "live:alpaca:PA1", updated_at: "2026-06-03T19:41:10Z" },
        { ...row, scope: "live:local:local", updated_at: "2026-06-10T13:59:58Z" },
      ],
    },
  });
  const html = renderToStaticMarkup(createElement(StatusLine, { summary, error: null }));
  const badges = [...html.matchAll(/<span class="status-attention">(.*?)<\/span>/g)];
  const [abandoned, current] = badges.map(([, text]) => text);
  expect(abandoned).toMatch(/live:alpaca:PA1: blocked.*2026-06-03 19:41 UTC/);
  expect(current).toBe("live:local:local: blocked");
});

it.each(["open", "closed", "unavailable"])(
  "shows global market %s in the collapsed status",
  (state) => {
    const summary = describeStatus({
      source: null,
      status: null,
      apiFailed: false,
      checkedAt: null,
    });
    const html = renderToStaticMarkup(
      createElement(StatusLine, {
        summary,
        error: null,
        marketLabel: `US regular market: ${state}`,
        marketCheckedAt: "2026-10-28T15:00:00Z",
      }),
    );
    expect(html.match(/<summary>(.*?)<\/summary>/)?.[1]).toContain(`US regular market: ${state}`);
    expect(html).toContain("extended hours are excluded");
  },
);

const order = {
  id: "1",
  ticker: "SPY",
  purpose: "entry",
  state: "unresolved",
  filled_qty: 0,
  requested_qty: 10,
  last_error: "read timed out",
  account: "paper-a",
};

function statusWithOrders(orders: Partial<OperationalStatus>): string {
  const summary = describeStatus({
    source: "live",
    apiFailed: false,
    checkedAt: "2026-06-10T14:00:00Z",
    status: { latest_bar: null, runtime: [], unresolved_orders: [], ...orders },
  });
  const html = renderToStaticMarkup(createElement(StatusLine, { summary, error: null }));
  // What is visible while the details stay closed.
  return html.replace(/<details.*<\/details>/, "").replace(/<[^>]*>/g, " ");
}

it("says without opening the details which order is stuck or was refused, and why", () => {
  const visible = statusWithOrders({
    unresolved_orders: [order],
    refused_orders: [
      {
        ...order,
        id: "2",
        ticker: "QQQ",
        purpose: "exit",
        state: "rejected",
        last_error: "insufficient buying power",
        exit_reason: "session_close",
        updated_at: "2026-06-10T13:50:00Z",
        times: 3,
      },
    ],
  });
  expect(visible).toMatch(/SPY entry: unresolved.*0\/10.*read timed out/);
  expect(visible).toMatch(
    /QQQ exit \(session_close\): rejected.*3 times.*13:50 UTC.*insufficient buying power/,
  );
});

it("does not report the working stop and target orders of an open position as a problem", () => {
  const leg = { ...order, purpose: "exit", last_error: null };
  const visible = statusWithOrders({
    unresolved_orders: [
      { ...leg, id: "leg-1", state: "held" },
      { ...leg, id: "leg-2", state: "new" },
      { ...leg, id: "leg-3", state: "accepted" },
      { ...leg, id: "leg-4", state: "partially_filled" },
      { ...leg, id: "leg-5", ticker: "QQQ", state: "unresolved" },
      { ...leg, id: "ss-1", ticker: "MSFT", state: "accepted" },
      { ...leg, id: "ss-2", ticker: "AAPL", purpose: "entry", state: "new" },
    ],
  });
  expect(visible).not.toContain("SPY");
  expect(visible).toContain("QQQ exit: unresolved");
  // An exit or entry sent by the engine itself blocks new entries until it settles.
  expect(visible).toContain("MSFT exit: accepted");
  expect(visible).toContain("AAPL entry: new");
});

it("warns about positions without a matching heartbeat even if another account is healthy", () => {
  const checkedAt = "2026-06-10T14:00:00Z";
  const active = { updated_at: checkedAt, status: "running", detail: "", data_at: null };
  const summary = describeStatus({
    source: "live",
    apiFailed: false,
    checkedAt,
    status: {
      latest_bar: null,
      unresolved_orders: [],
      open_local_accounts: ["old", "current", "missing", "closed"],
      runtime: [
        { ...active, scope: "live:local:old", updated_at: "2026-06-09T12:00:00Z" },
        { ...active, scope: "live:alpaca:old" },
        { ...active, scope: "live:local:current" },
        { ...active, scope: "live:local:closed", status: "stopped" },
      ],
    },
  });
  const html = renderToStaticMarkup(createElement(StatusLine, { summary, error: null }));
  const collapsed = html.match(/<summary>(.*?)<\/summary>/)?.[1];
  for (const account of ["old", "missing", "closed"])
    expect(collapsed).toContain(`Open local positions for ${account}`);
  expect(collapsed).not.toContain("Open local positions for current");
});

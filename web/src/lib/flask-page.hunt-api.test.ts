// @vitest-environment jsdom

import { readFileSync } from "node:fs";
import path from "node:path";
import { afterEach, expect, it, vi } from "vitest";

const page = readFileSync(
  path.resolve(__dirname, "../../../dashboard/templates/index.html"),
  "utf8",
);

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function openPage(responses: Record<string, unknown>) {
  vi.useFakeTimers({ toFake: ["setInterval"] });
  const stored = new Map<string, string>();
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => stored.get(key) ?? null,
    setItem: (key: string, value: string) => stored.set(key, value),
  });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => ({ json: async () => responses[url] ?? [] })),
  );
  const parsed = new DOMParser().parseFromString(page, "text/html");
  const script = parsed.querySelector("script")!.textContent!;
  document.body.innerHTML = parsed.body.innerHTML;
  // A function body keeps the page's top-level names out of the other tests.
  new Function(script)();
}

function openPosition(ticker: string, shares: number, remaining: number | null) {
  return {
    ticker,
    direction: "LONG",
    entry: 100,
    stop: 95,
    target: 110,
    shares,
    remaining_shares: remaining,
  };
}

it("shows the shares still held after a partial exit", async () => {
  openPage({
    "/api/metrics": { n_closed: 0 },
    "/api/open": [openPosition("SPY", 10, 4), openPosition("QQQ", 7, null)],
  });
  await vi.waitFor(() => expect(document.querySelectorAll("#open tbody tr")).toHaveLength(2));
  const held = [...document.querySelectorAll("#open tbody tr")].map(
    (row) => row.lastElementChild!.textContent,
  );
  expect(held).toEqual(["4", "7"]);
});

it("notifies the first alert of a new journal, but not a backlog", async () => {
  const notified: string[] = [];
  class FakeNotification {
    static permission = "granted";
    static requestPermission = async () => "granted";
    constructor(title: string) {
      notified.push(title);
    }
  }
  vi.stubGlobal("Notification", FakeNotification);
  const signal = (id: number, ticker: string) => ({
    key: `sig:${id}`,
    kind: "signal",
    ticker,
    direction: "LONG",
    confidence: 0.9,
    order_ts: "2026-03-10T15:00:00+00:00",
  });
  const updated = () => document.querySelector("#updated")!.textContent;
  const poll = async (alerts: unknown[]) => {
    responses["/api/alerts"] = alerts;
    document.querySelector("#updated")!.textContent = "";
    vi.advanceTimersByTime(15000);
    await vi.waitFor(() => expect(updated()).toContain("updated"));
  };
  const responses: Record<string, unknown> = { "/api/metrics": { n_closed: 0 } };

  openPage(responses);
  document.querySelector<HTMLButtonElement>("#notifyBtn")!.click();
  await vi.waitFor(() => expect(updated()).toContain("updated"));
  await poll([signal(1, "SPY")]);
  expect(notified).toEqual(["SPY LONG"]);

  vi.clearAllTimers(); // the first visit ends here
  notified.length = 0;
  responses["/api/alerts"] = [signal(7, "OLD")];
  openPage(responses);
  document.querySelector<HTMLButtonElement>("#notifyBtn")!.click();
  await vi.waitFor(() => expect(updated()).toContain("updated"));
  await poll([signal(8, "NEW"), signal(7, "OLD")]);
  expect(notified).toEqual(["NEW LONG"]);
});

it("does not present figures of a journal without closed trades", async () => {
  openPage({
    "/api/metrics": {
      n_closed: 0,
      n_wins: 0,
      n_losses: 0,
      win_rate: 0,
      expectancy: 0,
      profit_factor: null,
      total_pnl: 0,
      max_drawdown: 0,
      max_drawdown_pct: 0,
      avg_win: 0,
      avg_loss: 0,
      starting_capital: 100000,
      ending_capital: 100000,
    },
  });
  await vi.waitFor(() => expect(document.querySelectorAll(".card")).toHaveLength(8));
  const card = (label: string) =>
    [...document.querySelectorAll(".card")]
      .find((c) => c.querySelector(".k")!.textContent === label)!
      .querySelector(".v")!.textContent;
  expect(card("Win rate")).toBe("—");
  expect(card("Expectancy / trade")).toBe("—");
  expect(card("Profit factor")).toBe("—");
  expect(card("Avg win / loss")).toBe("— / —");
});

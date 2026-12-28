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
  vi.unstubAllEnvs();
});

function openPage(responses: Record<string, unknown>, stored = new Map<string, string>()) {
  vi.useFakeTimers({ toFake: ["setInterval"] });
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

// Browser storage, the notifications shown and one page visit at a time.
function visitor() {
  const responses: Record<string, unknown> = { "/api/metrics": { n_closed: 0 } };
  const stored = new Map<string, string>();
  const notified: string[] = [];
  vi.stubGlobal(
    "Notification",
    class {
      static permission = "granted";
      static requestPermission = async () => "granted";
      constructor(title: string) {
        notified.push(title);
      }
    },
  );
  const label = () => document.querySelector("#updated")!;
  const loaded = () => vi.waitFor(() => expect(label().textContent).toContain("updated"));
  return {
    notified,
    async open(alerts: unknown[]) {
      vi.clearAllTimers(); // the previous visit has ended
      responses["/api/alerts"] = alerts;
      openPage(responses, stored);
      document.querySelector<HTMLButtonElement>("#notifyBtn")!.click();
      await loaded();
    },
    async poll(alerts: unknown[]) {
      responses["/api/alerts"] = alerts;
      label().textContent = "";
      vi.advanceTimersByTime(15000);
      await loaded();
    },
  };
}

function signal(id: number, ticker: string) {
  return {
    key: `sig:${id}`,
    kind: "signal",
    ticker,
    direction: "LONG",
    confidence: 0.9,
    order_ts: "2026-03-10T15:00:00+00:00",
  };
}

it("notifies the first alert of a new journal", async () => {
  const { notified, open, poll } = visitor();
  await open([]);
  await poll([signal(1, "SPY")]);
  expect(notified).toEqual(["SPY LONG"]);
});

it("does not notify a backlog, also after a visit without alerts", async () => {
  const { notified, open, poll } = visitor();
  await open([]);
  await open([signal(7, "OLD")]);
  await poll([signal(8, "NEW"), signal(7, "OLD")]);
  expect(notified).toEqual(["NEW LONG"]);
});

it("does not repeat the alerts of a long feed on the next visit", async () => {
  const { notified, open, poll } = visitor();
  const old = signal(1, "OLD");
  const feed = [...Array.from({ length: 1200 }, (_, i) => signal(1201 - i, "SPY")), old];
  await open([old]);
  await poll(feed);
  notified.length = 0;
  await open(feed);
  expect(notified).toEqual([]);
});

it("does not repeat an alert that stayed in the feed behind many others", async () => {
  const { notified, open, poll } = visitor();
  const old = signal(1, "OLD");
  await open([old]);
  for (let start = 2; start < 5000; start += 1000)
    await poll([...Array.from({ length: 1000 }, (_, i) => signal(start + i, "SPY")), old]);
  notified.length = 0;
  await open([old]);
  expect(notified).toEqual([]);
});

it("limits what a long absence announces, without losing strong signals or closes", async () => {
  const { notified, open } = visitor();
  await open([signal(1, "SEEN")]);
  const weak = Array.from({ length: 100 }, (_, i) => ({
    ...signal(900 - i, "WEAK"),
    confidence: 0.55,
  }));
  const missed = Array.from({ length: 600 }, (_, i) => signal(700 - i, i ? "MISSED" : "NEWEST"));
  const close = { ...signal(1, "HELD"), key: "close:1", kind: "close", outcome: "WIN", pnl: 40 };
  await open([...weak, ...missed, close]);
  expect(notified).toHaveLength(81);
  expect(notified[0]).toBe("HELD WIN");
  expect(notified.at(-1)).toBe("NEWEST LONG");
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

it("dates alerts and signals in the reader's time, so that an old one does not look like today's", async () => {
  vi.stubEnv("TZ", "America/New_York");
  openPage({
    "/api/metrics": { n_closed: 0 },
    "/api/alerts": [
      { ...signal(2, "SPY"), order_ts: "2026-03-10T15:00:00.123456+00:00" },
      { ...signal(1, "SPY"), order_ts: "2026-03-05T15:00:00.123456+00:00" },
    ],
    "/api/signals": [{ ...signal(1, "SPY"), bar_timestamp: "2026-03-05 14:55:00+00:00" }],
  });
  await vi.waitFor(() => expect(document.querySelectorAll(".alertrow")).toHaveLength(2));
  const [newer, older] = [...document.querySelectorAll(".atime")].map((e) => e.textContent!);
  expect(newer).toMatch(/\b10\b.*\b11[:.]00/);
  expect(older).toMatch(/\b5\b.*\b10[:.]00/);
  await vi.waitFor(() =>
    expect(document.querySelector("#signals tbody td:last-child")!.textContent).toMatch(
      /\b5\b.*\b0?9[:.]55/,
    ),
  );
});

it("labels scopes and lists skipped signals without notifying", async () => {
  const { notified, open, poll } = visitor();
  await open([]);
  await poll([{ ...signal(3, "SPY"), skip_reason: "quality_gate" }]);
  expect(notified).toEqual([]);
  expect(document.querySelector("#alertsFeed")?.textContent).toContain("quality_gate");
  expect(document.body.textContent).toContain("Open positions · live only");
  expect(document.body.textContent).toContain("Recent trades · all sources");
});

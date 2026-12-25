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
  vi.stubGlobal("localStorage", { getItem: () => null, setItem: () => {} });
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

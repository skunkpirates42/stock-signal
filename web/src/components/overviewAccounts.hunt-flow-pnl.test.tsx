// @vitest-environment jsdom

import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: () => undefined }) }));

import OverviewPage from "@/app/page";

const LOCAL = { source: "live", backend: "local", account: "local", n_closed: 4 };
const ALPACA = { source: "live", backend: "alpaca", account: "PA1", n_closed: 2 };
const LEGACY = { source: "live", backend: null, account: null, n_closed: 1 };
const REPLAY = { source: "backtest", backend: "local", account: "local", n_closed: 9 };

const figures: Record<string, unknown> = {
  profit_factor: null,
  by_ticker: {},
  by_regime: {},
  equity: [],
  ...Object.fromEntries(
    [
      ..."n_closed n_open n_wins n_losses win_rate avg_win avg_loss expectancy".split(" "),
      ..."total_pnl max_drawdown max_drawdown_pct avg_bars_held avg_r_multiple".split(" "),
      ..."avg_win_r avg_loss_r starting_capital ending_capital".split(" "),
    ].map((name) => [name, 0]),
  ),
};

let asked: URLSearchParams[];
let portfolios: unknown[];

beforeEach(() => {
  asked = [];
  vi.stubGlobal("fetch", async (address: string) => {
    const url = new URL(address);
    if (url.pathname === "/api/portfolios") return Response.json(portfolios);
    expect(url.searchParams.get("include_portfolios")).toBe("1");
    url.searchParams.delete("include_portfolios");
    asked.push(url.searchParams);
    return Response.json({ ...figures, portfolios: [] });
  });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function open(searchParams: Record<string, string>) {
  render(await OverviewPage({ searchParams: Promise.resolve(searchParams) }));
  return screen.queryByLabelText<HTMLSelectElement>("Account");
}

describe("overview accounts", () => {
  it("opens the live view on one account, not on the sum of all", async () => {
    portfolios = [ALPACA, LOCAL];
    const picker = await open({});
    expect(asked.map(String)).toEqual(["source=live&backend=alpaca&account=PA1"]);
    expect(picker?.value).toBe("live:alpaca:PA1");
  });

  it("shows the chosen account within the chosen dates, and keeps it when dates are cleared", async () => {
    portfolios = [ALPACA, LOCAL, LEGACY];
    const picker = await open({ account: "live:unknown:unknown", from: "2026-03-01" });
    expect(asked.map(String)).toEqual([
      "from=2026-03-01&source=live&backend=unknown&account=unknown",
    ]);
    expect(picker?.value).toBe("live:unknown:unknown");
    expect(screen.getByText("Clear dates").getAttribute("href")).toBe(
      "/?account=live%3Aunknown%3Aunknown",
    );
  });

  it.each(["all", "unknown"])(
    "selects the literal account %s separately from missing accounts",
    async (name) => {
      portfolios = [LOCAL, { ...LOCAL, account: null }, { ...LOCAL, account: name }];
      const picker = await open({ account: `literal:live:local:${name}` });
      expect(asked.map(String)).toEqual([`source=live&backend=local&exact_account=${name}`]);
      expect(picker?.selectedOptions[0].text).toContain(`· ${name} (`);
      expect(new Set(Array.from(picker!.options, (option) => option.value)).size).toBe(3);
    },
  );

  it("falls back to an existing account when the address names one without trades", async () => {
    portfolios = [ALPACA, LOCAL];
    const picker = await open({ account: "live:alpaca:GONE" });
    expect(asked[0].get("account")).toBe("PA1");
    expect(picker?.value).toBe("live:alpaca:PA1");
  });

  it("combines accounts only in the view with replays, unless one is chosen there", async () => {
    portfolios = [ALPACA, LOCAL];
    const picker = await open({ source: "all" });
    expect(asked.map(String)).toEqual([""]);
    expect(picker?.selectedOptions[0].text).toBe("All accounts combined");

    cleanup();
    asked = [];
    portfolios = [REPLAY, LOCAL];
    await open({ source: "all", account: "live:local:local" });
    expect(asked.map(String)).toEqual(["source=live&backend=local&account=local"]);
  });

  it("does not mix a replay into the live account of the same name, or call it live", async () => {
    portfolios = [REPLAY, LOCAL];
    figures.n_closed = 9;
    await open({ source: "all", account: "backtest:local:local" });
    figures.n_closed = 0;
    expect(asked.map(String)).toEqual(["source=backtest&backend=local&account=local"]);
    expect(screen.getByText(/None of these 9 closed trades are recorded as live/)).toBeTruthy();
  });
});

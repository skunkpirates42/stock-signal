// @vitest-environment jsdom

import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: () => undefined }) }));

import OverviewPage from "@/app/page";

const figures = {
  profit_factor: null,
  by_ticker: {},
  by_regime: {},
  equity: [],
  metric_basis: "net of recorded costs",
  ...Object.fromEntries(
    [
      ..."n_open n_wins n_losses win_rate avg_win avg_loss expectancy total_pnl".split(" "),
      ..."max_drawdown max_drawdown_pct avg_bars_held avg_r_multiple avg_win_r".split(" "),
      ..."avg_loss_r starting_capital ending_capital".split(" "),
    ].map((name) => [name, 0]),
  ),
  n_closed: 3,
};
const LIVE = { source: "live", backend: "local", account: "local", n_closed: 3 };
const ALPACA = { ...LIVE, backend: "alpaca", account: "PA1" };
const RUN = {
  run_id: "46ff2a97e98c4de8b7e4fc2b14356073",
  feed: "synthetic:seeded-fixture",
  unfinished: false,
  other_runs: 0,
  newer: null,
};

const replayed = (changes = {}) => ({
  ...LIVE,
  source: "backtest",
  replay: { ...RUN, ...changes },
});

let answer: Record<string, unknown>;
let portfolios: (
  | typeof LIVE
  | ReturnType<typeof replayed>
  | { source: string; account: null; backend: null; n_closed: number }
)[];

beforeEach(() => {
  portfolios = [LIVE];
  vi.stubGlobal("fetch", async (address: string) =>
    Response.json(new URL(address).pathname === "/api/portfolios" ? portfolios : answer),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function open(changes: Record<string, unknown>, searchParams: Record<string, string> = {}) {
  const selected = searchParams.account
    ? portfolios.filter((p) => `${p.source}:${p.backend}:${p.account}` === searchParams.account)
    : searchParams.source === "all"
      ? portfolios
      : portfolios.slice(0, 1);
  answer = { ...figures, portfolios: selected, ...changes };
  const { container } = render(await OverviewPage({ searchParams: Promise.resolve(searchParams) }));
  return container.textContent;
}

describe("what the Overview says about its figures", () => {
  it("keeps the closed dates when switching between live trades and all trades", async () => {
    await open({}, { from: "2026-03-01", to: "2026-03-31" });
    expect(screen.getByText("Include backtest rows").getAttribute("href")).toBe(
      "/?source=all&from=2026-03-01&to=2026-03-31",
    );
  });

  it("names the replay run and its feed", async () => {
    portfolios = [replayed(), LIVE];
    const text = await open({}, { source: "all" });
    expect(text).toContain("46ff2a97");
    expect(text).toContain("synthetic:seeded-fixture");
    expect(text).not.toMatch(/unfinished|not counted/);

    cleanup();
    expect(await open({}, { source: "all", account: "live:local:local" })).not.toContain(
      "46ff2a97",
    );
  });

  it("labels the figures with the replay from the metrics snapshot when the selection list is stale", async () => {
    portfolios = [replayed({ run_id: "old-run", feed: "iex" })];
    const text = await open({ total_pnl: 900, portfolios: [replayed()] }, { source: "all" });
    expect(text).toContain("$900");
    expect(text).toContain("synthetic:seeded-fixture");
    expect(text).not.toContain("old-run");
    expect(text).not.toContain("feed iex");
  });

  it("says when a replay is partial, and when other runs are left out", async () => {
    portfolios = [replayed({ unfinished: true })];
    expect(await open({}, { source: "all" })).toMatch(/partial/);
    cleanup();
    portfolios = [replayed({ other_runs: 2, newer: "unfinished" })];
    const text = await open({}, { source: "all" });
    expect(text).toMatch(/2 other runs .*not counted/);
    expect(text).toMatch(/newest run is unfinished/);
    expect(text).not.toMatch(/partial/);
  });

  it("keeps several replays apart, and invents no run for trades without one", async () => {
    const legacy = { ...replayed({ run_id: null, feed: null }), backend: null, account: null };
    portfolios = [replayed({ other_runs: 1, newer: "no_trades" }), legacy];
    const text = await open({}, { source: "all" });
    expect(text).toMatch(/46ff2a97 of account local .*1 other run is not counted.*has no trades/);
    expect(text).toMatch(/of account unknown without a recorded run/);
    expect(text).not.toMatch(/assume/);
  });

  it("shows the recorded costs, and does not present missing ones as deducted", async () => {
    expect(await open({ costs: 125.47 })).toContain("$125.47");
    cleanup();
    expect(await open({ costs: 0 })).toMatch(/No trading costs are recorded/);
    cleanup();
    expect(await open({ costs: 0, n_closed: 0 })).not.toMatch(/No trading costs/);
    cleanup();
    expect(await open({ costs: undefined })).not.toMatch(/No trading costs/);
  });

  it("says that the balance behind equity and drawdown is assumed, unless it is simulated", async () => {
    portfolios = [LIVE, ALPACA];
    expect(await open({})).not.toMatch(/assume/);
    cleanup();
    expect(await open({}, { account: "live:alpaca:PA1" })).toMatch(/assume/);
    cleanup();
    portfolios = [{ ...LIVE, backend: null, account: null }];
    expect(await open({}, { source: "all" })).toMatch(/assume/);
  });
});

it("distinguishes reviewed account performance from later observations", async () => {
  portfolios = [ALPACA];
  const paper_equity = {
    first_observed_at: "2026-10-01T12:00:00Z",
    last_observed_at: "2026-10-03T12:00:00Z",
    first_equity: 25000,
    last_equity: 26000,
    observations: 3,
    reviewed_end_at: "2026-10-02T12:00:00Z",
    reviewed_end_equity: 24500,
    reviewed_net_pnl: -500,
    reviewed_return_pct: -2,
    deposits: 0,
    withdrawals: 0,
  };
  const text = await open({ paper_equity });
  expect(text).toContain("Latest $26,000.00");
  expect(text).toContain("-$500.00 (-2.0%)");
  expect(text).toContain("Later observations await review");
  cleanup();
  const pending = await open({
    paper_equity: { ...paper_equity, reviewed_net_pnl: null, reviewed_return_pct: null },
  });
  expect(pending).toContain("review of deposits and withdrawals");
  expect(pending).not.toContain("-$500.00");
});

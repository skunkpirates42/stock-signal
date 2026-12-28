import { formatBalance, formatCurrency, formatPercent, formatPrice } from "@/lib/format";
import type { Portfolio, ReplayRun } from "@/lib/portfolio";
import type { Metrics, PaperEquity } from "@/lib/types";

function describeRun(run: ReplayRun, account: string | null, named: boolean): string {
  const owner = named ? ` of account ${account ?? "unknown"}` : "";
  const sentences = [
    run.run_id
      ? `Replay run ${run.run_id.slice(0, 8)}${owner} on feed ${run.feed ?? "unknown"}.`
      : `Replay trades${owner} without a recorded run; they may come from several.`,
  ];
  if (run.unfinished) sentences.push("It is unfinished, so its figures are partial.");
  if (run.other_runs > 0) {
    const others = run.other_runs === 1 ? "1 other run is" : `${run.other_runs} other runs are`;
    sentences.push(`${others} not counted.`);
  }
  if (run.newer) {
    const reason = run.newer === "unfinished" ? "is unfinished" : "has no trades";
    sentences.push(`The newest run ${reason}.`);
  }
  return sentences.join(" ");
}

function ObservedEquity({ equity }: { equity: PaperEquity }) {
  return (
    <div className="note">
      <strong>Observed paper equity</strong> · {equity.observations}{" "}
      {equity.observations === 1 ? "sample" : "samples"} including open positions
      <div>
        First {formatBalance(equity.first_equity)} at {equity.first_observed_at}
      </div>
      <div>
        Latest {formatBalance(equity.last_equity)} at {equity.last_observed_at}
      </div>
      {equity.reviewed_net_pnl === null ? (
        <div>Account P&amp;L needs two observations and a review of deposits and withdrawals.</div>
      ) : (
        <div>
          Account P&amp;L through {equity.reviewed_end_at} at{" "}
          {formatBalance(equity.reviewed_end_equity)} was {formatCurrency(equity.reviewed_net_pnl)}
          {equity.reviewed_return_pct !== null &&
            ` (${formatPercent(equity.reviewed_return_pct / 100)})`}
          . Excluded {formatBalance(equity.deposits)} deposited and{" "}
          {formatBalance(equity.withdrawals)} withdrawn.
          {equity.reviewed_end_at !== equity.last_observed_at &&
            " Later observations await review."}
        </div>
      )}
    </div>
  );
}

export interface FiguresBasisProps {
  metrics: Metrics;
  /** The accounts whose trades the figures add up. */
  portfolios: Portfolio[];
}

// Without this, partial or synthetic results look like any other.
export default function FiguresBasis({ metrics, portfolios }: FiguresBasisProps) {
  const { metric_basis, costs, n_closed } = metrics;
  const replays = portfolios.flatMap(({ replay, account }) =>
    replay ? [{ replay, account }] : [],
  );
  const assumedStart = portfolios.some(
    ({ source, backend }) => source !== "backtest" && backend !== "local",
  );
  return (
    <>
      {metric_basis && (
        <p className="note">
          P&amp;L is {metric_basis}.{" "}
          {n_closed > 0 &&
            costs !== undefined &&
            (costs > 0
              ? `Recorded costs: ${formatPrice(costs)}.`
              : "No trading costs are recorded for these trades.")}
        </p>
      )}
      {replays.map(({ replay, account }) => (
        <p className="note" key={`${replay.run_id}:${account}`}>
          {describeRun(replay, account, replays.length > 1)}
        </p>
      ))}
      {assumedStart && (
        <p className="note">
          The closed-trade curve and drawdown assume simulated starting capital.
          {metrics.paper_equity
            ? " Earlier account balances are unknown."
            : " No observed account balance is shown for this selection."}
        </p>
      )}
      {metrics.paper_equity && <ObservedEquity equity={metrics.paper_equity} />}
    </>
  );
}

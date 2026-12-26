import { formatPrice } from "@/lib/format";
import type { Portfolio, ReplayRun } from "@/lib/portfolio";
import type { Metrics } from "@/lib/types";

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
  // Only the simulator really starts with the configured capital; the balance of an Alpaca
  // account is not journaled, and trades without a backend may come from one.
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
          Equity and drawdown % assume the simulator&apos;s starting capital; the balance of an
          Alpaca or unknown account is not recorded.
        </p>
      )}
    </>
  );
}

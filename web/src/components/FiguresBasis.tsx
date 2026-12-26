import { formatPrice, formatWholeDollars } from "@/lib/format";
import type { Metrics, ReplayRun } from "@/lib/types";

function describeRun(run: ReplayRun, named: boolean): string {
  const id = run.run_id ? run.run_id.slice(0, 8) : "without a recorded ID";
  const account = named ? ` of account ${run.account ?? "unknown"}` : "";
  const sentences = [`Replay run ${id}${account} on feed ${run.feed ?? "unknown"}.`];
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

// What the figures rest on: costs, the replay behind them and an assumed balance. Without
// this, partial or synthetic results look like any other.
export default function FiguresBasis({ metrics }: { metrics: Metrics }) {
  const { metric_basis, costs, n_closed, replay_runs = [], assumed_start } = metrics;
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
      {replay_runs.map((run) => (
        <p className="note" key={`${run.backend}:${run.account}`}>
          {describeRun(run, replay_runs.length > 1)}
        </p>
      ))}
      {typeof assumed_start === "number" && (
        <p className="note">
          Equity and drawdown % assume a start of {formatWholeDollars(assumed_start)}; the balance
          of an account outside the local simulator is not recorded.
        </p>
      )}
    </>
  );
}

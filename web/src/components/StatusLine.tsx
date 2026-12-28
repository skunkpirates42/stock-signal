import Disclosure from "@/components/Disclosure";
import { formatTimestamp } from "@/lib/format";
import type { RefusedOrder, StatusSummary, UnresolvedOrder } from "@/lib/health";

export interface StatusLineProps {
  summary: StatusSummary;
  error: string | null;
  marketLabel?: string;
  marketCheckedAt?: string;
}

// The API lists every unfinished order, and the stop and target of a healthy open position
// stay unfinished until one of them fills. The journal names those legs "leg-..."; an exit sent
// by the engine itself still blocks new entries and must stay visible.
const WORKING_LEG_STATES = ["new", "accepted", "held", "partially_filled"];

function needsAttention(order: UnresolvedOrder): boolean {
  return !order.id.startsWith("leg-") || !WORKING_LEG_STATES.includes(order.state);
}

function OrderProblem({ order, refusal }: { order: UnresolvedOrder; refusal?: RefusedOrder }) {
  return (
    <p className="status-attention">
      {order.ticker} {order.purpose}
      {refusal?.exit_reason && ` (${refusal.exit_reason})`}: {order.state}
      {refusal &&
        (refusal.times > 1
          ? ` ${refusal.times} times today, last at ${formatTimestamp(refusal.updated_at)}`
          : ` at ${formatTimestamp(refusal.updated_at)}`)}{" "}
      · filled {order.filled_qty}/{order.requested_qty}
      {order.last_error && order.last_error !== order.state && ` · ${order.last_error}`}
      {order.account && ` · account ${order.account}`}
    </p>
  );
}

export default function StatusLine({
  summary,
  error,
  marketLabel,
  marketCheckedAt,
}: StatusLineProps) {
  return (
    <aside className="status-line" aria-live="polite">
      <Disclosure
        summary={
          <>
            <span>{summary.scope}</span>
            <span>{marketLabel ?? "US regular market: unavailable"}</span>
            <span className={`status-api-${summary.api}`}>API {summary.api}</span>
            <span className={`status-heartbeat-${summary.heartbeat}`}>
              Heartbeat {summary.heartbeat}
            </span>
            {summary.unmonitoredLocalAccounts.map((account) => (
              <span className="status-attention" key={account}>
                Open local positions for {account} · no recent engine heartbeat
              </span>
            ))}
            {summary.runtime
              .filter((row) => row.status !== "running")
              .map((row) => (
                <span className="status-attention" key={row.scope}>
                  {row.scope}: {row.status}
                  {row.heartbeat === "stale" &&
                    ` (last heartbeat ${formatTimestamp(row.updated_at)})`}
                </span>
              ))}
          </>
        }
      >
        <div className="status-detail">
          <p>
            Market clock checked: {marketCheckedAt ?? "pending"}. Regular US equity session;
            extended hours are excluded.
          </p>
          <p>API checked: {summary.checkedAt ?? "pending"}</p>
          <p>
            Latest live signal bar: {summary.latestBar ?? "none recorded"}. API refresh does not
            establish stream health.
          </p>
          {summary.runtime.map((row) => (
            <p key={row.scope}>
              {row.scope}: {row.status} · heartbeat {row.heartbeat} ({row.updated_at}) · latest data{" "}
              {row.data_at ?? "none"} · {row.detail}
            </p>
          ))}
        </div>
      </Disclosure>
      {error && <p role="alert">{error}</p>}
      {summary.unresolvedOrders.filter(needsAttention).map((order) => (
        <OrderProblem key={order.id} order={order} />
      ))}
      {summary.refusedOrders?.map((order) => (
        <OrderProblem key={order.id} order={order} refusal={order} />
      ))}
    </aside>
  );
}

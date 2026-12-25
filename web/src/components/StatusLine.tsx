import Disclosure from "@/components/Disclosure";
import type { StatusSummary, UnresolvedOrder } from "@/lib/health";

export interface StatusLineProps {
  summary: StatusSummary;
  error: string | null;
  marketLabel?: string;
  marketCheckedAt?: string;
}

// The API lists every unfinished order, and the stop and target of a healthy open position
// stay unfinished until one of them fills.
const WORKING_EXIT_STATES = ["new", "accepted", "held", "partially_filled"];

function needsAttention(order: UnresolvedOrder): boolean {
  return order.purpose !== "exit" || !WORKING_EXIT_STATES.includes(order.state);
}

function OrderProblem({ order, times = 1 }: { order: UnresolvedOrder; times?: number }) {
  return (
    <p className="status-attention">
      {order.ticker} {order.purpose}: {order.state}
      {times > 1 && ` ${times} times today`} · filled {order.filled_qty}/{order.requested_qty}
      {order.last_error && order.last_error !== order.state && ` · ${order.last_error}`}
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
            {summary.runtime
              .filter((row) => row.status !== "running")
              .map((row) => (
                <span className="status-attention" key={row.scope}>
                  {row.scope}: {row.status}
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
        <OrderProblem key={order.id} order={order} times={order.times} />
      ))}
    </aside>
  );
}

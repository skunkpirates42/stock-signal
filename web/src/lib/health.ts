import {
  readArrayOf,
  readFields,
  readNullable,
  readNumber,
  readString,
  readBoolean,
  readOptional,
  type Read,
} from "@/lib/parse";

export function heartbeatState(timestamp: string, now: number): "fresh" | "stale" {
  const age = now - Date.parse(timestamp);
  return Number.isFinite(age) && age >= -5000 && age <= 30000 ? "fresh" : "stale";
}

export type ApiState = "checking" | "ok" | "unavailable";
export type HeartbeatSummary = "fresh" | "stale" | "none" | "unknown";

export interface RuntimeRow {
  scope: string;
  status: string;
  updated_at: string;
  detail: string;
  data_at: string | null;
}
export interface UnresolvedOrder {
  id: string;
  ticker: string;
  purpose: string;
  state: string;
  filled_qty: number;
  requested_qty: number;
  last_error: string | null;
  account: string | null;
}
/** The newest refusal of the New York day for one account, ticker, purpose and exit reason. */
export interface RefusedOrder extends UnresolvedOrder {
  exit_reason: string | null;
  updated_at: string;
  times: number;
}
export interface OperationalStatus {
  latest_bar: string | null;
  runtime: RuntimeRow[];
  open_local_accounts?: string[];
  unresolved_orders: UnresolvedOrder[];
  refused_orders?: RefusedOrder[];
}

export interface StatusSummary {
  scope: "Live" | "All sources";
  api: ApiState;
  heartbeat: HeartbeatSummary;
  checkedAt: string | null;
  latestBar: string | null;
  runtime: (RuntimeRow & { heartbeat: "fresh" | "stale"; replaced: boolean })[];
  unresolvedOrders: UnresolvedOrder[];
  unmonitoredLocalAccounts: string[];
  /** Null while the API has not reported them; that does not mean none were refused. */
  refusedOrders: RefusedOrder[] | null;
}

const REPLACED_AFTER_MS = 24 * 60 * 60 * 1000;

// The journal keeps one row per broker and account for good, so a change of BROKER leaves the
// old row behind. Without a clean stop, a short silence may also be a second engine that died.
function isReplaced(row: RuntimeRow, now: number): boolean {
  return row.status === "stopped" || now - Date.parse(row.updated_at) > REPLACED_AFTER_MS;
}

export function describeStatus({
  source,
  status,
  apiFailed,
  checkedAt,
}: {
  source: string | null;
  status: OperationalStatus | null;
  apiFailed: boolean;
  checkedAt: string | null;
}): StatusSummary {
  const api: ApiState = apiFailed ? "unavailable" : status ? "ok" : "checking";
  const observed = (status?.runtime ?? []).map((row) => {
    const now = Date.parse(checkedAt ?? row.updated_at);
    return { row, now, heartbeat: heartbeatState(row.updated_at, now) };
  });
  const engineBeats = observed.some(({ heartbeat }) => heartbeat === "fresh");
  const runtime = observed.map(({ row, now, heartbeat }) => ({
    ...row,
    heartbeat,
    replaced: engineBeats && heartbeat === "stale" && isReplaced(row, now),
  }));
  let heartbeat: HeartbeatSummary;
  if (api !== "ok") heartbeat = "unknown";
  else if (runtime.length === 0) heartbeat = "none";
  else
    heartbeat = runtime.some((row) => row.heartbeat === "stale" && !row.replaced)
      ? "stale"
      : "fresh";
  return {
    scope: source === "all" ? "All sources" : "Live",
    api,
    heartbeat,
    checkedAt,
    latestBar: status?.latest_bar ?? null,
    runtime,
    unmonitoredLocalAccounts: (status?.open_local_accounts ?? []).filter(
      (account) =>
        !runtime.some(
          (row) =>
            row.scope === `live:local:${account}` &&
            row.status !== "stopped" &&
            row.heartbeat === "fresh",
        ),
    ),
    unresolvedOrders: status?.unresolved_orders ?? [],
    refusedOrders: status?.refused_orders ?? null,
  };
}

export interface MarketStatus {
  market_open: boolean | null;
  checked_at: string;
}

export function marketStatusLabel(status: MarketStatus | null, now: number): string {
  const age = now - Date.parse(status?.checked_at ?? "");
  if (!status || !Number.isFinite(age) || age < -5000 || age > 60000 || status.market_open === null)
    return "US regular market: unavailable";
  return status.market_open ? "US regular market: open" : "US regular market: closed";
}

const readRuntimeRow: Read<RuntimeRow> = (value, path) => {
  const field = readFields(value, path);
  return {
    scope: field("scope", readString),
    status: field("status", readString),
    updated_at: field("updated_at", readString),
    detail: field("detail", readString),
    data_at: field("data_at", readNullable(readString)),
  };
};

const readUnresolvedOrder: Read<UnresolvedOrder> = (value, path) => {
  const field = readFields(value, path);
  return {
    id: field("id", readString),
    ticker: field("ticker", readString),
    purpose: field("purpose", readString),
    state: field("state", readString),
    filled_qty: field("filled_qty", readNumber),
    requested_qty: field("requested_qty", readNumber),
    last_error: field("last_error", readNullable(readString)),
    account: field("account", readNullable(readString)),
  };
};

const readRefusedOrder: Read<RefusedOrder> = (value, path) => {
  const field = readFields(value, path);
  return {
    ...readUnresolvedOrder(value, path),
    exit_reason: field("exit_reason", readNullable(readString)),
    updated_at: field("updated_at", readString),
    times: field("times", readNumber),
  };
};

export const readOperationalStatus: Read<OperationalStatus> = (value, path) => {
  const field = readFields(value, path);
  return {
    latest_bar: field("latest_bar", readNullable(readString)),
    runtime: field("runtime", readArrayOf(readRuntimeRow)),
    open_local_accounts: field("open_local_accounts", readOptional(readArrayOf(readString))),
    unresolved_orders: field("unresolved_orders", readArrayOf(readUnresolvedOrder)),
    refused_orders: field("refused_orders", readOptional(readArrayOf(readRefusedOrder))),
  };
};

export const readMarketStatus: Read<MarketStatus> = (value, path) => {
  const field = readFields(value, path);
  return {
    market_open: field("market_open", readNullable(readBoolean)),
    checked_at: field("checked_at", readString),
  };
};

import { readSource, type Source } from "@/lib/types";
import {
  readBoolean,
  readFields,
  readLiteral,
  readNullable,
  readNumber,
  readOptional,
  readString,
  type Read,
} from "@/lib/parse";

/** The replay run behind an account's figures. Runs are alternatives, so only one counts. */
export interface ReplayRun {
  run_id: string | null;
  feed: string | null;
  unfinished: boolean;
  /** Other runs of this account with trades, which the figures leave out. */
  other_runs: number;
  /** Why the newest run of this account is not the one shown. */
  newer: "unfinished" | "no_trades" | null;
}

export interface Portfolio {
  source: Source | null;
  backend: string | null;
  account: string | null;
  n_closed: number;
  replay?: ReplayRun;
}

const readReplayRun: Read<ReplayRun> = (value, path) => {
  const field = readFields(value, path);
  return {
    run_id: field("run_id", readNullable(readString)),
    feed: field("feed", readNullable(readString)),
    unfinished: field("unfinished", readBoolean),
    other_runs: field("other_runs", readNumber),
    newer: field("newer", readNullable(readLiteral("unfinished", "no_trades"))),
  };
};

export const readPortfolio: Read<Portfolio> = (value, path) => {
  const field = readFields(value, path);
  return {
    source: field("source", readSource),
    backend: field("backend", readNullable(readString)),
    account: field("account", readNullable(readString)),
    n_closed: field("n_closed", readNumber),
    replay: field("replay", readOptional(readReplayRun)),
  };
};

// The API filters on "unknown" for rows without a recorded source, backend or account.
const UNKNOWN = "unknown";

export function portfolioFilter({ source, backend, account }: Portfolio) {
  const scope = { source: source ?? UNKNOWN, backend: backend ?? UNKNOWN };
  return account === "all" || account === UNKNOWN
    ? { ...scope, exactAccount: account }
    : { ...scope, account: account ?? UNKNOWN };
}

export function portfolioKey(portfolio: Portfolio): string {
  const scope = portfolioFilter(portfolio);
  return "exactAccount" in scope
    ? `literal:${scope.source}:${scope.backend}:${scope.exactAccount}`
    : `${scope.source}:${scope.backend}:${scope.account}`;
}

export function portfolioLabel({ source, backend, account, n_closed }: Portfolio): string {
  const engine =
    backend === "alpaca"
      ? "Alpaca paper"
      : backend === "local"
        ? "Local simulator"
        : (backend ?? "Unknown engine");
  const origin = source === "live" ? "" : source === "backtest" ? "Replay · " : "Unknown source · ";
  const owner = account === "" ? "blank account" : (account ?? "unknown account");
  return `${origin}${engine} · ${owner} (${n_closed} closed)`;
}

// Every account has its own capital, so the live view always shows one of them: the requested
// one, or the first one the API lists. The view with replays is a blend on purpose and says so.
export function selectPortfolio(
  portfolios: Portfolio[],
  requested: string | undefined,
  scope: "live" | "all",
): Portfolio | undefined {
  const chosen = portfolios.find((portfolio) => portfolioKey(portfolio) === requested);
  return chosen ?? (scope === "live" ? portfolios[0] : undefined);
}

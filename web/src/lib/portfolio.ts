import { readSource, type Source } from "@/lib/types";
import { readFields, readNullable, readNumber, readString, type Read } from "@/lib/parse";

export interface Portfolio {
  source: Source | null;
  backend: string | null;
  account: string | null;
  n_closed: number;
}

export const readPortfolio: Read<Portfolio> = (value, path) => {
  const field = readFields(value, path);
  return {
    source: field("source", readSource),
    backend: field("backend", readNullable(readString)),
    account: field("account", readNullable(readString)),
    n_closed: field("n_closed", readNumber),
  };
};

// The API filters on "unknown" for rows without a recorded source, backend or account.
const UNKNOWN = "unknown";

export function portfolioFilter({ source, backend, account }: Portfolio) {
  return { source: source ?? UNKNOWN, backend: backend ?? UNKNOWN, account: account ?? UNKNOWN };
}

export function portfolioKey(portfolio: Portfolio): string {
  const { source, backend, account } = portfolioFilter(portfolio);
  return `${source}:${backend}:${account}`;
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

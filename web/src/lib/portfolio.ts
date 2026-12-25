import { readFields, readNullable, readNumber, readString, type Read } from "@/lib/parse";

export interface Portfolio {
  backend: string | null;
  account: string | null;
  n_closed: number;
}

export const readPortfolio: Read<Portfolio> = (value, path) => {
  const field = readFields(value, path);
  return {
    backend: field("backend", readNullable(readString)),
    account: field("account", readNullable(readString)),
    n_closed: field("n_closed", readNumber),
  };
};

// The API filters on "unknown" for rows without a recorded backend or account.
const UNKNOWN = "unknown";

export function portfolioFilter({ backend, account }: Portfolio) {
  return { backend: backend ?? UNKNOWN, account: account ?? UNKNOWN };
}

export function portfolioKey(portfolio: Portfolio): string {
  const { backend, account } = portfolioFilter(portfolio);
  return `${backend}:${account}`;
}

export function portfolioLabel({ backend, account, n_closed }: Portfolio): string {
  const engine =
    backend === "alpaca"
      ? "Alpaca paper"
      : backend === "local"
        ? "Local simulator"
        : (backend ?? "Unknown engine");
  return `${engine} · ${account ?? "unknown account"} (${n_closed} closed)`;
}

// Every account has its own capital, so the live view always shows one of them: the requested
// one, or the one journaled last. The view with replays is a blend on purpose and says so.
export function selectPortfolio(
  portfolios: Portfolio[],
  requested: string | undefined,
  scope: "live" | "all",
): Portfolio | undefined {
  const chosen = portfolios.find((portfolio) => portfolioKey(portfolio) === requested);
  return chosen ?? (scope === "live" ? portfolios[0] : undefined);
}

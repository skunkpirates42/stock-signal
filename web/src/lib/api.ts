import "server-only";

import { API_BASE, READ_TIMEOUT_MS } from "@/lib/backend";
import { readMetrics, readSignal, readSignalSearchResult, readTrade } from "@/lib/types";
import { signalQueryParams, type SignalQuery } from "@/lib/signalSearch";
import { dateRangeQuery, type DateRange } from "@/lib/dateRange";
import { readPortfolio } from "@/lib/portfolio";
import { readArrayOf, readFields, type Read } from "@/lib/parse";

async function get<T>(path: string, read: Read<T>): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    cache: "no-store",
    signal: AbortSignal.timeout(READ_TIMEOUT_MS),
  });
  if (!response.ok) {
    throw new Error(`${path} responded ${response.status}`);
  }
  return read(await response.json(), path);
}

export interface MetricsFilter extends DateRange {
  backend?: string;
  account?: string;
  exactAccount?: string;
}

export function getMetrics(source?: string, filter: MetricsFilter = {}) {
  const params = dateRangeQuery(filter);
  params.set("include_portfolios", "1");
  if (source) params.set("source", source);
  if (filter.backend) params.set("backend", filter.backend);
  // A blank account name is an account too; without the parameter Flask adds all accounts up.
  if (filter.account !== undefined) params.set("account", filter.account);
  if (filter.exactAccount !== undefined) params.set("exact_account", filter.exactAccount);
  const query = params.size ? `?${params}` : "";
  return get(`/api/metrics${query}`, (value, path) => ({
    ...readMetrics(value, path),
    portfolios: readFields(value, path)("portfolios", readArrayOf(readPortfolio)),
  }));
}

export function getPortfolios(source?: string) {
  const query = source ? `?${new URLSearchParams({ source })}` : "";
  return get(`/api/portfolios${query}`, readArrayOf(readPortfolio));
}

export function getSignals(opts: { source?: string; limit?: number } = {}) {
  const params = new URLSearchParams();
  if (opts.source) params.set("source", opts.source);
  params.set("limit", String(opts.limit ?? 500));
  return get(`/api/signals?${params}`, readArrayOf(readSignal));
}

export function searchSignals(query: SignalQuery) {
  return get(`/api/signals/search?${signalQueryParams(query)}`, readSignalSearchResult);
}

export function getTrades(opts: { source?: string; limit?: number } = {}) {
  const params = new URLSearchParams();
  if (opts.source) params.set("source", opts.source);
  params.set("limit", String(opts.limit ?? 500));
  return get(`/api/trades?${params}`, readArrayOf(readTrade));
}

export function getOpenPositions(source = "live") {
  return get(`/api/open?source=${encodeURIComponent(source)}`, readArrayOf(readTrade));
}

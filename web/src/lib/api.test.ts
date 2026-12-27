import { afterEach, expect, it, vi } from "vitest";
import { getMetrics } from "./api";
import { READ_TIMEOUT_MS } from "./backend";
import { portfolioFilter, portfolioLabel, type Portfolio } from "./portfolio";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("rejects instead of hanging when Flask never responds", async () => {
  const timeout = new AbortController();
  const timeoutSpy = vi.spyOn(AbortSignal, "timeout").mockReturnValue(timeout.signal);
  vi.stubGlobal(
    "fetch",
    vi.fn(
      (_url: string, init: RequestInit) =>
        new Promise((_resolve, reject) => {
          init.signal?.addEventListener("abort", () => reject(init.signal?.reason));
        }),
    ),
  );

  const metrics = getMetrics();
  timeout.abort(new DOMException("The operation timed out.", "TimeoutError"));

  await expect(metrics).rejects.toMatchObject({ name: "TimeoutError" });
  expect(timeoutSpy).toHaveBeenCalledWith(READ_TIMEOUT_MS);
});

// Trades saved under a blank ACCOUNT_NAMESPACE stay in the journal with an empty account name.
it("asks for the trades of a blank account only, not for those of every account", async () => {
  const requested = vi.fn<(url: string) => Promise<Response>>(async () => Response.json({}));
  vi.stubGlobal("fetch", requested);
  const blank: Portfolio = { source: "live", backend: "local", account: "", n_closed: 1 };

  const { source, ...filter } = portfolioFilter(blank);
  await expect(getMetrics(source, filter)).rejects.toThrow("expected");

  const query = new URL(requested.mock.calls[0][0]).searchParams;
  expect(query.get("include_portfolios")).toBe("1");
  expect(query.get("account")).toBe("");
  expect(portfolioLabel(blank)).toBe("Local simulator · blank account (1 closed)");
});

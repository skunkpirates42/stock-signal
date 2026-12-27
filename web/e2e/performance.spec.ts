import { mkdirSync, writeFileSync } from "node:fs";
import type { Page, Request } from "@playwright/test";
import { expect, test } from "./fixtures";

type Fixture = "small" | "large";

function fixtureFromEnvironment(): Fixture {
  const requested = process.env.PERF_FIXTURE ?? "small";
  if (requested === "small" || requested === "large") return requested;
  throw new Error(`PERF_FIXTURE must be "small" or "large", not "${requested}"`);
}

const fixture = fixtureFromEnvironment();
const CPU_SLOWDOWN = 4;
const BACKGROUND_WINDOW_MS = 31_000;
const MEASURED_ROUTES = 5;

interface PageTiming {
  documentBytes: number;
  scriptBytes: number;
  scriptRequests: number;
  chartScriptBytes: number;
  chartVisibleMs: number | null;
  firstContentfulPaintMs: number | null;
  largestContentfulPaintMs: number | null;
  longTaskBlockingMs: number;
  domNodes: number;
}

interface RouteMeasurement extends PageTiming {
  route: string;
  chartRendered: boolean;
  dataTableOpenMs: number | null;
  backgroundRequests: Record<string, number>;
  backgroundRequestLimit: number;
}

interface RouteUnderTest {
  label: string;
  path: string;
  backgroundRequestLimit: number;
  ready: (page: Page) => Promise<void>;
}

interface ObservedInPage {
  longTaskBlockingMs: number;
  lcp: number | null;
  chartVisibleAt: number | null;
}

// Headroom over the optimized runs in docs/frontend/performance-evidence.md. Raise a
// budget only with new evidence.
const BUDGETS = {
  small: {
    scriptBytes: 260_000,
    documentBytes: 20_000,
    longTaskBlockingMs: 200,
    domNodes: 1_200,
    dataTableOpenMs: 150,
  },
  large: {
    scriptBytes: 260_000,
    documentBytes: 64_000,
    longTaskBlockingMs: 700,
    domNodes: 1_200,
    dataTableOpenMs: 650,
  },
} as const;

// Expected polls in the window: 15 s route refresh and two 15 s status polls everywhere,
// 5 s position state, and the 3 s active-run refresh. Two spare requests absorb timer
// jitter; link prefetch amplification adds seven or more per refresh.
const REFRESHING_ROUTE_REQUEST_LIMIT = 8;
const POSITIONS_REQUEST_LIMIT = 12;
const ACTIVE_RUN_REQUEST_LIMIT = 16;

const results: RouteMeasurement[] = [];

test.describe.configure({ mode: "serial" });

test.beforeEach(async ({ page }) => {
  const session = await page.context().newCDPSession(page);
  await session.send("Emulation.setCPUThrottlingRate", { rate: CPU_SLOWDOWN });
  await page.addInitScript(() => {
    const observed: ObservedInPage = { longTaskBlockingMs: 0, lcp: null, chartVisibleAt: null };
    Object.assign(window, { __performanceObserved: observed });
    new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) {
        observed.longTaskBlockingMs += Math.max(0, entry.duration - 50);
      }
    }).observe({ type: "longtask", buffered: true });
    new PerformanceObserver((list) => {
      const entries = list.getEntries();
      observed.lcp = entries[entries.length - 1].startTime;
    }).observe({ type: "largest-contentful-paint", buffered: true });
    const chartObserver = new MutationObserver(() => {
      if (!document.querySelector(".recharts-surface")) return;
      observed.chartVisibleAt = performance.now();
      chartObserver.disconnect();
    });
    chartObserver.observe(document, { childList: true, subtree: true });
  });
});

function collectChartScriptUrls(page: Page): Set<string> {
  const chartScriptUrls = new Set<string>();
  page.on("response", async (response) => {
    if (response.request().resourceType() !== "script") return;
    const body = await response.text().catch(() => "");
    if (body.includes("recharts-surface")) chartScriptUrls.add(response.url());
  });
  return chartScriptUrls;
}

async function readPageTiming(page: Page, chartScriptUrls: Set<string>): Promise<PageTiming> {
  return page.evaluate((chartUrls) => {
    const resources = performance.getEntriesByType("resource") as PerformanceResourceTiming[];
    const scripts = resources.filter((entry) => entry.initiatorType === "script");
    const navigation = performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming;
    const paint = performance.getEntriesByName("first-contentful-paint")[0];
    const observed = (window as unknown as { __performanceObserved: ObservedInPage })
      .__performanceObserved;
    return {
      documentBytes: navigation.encodedBodySize,
      scriptBytes: scripts.reduce((total, entry) => total + entry.encodedBodySize, 0),
      scriptRequests: scripts.length,
      chartScriptBytes: scripts
        .filter((entry) => chartUrls.includes(entry.name))
        .reduce((total, entry) => total + entry.encodedBodySize, 0),
      chartVisibleMs: observed.chartVisibleAt === null ? null : Math.round(observed.chartVisibleAt),
      firstContentfulPaintMs: paint ? Math.round(paint.startTime) : null,
      largestContentfulPaintMs: observed.lcp === null ? null : Math.round(observed.lcp),
      longTaskBlockingMs: Math.round(observed.longTaskBlockingMs),
      domNodes: document.getElementsByTagName("*").length,
    };
  }, Array.from(chartScriptUrls));
}

async function simulateNavigationHover(page: Page) {
  const links = page.getByRole("navigation", { name: "Primary" }).getByRole("link");
  await expect(links.first()).toBeVisible();
  for (const link of await links.all()) await link.hover();
  await page.mouse.move(1_200, 700);
  await page.waitForTimeout(1_000);
}

function backgroundRequestKey(request: Request): string {
  const path = new URL(request.url()).pathname;
  const headers = request.headers();
  if ("next-router-prefetch" in headers) return `${path} (prefetch)`;
  if ("rsc" in headers) return `${path} (route refresh)`;
  return path;
}

async function countBackgroundRequests(page: Page): Promise<Record<string, number>> {
  const counts: Record<string, number> = {};
  const countRequest = (request: Request) => {
    if (!["fetch", "xhr"].includes(request.resourceType())) return;
    const key = backgroundRequestKey(request);
    counts[key] = (counts[key] ?? 0) + 1;
  };
  page.on("request", countRequest);
  await page.waitForTimeout(BACKGROUND_WINDOW_MS);
  page.off("request", countRequest);
  return counts;
}

async function measureDataTableOpen(page: Page): Promise<number> {
  const disclosure = page.locator(".equity-data summary");
  await expect(disclosure).toBeVisible();
  const elapsed = await disclosure.evaluate(async (summary) => {
    if (!(summary instanceof HTMLElement)) throw new Error("Expected an HTML disclosure");
    const started = performance.now();
    summary.click();
    const nextFrame = () => new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
    while (!document.querySelector(".equity-data tbody tr")) {
      if (performance.now() - started > 5000) throw new Error("Equity rows did not render");
      await nextFrame();
    }
    await nextFrame();
    return Math.round(performance.now() - started);
  });
  const table = page.getByRole("table", { name: "Equity data", exact: true });
  await expect(table).toBeVisible();
  await expect(table.locator("tbody tr").last()).toBeVisible();
  return elapsed;
}

async function measureRoute(page: Page, route: RouteUnderTest): Promise<RouteMeasurement> {
  const chartScriptUrls = collectChartScriptUrls(page);
  await page.goto(route.path);
  await route.ready(page);
  await page.waitForLoadState("load");
  await page.waitForTimeout(1_000);
  const timing = await readPageTiming(page, chartScriptUrls);
  const expectsChart =
    route.label === "/?source=all" || (route.label === "/" && fixture === "large");
  expect(timing.chartVisibleMs !== null, route.label).toBe(expectsChart);
  await simulateNavigationHover(page);
  const backgroundRequests = await countBackgroundRequests(page);
  return {
    route: route.label,
    ...timing,
    chartRendered: timing.chartVisibleMs !== null,
    dataTableOpenMs: expectsChart ? await measureDataTableOpen(page) : null,
    backgroundRequests,
    backgroundRequestLimit: route.backgroundRequestLimit,
  };
}

async function queueActiveRun(page: Page): Promise<string> {
  await page.goto("/run");
  await page.getByRole("button", { name: "Queue historical replay" }).click();
  await page.waitForURL(/\/runs\/[^/]+$/);
  return new URL(page.url()).pathname;
}

test("overview", async ({ page }) => {
  results.push(
    await measureRoute(page, {
      label: "/",
      path: "/",
      backgroundRequestLimit: REFRESHING_ROUTE_REQUEST_LIMIT,
      ready: async (current) => {
        await expect(current.getByText("Closed-trade net P&L")).toBeVisible();
        if (fixture === "large") await expect(current.locator(".recharts-surface")).toBeVisible();
      },
    }),
  );
});

test("overview, all sources", async ({ page }) => {
  results.push(
    await measureRoute(page, {
      label: "/?source=all",
      path: "/?source=all",
      backgroundRequestLimit: REFRESHING_ROUTE_REQUEST_LIMIT,
      ready: async (current) => {
        await expect(current.locator(".recharts-surface")).toBeVisible();
      },
    }),
  );
});

test("positions", async ({ page }) => {
  results.push(
    await measureRoute(page, {
      label: "/positions",
      path: "/positions",
      backgroundRequestLimit: POSITIONS_REQUEST_LIMIT,
      ready: async (current) => {
        await expect(current.getByText("Loading position state…")).toHaveCount(0);
      },
    }),
  );
});

test("signals", async ({ page }) => {
  results.push(
    await measureRoute(page, {
      label: "/signals",
      path: "/signals",
      backgroundRequestLimit: REFRESHING_ROUTE_REQUEST_LIMIT,
      ready: async (current) => {
        await expect(current.getByText(/Showing \d+–\d+ of/)).toBeVisible();
      },
    }),
  );
});

test("active run", async ({ page }) => {
  const runPath = await queueActiveRun(page);
  results.push(
    await measureRoute(page, {
      label: "/runs/active",
      path: runPath,
      backgroundRequestLimit: ACTIVE_RUN_REQUEST_LIMIT,
      ready: async (current) => {
        await expect(
          current.getByRole("heading", { name: "Exact queued configuration", exact: true }),
        ).toBeVisible();
      },
    }),
  );
});

test("keyboard focus still prefetches a navigation target", async ({ page }) => {
  await page.goto("/");
  await page.waitForLoadState("load");
  const prefetch = page.waitForRequest(
    (request) =>
      new URL(request.url()).pathname === "/signals" && "next-router-prefetch" in request.headers(),
  );
  await page
    .getByRole("navigation", { name: "Primary" })
    .getByRole("link", { name: "Signals" })
    .focus();
  await prefetch;
});

test.afterAll(() => {
  mkdirSync("performance-results", { recursive: true });
  writeFileSync(
    `performance-results/${fixture}.json`,
    JSON.stringify({ fixture, cpuSlowdown: CPU_SLOWDOWN, results }, null, 2),
  );
});

test("results stay within regression budgets", () => {
  expect(results, "run the whole file so every route is measured").toHaveLength(MEASURED_ROUTES);
  const budget = BUDGETS[fixture];
  for (const result of results) {
    expect
      .soft(result.scriptBytes, `${result.route} script bytes`)
      .toBeLessThanOrEqual(budget.scriptBytes);
    expect
      .soft(result.documentBytes, `${result.route} document bytes`)
      .toBeLessThanOrEqual(budget.documentBytes);
    expect
      .soft(result.longTaskBlockingMs, `${result.route} long-task blocking`)
      .toBeLessThanOrEqual(budget.longTaskBlockingMs);
    expect.soft(result.domNodes, `${result.route} DOM nodes`).toBeLessThanOrEqual(budget.domNodes);
    if (result.dataTableOpenMs !== null) {
      expect
        .soft(result.dataTableOpenMs, `${result.route} equity data open`)
        .toBeLessThanOrEqual(budget.dataTableOpenMs);
    }
    if (!result.chartRendered) {
      expect.soft(result.chartScriptBytes, `${result.route} chart script without a chart`).toBe(0);
    }
    const backgroundTotal = Object.values(result.backgroundRequests).reduce((a, b) => a + b, 0);
    expect
      .soft(backgroundTotal, `${result.route} background requests`)
      .toBeLessThanOrEqual(result.backgroundRequestLimit);
  }
});

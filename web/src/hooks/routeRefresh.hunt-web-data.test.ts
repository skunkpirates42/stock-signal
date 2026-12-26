// @vitest-environment jsdom

import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useRouteRefresh } from "./useRouteRefresh";

const router = vi.hoisted(() => ({ refresh: vi.fn(), bfcacheId: "" }));
// Next returns a new router object when the ID changes, and the same one otherwise.
vi.mock("next/navigation", async () => {
  const { useMemo } = await import("react");
  return {
    useRouter: () => {
      const { bfcacheId } = router;
      return useMemo(() => ({ refresh: router.refresh, bfcacheId }), [bfcacheId]);
    },
  };
});

let pages = 0;
beforeEach(() => {
  vi.useFakeTimers();
  vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
  router.refresh.mockReset();
  router.bfcacheId = `page-${++pages}`;
  window.history.replaceState(null, "", "/signals");
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

const wait = (ms: number) => act(async () => vi.advanceTimersByTimeAsync(ms));

it("refreshes at once when Back reopens a page from the router's cache", async () => {
  const visit = renderHook(() => useRouteRefresh(15_000));
  await wait(1000);
  expect(router.refresh).not.toHaveBeenCalled();
  visit.unmount();

  renderHook(() => useRouteRefresh(15_000));
  await wait(0);
  expect(router.refresh).toHaveBeenCalledTimes(1);
  await wait(14_999);
  expect(router.refresh).toHaveBeenCalledTimes(1);
  await wait(1);
  expect(router.refresh).toHaveBeenCalledTimes(2);
});

it("leaves a finished record alone when Back reopens it", async () => {
  renderHook(() => useRouteRefresh(null)).unmount();
  renderHook(() => useRouteRefresh(null));
  await wait(60_000);
  expect(router.refresh).not.toHaveBeenCalled();
});

it("refreshes when Back restores an earlier search of the same page", async () => {
  renderHook(() => useRouteRefresh(15_000));
  window.history.replaceState(null, "", "/signals?ticker=SPY");
  window.dispatchEvent(new PopStateEvent("popstate"));
  // Not before the router has restored the page, or it would refresh the page being left.
  expect(router.refresh).not.toHaveBeenCalled();
  await wait(0);
  expect(router.refresh).toHaveBeenCalledTimes(1);
});

it("does not refresh the page that Back leads to from this one", async () => {
  const visit = renderHook(() => useRouteRefresh(15_000));
  window.history.replaceState(null, "", "/positions");
  window.dispatchEvent(new PopStateEvent("popstate"));
  await wait(0);
  visit.unmount();
  await wait(60_000);
  expect(router.refresh).not.toHaveBeenCalled();
});

it("refreshes when Back skips to an older visit of the same page without mounting it", async () => {
  renderHook(() => useRouteRefresh(15_000)).unmount();
  const older = router.bfcacheId;
  router.bfcacheId = `page-${++pages}`;
  const visit = renderHook(() => useRouteRefresh(15_000));
  window.dispatchEvent(new PopStateEvent("popstate"));
  router.bfcacheId = older;
  visit.rerender();
  await wait(0);
  expect(router.refresh).toHaveBeenCalledTimes(1);
});

"use client";

import { useCallback, useEffect, useRef, useTransition } from "react";
import { useRouter } from "next/navigation";
import { startVisiblePolling } from "@/lib/polling";

// The router keeps the ID of a page that Back or Forward reopens from its cache, however old the
// content is. A page opened by a link gets a new ID, and its content was just fetched.
const openedPages = new Set<string>();

export function useRouteRefresh(intervalMs: number | null) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const refreshing = useRef(false);
  const { bfcacheId } = router;
  const registered = useRef<string | null>(null);
  const fromCache = useRef(false);

  useEffect(() => {
    if (!pending) refreshing.current = false;
  }, [pending]);

  const refresh = useCallback(() => {
    if (refreshing.current) return;
    refreshing.current = true;
    startTransition(() => router.refresh());
  }, [router]);

  useEffect(() => {
    if (!bfcacheId || registered.current === bfcacheId) return;
    registered.current = bfcacheId;
    fromCache.current = openedPages.has(bfcacheId);
    openedPages.add(bfcacheId);
  }, [bfcacheId]);

  useEffect(() => {
    if (intervalMs === null) return;
    const immediately = fromCache.current;
    fromCache.current = false;
    return startVisiblePolling(async () => refresh(), document, intervalMs, immediately);
  }, [intervalMs, refresh]);

  // Between two searches of one page, Back also shows cached content but mounts nothing.
  useEffect(() => {
    if (intervalMs === null) return;
    const { pathname } = window.location;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const onTraverse = () => {
      clearTimeout(timer);
      // The router restores the page in its own listener, which may run after this one.
      if (window.location.pathname === pathname) timer = setTimeout(refresh, 0);
    };
    window.addEventListener("popstate", onTraverse);
    return () => {
      clearTimeout(timer);
      window.removeEventListener("popstate", onTraverse);
    };
  }, [intervalMs, refresh]);

  return refresh;
}

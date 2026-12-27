"use client";

import { useEffect, useEffectEvent, useRef, type RefObject } from "react";
import { useSearchParams } from "next/navigation";
import ErrorDetails from "@/components/ErrorDetails";
import Page from "@/components/Page";
import ScopeNote from "@/components/ScopeNote";
import Button from "@/components/Button";

// Which mounted page last showed each failure.
const lastShownBy = new WeakMap<object, RefObject<string>>();

export default function Error({
  error,
  retry,
}: {
  error: Error & { digest?: string };
  retry: () => void;
}) {
  // Next clears this page when the path changes, but not when only the query does. Without this
  // it would cover a page that loaded after Back, a scope switch or a cleared filter.
  const query = useSearchParams().toString();
  const failedQuery = useRef(query);
  useEffect(() => {
    if (failedQuery.current === query) return;
    failedQuery.current = query;
    retry();
  }, [query, retry]);

  // Back and Forward bring a failed page out of Next's cache with its old error, although the
  // data may load by now. A retry that fails again has a new error, so this cannot loop.
  const loadAgain = useEffectEvent(() => retry());
  useEffect(() => {
    const previous = lastShownBy.get(error);
    lastShownBy.set(error, failedQuery);
    if (previous && previous !== failedQuery) loadAgain();
  }, [error]);

  return (
    <Page>
      <h1>Something went wrong</h1>
      <ScopeNote>
        This dashboard view could not be loaded. Try again. If the problem continues, use the error
        reference when checking the dashboard logs.
      </ScopeNote>
      <Button onClick={() => retry()}>Try again</Button>
      <ErrorDetails error={error} resource="route" />
    </Page>
  );
}

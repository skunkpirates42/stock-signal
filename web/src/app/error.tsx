"use client";

import { useEffect, useRef } from "react";
import { useSearchParams } from "next/navigation";
import ErrorDetails from "@/components/ErrorDetails";
import Page from "@/components/Page";
import ScopeNote from "@/components/ScopeNote";
import Button from "@/components/Button";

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

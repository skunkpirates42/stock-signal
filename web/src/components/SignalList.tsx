"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, useTransition } from "react";
import type { SignalSearchResult } from "@/lib/types";
import type { SignalCriteria } from "@/lib/filters";
import { formatRatio } from "@/lib/format";
import { signalSearchHref, type SignalQuery } from "@/lib/signalSearch";
import FilterBar from "@/components/FilterBar";
import SignalRow from "@/components/SignalRow";
import Button from "@/components/Button";

export interface SignalListProps {
  result: SignalSearchResult;
  query: SignalQuery;
}

function shownCriteria(form: HTMLFormElement, current: SignalCriteria): SignalCriteria {
  const fields = new FormData(form);
  const text = (name: string) => String(fields.get(name) ?? "") || undefined;
  const minConfidence = Number(fields.get("min_confidence"));
  return {
    ...current,
    ticker: text("ticker"),
    from: text("from"),
    to: text("to"),
    // The slider rounds an exact value from the address, which is not a change.
    minConfidence:
      formatRatio(minConfidence) === formatRatio(current.minConfidence ?? 0)
        ? current.minConfidence
        : minConfidence,
    // The checkbox is disabled, and so not in the form data, while a direction is chosen.
    hideWait: current.direction ? current.hideWait : !fields.has("include_wait"),
  };
}

export default function SignalList({ result, query }: SignalListProps) {
  const router = useRouter();
  const [criteria, setCriteria] = useState<SignalCriteria>(query);
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const [isPending, startTransition] = useTransition();
  const form = useRef<HTMLFormElement>(null);

  // A quick user can change the plain HTML before React listens. React keeps what the fields
  // show, so take it over; otherwise "Apply filters" searches for something else.
  useEffect(() => {
    if (form.current) setCriteria(shownCriteria(form.current, query));
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only the first render can differ
  }, []);
  const invalidDateRange = !!(criteria.from && criteria.to && criteria.from > criteria.to);
  const first = result.total ? (result.page - 1) * result.page_size + 1 : 0;
  const last = first ? first + result.items.length - 1 : 0;
  const pageHref = (page: number) =>
    signalSearchHref({ ...query, page, snapshotId: result.snapshot_id });
  const resetQuery: SignalQuery = {
    source: query.source,
    page: 1,
    ticker: undefined,
    direction: undefined,
    minConfidence: 0,
    from: undefined,
    to: undefined,
    hideWait: true,
  };
  const resetHref = signalSearchHref(resetQuery);
  const tickers = Array.from(
    new Set([...result.tickers, ...(query.ticker ? [query.ticker] : [])]),
  ).sort();

  return (
    <div className="signal-list" aria-busy={isPending}>
      <form
        ref={form}
        autoComplete="off"
        onSubmit={(event) => {
          event.preventDefault();
          if (invalidDateRange) return;
          startTransition(() =>
            router.push(
              signalSearchHref({ ...query, ...criteria, page: 1, snapshotId: undefined }),
              { scroll: false },
            ),
          );
        }}
      >
        {/* Pressed before the page is interactive, the button sends the form as it stands. */}
        {query.source === "all" && <input type="hidden" name="source" value="all" />}
        {criteria.direction && <input type="hidden" name="direction" value={criteria.direction} />}
        <fieldset className="signal-filter-fields" disabled={isPending}>
          <legend className="sr-only">Signal filters</legend>
          <FilterBar criteria={criteria} tickers={tickers} onChange={setCriteria} />
          {invalidDateRange && <p role="alert">From must be on or before To.</p>}
          <div className="date-range-actions">
            <Button type="submit" disabled={invalidDateRange}>
              {isPending ? "Searching…" : "Apply filters"}
            </Button>
            <Link
              href={resetHref}
              scroll={false}
              // At the default address the link navigates nowhere, so clear unapplied changes here.
              onNavigate={() => setCriteria(resetQuery)}
            >
              Reset filters
            </Link>
          </div>
        </fieldset>
      </form>

      <p className="signal-list-count" role="status">
        Showing {first}–{last} of {result.total} matching signals
        {result.hidden_wait_count > 0 &&
          ` · ${result.hidden_wait_count} WAIT hidden by these filters`}
      </p>
      <p className="signal-list-count">
        Newest recorded signals first. Outcomes show the latest trade linked to each signal in the
        same source, backend and account.
      </p>
      {query.snapshotId !== undefined && (
        <p className="signal-list-count">
          Pagination holds the signal set fixed so new arrivals do not move rows between pages.{" "}
          <Link
            href={signalSearchHref({ ...query, page: 1, snapshotId: undefined })}
            scroll={false}
          >
            Include newly recorded signals
          </Link>
        </p>
      )}

      <div className="signal-rows">
        {result.items.map((signal) => (
          <SignalRow
            key={signal.id}
            signal={signal}
            outcome={signal.outcome}
            expanded={expandedId === signal.id}
            onToggle={() => setExpandedId((current) => (current === signal.id ? null : signal.id))}
          />
        ))}
        {result.total === 0 && (
          <p className="signal-list-empty">
            {result.scope_total === 0
              ? "No signals are recorded in this source scope."
              : "No signals match these filters across the complete source scope. Try changing or resetting the filters."}
          </p>
        )}
      </div>
      {result.total_pages > 1 && (
        <nav className="signal-pagination" aria-label="Signal pages">
          {result.page > 1 && (
            <Link href={pageHref(result.page - 1)} scroll={false}>
              Previous page
            </Link>
          )}
          <span>
            Page {result.page} of {result.total_pages}
          </span>
          {result.page < result.total_pages && (
            <Link href={pageHref(result.page + 1)} scroll={false}>
              Next page
            </Link>
          )}
        </nav>
      )}
    </div>
  );
}

import IntentPrefetchLink from "@/components/IntentPrefetchLink";
import { dateRangeQuery, type DateRange } from "@/lib/dateRange";
import { sampleWarning } from "@/lib/provenance";

export interface ProvenanceBandProps {
  source: "live" | "all";
  /** Total closed trades in the current view. */
  nClosed: number;
  /** How many of those closed trades have live provenance. */
  nLiveClosed: number;
  /** The closed dates of the current view, kept when switching to the other one. */
  range?: DateRange;
}

// The chosen account is left out: it belongs to one view and would hide what the other promises.
function overviewHref(source: "live" | "all", range: DateRange): string {
  const query = new URLSearchParams(source === "all" ? { source } : {});
  for (const [name, date] of dateRangeQuery(range)) query.set(name, date);
  return query.size ? `/?${query}` : "/";
}

function liveShare(nClosed: number, nLiveClosed: number): string {
  if (nClosed === 0) return "";
  if (nLiveClosed === 0) return ", none recorded as live";
  return `, ${nLiveClosed === nClosed ? "all" : nLiveClosed} recorded as live`;
}

export default function ProvenanceBand({
  source,
  nClosed,
  nLiveClosed,
  range = {},
}: ProvenanceBandProps) {
  const isLive = source === "live";
  const warning = sampleWarning(source, nClosed, nLiveClosed);

  return (
    <div className="provenance">
      <p className="provenance-statement note">
        {isLive ? (
          <>
            Showing {nClosed} live trades. Backtest rows excluded.{" "}
            <IntentPrefetchLink href={overviewHref("all", range)}>
              Include backtest rows
            </IntentPrefetchLink>
          </>
        ) : (
          <>
            Showing {nClosed} trades{liveShare(nClosed, nLiveClosed)}.{" "}
            <IntentPrefetchLink href={overviewHref("live", range)}>
              Show live trades only
            </IntentPrefetchLink>
          </>
        )}
      </p>
      {warning && (
        <p className="provenance-warning">
          <span aria-hidden="true">⚠ </span>
          {warning}
        </p>
      )}
    </div>
  );
}

"use client";

import { usePolledResource } from "@/hooks/usePolledResource";
import { readPositionPrices } from "@/lib/prices";
import { formatTimestamp } from "@/lib/format";
import { isStale } from "@/lib/positions";
import { newerOf } from "@/lib/polledResource";
import PositionCard, { type PositionCardProps } from "@/components/PositionCard";

export interface OpenPositionsProps {
  positions: PositionCardProps["position"][];
  now: Date;
  /** False when the last update failed or is old, so that holdings may have changed since. */
  isCurrent?: boolean;
  /** Shares the broker reported for tickers without an open position in the journal. */
  unlistedHoldings?: { account: string; observedAt: string | null; shares: [string, number][] };
  /** Other paper accounts with holdings, by the journal or the broker, that the selected account leaves out. */
  otherAccounts?: string[];
}

export default function OpenPositions({
  positions,
  now,
  isCurrent = true,
  unlistedHoldings,
  otherAccounts = [],
}: OpenPositionsProps) {
  const hasLive = positions.some((position) => position.source === "live");
  const {
    data: prices,
    failed,
    checkedAt,
  } = usePolledResource(hasLive ? "/api/position-prices" : null, readPositionPrices, 5000);
  return (
    <section className="open-positions stack">
      <h2 className="micro">Open positions</h2>
      <p className="positions-note">
        Live positions use the latest IEX trade, refreshed while visible with five seconds between
        requests. Estimated unrealized P&amp;L excludes fees and is not a guaranteed exit value.
        Historical and unknown-source positions show distances as of entry.
      </p>
      {hasLive && failed && (
        <p className="micro" role="status">
          Price service unavailable. Last received prices may be stale.
        </p>
      )}
      {!!unlistedHoldings?.shares.length && (
        <p className="status-attention" role="status">
          Paper account {unlistedHoldings.account} also held{" "}
          {unlistedHoldings.shares.map(([ticker, shares]) => `${shares} ${ticker}`).join(", ")} at
          the last broker observation ({formatTimestamp(unlistedHoldings.observedAt)}). The journal
          links no open position to this account for them.
        </p>
      )}
      {otherAccounts.length > 0 && (
        <p className="positions-note">
          Not shown: recorded holdings of paper account {otherAccounts.join(", ")}. Select it in the
          account details above.
        </p>
      )}
      {positions.length === 0 ? (
        <p className="positions-empty">
          {isCurrent
            ? "No open positions in the journal."
            : "No open positions at the last update. Current holdings are unknown."}
        </p>
      ) : (
        <div className="position-grid">
          {positions.map((position) => (
            <PositionCard
              key={position.id}
              position={position}
              mark={position.source === "live" ? prices?.prices[position.ticker] : undefined}
              now={newerOf(now, checkedAt)}
              priceFailed={failed}
              stale={isStale(position.entry_at ?? position.created_at, now)}
            />
          ))}
        </div>
      )}
    </section>
  );
}

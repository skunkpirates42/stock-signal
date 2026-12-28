import { labelFromKey } from "@/lib/format";
import type { Signal } from "@/lib/types";

// The codes come from live/trader.py, which stores them in signals.skip_reason.
const REASONS: Record<string, string> = {
  position_or_order_open: "this ticker already had an open position or order",
  exited_this_bar: "a position in this ticker closed on the same bar",
  session_closed: "the session was over before an entry was possible",
  incomplete_data: "the market data needed for entry was incomplete",
  session_closing: "the session was about to close",
  execution_unresolved: "new entries were blocked until execution state was reconciled",
  stale_decision: "the entry would have come too long after the decision",
  quality_gate: "the research quality gate rejected it",
  entry_not_accepted:
    "the entry was refused, was smaller than one share, or its price lay outside the stop and target",
};

/** For a LONG or SHORT signal that has no linked trade. */
export function describeMissingTrade(signal: Pick<Signal, "skip_reason" | "source">): string {
  const { skip_reason: skipReason, source } = signal;
  if (!skipReason)
    return source === "live"
      ? "No trade is linked to this signal. Either its entry has not filled yet, or it was dropped without a recorded reason."
      : "No trade is linked to this signal, and no reason was recorded.";
  return `Not traded: ${REASONS[skipReason] ?? labelFromKey(skipReason)}.`;
}

import type { Signal, Trade } from "@/lib/types";
import {
  atrArithmetic,
  parseAtr,
  parseIndicators,
  parseVolumeRatio,
  voteTally,
} from "@/lib/indicators";
import { describeMissingTrade } from "@/lib/skipReason";
import { formatMultiplier, formatPrice, formatRatio } from "@/lib/format";
import LevelScale from "@/components/LevelScale";
import SignalReasoning from "@/components/SignalReasoning";
import VoteTable from "@/components/VoteTable";

export interface RationalePanelProps {
  signal: Signal;
  outcome: Trade["outcome"] | null;
}

// The engine casts no votes when an indicator cannot be computed, and lists the culprits.
function uncomputedIndicators(json: string | null): string[] {
  try {
    const invalid: unknown = JSON.parse(json ?? "{}")?.invalid;
    return Array.isArray(invalid) ? invalid.map(String) : [];
  } catch {
    return [];
  }
}

function waitReason(uncomputed: string[], hasVotes: boolean): string {
  if (uncomputed.length > 0)
    return `No votes were cast, because these indicators could not be computed: ${uncomputed.join(", ")}. The engine stood aside, so no entry, stop, or target was set.`;
  if (!hasVotes)
    return "The engine stood aside, so no entry, stop, or target was set. The votes behind this decision were not recorded.";
  return "The engine stood aside — indicator agreement fell short of the threshold, so no entry, stop, or target was set.";
}

export default function RationalePanel({ signal, outcome }: RationalePanelProps) {
  const rows = parseIndicators(signal.indicators_json);
  const tally = voteTally(rows);
  const uncomputed = uncomputedIndicators(signal.indicators_json);
  const atr = parseAtr(signal.indicators_json);
  const arithmetic =
    atr !== null && signal.direction !== "WAIT" ? atrArithmetic(signal.direction, atr) : null;
  const volumeRatio = parseVolumeRatio(signal.indicators_json);

  return (
    <div className="rationale-panel">
      <div className="rationale-columns">
        <SignalReasoning
          signalId={signal.id}
          reasoning={signal.reasoning}
          synthesisSource={signal.synthesis_source}
        />

        <div className="rationale-votes">
          <h3>
            Votes
            {rows.length > 0 &&
              ` — ${tally.bull} bull / ${tally.bear} bear / ${tally.neutral} neutral`}
          </h3>
          <VoteTable rows={rows} />
          {rows.length > 0 && volumeRatio !== null && (
            <p className="rationale-volume-note">
              Confidence also factors in a volume modifier (volume ratio {formatRatio(volumeRatio)}
              ×) beyond these six directional votes.
            </p>
          )}
        </div>

        <div className="rationale-levels">
          {signal.direction !== "WAIT" &&
            signal.entry !== null &&
            signal.stop !== null &&
            signal.target !== null && (
              <LevelScale
                stop={signal.stop}
                entry={signal.entry}
                target={signal.target}
                direction={signal.direction}
              />
            )}
          {signal.direction !== "WAIT" && outcome === null && (
            <p className="rationale-wait-note">{describeMissingTrade(signal.skip_reason)}</p>
          )}
          {signal.direction === "WAIT" ? (
            <p className="rationale-wait-note">{waitReason(uncomputed, rows.length > 0)}</p>
          ) : (
            <dl className="rationale-level-grid">
              <div>
                <dt>Entry</dt>
                <dd>{formatPrice(signal.entry)}</dd>
              </div>
              <div>
                <dt>Stop</dt>
                <dd>{formatPrice(signal.stop)}</dd>
              </div>
              <div>
                <dt>Target</dt>
                <dd>{formatPrice(signal.target)}</dd>
              </div>
              <div>
                <dt>R:R</dt>
                <dd>{formatRatio(signal.rr)}</dd>
              </div>
            </dl>
          )}
          {arithmetic && signal.entry !== null && (
            <p className="rationale-atr-note">
              Stop = entry {arithmetic.stopOperator} (ATR ×{" "}
              {formatMultiplier(arithmetic.stopMultiplier)}) = {formatPrice(signal.entry)}{" "}
              {arithmetic.stopOperator} ({formatPrice(arithmetic.atr)} ×{" "}
              {formatMultiplier(arithmetic.stopMultiplier)})
              <br />
              Target = entry {arithmetic.targetOperator} (ATR ×{" "}
              {formatMultiplier(arithmetic.targetMultiplier)}) = {formatPrice(signal.entry)}{" "}
              {arithmetic.targetOperator} ({formatPrice(arithmetic.atr)} ×{" "}
              {formatMultiplier(arithmetic.targetMultiplier)})
            </p>
          )}
        </div>
      </div>
    </div>
  );
}

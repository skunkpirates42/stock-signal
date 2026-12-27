import { CONFIDENCE_THRESHOLD } from "@/lib/indicators";
import { formatPercent } from "@/lib/format";
import type { Direction } from "@/lib/types";

export interface ConfidenceMeterProps {
  confidence: number;
  direction: Direction;
}

export default function ConfidenceMeter({ confidence, direction }: ConfidenceMeterProps) {
  // The engine compares the votes with the threshold before volume adjusts the confidence, so
  // a LONG or SHORT has always cleared it, even when the adjusted value lies below.
  const clearedByVotes = direction !== "WAIT" && confidence < CONFIDENCE_THRESHOLD;
  const cleared = clearedByVotes || confidence >= CONFIDENCE_THRESHOLD;
  const threshold = `${formatPercent(CONFIDENCE_THRESHOLD)}${
    clearedByVotes ? ", cleared by the votes before the volume adjustment" : ""
  }`;

  return (
    <span className="meter" title={`Threshold ${threshold}`}>
      <span className="sr-only">Confidence</span>
      <span className="meter-track" aria-hidden="true">
        <span
          className={`meter-fill${cleared ? " meter-fill-cleared" : ""}`}
          style={{ width: `${Math.min(100, Math.max(0, confidence * 100))}%` }}
        />
        <span className="meter-threshold" style={{ left: `${CONFIDENCE_THRESHOLD * 100}%` }} />
      </span>
      <span className="meter-value num">{formatPercent(confidence)}</span>
      <span className="sr-only">, threshold {threshold}</span>
    </span>
  );
}

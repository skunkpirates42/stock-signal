export const PROVISIONAL_FLOOR = 50;

export function isProvisional(nClosed: number): boolean {
  return nClosed < PROVISIONAL_FLOOR;
}

// Legacy trades may have no recorded source, and the counts do not separate them from replay.
const NOT_LIVE = "backtest replay of a different period or trades of unknown source";

export function sampleWarning(
  source: "live" | "all",
  nClosed: number,
  nLiveClosed: number,
): string | null {
  const floor = `The project's evaluation floor is ${PROVISIONAL_FLOOR} closed trades`;
  if (source === "live") {
    if (nClosed === 0) return `No closed live trades in this view. ${floor}.`;
    if (!isProvisional(nClosed)) return null;
    const trades = nClosed === 1 ? "trade" : "trades";
    return `Provisional: only ${nClosed} closed ${trades}. ${floor} — no conclusion should be drawn from this sample yet.`;
  }
  if (nClosed === 0) return null;
  if (nLiveClosed === nClosed) return sampleWarning("live", nClosed, nLiveClosed);
  if (nLiveClosed === 0) {
    return `None of these ${nClosed} closed trades are live. They are ${NOT_LIVE}, not a live track record.`;
  }
  return (
    `Only ${nLiveClosed} of these ${nClosed} closed trades are live; the other ${nClosed - nLiveClosed} are ${NOT_LIVE}. ` +
    "These blended figures are not a live track record — switch to the live-only view above for the real sample."
  );
}

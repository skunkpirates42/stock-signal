export const PROVISIONAL_FLOOR = 50;

export function isProvisional(nClosed: number): boolean {
  return nClosed < PROVISIONAL_FLOOR;
}

// Legacy trades may have no recorded source, and the counts do not separate them from replay.
const SOURCE_WARNING =
  "The remaining records can include backtest replays or trades of unknown source. Missing source data can combine live trades and multiple replays.";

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
  const recorded = nLiveClosed === 0 ? "None" : String(nLiveClosed);
  return `${recorded} of these ${nClosed} closed trades are recorded as live. ${SOURCE_WARNING}`;
}

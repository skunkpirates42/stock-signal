import { observationFresh, type PositionState } from "./execution";

// Accounts stay in the journal after the owner moves to a new one, so prefer an account whose
// worker still beats. Heartbeats are compared with each other, not with the clock, so the
// choice holds when polls fail and while the beats of two running workers alternate.
function defaultAccount({ accounts, stale_seconds }: PositionState): string | undefined {
  const beats = accounts.map(({ heartbeat_at }) => Date.parse(heartbeat_at ?? ""));
  const newest = Math.max(...beats.filter(Number.isFinite));
  const recent = accounts.filter((_, index) => newest - beats[index] <= stale_seconds * 1000);
  const running = recent.find(({ worker_status }) => worker_status !== "stopped");
  const holding = accounts.find(({ journal_positions }) => Object.keys(journal_positions).length);
  return (running ?? recent[0] ?? holding ?? accounts[0])?.account;
}

export function deriveAccountPositionView({
  positionState,
  requestedAccount,
  pollFailed,
  now,
}: {
  positionState: PositionState;
  requestedAccount: string;
  pollFailed: boolean;
  now: Date;
}) {
  const selectedAccount = positionState.accounts.some(
    (observation) => observation.account === requestedAccount,
  )
    ? requestedAccount
    : defaultAccount(positionState);
  const accountObservation = positionState.accounts.find(
    (observation) => observation.account === selectedAccount,
  );
  const isPositionStateCurrent =
    !pollFailed && observationFresh(positionState.fetched_at, now, positionState.stale_seconds);
  const isBrokerObservationCurrent =
    isPositionStateCurrent &&
    !!accountObservation &&
    observationFresh(accountObservation.observed_at, now, positionState.stale_seconds);
  const positions = positionState.positions.filter(
    (position) => position.provenance !== "Alpaca paper" || position.account === selectedAccount,
  );

  return {
    selectedAccount,
    accountObservation,
    accounts: positionState.accounts,
    fetchedAt: positionState.fetched_at,
    isPositionStateCurrent,
    isBrokerObservationCurrent,
    isExecutionCurrent: isBrokerObservationCurrent && !accountObservation?.mismatch,
    statusNeedsAttention: !isPositionStateCurrent || !!accountObservation?.mismatch,
    statusLabel: pollFailed
      ? "Position service unavailable"
      : !isPositionStateCurrent
        ? "Position data is stale"
        : accountObservation
          ? isBrokerObservationCurrent
            ? accountObservation.status
            : "Broker observation stale / unavailable"
          : "No account observed",
    protectionWarning: pollFailed
      ? "Showing last-known data; current holdings and protection are unconfirmed."
      : !isPositionStateCurrent
        ? "Current protection is unconfirmed."
        : null,
    workerStatus:
      accountObservation &&
      observationFresh(accountObservation.heartbeat_at, now, positionState.stale_seconds)
        ? accountObservation.worker_status
        : "stale / unknown",
    positions,
    executionPositions: positions.filter((position) => position.execution),
    pendingEntries: positionState.pending_entries.filter(
      (entry) => entry.account === selectedAccount,
    ),
    exitFills: positionState.exit_fills.filter((fill) => fill.account === selectedAccount),
    closedTrades: positionState.closed_trades.filter(
      (trade) => trade.backend !== "alpaca" || trade.account === selectedAccount,
    ),
  };
}

export type AccountPositionView = ReturnType<typeof deriveAccountPositionView>;

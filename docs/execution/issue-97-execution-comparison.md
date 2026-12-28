# Paper exit timing on October 29, 2026

In one Alpaca paper diagnostic, a bracket stop filled **228.616 seconds before
the five-minute bar closed**. The previous rule needed the completed bar,
so it could decide at bar close at the earliest. The old worker did
not run alongside the bracket, so its actual response time remains unknown.

## Procedure

The [frozen plan](evidence/issue-97-execution-comparison-plan-2026-10-29.json)
specified one long SPY share, a target $0.05 above the starting ask and a stop
$0.30 below it. The levels were chosen for this diagnostic. No strategy signal
triggered the order. The plan limited exposure to three minutes and called for
observations roughly every two seconds through 40 seconds after bar close.

The diagnostic used the bracket implementation at `4a4c801`. To reconstruct
the previous rule at `32e30e6`, the comparison held the entry and exit levels
fixed and applied the stop-first rule to all five completed IEX minute bars.
The first fresh bid sampled at or after bar close served as a hypothetical
sale price. No second order was submitted.

## What happened

- The bracket stop filled $0.08 below its trigger. The paper trade lost $0.33
  on one share. The sibling target was canceled.
- The reconstructed bar reached the stop only. The bracket fill was $0.05
  above the later bid proxy. That difference cannot establish realized savings.
- The journal showed zero remaining shares. Both the cleanup check and the
  final account check found no open orders or positions.

## Limits

The REST samples can miss events between requests. IEX observations and the
paper execution feed can differ. The reconstructed bars cannot establish what
the previous worker would have received in real time or when it would have
submitted an exit. This single diagnostic cannot establish strategy profitability.

The raw quotes, trades, minute bars and broker observations remain private.
The plan documents the procedure. Readers would need the original observations
to independently recompute these results.

Related work includes [issue #97](https://github.com/skunkpirates42/stock-signal/issues/97)
and [PR #102](https://github.com/skunkpirates42/stock-signal/pull/102).

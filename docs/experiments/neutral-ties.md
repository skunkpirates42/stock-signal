# Exact ties in the six-vote baseline

Keep the current rule. In the two previously examined base-cost IEX windows,
neutral ties changed two votes and no decisions. This is a retrospective comparison
of saved indicator snapshots. It provides no estimate of execution or profit.

| 2026 window | Paired decisions | Exact ties | Direction changes | Confidence changes |
| --- | ---: | ---: | ---: | ---: |
| March–June | 52,416 | 1 | 0 | 0 |
| July–August | 26,832 | 1 | 0 | 0 |

Both observations were AAPL close equal to SMA20, on June 11 at 17:15 UTC and
July 9 at 17:00 UTC. Both stayed WAIT. No invalid decisions were excluded.
One SPY decision on April 16 at 18:40 UTC was archived as WAIT and scored SHORT
under both current arms. The current comparison treats differences within its
roundoff tolerance as equal when testing whether one price exceeds another.
The experiment changes only exact equality. It leaves near ties alone.

## Reproduce

Use closed baseline journals from the base-v2 comparison with default settings.
The script checks hashes before and after reading and emits settings, code identity,
journal hashes, counts and examples. The two windows were already examined.

```sh
root=research-output/alpaca-iex-2026-base-v2
.venv/bin/python -m scripts.compare_neutral_ties \
  "$root/development/baseline/run.db" "$root/holdout/baseline/run.db"
```

The development journal SHA-256 was `cbff4919473aee255f4b8b7677deed563ee7b7e8cd92e49023e2bb30c9c2a668`.
The later journal SHA-256 was `fafb71b92f2dfe45c933f8692a5a545174078eed1adf676c4e4fe80c848eb50d`.

For each recorded row the script recomputes the current baseline, then changes
exact close/SMA20, SMA20/SMA50, close/VWAP and zero MACD ties to neutral.
Both arms retain the six-vote denominator, volume modifier and risk rules.
A flat synthetic fixture changes SHORT to WAIT, so this sample cannot establish
equivalence in other periods. The candidate is available only in the offline script.

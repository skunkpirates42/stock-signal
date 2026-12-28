"""Fixed gate comparisons on predeclared chronological windows; no threshold search."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

import pandas as pd

import config
from analytics.metrics import CLOSED, compute_metrics
from analytics.research_review import review, session_coverage
from backtest import (
    check_replayable,
    export_result,
    manifest_for,
    normalize_bars,
    run_portfolio,
)
from data.sessions import calendar, session_bounds, utc
from db.logger import _connect
from signals.quality import POLICY, ResearchGate

# Preserve the historical module API while exposing the bounded shadow submodule.
__path__ = [str(Path(__file__).with_name("research"))]

QUALITY_VARIANTS = ("baseline", "strength", "rvol", "both")
REGIME_VARIANTS = ("baseline", "regime")
REGIME_REGISTRATION_VERSION = "t07_regime_v1"
OUTPUT_IN_USE = "Output directory must be empty; preserve prior experiment records"
# The frozen labels of docs/experiments/cost-evidence.md: spread, slippage per fill, fee per share.
COST_POLICIES = {"base-modeled-v1": (2, 1, 0), "adverse-modeled-v1": (5, 2, 0)}


def validate_regime_registration(registration, windows):
    """Validate the frozen T07 period before any regime result is produced."""
    if not isinstance(registration, dict) or registration.get("status") != "registered":
        raise ValueError("T07 regime experiment is blocked until a registered period is supplied")
    if (
        registration.get("experiment") != "regime"
        or registration.get("version") != REGIME_REGISTRATION_VERSION
    ):
        raise ValueError("T07 registration version or experiment does not match")
    if registration.get("variants") != list(REGIME_VARIANTS):
        raise ValueError("T07 registration must contain baseline and regime only")
    operator = registration.get("operator")
    if not isinstance(operator, str) or not operator.strip():
        raise ValueError("T07 registration requires an operator")
    symbols = registration.get("symbols")
    if (
        not isinstance(symbols, list)
        or not symbols
        or any(not isinstance(s, str) or not s.strip() for s in symbols)
    ):
        raise ValueError("T07 registration requires a non-empty symbol list")
    for key in ("feed", "calendar", "accounting_policy_version", "cost_policy_version"):
        if not isinstance(registration.get(key), str) or not registration[key].strip():
            raise ValueError(f"T07 registration requires {key}")
    risk_limits = registration.get("risk_limits")
    required_limits = (
        "max_marked_drawdown",
        "max_gross_exposure",
        "max_turnover",
        "max_adverse_loss",
        "max_stale_fraction",
    )
    if not isinstance(risk_limits, dict) or any(
        not isinstance(risk_limits.get(key), (int, float)) or risk_limits[key] < 0
        for key in required_limits
    ):
        raise ValueError("T07 registration requires non-negative numeric risk limits")
    period = registration.get("evaluation_period")
    if not isinstance(period, dict) or period.get("role") != "holdout":
        raise ValueError("T07 registration requires a holdout evaluation period")
    start, end = period.get("start"), period.get("end")
    if not start or not end or utc(start) >= utc(end):
        raise ValueError("T07 registration requires a bounded evaluation period")
    holdouts = [w for w in windows if w["role"] == "holdout"]
    if len(holdouts) != 1:
        raise ValueError("T07 registration requires exactly one holdout window")
    matching = [w for w in holdouts if utc(w["start"]) == utc(start) and utc(w["end"]) == utc(end)]
    if len(matching) != 1:
        raise ValueError("T07 registered period must exactly match the supplied holdout window")
    return registration


def validate_windows(windows):
    previous = None
    holdout_seen = False
    names = set()
    if not windows:
        raise ValueError("At least one development and one holdout window are required")
    for w in windows:
        start, end = utc(w["start"]), utc(w["end"])
        name = w["name"]
        if (
            not name
            or name in (".", "..")
            or "/" in name
            or "\\" in name
            or name in names
            or pd.isna(start)
            or pd.isna(end)
            or start >= end
            or (previous is not None and start < previous)
            or w["role"] not in ("development", "holdout")
            or (holdout_seen and w["role"] == "development")
        ):
            raise ValueError(
                "Windows need unique safe names, chronological nonoverlap, development before holdout"
            )
        names.add(name)
        holdout_seen |= w["role"] == "holdout"
        previous = end
    if {w["role"] for w in windows} != {"development", "holdout"}:
        raise ValueError("Both development and holdout windows are required")


def window_sessions(w):
    start, end = utc(w["start"]), utc(w["end"])
    days = set()
    for year in range(start.year, end.year + 1):
        for d in calendar(year).sessions:
            day = str(d.date())
            opening, closing = session_bounds(day + "T17:00Z")
            if opening < end and closing > start:
                days.add(day)
    return sorted(days)


def diagnostics(result, db, w):
    with _connect(db) as conn:
        signals = [
            dict(r)
            for r in conn.execute(
                "SELECT ticker,direction,skip_reason,gate_json FROM signals WHERE run_id=?",
                (result["run_id"],),
            )
        ]
    reasons, checks = Counter(), Counter()
    gate_candidates, gate_rejections = 0, Counter()
    for s in signals:
        reasons[s["skip_reason"] or "eligible"] += 1
        if s["gate_json"]:
            detail = json.loads(s["gate_json"])
            checks["accepted" if detail["accepted"] else "rejected"] += 1
            if detail.get("mode") != "baseline":
                gate_candidates += 1
                if not detail["accepted"]:
                    gate_rejections[detail.get("reason", "unknown_context")] += 1
            for name, check in detail["checks"].items():
                checks[name + ":" + check["reason"]] += 1
    closed = [t for t in result["trades"] if t["outcome"] in CLOSED]
    expected = window_sessions(w)
    daily = dict.fromkeys(expected, 0.0)
    for t in closed:
        day = str(utc(t["exit_at"]).tz_convert("America/New_York").date())
        daily[day] = daily.get(day, 0.0) + t["pnl"]
    total = sum(daily.values())
    tickers = result["metrics"]["by_ticker"]
    earliest_excluded_start = utc(w["start"]) - pd.Timedelta(minutes=5)
    end = utc(w["end"])
    observed_by_symbol = {
        symbol: {
            str(start.tz_convert("America/New_York").date())
            for r in rows
            if earliest_excluded_start < (start := utc(r["timestamp"])) < end
        }
        for symbol, rows in result["dataset"].items()
    }
    observed = sorted(set.intersection(*observed_by_symbol.values())) if observed_by_symbol else []
    incomplete = sorted(set(expected) - set(observed))
    eligible = sorted(set(expected) - set(incomplete))
    covered = set(expected).intersection(set().union(*observed_by_symbol.values()))
    return {
        "sessions": len(daily),
        "closed_net_pnl_by_exit_session": daily,
        "session_inventory": {
            "expected": expected,
            "observed": observed,
            "incomplete": incomplete,
            "eligible": eligible,
        },
        "session_coverage": session_coverage(expected, covered, eligible),
        "net_pnl_per_session_basis": "all_exchange_sessions",
        "net_pnl_per_session": total / len(daily) if daily else None,
        "net_pnl_without_best_session": total - max(daily.values(), default=0),
        "net_pnl_without_best_ticker": total - max((b["pnl"] for b in tickers.values()), default=0),
        "signal_execution_reasons": dict(reasons),
        "candidate_gate_checks": dict(checks),
        "opportunity_loss": {
            "definition": "directional candidates rejected by the gate of this variant",
            "directional_candidates": gate_candidates,
            "rejected_candidates": sum(gate_rejections.values()),
            "rejection_rate": (
                sum(gate_rejections.values()) / gate_candidates if gate_candidates else None
            ),
            "by_reason": dict(gate_rejections),
        },
        "by_side": {
            side: compute_metrics([t for t in closed if t["direction"] == side])
            for side in ("LONG", "SHORT")
        },
        "by_asset_group": {
            name: compute_metrics([t for t in closed if (t["ticker"] in ("SPY", "QQQ")) == etf])
            for name, etf in (("stocks", False), ("SPY_QQQ", True))
        },
        "pending_candidates": result["pending_candidates"],
        "adverse_cost_loss": None,
        "adverse_cost_loss_status": "not_supplied; run a separately registered adverse-cost artifact",
        "stale_data_fraction": (len(incomplete) / len(expected) if expected else None),
        "stale_data_status": "fraction of expected exchange sessions missing bars for at least one symbol",
        "limitations": [
            "P&L and drawdown are realized-only; open positions are censored, not marked to market.",
            "Window portfolios start flat; history before start only warms features.",
            "Gate counts include directional candidates blocked by portfolio/session state.",
            "No statistical significance or promotion decision is inferred from this report.",
        ],
    }


def run_comparison(
    dataset,
    windows_path,
    output,
    allow_synthetic=False,
    allow_zero_costs=False,
    experiment="quality",
    registration_path=None,
):
    if experiment not in ("quality", "regime"):
        raise ValueError("Unknown experiment")
    variants = QUALITY_VARIANTS if experiment == "quality" else REGIME_VARIANTS
    dataset, windows_path, output = Path(dataset), Path(windows_path), Path(output)
    windows = json.loads(windows_path.read_text())
    validate_windows(windows)
    registration = None
    if experiment == "regime":
        if registration_path is None:
            raise ValueError("T07 regime experiment requires --registration")
        registration_path = Path(registration_path)
        registration = validate_regime_registration(
            json.loads(registration_path.read_text()), windows
        )
    meta_path = dataset.with_suffix(".meta.json")
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    feed = meta.get("feed", "saved:unknown provenance")
    synthetic_feed = "synthetic" in feed.lower() or feed == "fixture"
    unproven_feed = synthetic_feed or "unknown" in feed.lower()
    if not allow_synthetic and unproven_feed:
        raise ValueError(
            "Market-data feed provenance required; --allow-synthetic is for correctness checks only"
        )
    if not allow_zero_costs and not any(
        (config.SPREAD_BPS, config.SLIPPAGE_BPS, config.FEE_PER_SHARE)
    ):
        raise ValueError(
            "Declare nonzero modeled costs, or explicitly use --allow-zero-costs for a frictionless check"
        )
    if output.exists() and any(output.iterdir()):
        raise ValueError(OUTPUT_IN_USE)
    # A comparison runs for a long time. Record the code and data it loaded, not the files that
    # an edit, a commit or a new download leaves on disk before the last replay.
    code = manifest_for({}, feed)
    code = {key: code[key] for key in ("revision", "source_sha256", "working_diff_sha256")}
    dataset_bytes = dataset.read_bytes()
    dataset_sha256 = hashlib.sha256(dataset_bytes).hexdigest()
    raw = {s: pd.DataFrame(rows) for s, rows in json.loads(dataset_bytes).items()}
    check_replayable(raw)
    bars = {s: normalize_bars(df) for s, df in raw.items()}
    if "SPY" not in bars or not any(s != "SPY" for s in bars):
        raise ValueError("Comparison requires SPY and at least one other symbol")
    if registration is not None:
        if {s.strip() for s in registration["symbols"]} != set(bars):
            raise ValueError("T07 registered symbols must exactly match the dataset symbols")
        # Synthetic checks reuse one registration; market data must keep its registered feed.
        if not unproven_feed and registration["feed"].strip() != feed:
            raise ValueError("T07 registered feed must match the dataset feed")
        costs = (config.SPREAD_BPS, config.SLIPPAGE_BPS, config.FEE_PER_SHARE)
        label = registration["cost_policy_version"].strip()
        # Other labels have no recorded values here, so only the frozen ones can be compared.
        if COST_POLICIES.get(label, costs) != costs:
            raise ValueError(
                f"T07 registered cost policy {label} means SPREAD_BPS, SLIPPAGE_BPS, "
                f"FEE_PER_SHARE = {COST_POLICIES[label]}, but this run uses {costs}"
            )
    coverage = {}
    for w in windows:
        start, end = utc(w["start"]), utc(w["end"])
        coverage[w["name"]] = {}
        expected_sessions = window_sessions(w)
        for s, df in bars.items():
            selected = df[(df.timestamp >= start) & (df.timestamp < end)]
            if selected.empty:
                raise ValueError(f"No evaluation bars for {s} in {w['name']}")
            if any(
                (t - session_bounds(t)[0]) % pd.Timedelta(minutes=5) != pd.Timedelta(0)
                for t in df.timestamp
            ):
                raise ValueError("Expected exchange-aligned five-minute bar start timestamps")
            observed_sessions = sorted(
                selected.timestamp.dt.tz_convert("America/New_York")
                .dt.strftime("%Y-%m-%d")
                .unique()
            )
            coverage[w["name"]][s] = {
                "bars": len(selected),
                "sessions": len(observed_sessions),
                "observed_sessions": observed_sessions,
                "expected_sessions": expected_sessions,
                "incomplete_sessions": sorted(set(expected_sessions) - set(observed_sessions)),
                "warmup_bars": int((df.timestamp < start).sum()),
            }
    output.mkdir(parents=True, exist_ok=True)
    population_fingerprint = hashlib.sha256(
        json.dumps(
            {
                "dataset_file_sha256": dataset_sha256,
                "windows": windows,
                "policy": POLICY,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    protocol = {
        "dataset_file_sha256": dataset_sha256,
        "dataset_metadata": meta,
        "windows": windows,
        "policy": POLICY,
        "population_fingerprint": population_fingerprint,
        "coverage": coverage,
        "costs": {
            "spread_bps": config.SPREAD_BPS,
            "slippage_bps_per_fill": config.SLIPPAGE_BPS,
            "fee_per_share_per_fill": config.FEE_PER_SHARE,
        },
        "experiment": experiment,
        "regime_registration": registration,
        "primary_comparison": "fully accounted marked net P&L per exchange session versus baseline",
        "uncertainty": {
            "method": "paired moving-block bootstrap",
            "block_sessions": 5,
            "draws": 2000,
            "seed": 20260918,
            "frozen": True,
        },
        "risk_limits": None,
        "registered_collection": False,
        "accounting_coverage": {
            "status": "unregistered",
            "reason": "registered journal coverage is required",
        },
        "registered_trials": [
            {"window": w["name"], "variant": mode} for w in windows for mode in variants
        ],
        "acceptance": {
            "minimum_sessions": 60,
            "keep": ["positive net expectancy", "paired interval lower bound above zero"],
            "reject": ["negative net expectancy", "paired interval upper bound below zero"],
            "risk_limits_required_for_promotion": True,
        },
        "all_trials_retained": True,
        "promotion": "inconclusive; inspect censoring, marked exposure, sample adequacy and cost sensitivity before promotion",
        # The saved-result import accepts and labels a synthetic bundle only by this record.
        "synthetic": synthetic_feed,
        "allow_synthetic": allow_synthetic,
        "allow_zero_costs": allow_zero_costs,
    }
    try:
        # Loading takes a while, so a second comparison can have found the directory empty too.
        with (output / "protocol.json").open("x") as file:
            file.write(json.dumps(protocol, indent=2) + "\n")
    except FileExistsError:
        raise ValueError(OUTPUT_IN_USE) from None
    summary = []
    indicator_cache = {}  # Reuse only within these fixed bars and unchanged settings.
    for w in windows:
        start, end = utc(w["start"]), utc(w["end"])
        subset = {s: df[df.timestamp < end] for s, df in bars.items()}
        for mode in variants:
            dest = output / w["name"] / mode
            dest.mkdir(parents=True)
            result = run_portfolio(
                subset,
                str(dest / "run.db"),
                feed=feed,
                gate=ResearchGate(subset, mode),
                gate_name=mode,
                evaluation_start=start,
                indicator_cache=indicator_cache,
                metadata={
                    **code,
                    "window": w,
                    "quality_policy": POLICY,
                    "dataset_metadata": meta,
                    "input_dataset_sha256": protocol["dataset_file_sha256"],
                    "population_fingerprint": population_fingerprint,
                },
            )
            export_result(result, dest)
            detail = diagnostics(result, str(dest / "run.db"), w)
            (dest / "diagnostics.json").write_text(
                json.dumps(detail, indent=2, allow_nan=False) + "\n"
            )
            summary.append(
                {
                    "window": w,
                    "variant": mode,
                    "metrics": result["metrics"],
                    "diagnostics": detail,
                    "censored_positions": result["censored_positions"],
                }
            )
            print(f"{w['name']}/{mode}: {result['metrics']['n_closed']} closed trades", flush=True)
    (output / "comparison.json").write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n")
    lines = [
        "# Gate comparison",
        "",
        "Status: exploratory; no candidate promoted.",
        "",
        f"Feed: {feed}. Costs: {protocol['costs']}.",
        "",
        "| Window | Variant | Closed | Realized net P&L | Realized net/exchange session | Observed/expected | Missing | Eligible | Opportunity loss | Δ/exchange session vs baseline | Realized drawdown | Open |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    baselines = {
        r["window"]["name"]: r["diagnostics"]["net_pnl_per_session"]
        for r in summary
        if r["variant"] == "baseline"
    }
    for r in summary:
        m, d = r["metrics"], r["diagnostics"]
        counts = d["session_coverage"]
        loss = d["opportunity_loss"]["rejected_candidates"]
        lines.append(
            f"| {r['window']['name']} | {r['variant']} | {m['n_closed']} | {m['total_pnl']:.2f} | "
            f"{d['net_pnl_per_session']:.2f} | {counts['observed']}/{counts['expected']} | "
            f"{counts['missing']} | {counts['eligible']} | {loss} | "
            f"{d['net_pnl_per_session'] - baselines[r['window']['name']]:.2f} | "
            f"{m['max_drawdown']:.2f} | {r['censored_positions']} |"
        )
    lines += [
        "",
        "Realized net per exchange session includes every session in the window, even days without bars.",
        "Observed sessions have bars for any symbol. Missing sessions have none. "
        "Eligible sessions have bars for every symbol. Partial days can count.",
        "Synthetic fixtures establish correctness only. Missing or rejected context is recorded in diagnostics.json.",
        "Realized results omit open-position value and risk. Inspect coverage, censoring and per-session/ticker/side breakdowns.",
        "Costs are declared scenarios, not measured spreads. Run adverse costs in a separate output directory.",
        "This report does not supply marked-to-market exposure, session-block uncertainty, or a promotion decision.",
    ]
    (output / "comparison.md").write_text("\n".join(lines) + "\n")
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dataset")
    p.add_argument("--windows", help="JSON list of {name,start,end,role:development|holdout}")
    p.add_argument("--output")
    p.add_argument(
        "--review", help="Review an existing comparison directory and write marked-review.json"
    )
    p.add_argument("--min-sessions", type=int, default=60)
    p.add_argument("--allow-synthetic", action="store_true")
    p.add_argument("--allow-zero-costs", action="store_true")
    p.add_argument(
        "--experiment",
        choices=("quality", "regime"),
        default="quality",
        help="Run the original independent quality gates or the T07 regime gate",
    )
    p.add_argument("--registration", help="Frozen T07 regime registration JSON")
    args = p.parse_args()
    if args.review:
        review(args.review, min_sessions=args.min_sessions)
    elif not (args.dataset and args.windows and args.output):
        p.error("--dataset, --windows and --output are required unless --review is used")
    else:
        run_comparison(
            args.dataset,
            args.windows,
            args.output,
            args.allow_synthetic,
            args.allow_zero_costs,
            experiment=args.experiment,
            registration_path=args.registration,
        )


if __name__ == "__main__":
    main()

"""Local web dashboard.

A lightweight Flask app that reads the existing papertrader.db and serves a single
auto-refreshing page: performance stat cards, a realized-equity curve, per-ticker
breakdown, open positions, and recent trades/signals. Reuses analytics.metrics so the
numbers match report.py exactly.

Run:  python3 run_dashboard.py   (then open http://127.0.0.1:8000)
"""

import functools
import logging
import os
import sqlite3
import threading
from collections import Counter
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import Flask, Response, abort, jsonify, render_template, request

import config
from alerts.feed import ACTIONABLE, build_alert_events
from analytics.metrics import (
    CLOSED,
    compute_metrics,
    equity_curve,
    load_closed_trades,
    load_portfolios,
)
from dashboard.position_state import position_state
from dashboard.prices import MarketStatus, PositionPrices
from dashboard.replay_runs import ReplayRuns
from dashboard.signal_search import SignalSearch, search_signals
from db.logger import _connect, init_db, load_open_positions, scope_sql, transaction
from db.paper_equity import paper_equity_summary
from demo.jobs import IdempotencyConflict, InvalidPageRequest, JobStore
from demo.read_service import (
    MAX_JSON_RESPONSE_BYTES,
    DemoContentTooLarge,
    DemoNotFound,
    DemoReadService,
)
from demo.replay_catalog import ReplayRequestRejected, replay_catalog
from signals.llm_synthesis import signal_from_row, synthesize
from trades.alpaca_broker import TERMINAL_ORDER_STATES

logger = logging.getLogger(__name__)

MAX_RUN_REQUEST_BYTES = 4096
ALERTS_PER_KIND = 80


def _market_day_start() -> str:
    midnight = datetime.now(ZoneInfo("America/New_York")).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return midnight.astimezone(timezone.utc).isoformat()


def create_app(
    db_path: str = None,
    *,
    demo_db_path: str = None,
    demo_owner_id: str = None,
    demo_job_db_path: str = None,
) -> Flask:
    app = Flask(__name__)
    app.config["DB_PATH"] = db_path or config.DB_PATH
    # These are server configuration, never request parameters.  The demo index is
    # deliberately separate from the operational journal and has no write endpoint.
    app.config["DEMO_DB_PATH"] = (
        demo_db_path
        or os.environ.get("DEMO_ARTIFACT_DB_PATH")
        or str(Path(app.config["DB_PATH"]).with_name("demo-artifacts.db"))
    )
    app.config["DEMO_OWNER_ID"] = demo_owner_id or os.environ.get("DEMO_OPERATOR_OWNER_ID", "local")
    app.config["DEMO_JOB_DB_PATH"] = (
        demo_job_db_path
        or os.environ.get("DEMO_JOB_DB_PATH")
        or str(Path(app.config["DB_PATH"]).with_name("demo-jobs.db"))
    )
    init_db(app.config["DB_PATH"])
    demo = DemoReadService(app.config["DEMO_DB_PATH"], owner_id=app.config["DEMO_OWNER_ID"])

    @functools.cache  # an error is not kept, so the next request tries again
    def jobs() -> JobStore:
        return JobStore(app.config["DEMO_JOB_DB_PATH"])

    try:
        jobs()
    except sqlite3.OperationalError as exc:
        # A full disk, for example. Only the replay pages need this store; the positions must stay
        # visible, and start-live.sh stops the engine when the dashboard does not start.
        logger.error("Job database unavailable, replay runs cannot be shown: %s", exc)

    prices = PositionPrices()
    market = MarketStatus()
    unsaved_explanations: dict[int, dict] = {}
    explaining: dict[int, threading.Lock] = {}
    failed_explanations: dict[int, dict] = {}

    @app.route("/api/market-status")
    def api_market_status():
        response = jsonify(market.get())
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/api/position-prices")
    def api_position_prices():
        positions = load_open_positions(app.config["DB_PATH"], source="live")
        result = jsonify(prices.get([p["ticker"] for p in positions]))
        result.headers["Cache-Control"] = "no-store"
        return result

    def _db():
        return app.config["DB_PATH"]

    def _replay_runs():
        with _connect(_db()) as conn:
            return ReplayRuns(conn)

    def _recent(
        table: str,
        limit: int = 50,
        source: str = None,
        *,
        only: str = None,
        newest: str = "id",
        per: str = None,
    ):
        """The newest rows, or with `per` the newest rows for each value of that column."""
        conn = sqlite3.connect(_db())
        conn.row_factory = sqlite3.Row
        sql = "SELECT * FROM %s" % table
        params = []
        clauses, params = scope_sql(source)
        if table in ("trades", "signals"):
            more, values = scope_sql(
                backend=request.args.get("backend"), account=request.args.get("account")
            )
            clauses += more
            params += values
        if only:
            clauses.append(only)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        if per:
            rank = f"ROW_NUMBER() OVER (PARTITION BY {per} ORDER BY {newest} DESC)"
            sql += (
                f" WHERE id IN (SELECT id FROM (SELECT id, {rank} AS rank FROM {table}{where})"
                f" WHERE rank <= ?) ORDER BY {newest} DESC"
            )
        else:
            sql += f"{where} ORDER BY {newest} DESC LIMIT ?"
        params.append(limit)
        try:
            rows = conn.execute(sql, params).fetchall()
        finally:
            conn.close()
        return [dict(r) for r in rows]

    def _query_params(default_limit: int):
        raw = request.args.get("limit")
        if raw is None:
            return default_limit, request.args.get("source")
        try:
            limit = int(raw)
            if limit < 1 or limit > 5000:
                abort(400, "limit must be between 1 and 5000")
            return limit, request.args.get("source")
        except ValueError:
            abort(400, "limit must be an integer")

    @app.route("/")
    def index():
        return render_template("index.html", port=config.DASHBOARD_PORT)

    def _date_param(name: str):
        raw = request.args.get(name)
        if not raw:
            return None
        try:
            if len(raw) != 10:
                raise ValueError
            return date.fromisoformat(raw).isoformat()
        except ValueError:
            abort(400, "%s must be a YYYY-MM-DD date" % name)

    def _describe_portfolios(portfolios, runs, trades, *, replays_only=False):
        closed = Counter(
            (t["source"], t["backend"], t["account"]) for t in trades if t["outcome"] in CLOSED
        )
        for portfolio in portfolios:
            source, backend, account = (
                portfolio["source"],
                portfolio["backend"],
                portfolio["account"],
            )
            if replays_only and source != "backtest":
                continue
            portfolio["n_closed"] = closed[source, backend, account]
            if source == "backtest":
                portfolio["replay"] = runs.describe(backend, account)
        return sorted(portfolios, key=lambda p: p["n_closed"] == 0)

    def _starting_capital(runs, scope, closed_from):
        if not closed_from:
            return config.STARTING_CAPITAL
        earlier = runs.only_shown(load_closed_trades(_db(), **scope))
        # A trade without a close time is in every window, so it is not earlier than one.
        realized = sum(
            t["pnl"]
            for t in earlier
            if t["outcome"] in CLOSED
            and (closed_at := t["exit_at"] or t["closed_at"])
            and closed_at[:10] < closed_from
        )
        return round(config.STARTING_CAPITAL + realized, 2)

    @app.route("/api/metrics")
    def api_metrics():
        scope = {
            name: request.args.get(name)
            for name in ("source", "backend", "account", "exact_account")
        }
        if scope["account"] is not None and scope["exact_account"] is not None:
            abort(400, "Use either account or exact_account")
        closed_from = _date_param("from")
        closed_to = _date_param("to")
        # A replay may finish while we read. Its identity and all figures need one snapshot.
        with transaction(_db()) as conn:
            conn.execute("BEGIN")
            runs = ReplayRuns(conn)
            trades = runs.only_shown(
                load_closed_trades(_db(), **scope, closed_from=closed_from, closed_to=closed_to)
            )
            start = _starting_capital(runs, scope, closed_from)
            portfolios = (
                load_portfolios(_db(), **scope)
                if request.args.get("include_portfolios") == "1"
                else None
            )
            account = scope["exact_account"]
            if account is None and scope["account"] not in ("all", "unknown"):
                account = scope["account"]
            observed = None
            if scope["source"] == "live" and scope["backend"] == "alpaca" and account:
                observed = paper_equity_summary(
                    _db(), account, closed_from=closed_from, closed_to=closed_to
                )
        metrics = compute_metrics(trades, start)
        if observed is not None:
            metrics["paper_equity"] = observed
        metrics["equity"] = equity_curve(trades, start)
        if portfolios is not None:
            metrics["portfolios"] = _describe_portfolios(portfolios, runs, trades)
        return jsonify(metrics)

    @app.route("/api/portfolios")
    def api_portfolios():
        source = request.args.get("source")
        with transaction(_db()) as conn:
            conn.execute("BEGIN")
            portfolios = load_portfolios(_db(), source)
            if not any(p["source"] == "backtest" for p in portfolios):
                return jsonify(portfolios)
            runs = ReplayRuns(conn)
            replays = runs.only_shown(load_closed_trades(_db(), source="backtest"))
        return jsonify(_describe_portfolios(portfolios, runs, replays, replays_only=True))

    @app.route("/api/trades")
    def api_trades():
        limit, source = _query_params(100)
        return jsonify(_recent("trades", limit, source))

    @app.route("/api/signals")
    def api_signals():
        limit, source = _query_params(100)
        return jsonify(_recent("signals", limit, source))

    @app.route("/api/signals/search")
    def api_signal_search():
        if any(len(request.args.getlist(name)) > 1 for name in request.args):
            return jsonify(error="Search parameters must not be repeated"), 400
        try:
            search = SignalSearch.from_params(request.args)
        except ValueError as error:
            return jsonify(error=str(error)), 400
        response = jsonify(search_signals(_db(), search))
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/api/open")
    def api_open():
        positions = load_open_positions(
            _db(),
            source=request.args.get("source", "live"),
            backend=request.args.get("backend"),
            account=request.args.get("account"),
        )
        return jsonify(_replay_runs().only_shown(positions))

    @app.route("/api/position-state")
    def api_position_state():
        try:
            response = jsonify(position_state(_db()))
        except (sqlite3.Error, ValueError, TypeError):
            response = jsonify(error="Position state unavailable")
            response.status_code = 503
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/api/signals/<int:signal_id>/explain", methods=["POST"])
    def api_explain(signal_id):
        # A second request, from another tab or a reopened row, waits for the answer of the first
        # and finds it saved. Otherwise both would pay. It also shares a failure: one provider
        # timeout after another would keep the server threads from every other page.
        lock = explaining.setdefault(signal_id, threading.Lock())
        waited = not lock.acquire(blocking=False)
        if waited:
            lock.acquire()
        try:
            if waited and signal_id in failed_explanations:
                return jsonify(failed_explanations[signal_id])
            failed_explanations.pop(signal_id, None)
            return _explain(signal_id)
        finally:
            lock.release()

    def _explain(signal_id):
        # The live loop stores free template text for every signal; a real LLM call happens
        # only here, when someone actually asks to read one. Already-synthesized rows are
        # returned as-is so a second request costs nothing.
        conn = sqlite3.connect(_db())
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute("SELECT * FROM signals WHERE id = ?", (signal_id,)).fetchone()
        except sqlite3.OperationalError:
            row = None
        finally:
            conn.close()
        if row is None:
            abort(404, "no signal %d" % signal_id)

        existing = row["synthesis_source"] or ""
        if existing and not existing.startswith("template"):
            return jsonify(
                {
                    "id": signal_id,
                    "reasoning": row["reasoning"],
                    "synthesis_source": existing,
                    "cached": True,
                }
            )

        result = unsaved_explanations.get(signal_id) or synthesize(signal_from_row(row))
        source = result["synthesis_source"]
        # A fallback means the provider failed and the text is just the template the row
        # already has. Don't persist that — leave the row retryable on the next request.
        if not source.startswith("template"):
            try:
                with closing(sqlite3.connect(_db())) as conn, conn:
                    conn.execute(
                        "UPDATE signals SET reasoning = ?, synthesis_source = ? WHERE id = ?",
                        (result["reasoning"], source, signal_id),
                    )
                unsaved_explanations.pop(signal_id, None)
            except sqlite3.OperationalError:
                # Another process is writing. The call is already paid: show its text, and keep
                # it so that the next request can save it without paying again.
                unsaved_explanations[signal_id] = result

        answer = {
            "id": signal_id,
            "reasoning": result["reasoning"],
            "synthesis_source": source,
            "cached": False,
        }
        if source.startswith("template"):
            failed_explanations[signal_id] = answer
        return jsonify(answer)

    @app.route("/api/alerts")
    def api_alerts():
        # Unified, newest-first stream of alert-worthy events (actionable signals + trade
        # opens/closes). The page filters by kind and by confidence, so every kind has a limit of
        # its own, signals have one for each of the few confidence values that the votes can give,
        # and rows that raise no alert are left out before the limit.
        source = request.args.get("source", "live")
        actionable = "direction IN ({})".format(",".join(f"'{d}'" for d in ACTIONABLE))
        signals = _recent("signals", ALERTS_PER_KIND, source, only=actionable, per="confidence")
        trades = _recent("trades", ALERTS_PER_KIND, source)
        trades += _recent("trades", ALERTS_PER_KIND, source, newest="closed_at")
        trades = {t["id"]: t for t in trades}.values()
        events = build_alert_events(signals, trades, limit=len(signals) + 2 * len(trades))
        kept = [e for e in events if e["kind"] == "signal"]
        for kind in ("open", "close"):
            kept += [e for e in events if e["kind"] == kind][:ALERTS_PER_KIND]
        return jsonify(sorted(kept, key=lambda e: e["order_ts"], reverse=True))

    @app.route("/api/status")
    def api_status():
        with _connect(_db()) as conn:
            conn.execute("BEGIN")
            open_local_accounts = [
                row[0]
                for row in conn.execute(
                    """SELECT DISTINCT account FROM trades
                       WHERE outcome='OPEN' AND source='live' AND backend='local'
                         AND account IS NOT NULL AND account!='' ORDER BY account"""
                )
            ]
            runtime = [
                dict(r)
                for r in conn.execute("SELECT * FROM runtime_status WHERE scope LIKE 'live:%'")
            ]
            terminal = sorted(TERMINAL_ORDER_STATES)
            orders = [
                dict(r)
                for r in conn.execute(
                    "SELECT id,ticker,purpose,state,requested_qty,filled_qty,last_error,account "
                    f"FROM orders WHERE state NOT IN ({','.join('?' for _ in terminal)})",
                    terminal,
                )
            ]
            # A refused order is finished, so it is not unresolved, but without it an account
            # that refuses every entry looks healthy. MAX() picks the row SQLite returns.
            refused = [
                dict(r)
                for r in conn.execute(
                    "SELECT id,ticker,purpose,state,requested_qty,filled_qty,last_error,account,"
                    "json_extract(payload_json,'$.exit_reason') AS exit_reason,"
                    "MAX(updated_at) AS updated_at,COUNT(*) AS times "
                    "FROM orders WHERE state='rejected' AND updated_at>=? "
                    "GROUP BY account,ticker,purpose,json_extract(payload_json,'$.exit_reason') "
                    "ORDER BY updated_at DESC",
                    (_market_day_start(),),
                )
            ]
            latest = conn.execute(
                "SELECT MAX(bar_timestamp) FROM signals WHERE source='live'"
            ).fetchone()[0]
        return jsonify(
            runtime=runtime,
            open_local_accounts=open_local_accounts,
            unresolved_orders=orders,
            refused_orders=refused,
            latest_bar=latest,
        )

    def _demo_json(operation):
        try:
            payload = operation()
            # Flask owns JSON configuration (including Unicode escaping), so cap the
            # actual serialized response rather than an approximation of it.
            response = jsonify(payload)
            if len(response.get_data()) > MAX_JSON_RESPONSE_BYTES:
                raise DemoContentTooLarge(
                    "Demo JSON response exceeds the configured response limit"
                )
            return response
        except DemoNotFound:
            # Keep absent, wrong-owner, malformed IDs, and unavailable/tampered indexed
            # sources indistinguishable to the caller.
            abort(404)
        except DemoContentTooLarge:
            abort(413, "demo content exceeds the configured response limit")
        except ValueError as exc:
            abort(400, str(exc))

    @app.route("/api/demo/v1/strategies")
    def api_demo_strategies():
        return _demo_json(demo.strategy_catalog)

    @app.route("/api/demo/v1/datasets")
    def api_demo_datasets():
        return _demo_json(lambda: demo.dataset_catalog(limit=request.args.get("limit")))

    @app.route("/api/demo/v1/cost-profiles")
    def api_demo_cost_profiles():
        return _demo_json(lambda: demo.cost_profile_catalog(limit=request.args.get("limit")))

    @app.route("/api/demo/v1/research")
    def api_demo_research():
        return _demo_json(
            lambda: demo.list_research(
                limit=request.args.get("limit"), cursor=request.args.get("cursor")
            )
        )

    @app.route("/api/demo/v1/results/<result_id>")
    def api_demo_result(result_id):
        return _demo_json(lambda: demo.result_detail(result_id))

    @app.route("/api/demo/v1/results/<result_id>/artifacts/<artifact_id>")
    def api_demo_artifact(result_id, artifact_id):
        try:
            artifact = demo.artifact_content(result_id, artifact_id)
        except DemoNotFound:
            abort(404)
        except DemoContentTooLarge:
            abort(413, "demo content exceeds the configured response limit")
        response = Response(artifact.content, mimetype=artifact.mime_type)
        response.headers["Content-Length"] = str(artifact.byte_size)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    def _demo_error(status: int, code: str, message: str) -> Response:
        response = jsonify({"error": {"code": code, "message": message}})
        response.status_code = status
        return response

    def _is_lock_timeout(exc: sqlite3.OperationalError) -> bool:
        # Python 3.9 has no sqlite_errorcode; SQLITE_BUSY/LOCKED are only visible in the message.
        message = str(exc)
        return "locked" in message or "busy" in message

    def _demo_run_json(operation):
        try:
            return jsonify(operation())
        except DemoNotFound:
            return _demo_error(404, "not_found", "No run with this ID in this scope.")
        except InvalidPageRequest as exc:
            return _demo_error(400, "invalid_request", str(exc))
        except sqlite3.OperationalError as exc:
            if not _is_lock_timeout(exc):
                raise
            return _demo_error(503, "job_store_busy", "The job store is busy; try again.")

    @app.route("/api/demo/v1/replay-catalog")
    def api_demo_replay_catalog():
        return jsonify({"schema_version": 1, "data": replay_catalog(), "warnings": []})

    @app.route("/api/demo/v1/runs", methods=["POST"])
    def api_demo_submit_run():
        # Requiring a JSON body makes a cross-site form post fail CORS preflight.
        if not request.is_json:
            return _demo_error(
                415, "unsupported_media_type", "Run requests must be application/json."
            )
        if request.content_length is None:
            return _demo_error(
                411, "length_required", "Run requests must declare a Content-Length."
            )
        if request.content_length > MAX_RUN_REQUEST_BYTES:
            return _demo_error(413, "request_too_large", "Run requests must be at most 4 KB.")
        body = request.get_json(silent=True)
        if body is None:
            return _demo_error(400, "invalid_request", "Run request body is not valid JSON.")
        try:
            job_id, _ = jobs().submit(app.config["DEMO_OWNER_ID"], body)
        except ReplayRequestRejected as exc:
            return _demo_error(400, exc.code, str(exc))
        except IdempotencyConflict as exc:
            return _demo_error(409, "idempotency_conflict", str(exc))
        except sqlite3.OperationalError as exc:
            if not _is_lock_timeout(exc):
                raise
            return _demo_error(503, "job_store_busy", "The job store is busy; try again.")
        response = _demo_run_json(lambda: jobs().job_detail(app.config["DEMO_OWNER_ID"], job_id))
        if response.status_code == 200:
            response.status_code = 202
            response.headers["Location"] = "/api/demo/v1/runs/" + job_id
        return response

    @app.route("/api/demo/v1/runs")
    def api_demo_runs():
        return _demo_run_json(
            lambda: jobs().list_jobs(
                app.config["DEMO_OWNER_ID"],
                limit=request.args.get("limit"),
                cursor=request.args.get("cursor"),
            )
        )

    @app.route("/api/demo/v1/runs/<run_id>")
    def api_demo_run(run_id):
        return _demo_run_json(lambda: jobs().job_detail(app.config["DEMO_OWNER_ID"], run_id))

    @app.route("/api/demo/v1/runs/<run_id>/artifacts/<artifact_id>")
    def api_demo_run_artifact(run_id, artifact_id):
        try:
            artifact = jobs().artifact_content(app.config["DEMO_OWNER_ID"], run_id, artifact_id)
        except DemoNotFound:
            return _demo_error(404, "not_found", "No artifact with this ID for this run.")
        except DemoContentTooLarge:
            return _demo_error(
                413, "content_too_large", "The artifact exceeds the demo content limit."
            )
        except sqlite3.OperationalError as exc:
            if not _is_lock_timeout(exc):
                raise
            return _demo_error(503, "job_store_busy", "The job store is busy; try again.")
        response = Response(artifact.content, mimetype=artifact.mime_type)
        response.headers["Content-Length"] = str(artifact.byte_size)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/api/demo/v1/runs/<run_id>/cancel", methods=["POST"])
    def api_demo_cancel_run(run_id):
        if not request.is_json:
            return _demo_error(
                415, "unsupported_media_type", "Cancel requests must be application/json."
            )
        return _demo_run_json(lambda: jobs().request_cancel(app.config["DEMO_OWNER_ID"], run_id))

    return app


if __name__ == "__main__":
    from run_dashboard import main

    main()

"""The engine dies between two journal commits; the next start must pick up the rest."""

from contextlib import contextmanager

import trades.alpaca_broker as module
from db.logger import _connect
from tests.test_alpaca_brackets import BracketClient
from tests.test_alpaca_broker import LONG
from trades.alpaca_broker import AlpacaBroker


class Killed(BaseException):
    """Not an Exception: a dead process handles nothing."""


def die_after(monkeypatch, connections):
    """Let this many journal connections commit, then die."""
    left = connections

    @contextmanager
    def connect(path):
        nonlocal left
        with _connect(path) as conn:
            yield conn
        left -= 1
        if left == 0:
            raise Killed

    monkeypatch.setattr(module, "_connect", connect)


def test_entry_fill_survives_a_kill_after_any_commit(tmp_path, monkeypatch):
    kills = 0
    while True:
        c = BracketClient()
        c.next_state = "accepted"
        path = str(tmp_path / f"{kills}.db")
        b = AlpacaBroker(client=c, db_path=path)
        b.open_position(LONG, 0)
        entry = c.submitted[0]
        c.fill(entry, 100, 100)
        try:
            with monkeypatch.context() as dying:
                die_after(dying, kills + 1)
                b.reconcile()
        except Killed:
            kills += 1
        else:
            break  # the whole reconciliation fits: every commit was tried

        restarted = AlpacaBroker(client=c, db_path=path)
        assert restarted.reconcile(), f"commit {kills}: {restarted.blocked}"
        c.fill(entry + "-limit", 100, 104)
        c.orders[entry + "-stop"].status = "canceled"
        assert restarted.reconcile(), f"commit {kills}: {restarted.blocked}"
        with _connect(path) as conn:
            trades = conn.execute("SELECT outcome, remaining_shares, pnl FROM trades").fetchall()
        assert [tuple(t) for t in trades] == [("WIN", 0, 400)], f"commit {kills}"
        assert c.submitted == [entry]
    assert kills > 5

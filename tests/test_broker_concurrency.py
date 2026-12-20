"""The long-lived API server shares ONE broker across request threads. The
dashboard fires /api/account and /api/positions in parallel, so first use
races login()/connect(): two threads both see _connected=False, both open an
MCP session, the second overwrites the first's bridge/session mid-flight and
one request dies (seen on the mini 2026-09-06 as 502 "CancelledError").
These tests pin the invariants: one connect per broker no matter how many
threads log in at once, one broker per process, and a transport death that
another thread already repaired is not repaired twice. Network-free.
"""
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from src.config import Secrets
from src.execution.robinhood import RobinhoodBroker


class SlowFakeConn:
    """Stands in for McpConnection: connect() is slow enough that unlocked
    callers overlap; call() answers get_accounts and anything else."""
    def __init__(self):
        self.connects = 0
        self.closes = 0
        self._lock = threading.Lock()

    def connect(self):
        with self._lock:
            self.connects += 1
        time.sleep(0.05)

    def close(self):
        with self._lock:
            self.closes += 1

    def call(self, name, args=None):
        if name == "get_accounts":
            return {"data": {"accounts": [{"account_number": "ACCT1", "agentic_allowed": True}]},
                    "guide": ""}
        return {"data": {}, "guide": ""}


def _broker():
    b = RobinhoodBroker(Secrets("", "", "", ""), dry_run=True)
    b.conn = SlowFakeConn()
    return b


def test_concurrent_login_connects_once():
    b = _broker()
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda _: b.login(), range(8)))
    assert b.conn.connects == 1
    assert b.account_number == "ACCT1"


def test_reconnect_skipped_when_another_thread_already_repaired():
    b = _broker()
    b.login()
    gen = b._connection_generation()
    # Thread A repairs (close + login). Thread B, holding the OLD generation,
    # must not tear the fresh connection down again.
    b._reconnect(gen)
    assert b.conn.closes == 1
    assert b.conn.connects == 2
    b._reconnect(gen)
    assert b.conn.closes == 1
    assert b.conn.connects == 2


def test_get_broker_builds_one_instance_under_concurrency(monkeypatch):
    from src.api import deps

    built = []

    class CountingBroker:
        def __init__(self, *a, **k):
            time.sleep(0.02)
            built.append(self)

    monkeypatch.setattr(deps, "_broker", None)
    monkeypatch.setattr(deps, "RobinhoodBroker", CountingBroker)
    monkeypatch.setattr(deps, "get_config", lambda: type("C", (), {
        "secrets": None, "dry_run": True, "execution": {}})())
    with ThreadPoolExecutor(8) as ex:
        got = list(ex.map(lambda _: deps.get_broker(), range(8)))
    assert len(built) == 1
    assert all(g is built[0] for g in got)

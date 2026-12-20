"""Lazily-constructed singletons shared across requests.

The broker is built lazily and logs in on first use, so endpoints that only need
local data (prices, reference, runs, scores, config) work even when Robinhood
auth is unavailable (e.g. a headless box with no cached token). Only live reads
and order writes touch the broker.
"""
from __future__ import annotations

import logging
import os
import threading
from pathlib import Path

from src.config import Config, load_config
from src.execution.robinhood import RobinhoodBroker
from src.storage.db import Store

log = logging.getLogger("agent.api.deps")

_config: Config | None = None
_store: Store | None = None
_broker: RobinhoodBroker | None = None
_broker_lock = threading.Lock()


def get_config() -> Config:
    global _config
    if _config is None:
        _config = load_config()
    return _config


def reload_config() -> Config:
    """Re-read config.yaml (after the config endpoint persists a change)."""
    global _config
    _config = load_config()
    return _config


def get_store() -> Store:
    """The audit DB. `AGENT_DB_PATH` (absolute, or relative to the repo root)
    overrides `storage.db_path` so the laptop can serve the UI from a pulled
    copy of the mini's database without editing config.yaml."""
    global _store
    if _store is None:
        cfg = get_config()
        override = os.environ.get("AGENT_DB_PATH")
        _store = Store(cfg.path(override or cfg.storage.get("db_path", "data/agent.sqlite")))
    return _store


def effective_dry_run(cfg: Config | None = None, store: Store | None = None) -> bool:
    """The mode the AUDIT DATA is in — not always this box's mode.

    Every mode-filtered read (account curve, positions, spend/trades today)
    matches rows on `dry_run`. With `AGENT_DB_PATH` pointing at a pulled copy of
    the mini's LIVE database, the laptop's `config.dry_run` (True) matches
    nothing in it and the whole Account view renders empty. So when the DB is an
    override copy, take the mode from the data: the newest run's. `AGENT_DRY_RUN`
    forces the answer either way. Read-only — this never changes what is traded.
    """
    env = os.environ.get("AGENT_DRY_RUN")
    if env is not None and env.strip():
        return env.strip().lower() not in ("0", "false", "no", "off")
    cfg = cfg or get_config()
    if os.environ.get("AGENT_DB_PATH"):
        try:
            with (store or get_store())._conn() as c:
                row = c.execute("SELECT dry_run FROM runs ORDER BY id DESC LIMIT 1").fetchone()
            if row is not None and row[0] is not None:
                return bool(row[0])
        except Exception:
            log.exception("effective_dry_run: falling back to config.dry_run")
    return bool(cfg.dry_run)


def get_broker() -> RobinhoodBroker:
    # Request threads race the first call (the dashboard fetches account and
    # positions in parallel); without the lock each builds its own broker.
    global _broker
    if _broker is None:
        with _broker_lock:
            if _broker is None:
                cfg = get_config()
                _broker = RobinhoodBroker(cfg.secrets, dry_run=cfg.dry_run,
                                          order_cfg=cfg.execution)
    return _broker


def reference_db_path() -> Path:
    cfg = get_config()
    return cfg.path(cfg.dataset.get("reference_db_path", "data/reference.sqlite"))

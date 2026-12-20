"""Read + persist the tunables (weights/thresholds/risk limits).

Only scoring/strategy/risk are writable. dry_run and execution are deliberately
NOT editable here — dry-run stays an env/file decision (safety), never a UI toggle.
"""
from __future__ import annotations

import yaml
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..deps import get_config, reload_config

router = APIRouter(prefix="/api", tags=["config"])

WRITABLE = ("scoring", "strategy", "risk")


@router.get("/config")
def read_config() -> dict:
    cfg = get_config()
    return {"dry_run": cfg.dry_run, "scoring": cfg.scoring,
            "strategy": cfg.strategy, "risk": cfg.risk}


class ConfigUpdate(BaseModel):
    scoring: dict | None = None
    strategy: dict | None = None
    risk: dict | None = None


@router.put("/config")
def update_config(req: ConfigUpdate) -> dict:
    cfg = get_config()
    path = cfg.root / "config.yaml"
    try:
        with open(path) as f:
            raw = yaml.safe_load(f) or {}
    except Exception as e:
        raise HTTPException(500, f"could not read config.yaml: {e}")

    updates = req.model_dump(exclude_none=True)
    for section in WRITABLE:
        if section in updates and isinstance(updates[section], dict):
            raw.setdefault(section, {})
            for k, v in updates[section].items():
                if isinstance(v, dict):
                    raw[section].setdefault(k, {})
                    raw[section][k].update(v)
                else:
                    raw[section][k] = v
    with open(path, "w") as f:
        yaml.safe_dump(raw, f, sort_keys=False)
    new = reload_config()
    return {"dry_run": new.dry_run, "scoring": new.scoring,
            "strategy": new.strategy, "risk": new.risk}

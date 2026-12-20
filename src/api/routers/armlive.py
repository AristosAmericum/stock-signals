"""ARM-LIVE: the operator's pause switch for real orders.

Only meaningful when the process is live (DRY_RUN=false). A live process boots
ARMED (see state.py); posting armed=false pauses it and the pause persists
across restarts. In dry-run, arming is a no-op — the broker stubs every write
regardless — the endpoint reports armed=false so the UI shows live actions as
unavailable, and nothing is written (a dry-run session must not leave an
"off" behind for a later live boot).
"""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from ..deps import get_config
from ..state import STATE

router = APIRouter(prefix="/api", tags=["armlive"])


def _status() -> dict:
    dry = get_config().dry_run
    return {"dry_run": dry, "armed": (STATE.armed and not dry),
            "can_arm": not dry}


@router.get("/arm-live")
def get_arm() -> dict:
    return _status()


class ArmRequest(BaseModel):
    armed: bool


@router.post("/arm-live")
def set_arm(req: ArmRequest) -> dict:
    if not get_config().dry_run:
        STATE.set_armed(req.armed)
    return _status()

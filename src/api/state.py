"""Server session state.

Holds the ARM-LIVE flag — a second gate on top of the broker's dry_run.

ARM-LIVE persists. Policy (user decision 2026-09-06): the arm gate is NOT the
safety model — the account balance, config risk caps and the KILL file are. So
a live process (DRY_RUN=false) boots ARMED, and an operator's pause is written
to ARM_LIVE_FILE (default ~/.config/stockmarket/arm_live, "on"/"off") and
honored on the next boot.
"""
from __future__ import annotations

import os
from pathlib import Path

DEFAULT_ARM_FILE = "~/.config/stockmarket/arm_live"


def arm_file() -> Path:
    return Path(os.path.expanduser(os.environ.get("ARM_LIVE_FILE", DEFAULT_ARM_FILE)))


class AppState:
    def __init__(self) -> None:
        # ARM-LIVE: operator-controlled pause on top of dry_run. Missing file
        # means armed; only an explicit "off" pauses. In dry-run the flag is
        # reported false and never written (see routers/armlive.py).
        self.armed: bool = self._load_armed()

    @staticmethod
    def _load_armed() -> bool:
        try:
            return arm_file().read_text().strip().lower() != "off"
        except FileNotFoundError:
            return True

    def set_armed(self, value: bool) -> None:
        self.armed = bool(value)
        p = arm_file()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("on\n" if self.armed else "off\n")


STATE = AppState()

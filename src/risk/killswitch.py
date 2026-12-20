"""Emergency stop. If the kill file exists, no trading happens at all."""
from __future__ import annotations

from pathlib import Path


def kill_active(kill_file: str | Path) -> bool:
    return Path(kill_file).exists()

"""Configurable shell alias for the data-inspection CLI.

The canonical invocation `python -m src.inspect` is a mouthful, so this module
renders (and optionally installs) a short shell alias. The alias NAME comes from
`config.yaml` under `inspect.alias` (default `chk`), so editing the config and
re-running rebinds it — no code change. Install is IDEMPOTENT: appending the same
alias line twice is a no-op, so it's safe to re-run after a config change without
piling up duplicate lines (a stale binding lingers until removed by hand, which is
the trade-off for keeping this append-only and dependency-free).

The alias points at the `scripts/chk` wrapper (absolute path), NOT at
`python -m src.inspect`: the wrapper cd's into the repo and uses its venv, so the
alias works from ANY directory with no venv activated — which a bare module call
would not.
"""
from __future__ import annotations

import os
from pathlib import Path

from src.config import load_config

DEFAULT_ALIAS = "chk"
# The wrapper handles cwd + venv, so the alias is usable from anywhere.
CANONICAL_CMD = str(Path(__file__).resolve().parents[2] / "scripts" / "chk")


def alias_name(cfg=None) -> str:
    """The configured alias name from `inspect.alias`.

    `cfg` is an optional src.config.Config; if None we try load_config(). Falls
    back to DEFAULT_ALIAS on any error or missing/blank key, so a broken config
    never blocks rendering the alias.
    """
    try:
        if cfg is None:
            cfg = load_config()
        section = cfg.inspect or {}
        name = section.get("alias")
        if name:
            return str(name)
    except Exception:
        pass
    return DEFAULT_ALIAS


def alias_line(name: str | None = None) -> str:
    """The shell line, e.g. ``alias chk='/abs/path/to/scripts/chk'``.

    Uses alias_name() when `name` is None.
    """
    if name is None:
        name = alias_name()
    return f"alias {name}='{CANONICAL_CMD}'"


def detect_rc(shell: str | None = None) -> Path:
    """The shell rc file to install into.

    Derived from `shell` (defaults to $SHELL): a path containing 'zsh' -> ~/.zshrc,
    'bash' -> ~/.bashrc, else ~/.profile.
    """
    if shell is None:
        shell = os.environ.get("SHELL", "")
    home = Path.home()
    if "zsh" in shell:
        return home / ".zshrc"
    if "bash" in shell:
        return home / ".bashrc"
    return home / ".profile"


def install(name: str | None = None, rc_path=None) -> tuple[Path, bool]:
    """Append the alias line to the shell rc file, creating it if needed.

    Targets detect_rc() when `rc_path` is None. Idempotent: if an identical line
    is already present, do nothing. Returns (rc_path, added) where `added` is
    False when the line was already present.
    """
    rc = Path(rc_path) if rc_path is not None else detect_rc()
    line = alias_line(name)

    if rc.exists():
        existing = rc.read_text()
        # Match on whole lines so a substring elsewhere can't fool us.
        if line in existing.splitlines():
            return rc, False
        prefix = "" if existing.endswith("\n") or existing == "" else "\n"
    else:
        rc.parent.mkdir(parents=True, exist_ok=True)
        existing = ""
        prefix = ""

    with rc.open("a") as f:
        f.write(f"{prefix}{line}\n")
    return rc, True

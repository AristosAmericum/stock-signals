"""Configuration loading: secrets from .env, tunables from config.yaml.

The DRY_RUN env var, if set non-empty, overrides config.yaml's dry_run. The
safe default is True — real trades happen only when dry_run is explicitly false.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]


@dataclass
class Secrets:
    quiver_token: str
    rh_username: str
    rh_password: str
    rh_totp_secret: str
    # External signal sources (Congress.gov + CourtListener). Optional: a missing
    # key just gates the corresponding signal (logged loud), never crashes a run.
    # Defaulted so positional Secrets("", "", "", "") in tests keeps working.
    congress_gov_key: str = ""
    courtlistener_token: str = ""

    @classmethod
    def from_env(cls) -> "Secrets":
        load_dotenv(ROOT / ".env")
        return cls(
            quiver_token=os.environ.get("QUIVER_TOKEN", ""),
            rh_username=os.environ.get("RH_USERNAME", ""),
            rh_password=os.environ.get("RH_PASSWORD", ""),
            rh_totp_secret=os.environ.get("RH_TOTP_SECRET", ""),
            congress_gov_key=os.environ.get("CONGRESS_GOV_API_KEY", ""),
            courtlistener_token=os.environ.get("COURTLISTENER_TOKEN", ""),
        )

    def require(self, *names: str) -> None:
        """Raise if any named secret is empty. Names match dataclass fields."""
        missing = [n for n in names if not getattr(self, n)]
        if missing:
            raise RuntimeError(
                f"Missing required secrets in .env: {missing}. "
                f"Copy .env.example to .env and fill them in."
            )


@dataclass
class Config:
    raw: dict
    secrets: Secrets
    root: Path = ROOT

    @property
    def dry_run(self) -> bool:
        env = os.environ.get("DRY_RUN")
        if env is not None and env.strip() != "":
            return env.strip().lower() not in ("0", "false", "no", "off")
        return bool(self.raw.get("dry_run", True))

    def section(self, name: str) -> dict:
        return self.raw.get(name, {}) or {}

    @property
    def data(self) -> dict:
        return self.section("data")

    @property
    def scoring(self) -> dict:
        return self.section("scoring")

    @property
    def strategy(self) -> dict:
        return self.section("strategy")

    @property
    def risk(self) -> dict:
        return self.section("risk")

    @property
    def execution(self) -> dict:
        return self.section("execution")

    @property
    def storage(self) -> dict:
        return self.section("storage")

    @property
    def dataset(self) -> dict:
        return self.section("dataset")

    @property
    def external(self) -> dict:
        return self.section("external")

    @property
    def logging_cfg(self) -> dict:
        return self.section("logging")

    @property
    def inspect(self) -> dict:
        return self.section("inspect")

    def path(self, p: str | Path) -> Path:
        """Resolve a config path relative to the repo root unless absolute."""
        pp = Path(p)
        return pp if pp.is_absolute() else self.root / pp


def load_config(path: str | Path | None = None) -> Config:
    cfg_path = Path(path) if path else ROOT / "config.yaml"
    with open(cfg_path) as f:
        raw = yaml.safe_load(f) or {}
    return Config(raw=raw, secrets=Secrets.from_env())

"""LLM spend ledger + level downgrade for the research ladder.

The operator capped research at `research.budget.daily_usd` per local day
(default $5) with a separate weekend pool (`weekend_pool_usd`) so the deep
L4/L5 investigations can run on Saturday. Every model call is charged here
from the response `usage` (tokens + server web-search count) at list
prices, and `affordable_level` walks a requested level down to the highest
one whose per-study cap still fits the remaining budget. Level 1 is free
(no LLM) and always affordable.

Weekend semantics: Saturday and Sunday share one window whose budget is
daily_usd + weekend_pool_usd minus everything spent since Saturday 00:00
local. Weekdays: daily_usd minus today's spend.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

log = logging.getLogger("agent.research.budget")

# USD per 1M tokens (input, output). Cache reads bill at 10% of input, cache
# writes at 125%; server web search is $10 per 1,000 searches.
PRICING: dict[str, tuple[float, float]] = {
    "claude-opus-5": (5.0, 25.0),
    "claude-sonnet-5": (2.0, 10.0),
    "claude-haiku-4-5": (1.0, 5.0),
}
DEFAULT_PRICING_MODEL = "claude-opus-5"        # unknown model -> price as Opus (conservative)
CACHE_READ_MULT = 0.10
CACHE_WRITE_MULT = 1.25
WEB_SEARCH_USD = 0.01


def usage_cost(model: str, usage: dict, pricing: dict | None = None) -> float:
    pricing = pricing or PRICING
    inp, out = pricing.get(model) or pricing.get(DEFAULT_PRICING_MODEL) or (5.0, 25.0)
    u = usage or {}
    tokens_in = float(u.get("input_tokens") or 0)
    tokens_out = float(u.get("output_tokens") or 0)
    cache_read = float(u.get("cache_read_input_tokens") or 0)
    cache_write = float(u.get("cache_creation_input_tokens") or 0)
    searches = float(u.get("web_search_requests") or 0)
    usd = (tokens_in * inp + tokens_out * out
           + cache_read * inp * CACHE_READ_MULT + cache_write * inp * CACHE_WRITE_MULT) / 1_000_000
    return usd + searches * WEB_SEARCH_USD


class Budget:
    def __init__(self, store, rcfg: dict, pricing: dict | None = None):
        rcfg = rcfg or {}
        b = rcfg.get("budget") or {}
        self.store = store
        self.daily = float(b.get("daily_usd", 5.0))
        self.weekend_pool = float(b.get("weekend_pool_usd", 15.0))
        self.tz = ZoneInfo(str(rcfg.get("local_tz", "America/Los_Angeles")))
        self.pricing = pricing or PRICING
        caps = rcfg.get("level_caps") or {}
        self.level_caps: dict[int, float] = {}
        for k, v in caps.items():
            try:
                self.level_caps[int(k)] = float((v or {}).get("max_usd", 0.0))
            except (TypeError, ValueError):
                continue

    # ---- accounting ----
    def _day(self, now: datetime) -> str:
        return now.astimezone(self.tz).date().isoformat()

    def remaining(self, now: datetime | None = None) -> float:
        now = now or datetime.now(timezone.utc)
        local = now.astimezone(self.tz).date()
        if local.weekday() >= 5:
            sat = local - timedelta(days=local.weekday() - 5)
            spent = self.store.llm_spend_between(sat.isoformat(), (sat + timedelta(days=1)).isoformat())
            return max(self.daily + self.weekend_pool - spent, 0.0)
        spent = self.store.llm_spend_between(local.isoformat(), local.isoformat())
        return max(self.daily - spent, 0.0)

    def affordable_level(self, level: int, now: datetime | None = None) -> int:
        """Highest level <= `level` whose per-study cap fits the remaining
        budget; 1 when nothing fits (no LLM)."""
        rem = self.remaining(now)
        lvl = max(1, min(5, int(level)))
        while lvl > 1:
            cap = self.level_caps.get(lvl)
            if cap is not None and cap <= rem:
                return lvl
            if cap is None and rem > 0:      # unconfigured level: allow while budget remains
                return lvl
            lvl -= 1
        return 1

    def charge(self, model: str, usage: dict, level: int, now: datetime | None = None,
               study_id: int | None = None) -> float:
        now = now or datetime.now(timezone.utc)
        usd = usage_cost(model, usage, self.pricing)
        self.store.record_llm_spend(self._day(now), int(level), model, usage or {}, usd, study_id)
        log.info("llm spend: %s L%d $%.4f (study %s) — remaining $%.2f", model, level, usd,
                 study_id, self.remaining(now))
        return usd

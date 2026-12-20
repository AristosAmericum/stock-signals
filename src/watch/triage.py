"""Rule-based triage: an Event -> escalation level 1-5.

Mirrors the operator's ladder definition (spec §9):
  1  a wire item                          — cable/business feed, nothing else
  2  velocity                             — the same story across >= N sources
                                            within the velocity window
  3  government action                    — tariff/sanction/EO/FDA/DoJ/... keyword
  4  named public company + gov actor     — level-3 keyword AND a matched
                                            ticker/entity AND a government actor
  5  named official + company + money     — an "Sen. X"/"Secretary Y" pattern,
                                            a money/contract pattern, and a ticker

Pure and cheap (regex over title + text). A pre-set `Event.level` (e.g. the
loader-completion `data_landed` events at 2) is a floor, never lowered. The
budgeted Haiku tie-break lives with the research ladder (Phase 3), not here.
"""
from __future__ import annotations

import re

_cache: dict[str, re.Pattern] = {}


def _words_re(words: list[str]) -> re.Pattern | None:
    key = "w:" + "\x00".join(words)
    if key not in _cache:
        parts = [re.escape(w.strip()) for w in words if w and w.strip()]
        _cache[key] = re.compile(r"\b(?:" + "|".join(parts) + r")\b", re.I) if parts else None
    return _cache[key]


def _patterns_re(patterns: list[str]) -> re.Pattern | None:
    key = "p:" + "\x00".join(patterns)
    if key not in _cache:
        parts = [p for p in patterns if p]
        _cache[key] = re.compile("|".join(f"(?:{p})" for p in parts)) if parts else None
    return _cache[key]


def _hit(rx: re.Pattern | None, text: str) -> bool:
    return bool(rx and rx.search(text))


def assign_level(ev, cluster_count: int, rules: dict) -> int:
    rules = rules or {}
    text = " ".join(t for t in (ev.title, ev.text) if t)
    named = bool(ev.tickers or ev.entities)

    level = 1
    if int(cluster_count or 0) >= int(rules.get("velocity_min", 3)):
        level = 2
    kw = _hit(_words_re(list(rules.get("gov_keywords") or [])), text)
    if kw:
        level = 3
        if named and _hit(_words_re(list(rules.get("gov_actors") or [])), text):
            level = 4
    if (ev.tickers
            and _hit(_patterns_re(list(rules.get("official_patterns") or [])), text)
            and _hit(_patterns_re(list(rules.get("money_patterns") or [])), text)):
        level = 5
    if ev.level:
        level = max(level, int(ev.level))
    return max(1, min(5, level))

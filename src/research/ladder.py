"""The research ladder: an event + a level -> an ActionStudy (or nothing).

  L1  context only — tickers from the event/matcher, a few KB lines per
      ticker. No model call. Level-1 events are recorded, not studied.
  L2  one structured call on the extract model (Sonnet) over the inlined
      context: cheap, seconds, ~$0.02-0.10.
  L3  the reason model (Opus) runs the tool runner with the read-only KB/RH
      tools plus server-side web search (capped uses), writes a research
      memo, and the extract model turns the memo into the ActionStudy.
  L4/L5 (Phase 4) add the external government-ties tools and the recursive
      ties expansion on top of L3.

Every model call is charged to the Budget from its `usage`. A refusal, an
empty memo, or any exception yields (None, info) — never an exception out
of the conductor. The client is injected (`client_factory`) so tests run
without a key; the default is `anthropic.Anthropic()` (ANTHROPIC_API_KEY).

    python -m src.research.ladder --replay event.json --level 3   # laptop verification
"""
from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from src.research import prompts
from src.research.action_study import ActionStudy
from src.research.budget import usage_cost
from src.research.kb_tools import KBContext, as_beta_tools, make_tools
from src.research.ties import OfficialsList, dossier_text, expand

log = logging.getLogger("agent.research.ladder")

WEB_SEARCH_TOOL = "web_search_20260209"
DEFAULT_MODELS = {"extract": "claude-sonnet-5", "reason": "claude-opus-5"}


def usage_dict(usage) -> dict:
    """SDK Usage (or any object with the same attributes) -> plain dict the
    budget understands, incl. the server web-search count."""
    if usage is None:
        return {}
    stu = getattr(usage, "server_tool_use", None)
    return {
        "input_tokens": int(getattr(usage, "input_tokens", 0) or 0),
        "output_tokens": int(getattr(usage, "output_tokens", 0) or 0),
        "cache_read_input_tokens": int(getattr(usage, "cache_read_input_tokens", 0) or 0),
        "cache_creation_input_tokens": int(getattr(usage, "cache_creation_input_tokens", 0) or 0),
        "web_search_requests": int(getattr(stu, "web_search_requests", 0) or 0) if stu else 0,
    }


def _add_usage(a: dict, b: dict) -> dict:
    out = dict(a)
    for k, v in (b or {}).items():
        out[k] = int(out.get(k, 0) or 0) + int(v or 0)
    return out


def _text_of(message) -> str:
    parts = []
    for block in getattr(message, "content", None) or []:
        if getattr(block, "type", None) == "text" and getattr(block, "text", None):
            parts.append(block.text)
    return "\n".join(parts).strip()


class Ladder:
    def __init__(self, cfg, store, budget, *, kb_path, client_factory=None, broker=None,
                 matcher=None, clock=None, held=None, ext_tools=None):
        self.cfg = cfg
        self.store = store
        self.budget = budget
        self.kb_path = Path(kb_path)
        self.rcfg = cfg.section("research") or {}
        self.models = {**DEFAULT_MODELS, **(self.rcfg.get("models") or {})}
        self.level_caps = self.rcfg.get("level_caps") or {}
        self.client_factory = client_factory
        self.broker = broker
        self.matcher = matcher
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.held = list(held or [])          # tickers the agent currently holds (for sells)
        self.ext_tools = ext_tools            # L4/L5 plain tool functions (None = build lazily)
        self._client = None
        self._system = [{"type": "text", "text": prompts.SYSTEM_STUDY,
                         "cache_control": {"type": "ephemeral"}}]

    # ---- plumbing ----
    def client(self):
        if self._client is None:
            if self.client_factory is not None:
                self._client = self.client_factory()
            else:
                import anthropic
                self._client = anthropic.Anthropic()
        return self._client

    def _cap(self, level: int, key: str, default):
        caps = self.level_caps.get(level) or self.level_caps.get(str(level)) or {}
        return caps.get(key, default)

    def _tickers(self, ev: dict) -> list[str]:
        t = [str(x).upper() for x in (ev.get("tickers") or []) if x]
        if not t and self.matcher is not None:
            t = self.matcher.match(" ".join(x for x in (ev.get("title"), ev.get("text")) if x))
        return t

    # ---- entry point ----
    def study_event(self, ev: dict, level: int) -> tuple[ActionStudy | None, dict]:
        now = self.clock()
        level = max(1, min(5, int(level)))
        tickers = self._tickers(ev)
        context = KBContext.for_tickers(self.kb_path, tickers, today=now.date())
        info: dict = {"level_requested": ev.get("level"), "level_used": level, "model": None,
                      "cost_usd": 0.0, "memo": None, "notes": [], "tickers": tickers}
        if level < 2:
            info["notes"].append("level 1: context only, no model")
            return None, info
        try:
            if level == 2:
                study = self._l2(ev, tickers, context, info, now)
            elif level == 3:
                study = self._l3(ev, tickers, context, info, now, level)
            elif level == 4:
                study = self._l4(ev, tickers, context, info, now)
            else:
                study = self._l5(ev, tickers, context, info, now)
        except Exception as e:
            log.exception("ladder L%d failed for event %s", level, ev.get("id"))
            info["notes"].append(f"error: {type(e).__name__}: {e}"[:300])
            return None, info
        return study, info

    # ---- levels ----
    def _parse_study(self, user_text: str, info: dict, now, level: int) -> ActionStudy | None:
        model = self.models["extract"]
        resp = self.client().messages.parse(
            model=model, max_tokens=4096, system=self._system,
            messages=[{"role": "user", "content": user_text}],
            output_format=ActionStudy, output_config={"effort": "low"})
        info["cost_usd"] += self.budget.charge(model, usage_dict(getattr(resp, "usage", None)),
                                               level, now)
        info["model"] = model if info["model"] is None else info["model"]
        if getattr(resp, "stop_reason", None) == "refusal":
            info["notes"].append("model refusal on the structured extraction")
            return None
        study = getattr(resp, "parsed_output", None)
        if study is None:
            info["notes"].append("no parsed ActionStudy in the response")
            return None
        return study

    def _l2(self, ev: dict, tickers: list[str], context: str, info: dict, now) -> ActionStudy | None:
        return self._parse_study(prompts.l2_user(ev, tickers, context, self.held), info, now, 2)

    def _ext_tool_funcs(self, now) -> list:
        if self.ext_tools is not None:
            return list(self.ext_tools)
        try:
            from src.research.ext_tools import make_ext_tools
            return make_ext_tools(self.cfg, self.kb_path, today=now.date())
        except Exception as e:
            log.warning("external tools unavailable: %s", e)
            return []

    def _run_research(self, level: int, brief: str, tools: list, effort: str, info: dict,
                      now, messages_prefix: list | None = None) -> str | None:
        """One Opus tool-runner turn; returns the memo text (None on refusal /
        empty). Usage across the runner's messages is charged once.

        The level's `max_usd` is a HARD per-study ceiling here: the running
        cost is re-priced after every runner message and iteration stops at
        the first message that reaches it (no further tool calls / API
        requests). The partial memo is then the last message's text, or the
        concatenated text of the turns so far when the last turn was a tool
        call. Before 2026-09-08 the cap only gated *starting* a level, so one
        L3 run could — and did — overshoot the whole daily budget."""
        model = self.models["reason"]
        info["model"] = model
        max_calls = int(self._cap(level, "max_tool_calls", 20))
        cap = self._cap(level, "max_usd", None)
        cap = float(cap) if cap else None
        runner = self.client().beta.messages.tool_runner(
            model=model, max_tokens=8000, system=self._system, tools=tools,
            messages=(messages_prefix or []) + [{"role": "user", "content": brief}],
            max_iterations=max_calls, output_config={"effort": effort})
        usage: dict = {}
        last = None
        texts: list[str] = []
        capped = False
        for message in runner:
            last = message
            usage = _add_usage(usage, usage_dict(getattr(message, "usage", None)))
            if t := _text_of(message):
                texts.append(t)
            if cap is not None and usage_cost(model, usage, self.budget.pricing) >= cap:
                capped = True
                break
        info["cost_usd"] += self.budget.charge(model, usage, level, now)
        if last is None:
            info["notes"].append("research runner produced no message")
            return None
        if getattr(last, "stop_reason", None) == "refusal":
            info["notes"].append("model refusal during research")
            return None
        if getattr(last, "stop_reason", None) == "pause_turn":
            info["notes"].append("research paused by the server (pause_turn); using partial memo")
        if capped:
            info["notes"].append(f"level {level} cost cap ${cap:.2f} reached after "
                                 f"{len(texts)} text turn(s); using partial memo")
        memo = _text_of(last) or ("\n\n".join(texts) if capped else "")
        if not memo:
            info["notes"].append("empty research memo")
            return None
        return memo

    def _tools_for(self, level: int, now, with_ext: bool) -> list:
        max_searches = int(self._cap(level, "web_search_uses", 8))
        tools = [{"type": WEB_SEARCH_TOOL, "name": "web_search", "max_uses": max_searches}]
        funcs = make_tools(self.kb_path, broker=self.broker, today=now.date())
        if with_ext:
            funcs += self._ext_tool_funcs(now)
        return tools + as_beta_tools(funcs), max_searches

    def _l3(self, ev: dict, tickers: list[str], context: str, info: dict, now,
            level: int = 3) -> ActionStudy | None:
        tools, max_searches = self._tools_for(level, now, with_ext=False)
        brief = prompts.l3_brief(ev, tickers, context, self.held, max_searches)
        memo = self._run_research(level, brief, tools, "medium", info, now)
        if memo is None:
            return None
        info["memo"] = memo
        return self._parse_study(prompts.extract_from_memo(memo, self.held), info, now, level)

    def _l4(self, ev: dict, tickers: list[str], context: str, info: dict, now) -> ActionStudy | None:
        tools, max_searches = self._tools_for(4, now, with_ext=True)
        brief = prompts.l3_brief(ev, tickers, context, self.held, max_searches) + prompts.L4_MANDATE
        memo = self._run_research(4, brief, tools, "high", info, now)
        if memo is None:
            return None
        info["memo"] = memo
        return self._parse_study(prompts.extract_from_memo(memo, self.held), info, now, 4)

    def _l5(self, ev: dict, tickers: list[str], context: str, info: dict, now) -> ActionStudy | None:
        tools, max_searches = self._tools_for(5, now, with_ext=True)
        brief = prompts.l3_brief(ev, tickers, context, self.held, max_searches) + prompts.L5_MANDATE
        memo = self._run_research(5, brief, tools, "high", info, now)
        if memo is None:
            return None
        info["memo"] = memo
        # officials named in the memo -> bounded KB ties expansion -> refine pass
        officials = self._parse_officials(memo, info, now)
        if not officials:
            info["notes"].append("no officials named — no ties expansion")
            return self._parse_study(prompts.extract_from_memo(memo, self.held), info, now, 5)
        graph = self._expand_ties(officials, now, info)
        info["ties"] = graph
        refine = prompts.refine_with_dossier(memo, dossier_text(graph), self.held)
        memo2 = self._run_research(5, refine, tools, "high", info, now)
        if memo2:
            info["memo"] = memo2
        return self._parse_study(prompts.extract_from_memo(info["memo"], self.held), info, now, 5)

    def _parse_officials(self, memo: str, info: dict, now) -> list:
        model = self.models["extract"]
        resp = self.client().messages.parse(
            model=model, max_tokens=2048, system=self._system,
            messages=[{"role": "user", "content": prompts.extract_officials(memo)}],
            output_format=OfficialsList, output_config={"effort": "low"})
        info["cost_usd"] += self.budget.charge(model, usage_dict(getattr(resp, "usage", None)), 5, now)
        parsed = getattr(resp, "parsed_output", None)
        return list(parsed.officials) if parsed else []

    def _expand_ties(self, officials: list, now, info: dict) -> dict:
        import json as _json
        funcs = {f.__name__: f for f in self._ext_tool_funcs(now)}
        tcfg = self.rcfg.get("ties") or {}

        def lookup_member(name):
            f = funcs.get("member_profile")
            if not f:
                return None
            d = _json.loads(f(name))
            return None if "error" in d else d

        def lookup_connections(bio):
            f = funcs.get("member_connections")
            if not f:
                return {}
            d = _json.loads(f(bio))
            return {} if "error" in d else d

        graph = expand(officials, lookup_member=lookup_member, lookup_connections=lookup_connections,
                       max_nodes=int(tcfg.get("max_nodes", 25)), depth=int(tcfg.get("depth", 2)))
        log.info("ties expansion: %s", graph.get("stats"))
        return graph


# --------------------------------------------------------------------------- #
# CLI: replay one event through the ladder (laptop verification; spends money)
# --------------------------------------------------------------------------- #
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Replay one event through the research ladder.")
    ap.add_argument("--replay", required=True, help="JSON file with an events-row shaped dict")
    ap.add_argument("--level", type=int, default=2)
    args = ap.parse_args(argv)
    from src.config import load_config
    from src.dataset.base import paths
    from src.research.budget import Budget
    from src.storage.db import Store
    from src.watch.tickers import TickerMatcher
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = load_config()
    store = Store(cfg.path(cfg.storage.get("db_path", "data/agent.sqlite")))
    budget = Budget(store, cfg.section("research"))
    ev = json.loads(Path(args.replay).read_text())
    lad = Ladder(cfg, store, budget, kb_path=paths(cfg)["db"],
                 matcher=TickerMatcher.from_kb(paths(cfg)["db"]))
    level = budget.affordable_level(args.level)
    study, info = lad.study_event(ev, level)
    print(json.dumps({"info": info, "study": json.loads(study.model_dump_json()) if study else None},
                     indent=1))
    return 0 if study else 1


if __name__ == "__main__":
    raise SystemExit(main())

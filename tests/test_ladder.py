"""Research ladder (src/research/ladder.py) with a fake Anthropic client:
L1 = context only (no model), L2 = one structured parse on Sonnet, L3 = Opus
tool-runner memo + web search then a structured parse; budget downgrade,
refusal and exceptions yield no study."""
import json
from datetime import datetime, timezone
from types import SimpleNamespace as NS

from src.research.action_study import ActionStudy
from src.research.budget import Budget
from src.research.ladder import Ladder, usage_dict
from src.storage.db import Store
from src.watch.tickers import TickerMatcher

RCFG = {"models": {"extract": "claude-sonnet-5", "reason": "claude-opus-5"},
        "budget": {"daily_usd": 5, "weekend_pool_usd": 15},
        "level_caps": {2: {"max_usd": 0.10}, 3: {"max_usd": 1.5, "web_search_uses": 8, "max_tool_calls": 20}},
        "local_tz": "America/Los_Angeles"}
STUDY = ActionStudy(event_summary="tariffs", hypothesis_family="policy_shock", consequence_chain=[],
                    positions=[], sells=[], albatross=None, data_gaps=[], sources=[])
NOW = datetime(2026, 9, 8, 15, 0, tzinfo=timezone.utc)


class Cfg:
    def __init__(self):
        self.raw = {"research": RCFG}

    def section(self, name):
        return RCFG if name == "research" else {}


def _usage(inp=1000, out=200, searches=0, cache_read=0):
    return NS(input_tokens=inp, output_tokens=out, cache_read_input_tokens=cache_read,
              cache_creation_input_tokens=0,
              server_tool_use=NS(web_search_requests=searches) if searches else None)


class FakeClient:
    def __init__(self, *, parse_stop="end_turn", runner_msgs=None, raise_on_parse=None):
        self.calls = []
        self.messages = NS(parse=self._parse)
        self.beta = NS(messages=NS(tool_runner=self._runner))
        self.parse_stop = parse_stop
        self.runner_msgs = runner_msgs
        self.raise_on_parse = raise_on_parse

    def _parse(self, **kw):
        self.calls.append(("parse", kw))
        if self.raise_on_parse:
            raise self.raise_on_parse
        return NS(parsed_output=STUDY if self.parse_stop == "end_turn" else None,
                  usage=_usage(), stop_reason=self.parse_stop,
                  content=[NS(type="text", text=STUDY.model_dump_json())])

    def _runner(self, **kw):
        self.calls.append(("runner", kw))
        return iter(self.runner_msgs or [])


def _ladder(tmp_path, client, spent=0.0):
    store = Store(tmp_path / "a.sqlite")
    budget = Budget(store, RCFG)
    if spent:
        budget.charge("claude-opus-5", {"input_tokens": int(spent / 5 * 1_000_000)}, level=3, now=NOW)
    lad = Ladder(Cfg(), store, budget, kb_path=tmp_path / "missing.sqlite",
                 client_factory=lambda: client, matcher=TickerMatcher({"NVDA"}, {"nvidia": "NVDA"}),
                 clock=lambda: NOW)
    return lad, store, budget


def _event(level=3, tickers=None, title="White House tariffs hit Nvidia"):
    return {"id": 5, "source": "rss:cnbc_top", "kind": "article", "level": level, "title": title,
            "url": "https://x", "text": "Chips face duties.", "tickers": tickers or [],
            "entities": [], "meta": {}, "published_at": None, "seen_at": NOW.isoformat()}


def test_usage_dict():
    u = usage_dict(_usage(10, 2, searches=3, cache_read=5))
    assert u == {"input_tokens": 10, "output_tokens": 2, "cache_read_input_tokens": 5,
                 "cache_creation_input_tokens": 0, "web_search_requests": 3}
    assert usage_dict(None) == {}


def test_level_one_uses_no_model(tmp_path):
    client = FakeClient()
    lad, store, _ = _ladder(tmp_path, client)
    study, info = lad.study_event(_event(level=1), 1)
    assert study is None and client.calls == []
    assert info["level_used"] == 1 and info["tickers"] == ["NVDA"]        # matcher ran


def test_level_two_single_parse(tmp_path):
    client = FakeClient()
    lad, store, budget = _ladder(tmp_path, client)
    study, info = lad.study_event(_event(level=2), 2)
    assert study == STUDY and info["level_used"] == 2 and info["model"] == "claude-sonnet-5"
    assert [c[0] for c in client.calls] == ["parse"]
    kw = client.calls[0][1]
    assert kw["model"] == "claude-sonnet-5" and kw["output_format"] is ActionStudy
    assert kw["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "White House tariffs hit Nvidia" in kw["messages"][0]["content"]
    assert "NVDA" in kw["messages"][0]["content"]                       # KB context / tickers inlined
    assert info["cost_usd"] > 0 and abs(budget.remaining(NOW) - (5 - info["cost_usd"])) < 1e-9
    assert info["memo"] is None


def test_level_three_runner_then_parse(tmp_path):
    memo = "RESEARCH MEMO: steelmakers benefit; rails second-order."
    msgs = [NS(content=[NS(type="tool_use", name="security_profile")], usage=_usage(500, 50), stop_reason="tool_use"),
            NS(content=[NS(type="text", text=memo)], usage=_usage(2000, 800, searches=4), stop_reason="end_turn")]
    client = FakeClient(runner_msgs=msgs)
    lad, store, budget = _ladder(tmp_path, client)
    study, info = lad.study_event(_event(level=3), 3)
    assert study == STUDY and info["level_used"] == 3 and info["memo"] == memo
    assert [c[0] for c in client.calls] == ["runner", "parse"]
    rkw = client.calls[0][1]
    assert rkw["model"] == "claude-opus-5"
    names = [t["name"] if isinstance(t, dict) else t.name for t in rkw["tools"]]
    assert names[0] == "web_search" and "security_profile" in names
    assert rkw["tools"][0]["max_uses"] == 8
    assert "MEMO" in client.calls[1][1]["messages"][0]["content"]
    # two charges: runner (opus, incl. 4 searches) + parse (sonnet)
    rows = store.llm_spend_between("2026-09-08", "2026-09-08")
    assert rows > 0.04 and abs(info["cost_usd"] - rows) < 1e-9


def test_budget_downgrades_level(tmp_path):
    client = FakeClient()
    lad, store, budget = _ladder(tmp_path, client, spent=4.0)       # remaining $1 < L3 cap
    study, info = lad.study_event(_event(level=3), budget.affordable_level(3, NOW))
    assert info["level_used"] == 2 and [c[0] for c in client.calls] == ["parse"]


def test_refusal_and_exception_yield_none(tmp_path):
    client = FakeClient(parse_stop="refusal")
    lad, store, _ = _ladder(tmp_path, client)
    study, info = lad.study_event(_event(level=2), 2)
    assert study is None and "refusal" in " ".join(info["notes"])
    client = FakeClient(raise_on_parse=RuntimeError("api down"))
    lad, store, _ = _ladder(tmp_path, client)
    study, info = lad.study_event(_event(level=2), 2)
    assert study is None and any("api down" in n for n in info["notes"])


def test_runner_refusal_and_empty_memo(tmp_path):
    msgs = [NS(content=[], usage=_usage(100, 0), stop_reason="refusal")]
    lad, store, _ = _ladder(tmp_path, FakeClient(runner_msgs=msgs))
    study, info = lad.study_event(_event(level=3), 3)
    assert study is None and any("refusal" in n for n in info["notes"])
    msgs = [NS(content=[NS(type="text", text="   ")], usage=_usage(100, 0), stop_reason="end_turn")]
    lad, store, _ = _ladder(tmp_path, FakeClient(runner_msgs=msgs))
    study, info = lad.study_event(_event(level=3), 3)
    assert study is None and any("empty" in n for n in info["notes"])


# --------------------------------------------------------------------------- #
# L4 / L5
# --------------------------------------------------------------------------- #
from src.research.ties import Official, OfficialsList  # noqa: E402

RCFG["level_caps"][4] = {"max_usd": 5, "web_search_uses": 15, "max_tool_calls": 40}
RCFG["level_caps"][5] = {"max_usd": 15, "web_search_uses": 25, "max_tool_calls": 80}
RCFG["ties"] = {"max_nodes": 10, "depth": 2}


class FakeClient45(FakeClient):
    """parse() returns whatever schema was asked for."""

    def _parse(self, **kw):
        if kw["output_format"] is OfficialsList:
            self.calls.append(("parse", kw))
            return NS(parsed_output=OfficialsList(officials=[
                Official(name="Nancy Pelosi", role="Rep", organization="House", why_relevant="named")]),
                usage=_usage(), stop_reason="end_turn")
        return super()._parse(**kw)          # base records the call


def _ext_tools():
    def member_profile(name_or_bioguide: str) -> str:
        """Member profile.

        Args:
            name_or_bioguide: name
        """
        return json.dumps({"bioguide_id": "P000197", "full_name": "Nancy Pelosi", "party": "D", "chamber": "H",
                           "state": "CA", "committees": [], "recent_trades": [], "scores": None})

    def member_connections(bioguide_id: str, limit: int = 15) -> str:
        """Connections.

        Args:
            bioguide_id: id
            limit: n
        """
        return json.dumps({"contacts": [], "shared_tickers": []})

    def fec_contributions(query: str, cycle: int = 2026, by: str = "employer") -> str:
        """FEC.

        Args:
            query: q
            cycle: c
            by: b
        """
        return "{}"
    return [member_profile, member_connections, fec_contributions]


def _msgs(memo):
    return [NS(content=[NS(type="text", text=memo)], usage=_usage(2000, 800, searches=6), stop_reason="end_turn")]


def test_level_four_uses_ext_tools_and_higher_caps(tmp_path):
    client = FakeClient45(runner_msgs=_msgs("L4 MEMO"))
    lad, store, budget = _ladder(tmp_path, client)
    lad.ext_tools = _ext_tools()
    study, info = lad.study_event(_event(level=4), 4)
    assert study == STUDY and info["level_used"] == 4 and info["memo"] == "L4 MEMO"
    assert [c[0] for c in client.calls] == ["runner", "parse"]
    rkw = client.calls[0][1]
    names = [t["name"] if isinstance(t, dict) else t.name for t in rkw["tools"]]
    assert "fec_contributions" in names and "member_profile" in names and "security_profile" in names
    assert rkw["tools"][0]["max_uses"] == 15 and rkw["max_iterations"] == 40
    assert rkw["output_config"] == {"effort": "high"}
    assert "leadership" in rkw["messages"][0]["content"].lower()
    assert "ties" not in info


def test_level_five_expands_ties_and_refines(tmp_path):
    msgs = _msgs("L5 MEMO v1") + _msgs("L5 MEMO v2 with dossier")
    client = FakeClient45()
    seq = iter([iter(msgs[:1]), iter(msgs[1:])])
    client._runner = lambda **kw: (client.calls.append(("runner", kw)), next(seq))[1]
    client.beta = NS(messages=NS(tool_runner=client._runner))
    lad, store, budget = _ladder(tmp_path, client)
    lad.ext_tools = _ext_tools()
    study, info = lad.study_event(_event(level=5), 5)
    assert study == STUDY and info["level_used"] == 5
    assert [c[0] for c in client.calls] == ["runner", "parse", "runner", "parse"]
    assert client.calls[1][1]["output_format"] is OfficialsList
    assert "DOSSIER" in client.calls[2][1]["messages"][0]["content"]
    assert "Nancy Pelosi" in client.calls[2][1]["messages"][0]["content"]
    assert info["memo"].startswith("L5 MEMO v2")
    assert info["ties"]["stats"]["members"] == 1 and info["ties"]["nodes"][0]["name"] == "Nancy Pelosi"
    assert store.llm_spend_between("2026-09-08", "2026-09-08") > 0.1     # two runner turns charged


def test_level_five_without_officials_falls_back_to_memo(tmp_path):
    client = FakeClient45(runner_msgs=_msgs("L5 MEMO no officials"))
    client._parse_orig = client._parse

    def parse(**kw):
        if kw["output_format"] is OfficialsList:
            client.calls.append(("parse", kw))
            return NS(parsed_output=OfficialsList(officials=[]), usage=_usage(), stop_reason="end_turn")
        return client._parse_orig(**kw)
    client.messages = NS(parse=parse)
    lad, store, budget = _ladder(tmp_path, client)
    lad.ext_tools = _ext_tools()
    study, info = lad.study_event(_event(level=5), 5)
    assert study == STUDY and [c[0] for c in client.calls] == ["runner", "parse", "parse"]
    assert any("no officials" in n for n in info["notes"])


def test_level_cost_cap_stops_runner_and_uses_partial_memo(tmp_path):
    """max_usd is a hard per-study ceiling inside the tool-runner loop: iteration
    stops at the first message whose cumulative re-priced cost reaches the cap,
    the cost charged is only what ran, and the memo is the last text turn (so
    the study still gets extracted). 2026-09-08: one L3 overshot the day."""
    # Opus 5 input at $5/M: 200k tokens = $1.00 per message; L3 cap is $1.50.
    msgs = [NS(content=[NS(type="text", text="turn one findings")], usage=_usage(200_000, 10),
               stop_reason="tool_use"),
            NS(content=[NS(type="tool_use", name="security_profile")], usage=_usage(200_000, 10),
               stop_reason="tool_use"),                          # cap reached here -> stop
            NS(content=[NS(type="text", text="NEVER REACHED")], usage=_usage(200_000, 10),
               stop_reason="end_turn")]
    client = FakeClient(runner_msgs=msgs)
    lad, store, budget = _ladder(tmp_path, client)
    study, info = lad.study_event(_event(level=3), 3)
    assert study == STUDY
    assert any("cost cap $1.50 reached" in n for n in info["notes"])
    assert info["memo"] == "turn one findings"                    # partial memo, not the 3rd turn
    # charged for two messages (≈$2.00 + the Sonnet parse), never the third
    assert 2.0 <= info["cost_usd"] < 2.5
    assert 2.4 < budget.remaining(NOW) < 3.0                       # $5 daily minus what actually ran

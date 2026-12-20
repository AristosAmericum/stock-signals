"""Output layer: turn the query/fuzzy view objects into something a human (rich
tables + cards) or a pipe (`--json` / `--csv`) can read.

One module owns every formatting decision so the rest of the CLI stays about
*data*, not presentation. Human output goes to stdout via rich; machine output is
plain stdlib json/csv so it pipes cleanly (rich is never in the byte stream when
`--json`/`--csv` is set). Diagnostics print to stderr so they don't corrupt a pipe.
"""
from __future__ import annotations

import csv
import json
import sys
from dataclasses import asdict, is_dataclass

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

out = Console()
err = Console(stderr=True)


# ----- value formatting -------------------------------------------------
def _money(v) -> str:
    if v is None:
        return "—"
    try:
        return f"${float(v):,.0f}"
    except (TypeError, ValueError):
        return str(v)


def _num(v) -> str:
    if v is None:
        return "—"
    try:
        f = float(v)
        return f"{f:,.2f}" if f % 1 else f"{int(f):,}"
    except (TypeError, ValueError):
        return str(v)


def _s(v) -> str:
    return "—" if v in (None, "") else str(v)


def _table(title: str, columns: list[str], records: list[dict], fmts: dict | None = None) -> Table:
    """A rich Table from a list of dicts, picking only `columns`."""
    fmts = fmts or {}
    t = Table(title=title, title_justify="left", header_style="bold cyan", expand=False)
    for c in columns:
        t.add_column(c)
    for rec in records:
        t.add_row(*[fmts.get(c, _s)(rec.get(c)) for c in columns])
    return t


# ----- machine output ---------------------------------------------------
def _to_plain(obj):
    return asdict(obj) if is_dataclass(obj) else obj


def emit_json(obj) -> None:
    print(json.dumps(_to_plain(obj), default=str, indent=2))


def emit_csv(columns: list[str], records: list[dict]) -> None:
    w = csv.writer(sys.stdout)
    w.writerow(columns)
    for rec in records:
        w.writerow(["" if rec.get(c) is None else rec.get(c) for c in columns])


# ----- cards ------------------------------------------------------------
def member_card(card, fmt: str = "rich") -> None:
    if fmt == "json":
        return emit_json(card)
    if fmt == "csv":
        return emit_csv(["ticker", "txn_type", "txn_date", "amount_min", "amount_max",
                         "disclosure_lag_days"], card.trades)
    m = card.member
    head = (f"[bold]{_s(m.get('full_name'))}[/]  {_s(m.get('bioguide_id'))}\n"
            f"{_s(m.get('party'))}-{_s(m.get('state'))}"
            f"{('-' + str(m.get('district'))) if m.get('district') else ''}  "
            f"{'Senate' if m.get('chamber') == 'S' else 'House' if m.get('chamber') == 'H' else _s(m.get('chamber'))}"
            f"   years: {_s(m.get('years_serving'))}\n"
            f"trades: {card.trade_count}   contacts: {card.contact_count}   "
            f"sectors: {len(card.sectors)}")
    out.print(Panel(head, title="member", title_align="left"))
    if card.sectors:
        out.print(_table("privileged-knowledge sectors", ["sector"],
                         [{"sector": s} for s in card.sectors]))
    if card.trades:
        out.print(_table(f"trades (latest {len(card.trades)} of {card.trade_count})",
                         ["txn_date", "ticker", "txn_type", "amount_min", "amount_max",
                          "disclosure_lag_days"], card.trades,
                         {"amount_min": _money, "amount_max": _money}))
    if card.holdings:
        out.print(_table("holdings", ["ticker", "shares", "value_usd", "as_of"], card.holdings,
                         {"shares": _num, "value_usd": _money}))
    if card.contacts:
        out.print(_table(f"sphere (top {len(card.contacts)} of {card.contact_count})",
                         ["source", "counterparty_name", "interaction_count", "first_seen", "last_seen"],
                         card.contacts))


def ticker_card(card, fmt: str = "rich") -> None:
    if fmt == "json":
        return emit_json(card)
    if fmt == "csv":
        return emit_csv(["bioguide_id", "full_name", "party", "txn_type", "txn_date",
                         "amount_min", "amount_max"], card.traders)
    s, p = card.security, card.price
    idx = [k.replace("in_", "").upper() for k in ("in_sp500", "in_nasdaq100", "in_russell1000", "in_dow")
           if s.get(k)]
    head = (f"[bold]{_s(s.get('ticker'))}[/]  {_s(s.get('name'))}\n"
            f"{_s(s.get('sector'))} / {_s(s.get('industry'))}   cap {_money(s.get('market_cap'))}\n"
            f"index: {', '.join(idx) or '—'}\n"
            f"traded-by: {card.trader_count}   contracts: {card.contract_count}   "
            f"lobbying: {card.lobby_count}")
    if p:
        head += (f"\nprice: {_num(p.get('last_close'))} @ {_s(p.get('last_date'))}   "
                 f"52w {_num(p.get('low_52w'))}–{_num(p.get('high_52w'))}   "
                 f"avg vol {_num(p.get('avg_volume'))}   ({p.get('rows')} days)")
    out.print(Panel(head, title="security", title_align="left"))
    if card.traders:
        out.print(_table(f"traded by Congress (latest {len(card.traders)} of {card.trader_count})",
                         ["txn_date", "full_name", "party", "txn_type", "amount_min", "amount_max"],
                         card.traders, {"amount_min": _money, "amount_max": _money}))
    if card.contracts:
        out.print(_table(f"gov contracts (latest {len(card.contracts)} of {card.contract_count})",
                         ["date", "amount", "agency"], card.contracts, {"amount": _money}))
    if card.lobbying:
        out.print(_table(f"lobbying (latest {len(card.lobbying)} of {card.lobby_count})",
                         ["date", "amount", "client", "registrant"], card.lobbying, {"amount": _money}))


def sphere_view(view, fmt: str = "rich") -> None:
    if fmt == "json":
        return emit_json(view)
    if fmt == "csv":
        return emit_csv(["source", "counterparty_type", "counterparty_name", "interaction_count",
                         "first_seen", "last_seen"], view.contacts)
    by = "   ".join(f"{r['source']}:{r['n']}" for r in view.edges_by_source) or "—"
    head = (f"[bold]{_s(view.member_name)}[/]  {view.bioguide_id}\n"
            f"total edges: {view.total_edges}\nby source: {by}")
    out.print(Panel(head, title="sphere of interaction", title_align="left"))
    if view.contacts:
        out.print(_table(f"contacts (top {len(view.contacts)})",
                         ["source", "counterparty_name", "interaction_count", "first_seen", "last_seen"],
                         view.contacts))
    else:
        err.print("[yellow]no contacts in member_contacts for this member[/]")


# ----- spotlight hits + flat table -------------------------------------
def hits(hit_list, fmt: str = "rich") -> None:
    records = [{"type": h.type, "id": h.id, "label": h.label, "score": round(h.score, 1)}
               for h in hit_list]
    if fmt == "json":
        return emit_json(records)
    if fmt == "csv":
        return emit_csv(["type", "id", "label", "score"], records)
    if not records:
        return err.print("[yellow]no matches[/]")
    out.print(_table("matches", ["type", "id", "label", "score"], records))


# Surrogate keys that mean nothing to a human reading a table; hidden from the
# rich view but kept in --json/--csv so machine output stays full-fidelity.
_HIDE_IN_RICH = {"id", "uid"}


def table_rows(cols: list[str], records: list[dict], *, title: str, total: int | None = None,
               fmt: str = "rich") -> None:
    if fmt == "json":
        return emit_json(records)
    if fmt == "csv":
        return emit_csv(cols, records)
    shown = f"{title} (showing {len(records)}" + (f" of {total}" if total is not None else "") + ")"
    if not records:
        return err.print(f"[yellow]{shown} — no rows[/]")
    vis = [c for c in cols if c not in _HIDE_IN_RICH] or cols
    out.print(_table(shown, vis, records))

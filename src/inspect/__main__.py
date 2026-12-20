"""`python -m src.inspect` (alias `chk`): the data-inspection CLI entry point.

Thin dispatcher — it wires argparse to the focused modules (db / fuzzy / filters /
queries / render / picker / alias) and owns nothing but glue and error-to-message
translation. Subcommands:

    find <text>            global fuzzy spotlight across all anchors
    member <name|bioguide> member card
    ticker <sym|name>      security card
    sphere <member>        interaction-graph view
    table <name> [--k v]   flat browse any table with smart filters
    query "<SELECT ...>"   read-only SQL escape hatch
    alias [--install]      print/install the configurable shell alias

Any of the 19 table names used as the first word is a shorthand for `table <name>`
(so `chk trades --ticker NVDA` works). Read-only throughout.
"""
from __future__ import annotations

import argparse
import sys

from src.config import load_config
from src.inspect import alias as alias_mod
from src.inspect import db as dbmod
from src.inspect import filters, fuzzy, queries, render
from src.inspect.db import TABLE_NAMES, InspectError
from src.inspect.filters import FilterError
from src.inspect.picker import PickerUnavailable, pick


def _fmt(args) -> str:
    return "json" if args.json else "csv" if args.csv else "rich"


def _parse_filters(extras: list[str]) -> dict[str, str]:
    """Turn leftover `--key value` / `--key=value` tokens into a filter dict."""
    out: dict[str, str] = {}
    i = 0
    while i < len(extras):
        tok = extras[i]
        if not tok.startswith("--"):
            raise InspectError(f"unexpected argument {tok!r} (filters look like --col value)")
        key = tok[2:]
        if "=" in key:
            k, v = key.split("=", 1)
            out[k] = v
            i += 1
        else:
            if i + 1 >= len(extras) or extras[i + 1].startswith("--"):
                raise InspectError(f"filter --{key} needs a value")
            out[key] = extras[i + 1]
            i += 2
    return out


def _choose(hits, args):
    """Pick one hit to drill, or None to just show the candidate list.

    Auto-drills a lone hit or a clear winner (high score, wide margin). With
    --pick, routes through the fzf picker. Raises PickerUnavailable in a pipe.
    """
    if len(hits) == 1:
        return hits[0]
    if args.pick:
        return pick([(h.label, h) for h in hits], prompt="pick> ")
    margin = hits[0].score - hits[1].score
    if hits[0].score >= 95 or (hits[0].score >= 85 and margin >= 12) or margin >= 25:
        return hits[0]
    return None


def _drill(conn, hit, args, fmt) -> None:
    if hit.type == "member":
        committee_sectors = getattr(args, "committee_sectors", None)
        render.member_card(
            queries.member_card(conn, hit.id, limit=args.limit,
                                committee_sectors=committee_sectors), fmt)
    elif hit.type == "ticker":
        render.ticker_card(queries.ticker_card(conn, hit.id, limit=args.limit), fmt)
    else:  # org / handle have no card — show the matched row
        render.hits([hit], fmt)


# ----- subcommand handlers ---------------------------------------------
def cmd_find(conn, args) -> int:
    # Spotlight spans types, so a card-less org/handle can outscore a member;
    # don't auto-drill on margin here. Show the ranked list unless there's exactly
    # one hit, or the user asked to --pick one.
    types = args.type.split(",") if args.type else None
    hits = fuzzy.search(conn, args.text, types=types, limit=args.limit)
    if not hits:
        render.hits([], _fmt(args))
        return 1
    if args.pick:
        chosen = pick([(h.label, h) for h in hits], prompt="pick> ")
    elif len(hits) == 1:
        chosen = hits[0]
    else:
        chosen = None
    if chosen is None:
        render.hits(hits, _fmt(args))
    else:
        _drill(conn, chosen, args, _fmt(args))
    return 0


def _resolve_and_card(conn, args, resolve_fn, kind: str) -> int:
    hits = resolve_fn(conn, args.text)
    if not hits:
        render.err.print(f"[yellow]no {kind} match for {args.text!r}[/]")
        return 1
    chosen = _choose(hits, args)
    if chosen is None:
        render.hits(hits, _fmt(args))  # ambiguous — show candidates
        return 0
    _drill(conn, chosen, args, _fmt(args))
    return 0


def cmd_member(conn, args) -> int:
    return _resolve_and_card(conn, args, fuzzy.resolve_member, "member")


def cmd_ticker(conn, args) -> int:
    return _resolve_and_card(conn, args, fuzzy.resolve_ticker, "ticker")


def cmd_sphere(conn, args) -> int:
    hits = fuzzy.resolve_member(conn, args.text)
    if not hits:
        render.err.print(f"[yellow]no member match for {args.text!r}[/]")
        return 1
    chosen = hits[0] if len(hits) == 1 else _choose(hits, args)
    if chosen is None:
        render.hits(hits, _fmt(args))
        return 0
    render.sphere_view(queries.sphere_view(conn, chosen.id, limit=args.limit), _fmt(args))
    return 0


def cmd_table(conn, args) -> int:
    where, params = filters.build_where(args.table, _parse_filters(args.filters))
    total = queries.count(conn, args.table, where, params)
    cols, recs = queries.browse(conn, args.table, where, params, limit=args.limit, order=args.order)
    render.table_rows(cols, recs, title=args.table, total=total, fmt=_fmt(args))
    return 0


def cmd_query(conn, args) -> int:
    sql = args.sql.strip().rstrip(";").strip()
    head = sql.lstrip("(").split(None, 1)[0].lower() if sql else ""
    if head not in ("select", "with"):
        raise InspectError("only read-only SELECT/WITH queries are allowed")
    if ";" in sql:
        raise InspectError("multiple statements are not allowed")
    cur = conn.execute(sql)
    cols = [c[0] for c in cur.description] if cur.description else []
    recs = [dict(zip(cols, r)) for r in cur.fetchall()]
    render.table_rows(cols, recs, title="query", fmt=_fmt(args))
    return 0


def cmd_alias(args) -> int:
    name = alias_mod.alias_name()
    if args.install:
        path, added = alias_mod.install(name)
        msg = "added to" if added else "already in"
        render.err.print(f"alias [bold]{name}[/] {msg} {path}. Run: source {path}")
    else:
        print(alias_mod.alias_line(name))  # stdout so `eval "$(chk alias)"` works
    return 0


# ----- argument wiring --------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="chk", description="Inspect the reference knowledge base (read-only).")
    p.add_argument("--db", help="path to reference.sqlite (default: config / data/reference.sqlite)")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="machine output as JSON")
    common.add_argument("--csv", action="store_true", help="machine output as CSV")
    common.add_argument("--limit", type=int, default=20, help="max rows per section (default 20)")
    common.add_argument("--pick", action="store_true", help="choose among matches via fzf picker")

    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("find", parents=[common], help="global fuzzy spotlight")
    sp.add_argument("text")
    sp.add_argument("--type", help="restrict to comma-separated anchor types (member,ticker,org,handle)")

    for name, helptext in (("member", "member card"), ("ticker", "security card"),
                           ("sphere", "interaction-graph view")):
        s = sub.add_parser(name, parents=[common], help=helptext)
        s.add_argument("text")

    st = sub.add_parser("table", parents=[common], help="flat table browse with --col filters")
    st.add_argument("table", choices=TABLE_NAMES, metavar="table")
    st.add_argument("--order", help="ORDER BY this column DESC")
    # `--col value` filters aren't known flags; they arrive via parse_known_args
    # (see main) so real options like --limit still parse normally.

    sq = sub.add_parser("query", parents=[common], help="read-only SELECT escape hatch")
    sq.add_argument("sql")

    sa = sub.add_parser("alias", help="print/install the configurable shell alias")
    sa.add_argument("--install", action="store_true", help="append the alias to your shell rc")
    return p


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # Shorthand: a bare table name as the first word means `table <name> ...`.
    if argv and argv[0] in TABLE_NAMES:
        argv = ["table"] + argv
    parser = build_parser()
    # parse_known_args so `table`'s arbitrary `--col value` filters fall through as
    # `extras` while genuine options (--limit/--json/…) still parse normally.
    args, extras = parser.parse_known_args(argv)
    if args.cmd == "table":
        args.filters = extras
    elif extras:
        parser.error(f"unrecognized arguments: {' '.join(extras)}")

    if args.cmd == "alias":
        return cmd_alias(args)

    try:
        cfg = None
        try:
            cfg = load_config()
        except Exception:
            pass
        args.committee_sectors = cfg.external.get("committee_sectors", {}) if cfg else {}
        conn = dbmod.connect(dbmod.resolve_db_path(cfg, args.db))
    except InspectError as e:
        render.err.print(f"[red]{e}[/]")
        return 1

    try:
        if args.cmd == "find":
            return cmd_find(conn, args)
        if args.cmd == "member":
            return cmd_member(conn, args)
        if args.cmd == "ticker":
            return cmd_ticker(conn, args)
        if args.cmd == "sphere":
            return cmd_sphere(conn, args)
        if args.cmd == "table":
            return cmd_table(conn, args)
        if args.cmd == "query":
            return cmd_query(conn, args)
    except (InspectError, FilterError) as e:
        render.err.print(f"[red]{e}[/]")
        return 1
    except PickerUnavailable as e:
        render.err.print("[yellow]ambiguous — no interactive terminal to pick from. Candidates:[/]")
        for c in e.candidates:
            render.err.print(f"  {c}")
        return 2
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

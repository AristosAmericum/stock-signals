"""Robinhood execution via the official Robinhood agent MCP server.

Replaces the former robin_stocks/TOTP integration. Auth is OAuth 2.1 (dynamic
client registration + PKCE) handled in mcp_client.py; the first run opens a
browser to authorize, then cached tokens are reused/refreshed for headless runs.

Reads (account, positions, quotes) are always live — they drive decisions.
WRITES (place_buy / place_sell) stay gated by dry_run: in dry-run the intended
order is returned/logged and place_equity_order is NEVER invoked.

Tool surface (discovered from the live server, see scripts/rh_mcp_auth.py):
  get_accounts            -> account_number(s); pick the agentic-enabled one
  get_portfolio           -> buying power + market value      (needs account_number)
  get_equity_positions    -> symbol, quantity, average cost   (needs account_number)
  get_equity_quotes       -> real-time prices                 (symbols=[...])
  review_equity_order     -> simulate an order (no placement) — pre-trade check
  place_equity_order      -> REAL order; string args; needs an agentic_allowed acct
Order numeric fields (dollar_amount/quantity/limit_price) are STRINGS per schema.
Response field names are parsed defensively (candidate-key lookup) like quiver.py.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re
import threading
import time

from src.config import ROOT, Secrets
from src.execution.mcp_client import DEFAULT_MCP_URL, McpConnection, resolve_token_dir

log = logging.getLogger("agent.robinhood")

# The RH MCP fundamentals/tradability tools cap a request at 10 symbols (a 50-
# symbol batch returns "too many symbols (max 10)"). Chunk every multi-symbol
# read to this size.
_FUNDAMENTALS_CHUNK = 10

# Order states that still represent a live claim on buying power (an unfilled
# order re-proposing its ticker would double-buy). Terminal states (filled,
# cancelled, rejected, failed) are ignored.
_LIVE_ORDER_STATES = frozenset({
    "queued", "new", "unconfirmed", "partially_filled", "pending_cancelled",
    "locating",
})

# Broker results that mean "the order now exists at Robinhood" (live-pending
# above, or already terminal-good). execute_decision records these as
# `submitted` so the position they open is agent-owned and the exit engine
# manages it; anything else is an audit `error`. 2026-09-08: RH answered
# "unconfirmed" for five filled buys and they were logged as errors — orphaned
# from every stop rule until repaired by hand.
ACCEPTED_ORDER_STATES = frozenset({"dry_run", "submitted", "confirmed", "filled"}) | _LIVE_ORDER_STATES


def _num(node) -> float | None:
    """Coerce a value (or a {'amount': ...}/nested dict) to float."""
    if node is None:
        return None
    if isinstance(node, dict):
        for k in ("amount", "value", "price", "last_trade_price", "mark_price"):
            if k in node:
                return _num(node[k])
        return None
    try:
        return float(node)
    except (TypeError, ValueError):
        return None


_SPAN_DAYS = {
    "day": 1, "week": 7, "month": 30, "3month": 91, "6month": 182,
    "year": 365, "ytd": 365, "5year": 1826, "10year": 3653, "20year": 7305,
}


def _span_to_start(span: str) -> str:
    """Translate a Robinhood-style span ('5y','5year','3month','90d',...) into
    the RFC3339 UTC `start_time` the agent MCP get_equity_historicals expects."""
    s = str(span or "5year").strip().lower()
    days = _SPAN_DAYS.get(s)
    if days is None:  # parse leading number + unit, e.g. '5y','3mo','90d','2w'
        m = re.match(r"(\d+)\s*([a-z]*)", s)
        n = int(m.group(1)) if m and m.group(1) else 5
        unit = (m.group(2) if m else "y") or "y"
        per = (365 if unit.startswith("y")
               else 30 if unit.startswith("mo") or unit == "m"
               else 7 if unit.startswith("w")
               else 1 if unit.startswith("d") else 365)
        days = n * per
    start = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    return start.strftime("%Y-%m-%dT%H:%M:%SZ")


def _first(d, *keys, default=None):
    if not isinstance(d, dict):
        return default
    for k in keys:
        if d.get(k) is not None:
            return d[k]
    return default


def _rows(data, *keys):
    """Normalize a tool result to a list of dict rows (handles list or
    {results|positions|...: [...]} envelopes)."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in (*keys, "results", "data"):
            v = data.get(k)
            if isinstance(v, list):
                return v
    return []


class RobinhoodBroker:
    def __init__(self, secrets: Secrets, dry_run: bool = True, order_cfg: dict | None = None):
        self.secrets = secrets
        self.dry_run = dry_run
        self.order_cfg = order_cfg or {}
        url = self.order_cfg.get("mcp_url", DEFAULT_MCP_URL)
        tp = str(resolve_token_dir(self.order_cfg, root=ROOT))
        port = int(self.order_cfg.get("oauth_redirect_port", 8765))
        self.conn = McpConnection(url=url, token_dir=tp, redirect_port=port)
        self._connected = False
        # The API server shares one broker across request threads (the
        # dashboard fires account + positions in parallel). login/close/
        # reconnect are serialized on this lock; _gen counts successful logins
        # so a thread whose call died on an OLD connection doesn't tear down
        # the fresh one another thread already built.
        self._auth_lock = threading.RLock()
        self._gen = 0
        self.account_number: str | None = self.order_cfg.get("account_number")
        # Per-cycle read caches: the broker is recreated each run, so these
        # dedupe the within-cycle double reads (positions() is called by run()
        # and by the account_summary fallback; held symbols are quoted by
        # positions() and again for the candidate union).
        self._positions_cache: dict | None = None
        self._price_cache: dict[str, float] = {}
        self._orders_cache: dict | None = None

    # ------------------------------------------------------------------ auth
    def login(self) -> None:
        """Connect/authorize the MCP session and resolve the account number.

        Not needed for dry-run writes (those never touch the network), but run()
        calls it so reads are live."""
        if self._connected:
            return
        with self._auth_lock:
            if self._connected:  # another thread logged in while we waited
                return
            self.conn.connect()
            if not self.account_number:
                self.account_number = self._select_account()
            self._connected = True
            self._gen += 1

    def close(self) -> None:
        with self._auth_lock:
            self.conn.close()
            self._connected = False

    def _connection_generation(self) -> int:
        return self._gen

    def reset_cycle_cache(self) -> None:
        """Drop the per-cycle read caches (positions + quotes).

        The broker is normally recreated each CLI run, so its caches live for one
        cycle. The long-lived API server reuses a single broker, so it calls this
        before a fresh read cycle to avoid serving stale positions/prices."""
        self._positions_cache = None
        self._price_cache = {}
        self._orders_cache = None

    # Order placement is excluded from the reconnect-retry below: a transport
    # death mid-flight is ambiguous (the order may have landed), so a blind
    # retry risks a double order. Reads/reviews are idempotent and safe.
    _NO_RETRY_TOOLS = frozenset({"place_equity_order", "place_option_order"})

    # Backoff schedule for server-side RATE_LIMITED tool errors (seen when the
    # nightly autopull sweeps tradability/quotes in bulk). Reads only.
    _RATE_LIMIT_DELAYS = (2.0, 8.0, 20.0)

    def _call(self, name: str, args: dict | None = None, _retried: bool = False,
              _rl_attempt: int = 0):
        """Invoke a tool and unwrap the Robinhood {data, guide} envelope.

        Self-healing: the long-lived API server keeps one broker, and the MCP
        session can die under it (server-side drop / cancelled stream). On a
        transport failure — anything that is NOT a tool-reported error — tear
        down, reconnect, and retry ONCE (never for order placement). A
        RATE_LIMITED tool error backs off and retries per _RATE_LIMIT_DELAYS
        (again never for order placement)."""
        gen = self._gen
        try:
            res = self.conn.call(name, args or {})
        except (Exception, asyncio.CancelledError) as e:
            tool_err = isinstance(e, RuntimeError) and str(e).startswith("MCP tool error")
            if (tool_err and "RATE_LIMITED" in str(e)
                    and name not in self._NO_RETRY_TOOLS
                    and _rl_attempt < len(self._RATE_LIMIT_DELAYS)):
                delay = self._RATE_LIMIT_DELAYS[_rl_attempt]
                log.warning("RH rate-limited on %s; retry %d in %.0fs",
                            name, _rl_attempt + 1, delay)
                time.sleep(delay)
                return self._call(name, args, _retried=_retried,
                                  _rl_attempt=_rl_attempt + 1)
            if tool_err or _retried or name in self._NO_RETRY_TOOLS:
                raise
            log.warning("MCP call %s died (%s: %s); reconnecting once",
                        name, type(e).__name__, e)
            self._reconnect(gen)
            return self._call(name, args, _retried=True)
        if isinstance(res, dict) and "data" in res and "guide" in res:
            return res["data"]
        return res

    def _reconnect(self, gen: int | None = None) -> None:
        """Drop the (possibly wedged) connection and log in again. `gen` is
        the generation the failed call ran on: if another thread has already
        replaced that connection, keep theirs instead of tearing it down."""
        with self._auth_lock:
            if gen is not None and gen != self._gen:
                return
            try:
                self.conn.close()
            except Exception:
                pass
            self._connected = False
            self.login()

    def _select_account(self) -> str | None:
        accts = _rows(self._call("get_accounts", {}), "accounts")
        if not accts:
            raise RuntimeError("get_accounts returned no brokerage accounts")
        # Prefer an account explicitly enabled for agentic trading.
        for a in accts:
            if _first(a, "agentic_allowed", "agentic", "agent_enabled") in (True, "true"):
                num = _first(a, "account_number", "number", "account")
                if num:
                    return str(num)
        num = _first(accts[0], "account_number", "number", "account")
        if not num:
            raise RuntimeError(f"could not find account_number in: {accts[0]}")
        return str(num)

    def _require_conn(self) -> None:
        if not self._connected:
            self.login()

    # ------------------------------------------------------------------ reads
    def account_summary(self) -> dict:
        """{'portfolio_value', 'buying_power'} in USD."""
        self._require_conn()
        d = self._call("get_portfolio", {"account_number": self.account_number})
        bp = pv = None
        if isinstance(d, dict):
            pv = _num(_first(d, "total_value", "portfolio_value", "total_market_value",
                             "equity_value"))
            bp_node = d.get("buying_power")  # nested {buying_power: "..."}
            if isinstance(bp_node, dict):
                bp = _num(_first(bp_node, "buying_power", "unleveraged_buying_power"))
            else:
                bp = _num(bp_node)
            if bp is None:
                bp = _num(_first(d, "cash", "cash_available_for_trading"))
        if pv is None:
            holdings = self.positions()
            pv = sum(p["equity"] for p in holdings.values()) + (bp or 0)
        return {"portfolio_value": float(pv or 0), "buying_power": float(bp or 0)}

    def positions(self) -> dict:
        """ticker -> {quantity, price, average_buy_price, equity}.

        get_equity_positions yields qty + average cost; prices are filled from
        get_equity_quotes so equity is mark-to-market."""
        if self._positions_cache is not None:
            return self._positions_cache
        self._require_conn()
        rows: list = []
        cursor = None
        for _ in range(20):  # bounded pagination
            args = {"account_number": self.account_number}
            if cursor:
                args["cursor"] = cursor
            data = self._call("get_equity_positions", args)
            rows += _rows(data, "positions")
            cursor = _first(data if isinstance(data, dict) else {}, "next", "cursor",
                            "next_cursor")
            if not cursor:
                break

        out: dict[str, dict] = {}
        for info in rows:
            if not isinstance(info, dict):
                continue
            tkr = _first(info, "symbol", "ticker", "instrument_symbol")
            qty = _num(_first(info, "quantity", "shares", "qty"))
            if not tkr or not qty:
                continue
            avg = _num(_first(info, "average_buy_price", "average_cost", "avg_cost",
                              "cost_basis_per_share")) or 0.0
            out[str(tkr).upper()] = {
                "quantity": float(qty), "price": 0.0,
                "average_buy_price": float(avg), "equity": 0.0,
            }
        if out:
            prices = self.latest_prices(list(out))
            for t, p in out.items():
                px = prices.get(t) or p["average_buy_price"]
                p["price"] = float(px)
                p["equity"] = float(px * p["quantity"])
        self._positions_cache = out
        return out

    def open_orders(self) -> dict:
        """ticker -> {side, state, notional_usd, quantity, order_id, created_at}
        for every LIVE (unfilled) equity order in Robinhood's queue.

        Feeds the guardrail double-buy dedup: a ticker already queued must not be
        re-bought. Best-effort — any failure logs and returns {} so a queue-read
        hiccup can never sink the propose cycle (guardrails then behave as before).
        Multiple live orders on one ticker collapse to one entry: notionals sum,
        the newest order's state/side/id win (the rule needs existence + size)."""
        if self._orders_cache is not None:
            return self._orders_cache
        try:
            self._require_conn()
            rows: list = []
            cursor = None
            for _ in range(20):  # bounded pagination, same as positions()
                args = {"account_number": self.account_number}
                if cursor:
                    args["cursor"] = cursor
                data = self._call("get_equity_orders", args)
                rows += _rows(data, "orders")
                cursor = _first(data if isinstance(data, dict) else {}, "next",
                                "cursor", "next_cursor")
                if not cursor:
                    break

            out: dict[str, dict] = {}
            for info in rows:
                if not isinstance(info, dict):
                    continue
                state = _first(info, "state", "status")
                if str(state or "").lower() not in _LIVE_ORDER_STATES:
                    continue
                tkr = _first(info, "symbol", "ticker", "instrument_symbol")
                if not tkr:
                    continue
                tkr = str(tkr).upper()
                qty = _num(_first(info, "quantity", "shares", "qty"))
                # notional: prefer the dollar-based order amount; else qty*price
                # off the order's own average/limit price; else unknown (None).
                notional = _num(_first(info, "dollar_based_amount", "dollar_amount"))
                if notional is None:
                    px = _num(_first(info, "average_price", "price", "limit_price",
                                     "executed_price"))
                    if qty is not None and px is not None:
                        notional = qty * px
                entry = {
                    "side": (str(_first(info, "side", "order_side") or "").lower() or None),
                    "state": state,
                    "notional_usd": notional,
                    "quantity": qty,
                    "order_id": _first(info, "id", "order_id", "ref_id"),
                    "created_at": _first(info, "created_at", "created", "updated_at",
                                         "last_transaction_at"),
                }
                prev = out.get(tkr)
                if prev is None:
                    out[tkr] = entry
                    continue
                # sum notionals across all live orders on the ticker
                if notional is not None:
                    prev["notional_usd"] = (prev["notional_usd"] or 0.0) + notional
                # keep the newest order's state/side/id (created_at is ISO8601 →
                # lexicographic compare; a missing timestamp never wins)
                if str(entry["created_at"] or "") > str(prev["created_at"] or ""):
                    for k in ("side", "state", "order_id", "created_at", "quantity"):
                        prev[k] = entry[k]
            self._orders_cache = out
            return out
        except Exception as e:
            log.warning("open_orders read failed (%s: %s); treating queue as empty",
                        type(e).__name__, e)
            return {}

    # Equity vs option order payloads name the underlying differently.
    _EQUITY_SYMBOL_KEYS = ("symbol", "ticker", "instrument_symbol")
    _OPTION_SYMBOL_KEYS = ("chain_symbol", "symbol", "underlying_symbol")

    def orders_by_id(self, order_ids: list[str]) -> dict[str, dict]:
        """order_id -> {state, average_price, quantity, filled_quantity, symbol,
        side, updated_at} for the requested EQUITY orders.

        The broker half of fill sync (src/execution/fills.py): a READ that walks
        get_equity_orders with the same bounded pagination open_orders() uses and
        keeps only the ids asked for. Best-effort — any failure logs and returns
        {} so an audit-only sync can never disturb the cycle that called it."""
        want = {str(i) for i in order_ids if i}
        if not want:
            return {}
        try:
            self._require_conn()
            return self._walk_orders("get_equity_orders", want, self._EQUITY_SYMBOL_KEYS)
        except Exception as e:
            log.warning("orders_by_id read failed (%s: %s); no fills synced",
                        type(e).__name__, e)
            return {}

    def option_orders_by_id(self, order_ids: list[str]) -> dict[str, dict]:
        """Same as orders_by_id over get_option_orders (put fills).

        Returns {} when the server's discovered tool surface has no
        get_option_orders — an option-order read the account can't make must
        degrade to "unknown", never to an error."""
        want = {str(i) for i in order_ids if i}
        if not want:
            return {}
        try:
            self._require_conn()
            tools = getattr(self.conn, "tools", None)
            if tools is not None and "get_option_orders" not in tools:
                log.info("get_option_orders not in the tool surface; skipping option fills")
                return {}
            return self._walk_orders("get_option_orders", want, self._OPTION_SYMBOL_KEYS)
        except Exception as e:
            log.warning("option_orders_by_id read failed (%s: %s); no fills synced",
                        type(e).__name__, e)
            return {}

    def _walk_orders(self, tool: str, want: set[str], symbol_keys) -> dict[str, dict]:
        """Page through an order-history tool until every wanted id is found
        (or the pages run out). Read-only; parsed defensively like open_orders."""
        out: dict[str, dict] = {}
        cursor = None
        for _ in range(20):  # bounded pagination, same as open_orders()
            args = {"account_number": self.account_number}
            if cursor:
                args["cursor"] = cursor
            data = self._call(tool, args)
            for info in _rows(data, "orders"):
                if not isinstance(info, dict):
                    continue
                oid = _first(info, "id", "order_id", "ref_id")
                if oid is None or str(oid) not in want:
                    continue
                out[str(oid)] = {
                    "state": _first(info, "state", "status"),
                    "average_price": _num(_first(info, "average_price", "executed_price",
                                                 "price", "limit_price")),
                    # Cumulative/filled quantity first: plain `quantity` is the
                    # ORDERED size, which overstates a partial fill.
                    "quantity": _num(_first(info, "cumulative_quantity", "filled_quantity",
                                            "executed_quantity", "quantity", "shares", "qty")),
                    # STRICTLY what the broker says executed — no fallback to the
                    # ordered size. `None` means "the payload didn't say", which
                    # fill sync must treat as unknown, not as zero (a cancelled
                    # order with shares already bought is a live position).
                    "filled_quantity": _num(_first(info, "cumulative_quantity",
                                                   "filled_quantity", "executed_quantity")),
                    "symbol": (str(_first(info, *symbol_keys) or "").upper() or None),
                    "side": (str(_first(info, "side", "order_side") or "").lower() or None),
                    "updated_at": _first(info, "updated_at", "last_transaction_at",
                                         "updated", "created_at"),
                }
            if len(out) >= len(want):
                break
            cursor = _first(data if isinstance(data, dict) else {}, "next", "cursor",
                            "next_cursor")
            if not cursor:
                break
        return out

    def latest_prices(self, symbols: list[str]) -> dict:
        if not symbols:
            return {}
        self._require_conn()
        want = [str(s).upper() for s in symbols]
        # Only quote symbols not already fetched this cycle (held names are
        # quoted by positions() and would otherwise be re-quoted for the union).
        missing = [s for s in dict.fromkeys(want) if s not in self._price_cache]
        if missing:
            data = self._call("get_equity_quotes", {"symbols": missing})
            for row in _rows(data, "quotes"):
                if not isinstance(row, dict):
                    continue
                q = row.get("quote", row)  # quotes nest under "quote"
                s = _first(q, "symbol", "ticker")
                px = _num(_first(q, "last_trade_price", "last_non_reg_trade_price",
                                 "price", "mark_price", "ask_price", "bid_price"))
                if s and px is not None:
                    self._price_cache[str(s).upper()] = float(px)
        return {s: self._price_cache[s] for s in want if s in self._price_cache}

    def sectors(self, symbols: list[str]) -> dict:
        """ticker -> sector string, via get_equity_fundamentals (best-effort).

        Used only to contextualize signals (committee relevance, legislation
        tilt), never to place orders, so any failure returns a partial/empty map
        and the caller degrades to no sector context. Chunked to keep request
        sizes bounded; the whole thing is wrapped defensively."""
        if not symbols:
            return {}
        self._require_conn()
        want = list(dict.fromkeys(str(s).upper() for s in symbols))
        out: dict[str, str] = {}
        for i in range(0, len(want), _FUNDAMENTALS_CHUNK):  # bounded chunks
            chunk = want[i:i + _FUNDAMENTALS_CHUNK]
            try:
                data = self._call("get_equity_fundamentals", {"symbols": chunk})
            except Exception as e:
                log.warning("get_equity_fundamentals failed for %d symbols: %s", len(chunk), e)
                continue
            for row in _rows(data, "fundamentals", "results"):
                if not isinstance(row, dict):
                    continue
                s = _first(row, "symbol", "ticker", "instrument_symbol")
                sec = _first(row, "sector", "sector_name", "sectorName", "industry")
                if s and sec:
                    out[str(s).upper()] = str(sec)
        return out

    def fundamentals(self, symbols: list[str]) -> dict:
        """ticker -> rich fundamentals dict for the reference dataset.

        Superset of sectors(): name/sector/industry/market_cap/num_employees/
        pe_ratio/average_volume. Read-only, chunked, defensively parsed; a failed
        chunk is skipped so a partial map still comes back (best-effort)."""
        if not symbols:
            return {}
        self._require_conn()
        want = list(dict.fromkeys(str(s).upper() for s in symbols))
        out: dict[str, dict] = {}
        for i in range(0, len(want), _FUNDAMENTALS_CHUNK):
            chunk = want[i:i + _FUNDAMENTALS_CHUNK]
            try:
                data = self._call("get_equity_fundamentals", {"symbols": chunk})
            except Exception as e:
                log.warning("get_equity_fundamentals failed for %d symbols: %s", len(chunk), e)
                continue
            for row in _rows(data, "fundamentals", "results"):
                if not isinstance(row, dict):
                    continue
                s = _first(row, "symbol", "ticker", "instrument_symbol")
                if not s:
                    continue
                out[str(s).upper()] = {
                    "name": _first(row, "name", "company_name", "instrument_name"),
                    "sector": _first(row, "sector", "sector_name", "sectorName"),
                    "industry": _first(row, "industry", "industry_name"),
                    "market_cap": _num(_first(row, "market_cap", "marketCap")),
                    "num_employees": _num(_first(row, "num_employees",
                                                 "number_of_employees", "employees")),
                    "pe_ratio": _num(_first(row, "pe_ratio", "peRatio", "pe")),
                    "average_volume": _num(_first(row, "average_volume",
                                                  "average_volume_2_weeks", "volume")),
                    # company profile (live-only; not persisted to the KB) — used
                    # by the /api/security tooltip for "main service or product".
                    "description": _first(row, "description", "long_description"),
                    "ceo": _first(row, "ceo"),
                    "headquarters_city": _first(row, "headquarters_city", "hq_city"),
                    "headquarters_state": _first(row, "headquarters_state", "hq_state"),
                    "year_founded": _first(row, "year_founded", "founded"),
                }
        return out

    def news(self, symbol: str, limit: int = 10) -> list[dict]:
        """Recent articles for one symbol via get_equity_news (read-only,
        best-effort). Each row: title/url/source/published_at/summary."""
        self._require_conn()
        try:
            data = self._call("get_equity_news", {"symbol": str(symbol).upper(),
                                                  "limit": int(limit)})
        except Exception as e:
            log.warning("get_equity_news failed for %s: %s", symbol, e)
            return []
        out: list[dict] = []
        for row in _rows(data, "news", "articles", "results"):
            if not isinstance(row, dict):
                continue
            out.append({
                "title": _first(row, "title", "headline"),
                "url": _first(row, "url", "link"),
                "source": _first(row, "source", "publisher", "site"),
                "published_at": _first(row, "published_at", "published", "date", "updated_at"),
                "summary": _first(row, "summary", "preview_text", "description"),
            })
        return out[: int(limit)]

    def tradability(self, symbols: list[str]) -> dict:
        """ticker -> bool tradable on Robinhood (best-effort, chunked)."""
        if not symbols:
            return {}
        self._require_conn()
        want = list(dict.fromkeys(str(s).upper() for s in symbols))
        out: dict[str, bool] = {}
        for i in range(0, len(want), _FUNDAMENTALS_CHUNK):
            chunk = want[i:i + _FUNDAMENTALS_CHUNK]
            try:
                data = self._call("get_equity_tradability",
                                  {"symbols": chunk, "account_number": self.account_number})
            except Exception as e:
                log.warning("get_equity_tradability failed for %d symbols: %s", len(chunk), e)
                continue
            for row in _rows(data, "tradability", "results"):
                if not isinstance(row, dict):
                    continue
                s = _first(row, "symbol", "ticker")
                tr = _first(row, "tradable", "tradeable", "can_trade", "tradability")
                if s:
                    out[str(s).upper()] = tr in (True, "true", "tradable", "active")
        return out

    def historicals(self, symbol: str, span: str = "5year", interval: str = "day") -> list:
        """Raw OHLCV bars for one symbol via get_equity_historicals.

        Returns the raw bar dicts (caller parses defensively, see
        src/dataset/prices.py) so the RH response shape stays testable offline.
        Handles both a flat bar list and a per-symbol {historicals:[...]} envelope.

        The agent MCP tool takes an explicit `start_time` range (not a `span`);
        we translate `span` -> a start_time and pass a valid bar `interval`."""
        self._require_conn()
        try:
            data = self._call("get_equity_historicals",
                              {"symbols": [str(symbol).upper()], "interval": interval,
                               "start_time": _span_to_start(span)})
        except Exception as e:
            log.warning("get_equity_historicals failed for %s: %s", symbol, e)
            return []
        bars: list = []
        for r in _rows(data, "historicals", "results"):
            if isinstance(r, dict) and isinstance(r.get("bars"), list):
                bars += r["bars"]  # agent MCP: results[].bars
            elif isinstance(r, dict) and isinstance(r.get("historicals"), list):
                bars += r["historicals"]
            elif isinstance(r, dict):
                bars.append(r)
        return bars

    def historicals_batch(self, symbols, span: str = "5year",
                          interval: str = "day") -> dict[str, list]:
        """Raw OHLCV bars for up to 10 symbols in ONE get_equity_historicals call.

        The agent MCP tool accepts up to 10 symbols and returns one results[]
        envelope per symbol, so a batch is 1 throttled call for N symbols. Returns
        {SYMBOL -> [bar dicts]} (parse each with src/dataset/prices.prices_frame);
        symbols the server omits simply won't appear in the map."""
        self._require_conn()
        syms = [str(s).upper().strip() for s in symbols if str(s).strip()][:10]
        if not syms:
            return {}
        try:
            data = self._call("get_equity_historicals",
                              {"symbols": syms, "interval": interval,
                               "start_time": _span_to_start(span)})
        except Exception as e:
            log.warning("get_equity_historicals batch failed for %s: %s", syms, e)
            return {}
        out: dict[str, list] = {}
        for r in _rows(data, "historicals", "results"):
            if not isinstance(r, dict):
                continue
            sym = str(_first(r, "symbol", "ticker") or "").upper().strip()
            if not sym:
                continue
            bars = r.get("bars") if isinstance(r.get("bars"), list) else (
                r.get("historicals") if isinstance(r.get("historicals"), list) else None)
            if bars is not None:
                out.setdefault(sym, []).extend(bars)
        return out

    # ------------------------------------------------------------------ options (reads)
    def option_positions(self) -> dict:
        """option_id -> {symbol, type(long|short), option_type, quantity,
        average_price (per contract), expiration, option_id}. Open positions
        only (nonzero). Read-only, best-effort."""
        self._require_conn()
        try:
            data = self._call("get_option_positions",
                              {"account_number": self.account_number, "nonzero": True})
        except Exception as e:
            log.warning("get_option_positions failed: %s", e)
            return {}
        out: dict[str, dict] = {}
        for row in _rows(data, "positions", "results"):
            if not isinstance(row, dict):
                continue
            oid = _first(row, "option_id", "option", "instrument_id", "id")
            if not oid:
                continue
            oid = str(oid).rsplit("/", 1)[-1] if "/" in str(oid) else str(oid)
            out[oid] = {
                "option_id": oid,
                "symbol": str(_first(row, "chain_symbol", "symbol") or "").upper(),
                "type": _first(row, "type", "position_type"),
                "option_type": _first(row, "option_type"),
                "quantity": _num(_first(row, "quantity")) or 0.0,
                "average_price": _num(_first(row, "average_price", "average_open_price")),
                "expiration": _first(row, "expiration_date", "expiration"),
                "raw": row,
            }
        return out

    def option_chain(self, symbol: str) -> dict | None:
        """First chain for `symbol` that can open positions: {id, expirations, multiplier}."""
        self._require_conn()
        try:
            data = self._call("get_option_chains", {"underlying_symbol": str(symbol).upper()})
        except Exception as e:
            log.warning("get_option_chains failed for %s: %s", symbol, e)
            return None
        for row in _rows(data, "chains", "results"):
            if not isinstance(row, dict) or row.get("can_open_position") is False:
                continue
            exps = sorted(str(x) for x in (row.get("expiration_dates") or []))
            return {"id": row.get("id"), "symbol": str(_first(row, "symbol") or symbol).upper(),
                    "expirations": exps,
                    "multiplier": _num(_first(row, "trade_value_multiplier")) or 100.0}
        return None

    def option_instruments(self, chain_id: str, expiration: str, opt_type: str = "put") -> list[dict]:
        """Tradable contracts for one chain/expiry/type, sorted by strike."""
        self._require_conn()
        try:
            data = self._call("get_option_instruments",
                              {"chain_id": chain_id, "expiration_dates": expiration, "type": opt_type})
        except Exception as e:
            log.warning("get_option_instruments failed for %s %s: %s", chain_id, expiration, e)
            return []
        out = []
        for row in _rows(data, "instruments", "results"):
            if not isinstance(row, dict):
                continue
            if row.get("state", "active") != "active" or row.get("tradability", "tradable") != "tradable":
                continue
            strike = _num(_first(row, "strike_price", "strike"))
            if strike is None:
                continue
            out.append({"id": row.get("id"), "strike": strike,
                        "expiration": _first(row, "expiration_date", "expiration"),
                        "type": row.get("type", opt_type), "tradable": True})
        return sorted(out, key=lambda r: r["strike"])

    def option_quotes(self, ids: list[str]) -> dict:
        """instrument id -> {ask, bid, mark, delta, iv, open_interest, volume, updated_at}."""
        ids = [str(i) for i in ids if i]
        if not ids:
            return {}
        self._require_conn()
        try:
            data = self._call("get_option_quotes", {"instrument_ids": ids})
        except Exception as e:
            log.warning("get_option_quotes failed: %s", e)
            return {}
        out: dict[str, dict] = {}
        for row in _rows(data, "results", "quotes"):
            if not isinstance(row, dict):
                continue
            q = row.get("quote") if isinstance(row.get("quote"), dict) else row
            iid = _first(q, "instrument_id", "id")
            if not iid:
                continue
            out[str(iid)] = {
                "ask": _num(_first(q, "ask_price", "ask")) or 0.0,
                "bid": _num(_first(q, "bid_price", "bid")) or 0.0,
                "mark": _num(_first(q, "mark_price", "adjusted_mark_price", "mark")) or 0.0,
                "delta": _num(_first(q, "delta")),
                "iv": _num(_first(q, "implied_volatility")),
                "open_interest": _num(_first(q, "open_interest")) or 0,
                "volume": _num(_first(q, "volume")) or 0,
                "updated_at": _first(q, "updated_at"),
            }
        return out

    def find_put(self, symbol: str, spot: float, min_dte: int = 30, moneyness: float = 0.97,
                 today=None) -> dict | None:
        """The put a study's short view maps to: first expiry >= min_dte days
        out, highest strike at or below spot*moneyness (nearest if none), with
        its live quote. None when the chain/expiry/quote is unavailable."""
        today = today or dt.date.today()
        chain = self.option_chain(symbol)
        if not chain or not chain.get("expirations"):
            return None
        target_day = today + dt.timedelta(days=int(min_dte))
        expiry = next((e for e in chain["expirations"]
                       if dt.date.fromisoformat(e[:10]) >= target_day), None)
        if not expiry:
            return None
        instr = self.option_instruments(chain["id"], expiry, "put")
        if not instr:
            return None
        cap = float(spot) * float(moneyness)
        below = [i for i in instr if i["strike"] <= cap]
        pick = below[-1] if below else min(instr, key=lambda i: abs(i["strike"] - cap))
        q = self.option_quotes([pick["id"]]).get(pick["id"]) or {}
        dte = (dt.date.fromisoformat(expiry[:10]) - today).days
        return {"option_id": pick["id"], "symbol": str(symbol).upper(), "strike": pick["strike"],
                "expiration": expiry, "dte": dte, "multiplier": chain.get("multiplier") or 100.0,
                "ask": q.get("ask", 0.0), "bid": q.get("bid", 0.0), "mark": q.get("mark", 0.0),
                "delta": q.get("delta"), "iv": q.get("iv"),
                "open_interest": q.get("open_interest", 0), "volume": q.get("volume", 0)}

    # ------------------------------------------------------------------ options (writes)
    def buy_put(self, symbol: str, option_id: str, contracts: int, limit_price: float) -> dict:
        """Buy-to-open a single-leg put, limit at `limit_price` (the ask). Dry-run
        returns the intended order; live reviews then places with a ref_id."""
        contracts = int(contracts)
        if self.dry_run:
            return {"status": "dry_run", "id": None, "ticker": symbol, "option_id": option_id,
                    "contracts": contracts, "limit_price": round(float(limit_price), 2)}
        self._require_conn()
        return self._submit_option(symbol, option_id, "buy", "open", contracts, limit_price)

    def close_option(self, symbol: str, option_id: str, contracts: int, limit_price: float) -> dict:
        """Sell-to-close a held long option, limit at `limit_price`."""
        contracts = int(contracts)
        if self.dry_run:
            return {"status": "dry_run", "id": None, "ticker": symbol, "option_id": option_id,
                    "contracts": contracts, "limit_price": round(float(limit_price), 2)}
        self._require_conn()
        return self._submit_option(symbol, option_id, "sell", "close", contracts, limit_price)

    def _submit_option(self, symbol: str, option_id: str, side: str, effect: str,
                       contracts: int, limit_price: float) -> dict:
        import uuid
        args: dict = {
            "account_number": self.account_number,
            "legs": [{"option_id": option_id, "side": side, "position_effect": effect,
                      "ratio_quantity": 1}],
            "quantity": str(int(contracts)),
            "type": "limit",
            "price": f"{float(limit_price):.2f}",
            "time_in_force": "gfd",
            "market_hours": "regular_hours",
        }
        # Review is MANDATORY for options (pre-trade alerts only surface there);
        # a review failure aborts — unlike equities, where it is advisory.
        try:
            rev = self._call("review_option_order",
                             {**args, "chain_symbol": str(symbol).upper(), "underlying_type": "equity"})
            checks = _first(rev if isinstance(rev, dict) else {}, "order_checks", default={})
            if checks:
                log.warning("option review %s %s %s alert (advisory): %s", side, effect, symbol, checks)
            else:
                log.info("option review %s %s %s clean", side, effect, symbol)
        except Exception as e:
            log.error("review_option_order failed for %s: %s — NOT placing", symbol, e)
            return {"status": "error", "id": None, "reason": f"review failed: {e}"[:300]}
        res = self._call("place_option_order", {**args, "ref_id": str(uuid.uuid4())})
        return self._parse_order_result(res)

    # ------------------------------------------------------------------ writes
    def place_buy(self, ticker: str, usd: float) -> dict:
        usd = round(float(usd), 2)
        if self.dry_run:
            return {"status": "dry_run", "id": None, "ticker": ticker, "usd": usd}
        self._require_conn()
        return self._submit("buy", ticker, dollar_amount=usd)

    def place_sell(self, ticker: str, quantity: float) -> dict:
        quantity = round(float(quantity), 6)
        if self.dry_run:
            return {"status": "dry_run", "id": None, "ticker": ticker, "quantity": quantity}
        self._require_conn()
        return self._submit("sell", ticker, quantity=quantity)

    def _submit(self, side: str, ticker: str, dollar_amount: float | None = None,
                quantity: float | None = None) -> dict:
        """Place a real equity order via place_equity_order. Numeric fields are
        sent as strings per the server schema. If review_before_order is set, a
        review_equity_order simulation runs first and a blocking alert aborts."""
        args: dict = {
            "account_number": self.account_number,
            "symbol": ticker,
            "side": side,
            "type": "market",
            "time_in_force": self.order_cfg.get("time_in_force", "gfd"),
            "market_hours": self.order_cfg.get("market_hours", "regular_hours"),
        }
        if dollar_amount is not None:
            args["dollar_amount"] = f"{dollar_amount:.2f}"
        if quantity is not None:
            args["quantity"] = f"{quantity:.6f}"

        if self.order_cfg.get("review_before_order", True):
            try:
                rev = self._call("review_equity_order", args)
                # Broker pre-trade alerts surface in order_checks ({} == clean).
                # Advisory-only: alerts are LOGGED but never block the order (real
                # position/spend limits live in src/risk/guardrails.py).
                checks = _first(rev if isinstance(rev, dict) else {}, "order_checks",
                                default={})
                if checks:
                    log.warning("review %s %s alert (advisory, not blocking): %s",
                                side, ticker, checks)
                else:
                    log.info("review %s %s clean", side, ticker)
            except Exception as e:
                log.warning("review_equity_order failed (%s); proceeding to place", e)

        res = self._call("place_equity_order", args)
        return self._parse_order_result(res)

    @staticmethod
    def _parse_order_result(res) -> dict:
        if isinstance(res, list) and res:
            res = res[0]
        if not isinstance(res, dict):
            return {"status": "submitted", "id": None, "raw": res}
        # place_equity_order nests the order under "order"; hoist it so id/state
        # extraction below sees the real fields (a flat dict passes through).
        if isinstance(res.get("order"), dict):
            detail = _first(res, "detail", "error", "message", "reject_reason")
            res = {**res["order"], **({"detail": detail} if detail else {})}
        oid = _first(res, "id", "order_id", "ref_id")
        state = _first(res, "state", "status")
        detail = _first(res, "detail", "error", "message", "reject_reason")
        if oid:
            return {"status": state or "submitted", "id": oid, "raw": res}
        if detail:
            return {"status": "error", "id": None, "reason": str(detail), "raw": res}
        return {"status": state or "submitted", "id": None, "raw": res}

"""Parse human `--key value` CLI flags into a parameterized SQLite WHERE clause.

WHY this shape:
- The inspect CLI is read-only, but a filter still concatenates user input into
  SQL. To make injection structurally impossible, **values are NEVER interpolated**
  — every value binds as a `?` placeholder and travels back in the `params` list.
- The set of filterable keys is whitelisted FROM THE SCHEMA (`TABLES`), so a typo
  or a hostile key can't reach an unknown/sensitive column: an unknown key raises
  `FilterError` that lists exactly what's allowed.
- Column TYPE (numeric / date / text) is inferred from the column NAME, which
  decides how the value string is parsed (operators `> >= < <= =`, `a..b` ranges,
  text `LIKE %v%`). Numbers bind as numbers; dates bind as ISO strings (ISO sorts
  lexically, so string compares are correct).
"""
from __future__ import annotations

from src.storage.dataset_db import TABLES


class FilterError(ValueError):
    """Bad filter key/value — message names the allowed keys."""


# Each table's primary date column — what the virtual `since`/`until` keys map to.
# A table absent here has no date column, so since/until are not offered/allowed.
PRIMARY_DATE_COLUMN: dict[str, str] = {
    "trades": "txn_date",
    "security_prices": "date",
    "gov_contracts": "date",
    "lobbying": "date",
    "security_sentiment": "date",
    "member_holdings": "as_of",
    "member_interactions": "date",
    "member_contacts": "last_seen",
    "principal_trades": "date",
    "principal_mentions": "date",
    "members": "term_start",
    "securities": "updated_at",
    "ingest_log": "run_at",
}

# Keyword set that marks a column NUMERIC. A column is numeric if its name equals
# or contains any of these. `raw_amount` is deliberately TEXT (free-form like
# "$1,001 - $15,000"), so it is excluded below despite containing "amount".
_NUMERIC_KEYWORDS = frozenset({
    "amount", "amount_min", "amount_max", "value", "value_usd", "market_cap",
    "cap", "shares", "pe_ratio", "pe", "num_employees", "volume", "avg_volume_1y",
    "open", "high", "low", "close", "sentiment", "signed_value", "net_worth",
    "years_serving", "interaction_count", "disclosure_lag_days",
})

# Columns that are DATE despite not ending in `_date`.
_DATE_NAMES = frozenset({
    "as_of", "first_seen", "last_seen", "birthday", "term_start",
    "first_elected", "updated_at", "run_at",
})

# Hidden from filtering: surrogate/identity columns the user never queries on.
_HIDDEN = frozenset({"id", "uid"})

_COMPARATORS = (">=", "<=", ">", "<", "=")  # longest-first so `>=` beats `>`


def _table_columns(table: str) -> list[str]:
    spec = TABLES.get(table)
    if spec is None:
        raise FilterError(f"unknown table {table!r}; choose one of: {', '.join(TABLES)}")
    return list(spec["columns"])


def allowed_keys(table: str) -> list[str]:
    """Filterable column keys for `table` (its columns minus 'id' and 'uid'),
    plus the virtual keys 'since' and 'until' when the table has a date column."""
    keys = [c for c in _table_columns(table) if c not in _HIDDEN]
    if table in PRIMARY_DATE_COLUMN:
        keys += ["since", "until"]
    return keys


def _coltype(col: str) -> str:
    """Infer 'numeric' / 'date' / 'text' from a column name. raw_amount -> text."""
    if col == "raw_amount":
        return "text"
    if col == "date" or col.endswith("_date") or col in _DATE_NAMES:
        return "date"
    # Match the full name or any underscore-delimited TOKEN against the keyword
    # set. Token (not raw substring) matching avoids greedy false positives like
    # `txn_type`/`counterparty_type` tripping on the `pe` keyword.
    tokens = set(col.split("_"))
    if col in _NUMERIC_KEYWORDS or tokens & _NUMERIC_KEYWORDS:
        return "numeric"
    return "text"


def _as_number(s: str):
    """Cast a numeric-value string to int when it looks integral, else float."""
    s = s.strip()
    try:
        return int(s)
    except ValueError:
        try:
            return float(s)
        except ValueError:
            raise FilterError(f"expected a number, got {s!r}")


def _cond_scalar_or_range(col: str, coltype: str, raw: str) -> tuple[str, list]:
    """Build a condition for a numeric/date column from its operator-bearing value."""
    qcol = f'"{col}"'
    cast = _as_number if coltype == "numeric" else (lambda x: x.strip())

    # Range `a..b` (inclusive). Checked before bare `=` so `a..b` isn't a scalar.
    if ".." in raw:
        lo, hi = raw.split("..", 1)
        return f"{qcol} >= ? AND {qcol} <= ?", [cast(lo), cast(hi)]

    for op in _COMPARATORS:
        if raw.startswith(op):
            sql_op = "=" if op == "=" else op
            return f"{qcol} {sql_op} ?", [cast(raw[len(op):])]

    # Bare value -> equality.
    return f"{qcol} = ?", [cast(raw)]


def _cond_text(col: str, raw: str) -> tuple[str, list]:
    """Text column: leading `=` means exact (case-insensitive), else contains."""
    qcol = f'"{col}"'
    if raw.startswith("="):
        return f"{qcol} = ? COLLATE NOCASE", [raw[1:]]
    return f"{qcol} LIKE ? COLLATE NOCASE", [f"%{raw}%"]


def build_where(table: str, filters: dict[str, str]) -> tuple[str, list]:
    """Return (clause, params). `clause` is a bare SQL condition with NO leading
    'WHERE' (empty string '' if `filters` is empty). `params` is the list of bind
    values, one or two per filter. Conditions are AND-joined. Every value is bound
    as a '?' placeholder — never interpolate values into SQL."""
    columns = _table_columns(table)  # also validates the table exists
    if not filters:
        return "", []

    allowed = allowed_keys(table)
    date_col = PRIMARY_DATE_COLUMN.get(table)

    conditions: list[str] = []
    params: list = []
    for key, value in filters.items():
        if key not in allowed:
            raise FilterError(
                f"unknown filter {key!r} for table {table!r}; "
                f"allowed: {', '.join(allowed)}"
            )

        if key in ("since", "until"):
            # Guaranteed present: since/until are only in `allowed` when dated.
            qcol = f'"{date_col}"'
            op = ">=" if key == "since" else "<="
            conditions.append(f"{qcol} {op} ?")
            params.append(value.strip())
            continue

        coltype = _coltype(key)
        if coltype == "text":
            cond, p = _cond_text(key, value)
        else:
            cond, p = _cond_scalar_or_range(key, coltype, value)
        conditions.append(cond)
        params.extend(p)

    return " AND ".join(conditions), params

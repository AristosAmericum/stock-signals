# `inspect` — data-inspection CLI over `reference.sqlite`

**Date:** 2026-06-19
**Status:** Design approved, pending implementation plan
**Branch:** `web-service`

## Purpose

A command-line tool for **human inspection** of the reference knowledge base
(`data/reference.sqlite` — 19 tables, ~8.5M price rows, 537 members, 10.4k
securities, 952 trades, 162k interactions). It exists because every generic
SQLite viewer (VisiData, Harlequin, litecli) treats the DB as 19 dumb tables and
knows nothing of the knowledge-base joins (member → trades → contacts → prices,
the sphere-of-interaction graph). That domain glue is the only thing worth
hand-building; everything else is reused.

Three headline capabilities, in the user's words: **smart filtering** and **fuzzy
finding**, packaged as a **CLI** (not a from-scratch TUI).

## Non-goals

- Not a SQL IDE, not a TUI app, not a writer. **Read-only** by construction.
- No new query engine — we own the schema, stdlib `sqlite3` suffices.
- Does not replace `src/api` (the web service) or `src/dataset/build.py` (the
  loader CLI). This is a sibling read-side tool.

## Reuse survey (why we build little)

| Tool | License | Role here |
|------|---------|-----------|
| **rapidfuzz** (already a dep) | MIT | spotlight fuzzy ranking |
| **fzf** (on PATH) | MIT | interactive picker via shell-out (optional, degrades) |
| **rich** (new dep) | MIT | cards/tables rendering + pager |
| stdlib `sqlite3` (FTS5 built in) | — | all queries over our own schema |
| sqlite-utils | Apache2 | *patterns only* (`--json/--csv` output modes); NOT a runtime dep |

VisiData/Harlequin/litecli were evaluated and rejected as the spine: generic, not
domain-aware. VisiData is also GPLv3 (moot since the repo is local-only, but still
avoided as a code dependency). Any of them remains usable ad-hoc against the file.

## Invocation & alias

Canonical: `python -m src.inspect <cmd>` (mirrors `python -m src.dataset.build`).

The user does not want to type `inspect` every time, so a **configurable alias**
is part of the design:

- `config.yaml` gains an `inspect.alias` knob, default **`chk`** (as in "check the
  data").
- `scripts/chk` is shipped as an exec-wrapper (`exec python -m src.inspect "$@"`),
  usable immediately via `./scripts/chk ...` or once its dir is on `PATH`.
- `chk alias` (a subcommand) prints the shell line `alias chk='python -m
  src.inspect'`, with the name pulled from `config.yaml` so changing the knob and
  re-running rebinds. `chk alias --install` appends that line to `~/.zshrc` or
  `~/.bashrc` (detected from `$SHELL`), idempotently (skip if already present).

All examples below use `chk`; `python -m src.inspect` is always equivalent.

## Subcommands

```
chk find <text>              # global spotlight: fuzzy across all anchors -> ranked hits
chk member <name|bioguide>   # member card
chk ticker <sym|name>        # security card
chk sphere <member>          # network view
chk table <name> [filters]   # flat browse ANY of the 19 tables
chk query "<SELECT ...>"     # raw read-only SQL escape hatch
chk alias [--install]        # print/install the configurable shell alias
```

Global flags (apply where meaningful): `--json`, `--csv` (machine output),
`--limit N`, `--pick` (route candidates through fzf), `--db PATH` (default from
config / `data/reference.sqlite`).

### `find` — global spotlight (fuzzy)

Builds a lazy candidate index per run (~11k strings: 537 member names+bioguides,
10.4k security tickers+names, distinct org names from `lobbying`/`donors`, social
handles). Ranks with `rapidfuzz.process.extract` (WRatio) over a normalized
string. Prints typed, ranked hits with a score. A single strong hit (score above a
threshold, clear margin over #2) auto-drills into its card; otherwise lists hits,
and `--pick` routes them through fzf to choose one to drill.

```
$ chk find pelo
member   P000197  Pelosi, Nancy   D-CA   0.97
ticker   PLNT     Planet Fitness         0.61
```

### `member` — member card

Resolve `<name|bioguide>` (fuzzy via the same engine, restricted to members;
ambiguous → picker / candidate list). Card aggregates: identity (party, state,
chamber, district, years), committees (`member_committees`), trades
(`trades`, with disclosure lag), holdings (`member_holdings`), and a sphere
summary (top contacts from `member_contacts`).

### `ticker` — security card

Resolve `<sym|name>` (fuzzy, restricted to securities). Card aggregates:
fundamentals (sector, industry, market_cap, index membership flags), who-in-
Congress traded it (`trades` join `members`), gov contracts (`gov_contracts`),
lobbying (`lobbying`), and a price summary (last close, 52-week range, avg volume)
computed with an **indexed** `WHERE ticker=?` aggregate — never `SELECT *` over the
8.5M-row `security_prices`.

### `sphere` — network view

A member's interaction graph: the `member_contacts` rollup (counterparty,
first_seen/last_seen, interaction_count) plus raw `member_interactions` edges
grouped by `source` (cosponsor / bluesky / lobbying). Surfaces the unvalidated
"orbit leaks before the trade" hypothesis for human eyeballing.

### `table` — flat browse (escape hatch)

`chk table <name> [filters]` lists any of the 19 tables uniformly, with smart
filters + fuzzy + paging. Covers everything the bespoke cards don't.

### `query` — raw SQL

`chk query "<SELECT ...>"` runs arbitrary read-only SQL. Rejects anything that is
not a single `SELECT` (first-token check + reject multiple statements / `;`
chaining / write keywords). Output honors `--json/--csv`.

## Smart filtering

`filters.py` parses `--key value` flags into a **parameterized** WHERE clause:

- Each table has a **whitelist** of filterable columns (prevents injection and
  gives a clear error on a bad key).
- Operators embedded in the value: `--amount '>50000'`, `--amount '<=1000'`,
  `--pe '10..20'` (range). Bare value = equality for numerics, case-insensitive
  `LIKE %v%` for text. `--since 2024-01` / `--until 2024-12` map to a date range on
  the table's primary date column.
- Filters compose with AND. All values bind as `?` params — no string
  interpolation into SQL.

```
$ chk trades --ticker NVDA --txn buy --amount '>50000' --since 2024-01
$ chk members --party D --chamber S --state CA
```

(`trades`/`members` shown as conveniences; mechanically they are `table trades …`
/ `table members …` with friendly aliases.)

## Interactive picker

`picker.py` shells out to **fzf** when it is on `PATH`: feeds candidate lines,
reads the selection, drills. When fzf is absent it falls back to a numbered
prompt. When stdout is **not a tty** (piped), it does not block — it prints the
candidate list and exits non-zero, so scripts fail fast instead of hanging.

## Architecture

New package `src/inspect/` (CLI word matches the user's mental model; `python -m
src.inspect` uses absolute imports so it does not shadow stdlib `inspect`).

| File | Single purpose |
|------|----------------|
| `__main__.py` | argparse wiring + subcommand dispatch (thin) |
| `db.py` | read-only connection (`file:…?mode=ro`, `uri=True`), small query helpers, DB-path resolution from config |
| `queries.py` | curated join SQL — the member/ticker/sphere cards + table browse. The domain glue. |
| `fuzzy.py` | spotlight candidate index + rapidfuzz ranking; typed hits |
| `filters.py` | parse `--key value` → parameterized WHERE + params, per-table column whitelist |
| `picker.py` | fzf shell-out + numbered-prompt fallback + no-tty guard |
| `render.py` | rich cards/tables + `--json`/`--csv` emitters. One place output format is decided. |
| `alias.py` | read configured alias name, print/install shell alias line |

### Data flow

```
argparse → handler → (fuzzy.resolve if a name/ticker arg) → queries.<view>() over
RO conn → render(rich | json | csv)
```

`--pick` inserts the fzf picker between the candidate list and the drill.

## Safety & performance

- **Read-only** SQLite connection (`mode=ro`); inspection never mutates the KB.
  Consistent with the repo's safety culture (writes gated, reads free).
- `query` rejects non-SELECT and multi-statement input.
- `security_prices` (8.5M rows): never `SELECT *`; the price summary uses the
  existing `idx_prices_ticker` with `WHERE ticker=?` + aggregates / `ORDER BY date
  DESC LIMIT 1`.

## Error handling

- Missing DB → "run `python -m src.dataset.build` first".
- Unknown table → list the valid 19.
- No fuzzy match → report nearest candidate.
- Ambiguous resolve with no tty → print candidates, exit non-zero (don't hang).
- Bad filter key → name the table's allowed filter columns.

## Dependencies

- **Add** `rich` to `requirements.txt` (MIT, pure-python, small).
- `rapidfuzz` already present. `fzf` optional (degrades). sqlite-utils not added.

## Testing (`tests/test_inspect.py`, no network)

Build a temp `reference.sqlite` via the real `DatasetStore` schema, seed a handful
of members / securities / trades / interactions. Cover:

- `filters.py`: `--key value` → correct WHERE fragment + params (operators, ranges,
  date since/until, text LIKE, bad-key error).
- `fuzzy.py`: exact and typo'd queries rank the right anchor; type tags correct.
- `queries.py`: member card / ticker card / sphere return expected aggregates;
  price summary uses indexed path and never scans.
- `query` subcommand rejects writes / multi-statements.
- `render.py`: `--json` / `--csv` shapes.
- `alias.py`: name resolves from config; `--install` is idempotent.
- `picker.py`: numbered-prompt fallback (fzf not required in CI); no-tty path exits
  non-zero.

## Deliverables

1. `src/inspect/` package (8 files above).
2. `scripts/chk` exec-wrapper.
3. `config.yaml`: `inspect.alias: chk`.
4. `requirements.txt`: add `rich`.
5. `tests/test_inspect.py`.
6. CLAUDE.md + README note (new read-side CLI + the `chk` alias).

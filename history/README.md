# history/

Development history for the stockMarket trading agent — a durable record of what
each Claude Code working session set out to do, what it produced, and the
resulting commits. Distinct from `git log` (commit-level) and `APPLICATION.md`
(current architecture): this folder captures *intent and conclusions* per
session so the project's reasoning survives across context resets.

- **`sessions.md`** — chronological session-by-session log (2026-06-18 → 06-19).

## Build timeline (one line each)

| Date | Workstream | Outcome | Commits |
|---|---|---|---|
| 06-18 | **Foundation / v1** | Built the v1 agent from scratch: Quiver signals → scoring → decide → guardrails → dry-run broker → SQLite audit. | `3681cdd` |
| 06-18 | **API efficiency** | Cut wasteful Quiver calls to dodge rate limits (lookback-bound pulls, don't cache empties, throttle backoff, dedupe reads). Git repo established; **no remote — sensitive data**. | `a1133dd` `fd6a5d3` `3e3605b` `19277b2` |
| 06-18 | **Robinhood MCP migration** | Replaced `robin_stocks`/TOTP with the official Robinhood **agent MCP server** (OAuth DCR+PKCE). Dry-run cycle verified end-to-end. | (in `3681cdd` line) |
| 06-18 | **Docs + gating discovery** | Wrote `APPLICATION.md` (+mermaid). Found the subscription is plan-gated; added status-tagging so a gated signal degrades loudly, never silently scores 0. | — |
| 06-18 | **Signals dashboard** | `web/dashboard.html` thermal console: Signals (mock) + Congress (live Quiver) tabs. | `91a5228` `55ece2c` |
| 06-18 | **External signals** | SEC EDGAR + Congress.gov + CourtListener integrated. Committee-tagging live; `scotus`/`legislation` scorers ship at weight 0. | (in `04bebfc`) |
| 06-18→19 | **Reference dataset** | Built `src/dataset/` + `data/reference.sqlite` knowledge base (3 anchors, staging-parquet → serial merge). | `04bebfc` |
| 06-19 | **Dataset build + prices fix** | Fixed RH historicals, batched the prices loader; ran the full initial build (8.56M price rows). | `3dfe176` |

## Current state (as of 2026-06-19)

- On branch **`reference-dataset`** (`3dfe176`), **ahead of `main`** by the
  reference-dataset subsystem + prices fix — **not yet merged**.
- `web/dashboard.html` has **uncommitted changes** (a **Reference** tab — a live
  sql.js navigator over `reference.sqlite` — built but not committed).
- `DRY_RUN` still true. No real orders ever placed.

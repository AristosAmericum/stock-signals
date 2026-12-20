// Typed fetch client for the FastAPI backend. All paths are relative (/api/...)
// and proxied to the backend by Vite in dev / same-origin in prod.

export interface Health { ok: boolean; dry_run: boolean }
export interface ArmState { dry_run: boolean; armed: boolean; can_arm: boolean }
export interface Account { portfolio_value: number; buying_power: number }
export interface Position {
  ticker: string; quantity: number; price: number; average_buy_price: number; equity: number
}
// A live (unfilled) order sitting in Robinhood's queue. notional_usd, quantity,
// and created_at may all be null; the list arrives sorted newest-first.
export interface OpenOrder {
  ticker: string; side: string; state: string;
  notional_usd: number | null; quantity: number | null;
  order_id: string; created_at: string | null
}
export interface Score { ticker: string; composite: number; subscores: Record<string, number> }
export interface Run {
  id: number; started_at: string; finished_at: string | null; dry_run: number;
  status: string; summary: any
}
export interface Proposal {
  id: number; run_id: number; ticker: string; side: string; composite: number | null;
  target_usd: number | null; quantity: number | null; est_price: number | null;
  vet_reason: string | null; status: string; approved_usd: number | null;
  note: string | null; order_id: number | null; decided_at: string | null; created_at: string
}
export interface Order {
  id: number; run_id: number; ticker: string; side: string; quantity: number;
  est_price: number | null; est_cost: number | null; order_type: string; status: string;
  reason: string | null; dry_run: number; rh_order_id: string | null; created_at: string
}
export interface Bar { date: string; open: number; high: number; low: number; close: number; volume: number }
export interface RefTable { name: string; rows: number; columns: string[] }
export interface Security {
  ticker: string; name: string | null; sector: string | null; industry: string | null;
  market_cap: number | null; num_employees: number | null;
  in_sp500: number | null; in_nasdaq100: number | null;
  description: string | null; ceo: string | null;
  headquarters_city: string | null; headquarters_state: string | null;
  year_founded: number | null
}
export interface Config { dry_run: boolean; scoring: any; strategy: any; risk: any }
export interface MemberRow {
  bioguide_id: string; full_name: string | null; party: string | null;
  chamber: string | null; state: string | null;
  trades_total: number; trades_scored: number; coverage: number | null;
  excess_30: number | null; excess_90: number | null;
  trading_score: number | null; donation_score: number | null;
  total_receipts: number | null; hit_rate: number | null; composite: number | null
}
export interface MemberTrade {
  ticker: string; txn_type: string; txn_date: string;
  amount_min: number | null; amount_max: number | null;
  disclosure_lag_days: number | null; entry_date: string | null;
  excess_30: number | null; mature_30: number | null;
  excess_90: number | null; mature_90: number | null
}
export interface MemberDetail {
  member: any; score: any | null; sectors: string[];
  trades: MemberTrade[]; holdings: any[]; contacts: any[]; post_count: number
}
export interface MembersQuery {
  limit?: number; offset?: number; sort?: string; desc?: boolean;
  party?: string; chamber?: string; state?: string; q?: string
}
export interface Post {
  bioguide_id: string; handle: string | null; author_did: string | null;
  author_handle: string | null; uri: string | null; text: string | null;
  created_at: string; is_repost: number | null;
  reply_count: number | null; repost_count: number | null;
  like_count: number | null; quote_count: number | null;
  full_name: string | null; party: string | null; chamber: string | null;
  state: string | null
}
export interface PostAuthor {
  bioguide_id: string; full_name: string; handle: string | null; post_count: number
}
// Data-health status (/api/status*). States: ok | warn | stale | never
// (| disabled for weight-0 quiver datasets); a table entry with `error` is a
// pre-migration DB degrade, not a crash.
export interface TableStatus {
  table: string; error?: string; rows?: number; date_column?: string | null;
  min_date?: string | null; max_date?: string | null;
  data_age_days?: number | null; data_budget_days?: number | null;
  data_state?: string | null; extra?: { max_cycle?: number } | null
}
export interface SourceStatus {
  source: string; last_run_at: string | null; last_status: string | null;
  last_rows: number | null; last_http_status: number | null;
  notes: string | null; pull_age_days: number | null;
  pull_budget_days: number; pull_state: string; tables: TableStatus[]
}
export interface PseudoSourceStatus {
  last_run_at: string | null; status: string | null; rows: number | null;
  age_days: number | null; budget_days: number; state: string;
  tables: TableStatus[]
}
export interface QuiverDatasetStatus {
  name: string; weight: number; enabled: boolean; scorers: string[];
  latest_cache_date: string | null; cache_mtime: string | null;
  file_size: number | null; age_days: number | null; state: string
}
export interface StatusSummary {
  generated_at: string
  reference: {
    db_path: string; db_size_bytes: number | null; sources: SourceStatus[];
    merge: PseudoSourceStatus; scores: PseudoSourceStatus
  }
  quiver: {
    cache_dir: string; datasets: QuiverDatasetStatus[];
    other_files: { prefix: string; latest_cache_date: string; age_days: number | null }[];
    error: string | null
  }
  agent: { latest_run: Run | null; age_days: number | null; budget_days: number; state: string; error?: string }
  totals: {
    tables: number; rows: number; sources_ok: number; sources_warn: number;
    sources_stale: number; sources_never: number
  }
}
export interface StaleTicker {
  ticker: string; name: string | null; sector: string | null;
  in_sp500: number | null; last_price_date: string | null; price_rows: number;
  last_trade_date: string | null; price_age_days: number | null
}
export interface StaleMember {
  bioguide_id: string; full_name: string | null; party: string | null;
  chamber: string | null; state: string | null; trade_count: number;
  last_trade_date: string | null; last_post_at: string | null;
  last_interaction_date: string | null; trade_age_days: number | null
}

// Trump-family disclosure tracker (/api/family*). summary = per-principal card;
// filings = OGE 278/278-T + SEC filing events; trades = Quiver + Form 4 union.
export interface FamilyFilingRef {
  form: string | null; filed_date: string | null; title: string | null; url: string | null
}
export interface FamilySocial { platform: string; handle: string | null }
export interface FamilyMember {
  principal_id: string; name: string | null; role: string | null;
  cik: string | null; socials: FamilySocial[]; filings_count: number;
  latest_filing: FamilyFilingRef | null; trades_count: number
}
export interface PrincipalFiling {
  id: number; principal_id: string | null; person: string | null;
  cik: string | null; form: string | null; filed_date: string | null;
  source: string | null; title: string | null; url: string | null
}
export interface FamilyTrade {
  src: string; principal_id: string | null; ticker: string | null;
  txn_type: string | null; date: string | null; amount: number | null;
  detail: string | null
}
export interface FamilyFilingsResp {
  rows: PrincipalFiling[]; total: number; limit: number; offset: number
}
export interface FamilyTradesResp {
  rows: FamilyTrade[]; total: number; limit: number; offset: number
}

async function req<T>(path: string, opts?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...opts,
  })
  if (!res.ok) {
    let detail = res.statusText
    try { detail = (await res.json()).detail ?? detail } catch { /* ignore */ }
    throw new Error(detail)
  }
  return res.json() as Promise<T>
}
const post = (p: string, body?: any) =>
  req(p, { method: 'POST', body: body ? JSON.stringify(body) : undefined })

export interface RhTokenStatus {
  token_dir: string; client_registered: boolean; tokens_present: boolean;
  has_refresh_token: boolean; issued_at: number | null;
  expires_at: number | null; remaining_s: number | null; rh_host_allowed: boolean
}

// Watcher events (RSS / GDELT / Bluesky / loader completions), triaged 1-5.
export interface EventRow {
  id: number; source: string; kind: string; level: number; title: string;
  url: string | null; text: string | null; tickers: string[]; entities: string[];
  meta: Record<string, any>; published_at: string | null; seen_at: string;
  status: string; study_id: number | null; cluster_key: string | null
}
export interface EventSummary {
  by_level: Record<string, number>; by_status: Record<string, number>;
  total: number; last_24h: number; latest_seen_at: string | null
}

// Action studies (research ladder output) + their paper-twin positions.
export interface StudyPositionRow {
  id: number; study_id: number; family: string; level: number; ticker: string;
  instrument: string; direction: string; conviction: number | null;
  entry_date: string; entry_price: number | null; horizon_days: number; horizon_end: string;
  invalidation: string | null; executed: number; order_id: number | null;
  exit_date: string | null; exit_price: number | null; exit_reason: string | null
}
export interface StudyRow {
  id: number; event_id: number | null; level: number; family: string; thesis: string;
  status: string; model: string | null; cost_usd: number; created_at: string;
  memo?: string | null; study: any; positions: StudyPositionRow[]; event?: EventRow | null
}
export interface ResearchSpend {
  today_usd: number; remaining_usd: number; daily_cap_usd: number; weekend_pool_usd: number;
  by_level: Record<string, number>; by_day: { day: string; usd: number }[];
  studies: Record<string, number>
}

export interface FamilyStat {
  family?: string; level?: number; n: number; mean_ret: number; mean_abn: number | null;
  hit_rate: number; t_stat: number | null
}
export interface ResearchEval {
  by_family: FamilyStat[]; by_level: FamilyStat[]; closed: number; open: number;
  gates: Record<string, { live: number; n: number | null; mean_abn: number | null; reason: string | null; updated_at: string }>;
  overrides: Record<string, { live?: boolean }>; gate_min_n: number
}
export interface ConductorSlot { at: string; at_local: string; job: string; args: Record<string, any> }
export interface JobRun {
  id: number; job: string; started_at: string; finished_at: string; duration_s: number;
  status: string; notes: string | null; slot_day: string | null
}
export interface ConductorPlan {
  day: string; kind: string; t_minutes: number; premarket_start: string | null;
  slots: ConductorSlot[]; durations: Record<string, number[]>; recent_jobs: JobRun[];
  kill: boolean; local_tz: string
}

// ---- Account state (/api/account/*) -------------------------------------
// The read-only statement of the LIVE account. `source: "snapshot"` means the
// broker read failed and the numbers come from the newest account_snapshots row.
export interface GuardrailState {
  trades_today: number; max_trades: number;
  spent_today: number; max_daily_spend: number;
  open_positions: number; max_open_positions: number
}
export interface AccountSummary {
  as_of: string; source: 'live' | 'snapshot'; dry_run: boolean;
  portfolio_value: number; buying_power: number; exposure_usd: number; n_positions: number;
  month_pnl_usd: number | null; month_pnl_pct: number | null; spy_month_pct: number | null;
  realized_usd: number | null; unrealized_usd: number | null;
  guardrails: GuardrailState
}
export interface CurvePoint { ts: string; portfolio_value: number; buying_power: number }
export interface CurveMarker {
  ts: string; side: string; ticker: string; order_id: number; source: string
}
export interface AccountCurve {
  points: CurvePoint[]
  spy: { date: string; close: number }[]
  markers: CurveMarker[]
}
// One held position with its agent lifecycle. Manual (non-agent) holdings come
// back with agent_opened=false and NULL lifecycle fields.
export interface LifecycleRow {
  ticker: string; quantity: number; price: number | null;
  average_buy_price: number | null; equity: number | null; pnl_pct: number | null;
  agent_opened: boolean; source: string | null; family: string | null;
  study_id: number | null; entry_ts: string | null; entry_order_id: number | null;
  hwm: number | null; dd_from_hwm_pct: number | null; held_days: number | null;
  tiers_fired: number | null; dist_stop_pct: number | null; dist_trail_pct: number | null;
  dist_tp_pct: number | null; days_to_max_age: number | null; last_check_ts: string | null
}
// The account as the agent saw it at a decision's timestamp.
export interface AccountSnapshot {
  id: number; run_id: number | null; ts: string; kind: string; dry_run: number;
  portfolio_value: number; buying_power: number; n_positions: number;
  positions?: Record<string, Position>
}

// ---- Decision dissection (/api/dissect/*) -------------------------------
// Opaque JSON — evidence payloads differ per decision kind (spec 9.2), so they
// are typed as JSON rather than `any` (which the lint config forbids).
export type Json = string | number | boolean | null | Json[] | { [key: string]: Json }

export type LedgerKind =
  'buy' | 'sell' | 'reject' | 'error' | 'hold' | 'skip' | 'study' | 'cycle'
export type Verdict = 'sound' | 'lucky' | 'wrong'
// r_n is always the UNDERLYING's long return (put rows are already sign-flipped
// by the API); the UI labels what that means per kind.
export interface LedgerOutcome {
  r1: number | null; r5: number | null; r20: number | null; realized_usd: number | null
}
export interface LedgerRow {
  key: string; ts: string; day: string; kind: LedgerKind;
  ticker: string | null; source: string;
  family: string | null; study_id: number | null; run_id: number | null;
  side: string | null; instrument: string | null;
  why: string; amount_usd: number | null; qty: number | null; price: number | null;
  status: string; dry_run: number;
  outcome: LedgerOutcome; annotated: boolean; verdict: Verdict | null
}
export interface LedgerResp {
  rows: LedgerRow[]; total: number; from: string | null; to: string | null
}
export interface LedgerQuery {
  kinds?: string; sources?: string; ticker?: string; from?: string; to?: string;
  annotated?: boolean; limit?: number; offset?: number
}
/** Wire shape of `decision.price_path`: daily closes around the decision plus
 *  every intraday risk-check price. Field names match the API exactly — the
 *  drawer reads them without a cast so a rename is a compile error here. */
export interface PricePath {
  daily: { date: string; close: number }[]
  intraday: { ts: string; price: number | null }[]
}
export interface Annotation {
  id: number; run_id: number | null; proposal_id: number | null; ticker: string | null;
  text: string; ref_kind: string | null; ref_id: number | null;
  verdict: Verdict | null; created_at: string
}
export interface DecisionDetail {
  row: LedgerRow
  evidence: Record<string, Json>
  account_then: AccountSnapshot | null
  price_path: PricePath
  annotations: Annotation[]
}
export interface AttributionBucket {
  source: string; family: string | null;
  n_buys: number; n_sells: number; n_open: number; n_closed: number;
  realized_usd: number | null; unrealized_usd: number | null;
  hit_rate_r5: number | null; mean_r5: number | null;
  would_be: { n: number; mean_r5: number | null }
}
export interface Attribution {
  from: string | null; to: string | null
  buckets: AttributionBucket[]
  skips: { n: number; mean_r5: number | null; best: { ticker: string; r5: number } | null }
  llm_spend_usd: number
  twins: FamilyStat[]
}

export const api = {
  health: () => req<Health>('/api/health'),
  rhToken: () => req<RhTokenStatus>('/api/status/rh-token'),
  armState: () => req<ArmState>('/api/arm-live'),
  setArm: (armed: boolean) => post('/api/arm-live', { armed }) as Promise<ArmState>,

  account: () => req<Account>('/api/account'),
  positions: () => req<{ positions: Position[] }>('/api/positions'),
  openOrders: () => req<{ orders: OpenOrder[] }>('/api/orders/open'),

  scores: () => req<{ run: Run | null; scores: Score[] }>('/api/scores'),

  proposals: (status?: string) =>
    req<{ run_id: number | null; proposals: Proposal[] }>(`/api/proposals${status ? `?status=${status}` : ''}`),
  // Emergency exit only: the conductor trades autonomously, so the API rejects
  // manual BUYs (400). Sells are never blocked.
  manualOrder: (b: { ticker: string; side: 'sell'; quantity?: number; confirm: boolean }) =>
    post('/api/orders/manual', b) as Promise<Json>,

  security: (ticker: string) => req<Security>(`/api/security/${ticker}`),

  prices: (ticker: string, span: string) =>
    req<{ ticker: string; span: string; bars: Bar[] }>(`/api/prices/${ticker}?span=${span}`),
  quote: (ticker: string) => req<{ ticker: string; price: number }>(`/api/quote/${ticker}`),
  orders: (ticker?: string) =>
    req<{ orders: Order[] }>(`/api/orders${ticker ? `?ticker=${ticker}` : ''}`),

  runs: () => req<{ runs: Run[] }>('/api/runs'),
  run: (id: number) => req<{ run: Run; scores: Score[]; proposals: Proposal[]; orders: Order[] }>(`/api/runs/${id}`),

  refTables: () => req<{ tables: RefTable[] }>('/api/reference/tables'),
  refTable: (name: string, limit = 100, offset = 0) =>
    req<{ name: string; columns: string[]; rows: any[]; total: number }>(`/api/reference/table/${name}?limit=${limit}&offset=${offset}`),
  refSql: (sql: string) =>
    post('/api/reference/sql', { sql }) as Promise<{ columns: string[]; rows: any[]; truncated: boolean }>,

  members: (query: MembersQuery = {}) => {
    const p = new URLSearchParams()
    for (const [k, v] of Object.entries(query)) if (v !== undefined && v !== '') p.set(k, String(v))
    return req<{ rows: MemberRow[]; total: number; limit: number; offset: number }>(`/api/members?${p}`)
  },
  member: (bioguide: string) => req<MemberDetail>(`/api/members/${bioguide}`),
  posts: (q: { limit?: number; offset?: number; bioguide?: string } = {}) => {
    const p = new URLSearchParams()
    for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== '') p.set(k, String(v))
    return req<{ posts: Post[]; total: number; limit: number; offset: number }>(`/api/posts?${p}`)
  },
  postAuthors: () => req<{ authors: PostAuthor[] }>('/api/posts/authors'),

  events: (q: { limit?: number; level_min?: number; status?: string } = {}) => {
    const p = new URLSearchParams()
    if (q.limit) p.set('limit', String(q.limit))
    if (q.level_min) p.set('level_min', String(q.level_min))
    if (q.status) p.set('status', q.status)
    return req<{ events: EventRow[] }>(`/api/events?${p}`)
  },
  eventsSummary: () => req<EventSummary>('/api/events/summary'),
  studies: (q: { limit?: number; status?: string } = {}) => {
    const p = new URLSearchParams()
    if (q.limit) p.set('limit', String(q.limit))
    if (q.status) p.set('status', q.status)
    return req<{ studies: StudyRow[] }>(`/api/studies?${p}`)
  },
  study: (id: number) => req<StudyRow>(`/api/studies/${id}`),
  researchSpend: () => req<ResearchSpend>('/api/research/spend'),
  researchEval: () => req<ResearchEval>('/api/research/eval'),
  conductorPlan: (date?: string) => req<ConductorPlan>(`/api/conductor/plan${date ? `?date=${date}` : ''}`),

  familySummary: () => req<FamilyMember[]>('/api/family/summary'),
  familyFilings: (q: { person?: string; source?: string; limit?: number; offset?: number } = {}) => {
    const p = new URLSearchParams()
    for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== '') p.set(k, String(v))
    return req<FamilyFilingsResp>(`/api/family/filings?${p}`)
  },
  familyTrades: (q: { person?: string; limit?: number; offset?: number } = {}) => {
    const p = new URLSearchParams()
    for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== '') p.set(k, String(v))
    return req<FamilyTradesResp>(`/api/family/trades?${p}`)
  },

  dataStatus: (refresh = false) =>
    req<StatusSummary>(`/api/status${refresh ? '?refresh=true' : ''}`),
  staleTickers: (q: { limit?: number; universe?: string; sort?: string } = {}) => {
    const p = new URLSearchParams()
    for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== '') p.set(k, String(v))
    return req<{ tickers: StaleTicker[]; universe_size: number; limit: number }>(`/api/status/stale-tickers?${p}`)
  },
  staleMembers: (q: { limit?: number; sort?: string; traded_only?: boolean } = {}) => {
    const p = new URLSearchParams()
    for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== '') p.set(k, String(v))
    return req<{ members: StaleMember[]; limit: number }>(`/api/status/stale-members?${p}`)
  },

  config: () => req<Config>('/api/config'),
  saveConfig: (b: any) => req<Config>('/api/config', { method: 'PUT', body: JSON.stringify(b) }),

  accountSummary: () => req<AccountSummary>('/api/account/summary'),
  accountCurve: (since?: string) =>
    req<AccountCurve>(`/api/account/curve${since ? `?since=${since}` : ''}`),
  accountPositions: () => req<{ positions: LifecycleRow[] }>('/api/account/positions'),

  ledger: (q: LedgerQuery = {}) => {
    const p = new URLSearchParams()
    for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== '') p.set(k, String(v))
    return req<LedgerResp>(`/api/dissect/ledger?${p}`)
  },
  // key is "<kind>:<id>" (e.g. "order:23") — the colon must survive the URL.
  decision: (key: string) => req<DecisionDetail>(`/api/dissect/decision/${encodeURIComponent(key)}`),
  attribution: (q: { from?: string; to?: string } = {}) => {
    const p = new URLSearchParams()
    for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== '') p.set(k, String(v))
    return req<Attribution>(`/api/dissect/attribution?${p}`)
  },
  annotate: (b: { ref_kind: string; ref_id: number; verdict?: Verdict | null; text: string }) =>
    post('/api/dissect/annotate', b) as Promise<{ id: number }>,
  dissectAnnotations: (q: { ref_kind?: string; ref_id?: number } = {}) => {
    const p = new URLSearchParams()
    for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== '') p.set(k, String(v))
    return req<{ annotations: Annotation[] }>(`/api/dissect/annotations?${p}`)
  },
}

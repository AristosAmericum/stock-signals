import { useEffect, useState } from 'react'
import {
  api, type ConductorPlan, type RhTokenStatus, type StaleMember, type StaleTicker, type StatusSummary,
  type PseudoSourceStatus, type SourceStatus, type TableStatus,
} from '../lib/api'
import { relTime } from '../lib/thermal'
import { useCollapse } from '../lib/useCollapse'
import ResizableLayout from '../components/ResizableLayout'

function StatePill({ state }: { state: string | null | undefined }) {
  if (!state) return null
  return <span className={`pill st-${state}`}>{state}</span>
}

function days(n: number | null | undefined) {
  return n == null ? '—' : `${n}d`
}

function num(n: number | null | undefined) {
  return n == null ? '—' : n.toLocaleString()
}

function gb(bytes: number | null | undefined) {
  if (bytes == null) return '—'
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(2)} GB`
  if (bytes >= 1e6) return `${(bytes / 1e6).toFixed(1)} MB`
  return `${Math.round(bytes / 1e3)} KB`
}

// staleness meter: bar fills as the data ages toward (and past) its budget
function AgeMeter({ label, age, budget, state, detail }: {
  label: string; age: number | null | undefined;
  budget: number | null | undefined; state: string | null | undefined;
  detail: string
}) {
  const r = age != null && budget ? Math.min(age / budget, 1) : 0
  const cls = state === 'stale' ? 'hot' : state === 'warn' ? 'warn' : 'ok'
  return (
    <div className="meter-row">
      <div className="meter-top">
        <span className="meter-label mono">{label}</span>
        <span className="meter-val" style={{ fontSize: 11 }}>
          {detail}{state && state !== 'ok' ? ' · ' : ''}
          {state && state !== 'ok' && <StatePill state={state} />}
        </span>
      </div>
      {state != null && state !== 'never' && (
        <div className="track"><div className={`fill ${cls}`} style={{ width: `${r * 100}%` }} /></div>
      )}
    </div>
  )
}

function TableRows({ tables }: { tables: TableStatus[] }) {
  return (
    <div className="meters" style={{ paddingTop: 4 }}>
      {tables.map((t) => {
        if (t.error) {
          return (
            <div className="spread" key={t.table}>
              <span className="meter-label mono">{t.table}</span>
              <span className="meter-val muted" style={{ fontSize: 11 }}>table missing (pre-migration DB)</span>
            </div>
          )
        }
        const bits = [`${num(t.rows)} rows`]
        if (t.max_date) bits.push(`newest ${String(t.max_date).slice(0, 10)}`)
        if (t.extra?.max_cycle) bits.push(`cycle ${t.extra.max_cycle}`)
        return (
          <AgeMeter key={t.table} label={t.table} age={t.data_age_days}
            budget={t.data_budget_days} state={t.data_state}
            detail={bits.join(' · ')} />
        )
      })}
    </div>
  )
}

function SourceBlock({ s }: { s: SourceStatus }) {
  return (
    <div style={{ padding: '8px 0', borderTop: '1px solid var(--hairline)' }}>
      <div className="spread">
        <span className="row-flex">
          <span className="mono" style={{ fontWeight: 700 }}>{s.source}</span>
          <StatePill state={s.pull_state} />
        </span>
        <span className="muted mono" style={{ fontSize: 11 }}>
          {s.last_run_at
            ? `pulled ${relTime(s.last_run_at)} ago · ${s.last_status} · ${num(s.last_rows)} rows (last pull)`
            : 'never ingested'}
        </span>
      </div>
      {s.notes && <div className="muted mono" style={{ fontSize: 10.5 }}>{s.notes}</div>}
      {s.tables.length > 0 && <TableRows tables={s.tables} />}
    </div>
  )
}

function PseudoBlock({ name, p }: { name: string; p: PseudoSourceStatus }) {
  return (
    <div style={{ padding: '8px 0', borderTop: '1px solid var(--hairline)' }}>
      <div className="spread">
        <span className="row-flex">
          <span className="mono" style={{ fontWeight: 700 }}>{name}</span>
          <StatePill state={p.state} />
        </span>
        <span className="muted mono" style={{ fontSize: 11 }}>
          {p.last_run_at
            ? `ran ${relTime(p.last_run_at)} ago · ${p.status} · ${num(p.rows)} rows`
            : 'never ran'}
        </span>
      </div>
      {p.tables.length > 0 && <TableRows tables={p.tables} />}
    </div>
  )
}

// RH OAuth countdown: the rhrefresh job keeps remaining lifetime above its
// 36h margin, so "under 24h" means the keep-alive is missing beats.
function rhTokenTile(rh: RhTokenStatus | null) {
  if (!rh) return { label: 'rh token', val: '—' }
  if (!rh.tokens_present) return { label: 'rh token', val: 'none', bad: true }
  if (rh.remaining_s == null) return { label: 'rh token', val: 'legacy', bad: true }
  if (rh.remaining_s <= 0) return { label: 'rh token', val: 'EXPIRED', bad: true }
  const d = rh.remaining_s / 86400
  const val = d >= 1 ? `${d.toFixed(1)}d` : `${Math.round(rh.remaining_s / 3600)}h`
  return { label: 'rh token', val, bad: rh.remaining_s < 24 * 3600 }
}

export default function HealthView() {
  const [rh, setRh] = useState<RhTokenStatus | null>(null)
  const [st, setSt] = useState<StatusSummary | null>(null)
  const [tickers, setTickers] = useState<StaleTicker[]>([])
  const [universeSize, setUniverseSize] = useState(0)
  const [membersRows, setMembersRows] = useState<StaleMember[]>([])
  const [err, setErr] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  const [tLimit, setTLimit] = useState(25)
  const [tUniverse, setTUniverse] = useState('all')
  const [tSort, setTSort] = useState('last_price_date')
  const [mLimit, setMLimit] = useState(25)
  const [mSort, setMSort] = useState('last_trade_date')
  const [tradedOnly, setTradedOnly] = useState(false)

  const quiverCollapse = useCollapse('health-quiver')
  const agentCollapse = useCollapse('health-agent')
  const sourcesCollapse = useCollapse('health-sources')
  const tickersCollapse = useCollapse('health-tickers')
  const membersCollapse = useCollapse('health-members')

  function load(refresh = false) {
    setLoading(true)
    setErr(null)
    api.dataStatus(refresh)
      .then((s) => setSt(s))
      .catch((e) => setErr(String(e.message || e)))
      .finally(() => setLoading(false))
  }

  useEffect(() => {
    load()
    api.rhToken().then(setRh).catch(() => {})
  }, [])
  useEffect(() => {
    api.staleTickers({ limit: tLimit, universe: tUniverse, sort: tSort })
      .then((r) => { setTickers(r.tickers); setUniverseSize(r.universe_size) })
      .catch((e) => setErr(String(e.message || e)))
  }, [tLimit, tUniverse, tSort])
  useEffect(() => {
    api.staleMembers({ limit: mLimit, sort: mSort, traded_only: tradedOnly })
      .then((r) => setMembersRows(r.members))
      .catch((e) => setErr(String(e.message || e)))
  }, [mLimit, mSort, tradedOnly])

  const totals = st?.totals
  const tiles: { label: string; val: string; bad?: boolean }[] = [
    { label: 'total rows', val: totals ? num(totals.rows) : '—' },
    { label: 'tables', val: totals ? String(totals.tables) : '—' },
    {
      label: 'sources ok / warn / stale',
      val: totals ? `${totals.sources_ok} / ${totals.sources_warn} / ${totals.sources_stale + totals.sources_never}` : '—',
    },
    { label: 'last merge', val: st ? relTime(st.reference.merge.last_run_at) : '—' },
    { label: 'agent run', val: st ? relTime(st.agent.latest_run?.started_at ?? null) : '—' },
    rhTokenTile(rh),
  ]

  const rail = (
    <>
      <ConductorCard />

      <div className="card">
        <div className="card-hd" onClick={quiverCollapse.toggle}>
          <h2>Quiver live cache</h2>
          <span className="hint">scoring pulls · file inference</span>
          <button className="collapse-btn" aria-label={quiverCollapse.open ? 'Collapse' : 'Expand'}>
            {quiverCollapse.open ? '▴' : '▾'}
          </button>
        </div>
        {quiverCollapse.open && (
          <div className="meters">
            {st?.quiver.error && <div className="empty">{st.quiver.error}</div>}
            {st?.quiver.datasets.map((d) => (
              <div className="spread" key={d.name}>
                <span className="row-flex">
                  <span className="mono">{d.name}</span>
                  <span className={`pill ${d.enabled ? 'st-ok' : ''}`}>{d.enabled ? `w ${d.weight}` : 'off'}</span>
                </span>
                <span className="meter-val" style={{ fontSize: 11 }}>
                  {d.latest_cache_date ? `${d.latest_cache_date} · ` : ''}
                  <StatePill state={d.state} />
                </span>
              </div>
            ))}
            {st && st.quiver.other_files.length > 0 && (
              <div className="muted mono" style={{ fontSize: 10.5, paddingTop: 6 }}>
                other cache files: {st.quiver.other_files.map((o) => `${o.prefix} (${o.latest_cache_date})`).join(' · ')}
              </div>
            )}
          </div>
        )}
      </div>

      <div className="card">
        <div className="card-hd" onClick={agentCollapse.toggle}>
          <h2>Agent runs</h2>
          <span className="hint">audit db</span>
          <button className="collapse-btn" aria-label={agentCollapse.open ? 'Collapse' : 'Expand'}>
            {agentCollapse.open ? '▴' : '▾'}
          </button>
        </div>
        {agentCollapse.open && (
          <div className="meters">
            {st?.agent.latest_run ? (
              <>
                <div className="spread">
                  <span className="meter-label">last cycle</span>
                  <span className="meter-val row-flex" style={{ fontSize: 11 }}>
                    #{st.agent.latest_run.id} · {relTime(st.agent.latest_run.started_at)} ago
                    <StatePill state={st.agent.state} />
                  </span>
                </div>
                <div className="spread">
                  <span className="meter-label">status</span>
                  <span className="meter-val row-flex" style={{ fontSize: 11 }}>
                    {st.agent.latest_run.status}
                    <span className={`badge ${st.agent.latest_run.dry_run ? 'badge-dry' : 'badge-live'}`}>
                      {st.agent.latest_run.dry_run ? 'DRY' : 'LIVE'}
                    </span>
                  </span>
                </div>
                {st.agent.latest_run.summary && typeof st.agent.latest_run.summary === 'object' && (
                  <div className="muted mono" style={{ fontSize: 10.5 }}>
                    {Object.entries(st.agent.latest_run.summary).slice(0, 6)
                      .map(([k, v]) => `${k}: ${typeof v === 'object' ? JSON.stringify(v) : v}`).join(' · ')}
                  </div>
                )}
              </>
            ) : (
              <div className="empty">{st?.agent.error ?? 'No agent cycles recorded yet.'}</div>
            )}
          </div>
        )}
      </div>
    </>
  )

  const main = (
    <>
      {err && <div className="card"><div className="empty" style={{ color: 'var(--red)' }}>{err}</div></div>}
      {loading && !st && <div className="card"><div className="empty">Scanning stores… first load can take a few seconds.</div></div>}

      <div className="card">
        <div className="card-hd" onClick={(e) => {
          if ((e.target as Element).closest('button:not(.collapse-btn)')) return
          sourcesCollapse.toggle()
        }}>
          <h2>Data sources — reference.sqlite</h2>
          <span className="hint">
            {st ? `${gb(st.reference.db_size_bytes)} · generated ${relTime(st.generated_at)} ago` : ''}
          </span>
          <button className="btn btn-sm" onClick={() => load(true)} disabled={loading}>
            {loading ? 'scanning…' : 'refresh'}
          </button>
          <button className="collapse-btn" aria-label={sourcesCollapse.open ? 'Collapse' : 'Expand'}>
            {sourcesCollapse.open ? '▴' : '▾'}
          </button>
        </div>
        {sourcesCollapse.open && st && (
          <div className="card-body">
            {st.reference.sources.map((s) => <SourceBlock key={s.source} s={s} />)}
            <PseudoBlock name="merge" p={st.reference.merge} />
            <PseudoBlock name="scores" p={st.reference.scores} />
          </div>
        )}
      </div>

      <div className="card">
        <div className="card-hd" onClick={(e) => {
          if ((e.target as Element).closest('select, input, button:not(.collapse-btn)')) return
          tickersCollapse.toggle()
        }}>
          <h2>Stalest tickers</h2>
          <span className="hint">{universeSize.toLocaleString()} in universe</span>
          <div className="row-flex">
            <select value={tUniverse} onChange={(e) => setTUniverse(e.target.value)}>
              <option value="all">all</option>
              <option value="sp500">S&P 500</option>
              <option value="nasdaq100">Nasdaq 100</option>
            </select>
            <select value={tSort} onChange={(e) => setTSort(e.target.value)}>
              <option value="last_price_date">by last price</option>
              <option value="last_trade_date">by last congress trade</option>
            </select>
            <select value={tLimit} onChange={(e) => setTLimit(Number(e.target.value))}>
              {[25, 50, 100].map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </div>
          <button className="collapse-btn" aria-label={tickersCollapse.open ? 'Collapse' : 'Expand'}>
            {tickersCollapse.open ? '▴' : '▾'}
          </button>
        </div>
        {tickersCollapse.open && (
          <div className="scrollx" style={{ maxHeight: 380, overflowY: 'auto' }}>
            <table className="tbl">
              <thead><tr>
                <th>ticker</th><th>name</th><th>last price</th><th>age</th>
                <th>price rows</th><th>last congress trade</th>
              </tr></thead>
              <tbody>
                {tickers.map((t) => (
                  <tr key={t.ticker}>
                    <td className="mono">{t.ticker}</td>
                    <td>{t.name ?? '—'}</td>
                    <td className="mono">{t.last_price_date ?? 'never'}</td>
                    <td className="mono">{days(t.price_age_days)}</td>
                    <td className="mono">{num(t.price_rows)}</td>
                    <td className="mono">{t.last_trade_date ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {tickers.length === 0 && <div className="empty">No tickers — is the universe loaded?</div>}
          </div>
        )}
      </div>

      <div className="card">
        <div className="card-hd" onClick={(e) => {
          if ((e.target as Element).closest('select, input, button:not(.collapse-btn)')) return
          membersCollapse.toggle()
        }}>
          <h2>Stalest members</h2>
          <span className="hint">in-office only</span>
          <div className="row-flex">
            <label className="muted mono" style={{ fontSize: 11, display: 'flex', alignItems: 'center', gap: 4 }}>
              <input type="checkbox" checked={tradedOnly} onChange={(e) => setTradedOnly(e.target.checked)} />
              traded only
            </label>
            <select value={mSort} onChange={(e) => setMSort(e.target.value)}>
              <option value="last_trade_date">by last disclosure</option>
              <option value="last_post_at">by last post</option>
              <option value="last_interaction_date">by last interaction</option>
            </select>
            <select value={mLimit} onChange={(e) => setMLimit(Number(e.target.value))}>
              {[25, 50, 100].map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </div>
          <button className="collapse-btn" aria-label={membersCollapse.open ? 'Collapse' : 'Expand'}>
            {membersCollapse.open ? '▴' : '▾'}
          </button>
        </div>
        {membersCollapse.open && (
          <div className="scrollx" style={{ maxHeight: 380, overflowY: 'auto' }}>
            <table className="tbl">
              <thead><tr>
                <th>member</th><th>party · state</th><th>last disclosure</th>
                <th>age</th><th>trades</th><th>last post</th><th>last interaction</th>
              </tr></thead>
              <tbody>
                {membersRows.map((m) => (
                  <tr key={m.bioguide_id}>
                    <td>{m.full_name ?? m.bioguide_id}</td>
                    <td className="mono">{m.party ?? '·'} · {m.state ?? '·'}</td>
                    <td className="mono">{m.last_trade_date ?? 'never'}</td>
                    <td className="mono">{days(m.trade_age_days)}</td>
                    <td className="mono">{num(m.trade_count)}</td>
                    <td className="mono">{m.last_post_at ? m.last_post_at.slice(0, 10) : '—'}</td>
                    <td className="mono">{m.last_interaction_date ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {membersRows.length === 0 && <div className="empty">No members match.</div>}
          </div>
        )}
      </div>
    </>
  )

  return (
    <>
      <div className="stat-tiles" style={{ marginBottom: 10 }}>
        {tiles.map((t) => (
          <div className="stat-tile" key={t.label}>
            <span className="stat-label">{t.label}</span>
            <span className="stat-val" style={t.bad ? { color: 'var(--red)' } : undefined}>{t.val}</span>
          </div>
        ))}
      </div>
      <ResizableLayout rail={rail} main={main} />
    </>
  )
}

// Conductor: today's planned timeline (variable pre-market start T), the
// most recent job executions, and the KILL flag. Read-only.
function ConductorCard() {
  const [plan, setPlan] = useState<ConductorPlan | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    const load = () => api.conductorPlan().then((p) => { setPlan(p); setErr(null) }).catch((e) => setErr(String(e.message || e)))
    load(); const t = setInterval(load, 60_000); return () => clearInterval(t)
  }, [])
  if (err) return <div className="card"><div className="empty">conductor plan unavailable — {err}</div></div>
  if (!plan) return null
  const nowIso = new Date().toISOString()
  const next = plan.slots.find((s) => s.at > nowIso)
  const byJob: Record<string, number> = {}
  plan.slots.forEach((s) => { byJob[s.job] = (byJob[s.job] ?? 0) + 1 })
  return (
    <div className="card">
      <div className="card-head">
        <h2>Conductor</h2>
        <span className="hint">
          {plan.day} · {plan.kind} · T = {plan.t_minutes} min{plan.premarket_start ? ` · collection at ${new Date(plan.premarket_start).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}` : ''}
          {plan.kill && <span className="pill st-stale" style={{ marginLeft: 8 }}>KILL present — idle</span>}
        </span>
      </div>
      <div className="hint" style={{ marginTop: 4 }}>
        slots: {Object.entries(byJob).map(([j, n]) => `${j}×${n}`).join(' · ')}
        {next && <> · next: <b>{next.job}</b> at {next.at_local}</>}
      </div>
      <table style={{ width: '100%', marginTop: 8, fontSize: 12 }}>
        <thead><tr><th style={{ textAlign: 'left' }}>recent job</th><th>status</th><th>duration</th><th>started</th><th style={{ textAlign: 'left' }}>notes</th></tr></thead>
        <tbody>
          {plan.recent_jobs.slice(0, 12).map((r) => (
            <tr key={r.id}>
              <td>{r.job}</td>
              <td style={{ textAlign: 'center' }}><StatePill state={r.status === 'ok' ? 'ok' : r.status === 'error' ? 'stale' : 'warn'} /></td>
              <td style={{ textAlign: 'center' }}>{r.duration_s >= 60 ? `${(r.duration_s / 60).toFixed(1)}m` : `${Math.round(r.duration_s)}s`}</td>
              <td style={{ textAlign: 'center' }}>{relTime(r.started_at)}</td>
              <td className="hint" style={{ overflowWrap: 'anywhere' }}>{(r.notes ?? '').slice(0, 90)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

import { useEffect, useState } from 'react'
import { api, type EventRow, type EventSummary, type ResearchEval, type ResearchSpend, type StudyRow } from '../lib/api'

// Watcher event stream (agent.sqlite `events`): news RSS, GDELT, Bluesky
// outlet/member posts and loader completions, deduplicated and triaged 1-5.
// Read-only; refreshes every 60 s. The research ladder (Phase 3) links a
// study_id onto rows it studies.
const LEVEL_LABEL: Record<number, string> = {
  1: 'wire', 2: 'velocity', 3: 'gov action', 4: 'company+gov', 5: 'official+money',
}
const LEVEL_TONE: Record<number, string> = {
  1: 'var(--muted, #888)', 2: '#5b8def', 3: '#e0a03c', 4: '#e8712d', 5: '#d63a3a',
}

function ago(iso: string | null): string {
  if (!iso) return ''
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
  if (s < 90) return `${Math.round(s)}s ago`
  if (s < 5400) return `${Math.round(s / 60)}m ago`
  if (s < 172800) return `${Math.round(s / 3600)}h ago`
  return `${Math.round(s / 86400)}d ago`
}

export default function EventsView() {
  const [events, setEvents] = useState<EventRow[]>([])
  const [summary, setSummary] = useState<EventSummary | null>(null)
  const [levelMin, setLevelMin] = useState(1)
  const [status, setStatus] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [studies, setStudies] = useState<StudyRow[]>([])
  const [spend, setSpend] = useState<ResearchSpend | null>(null)
  const [open, setOpen] = useState<StudyRow | null>(null)
  const [evalStats, setEval] = useState<ResearchEval | null>(null)

  const load = () => {
    Promise.all([api.events({ limit: 150, level_min: levelMin, status }), api.eventsSummary()])
      .then(([e, s]) => { setEvents(e.events); setSummary(s); setErr(null) })
      .catch((e) => setErr(String(e.message || e)))
    api.studies({ limit: 30 }).then((r) => setStudies(r.studies)).catch(() => {})
    api.researchSpend().then(setSpend).catch(() => {})
    api.researchEval().then(setEval).catch(() => {})
  }
  useEffect(() => { load(); const t = setInterval(load, 60_000); return () => clearInterval(t) },
    [levelMin, status])  // eslint-disable-line react-hooks/exhaustive-deps

  if (err) return <div className="card" style={{ marginTop: 16 }}><div className="empty">events unavailable — {err}</div></div>

  return (
    <div style={{ maxWidth: 860, margin: '0 auto', display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="card" style={{ padding: '10px 14px', display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
        <h2 style={{ margin: 0 }}>Events</h2>
        <span className="hint">
          {summary ? `${summary.total} total · ${summary.last_24h} in 24h · latest ${ago(summary.latest_seen_at)}` : '…'}
        </span>
        {summary && (
          <span className="hint" style={{ display: 'flex', gap: 6 }}>
            {[1, 2, 3, 4, 5].map((l) => (
              <span key={l} style={{ color: LEVEL_TONE[l] }}>L{l}:{summary.by_level[String(l)] ?? 0}</span>
            ))}
          </span>
        )}
        <label style={{ marginLeft: 'auto' }} className="hint">
          min level{' '}
          <select value={levelMin} onChange={(e) => setLevelMin(Number(e.target.value))}>
            {[1, 2, 3, 4, 5].map((l) => <option key={l} value={l}>{l} · {LEVEL_LABEL[l]}</option>)}
          </select>
        </label>
        <label className="hint">
          status{' '}
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">all</option>
            <option value="new">new</option>
            <option value="queued">queued</option>
            <option value="studied">studied</option>
            <option value="ignored">ignored</option>
          </select>
        </label>
      </div>

      {spend && (
        <div className="card" style={{ padding: '8px 14px', display: 'flex', gap: 14, flexWrap: 'wrap', alignItems: 'baseline' }}>
          <span className="hint">research spend today</span>
          <b>${spend.today_usd.toFixed(2)}</b>
          <span className="hint">remaining ${spend.remaining_usd.toFixed(2)} of ${spend.daily_cap_usd}/day (+${spend.weekend_pool_usd} weekend pool)</span>
          <span className="hint" style={{ marginLeft: 'auto' }}>
            studies: {Object.entries(spend.studies).map(([k, v]) => `${k} ${v}`).join(' · ') || 'none'}
          </span>
        </div>
      )}

      {evalStats && evalStats.by_family.length > 0 && (
        <div className="card" style={{ padding: '8px 12px' }}>
          <div style={{ display: 'flex', alignItems: 'baseline', gap: 10 }}>
            <h3 style={{ margin: 0 }}>Edge by hypothesis family</h3>
            <span className="hint">paper twins at horizon · {evalStats.closed} matured, {evalStats.open} open · demotion at n ≥ {evalStats.gate_min_n} with abnormal ≤ 0</span>
          </div>
          <table style={{ width: '100%', marginTop: 6, fontSize: 13 }}>
            <thead><tr><th style={{ textAlign: 'left' }}>family</th><th>n</th><th>mean ret</th><th>abnormal</th><th>hit</th><th>t</th><th>gate</th></tr></thead>
            <tbody>
              {evalStats.by_family.map((f) => {
                const g = evalStats.gates[f.family ?? '']
                const o = evalStats.overrides[f.family ?? '']
                const live = o && 'live' in o ? o.live : (g ? g.live === 1 : true)
                return (
                  <tr key={f.family}>
                    <td>{f.family}</td>
                    <td style={{ textAlign: 'center' }}>{f.n}</td>
                    <td style={{ textAlign: 'center' }}>{(f.mean_ret * 100).toFixed(2)}%</td>
                    <td style={{ textAlign: 'center' }}>{f.mean_abn == null ? '—' : `${(f.mean_abn * 100).toFixed(2)}%`}</td>
                    <td style={{ textAlign: 'center' }}>{f.hit_rate.toFixed(2)}</td>
                    <td style={{ textAlign: 'center' }}>{f.t_stat == null ? '—' : f.t_stat.toFixed(2)}</td>
                    <td style={{ textAlign: 'center', color: live ? 'inherit' : '#d63a3a' }} title={g?.reason ?? ''}>
                      {live ? 'live' : 'paper-only'}{o && 'live' in o ? ' (override)' : ''}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      {studies.length > 0 && (
        <div className="card" style={{ padding: '8px 12px' }}>
          <div style={{ display: 'flex', alignItems: 'baseline', gap: 10 }}>
            <h3 style={{ margin: 0 }}>Action studies</h3>
            <span className="hint">newest first · click for the chain, positions and albatross</span>
          </div>
          {studies.map((s) => (
            <div key={s.id} style={{ padding: '6px 0', borderTop: '1px solid var(--line, #333)', cursor: 'pointer' }}
                 onClick={() => setOpen(open?.id === s.id ? null : s)}>
              <div style={{ display: 'flex', gap: 8, alignItems: 'baseline', flexWrap: 'wrap' }}>
                <span style={{ fontWeight: 700, color: LEVEL_TONE[s.level] }}>#{s.id} L{s.level}</span>
                <span className="chip">{s.family}</span>
                <span className="hint">{s.status} · {s.model ?? '—'} · ${s.cost_usd.toFixed(2)} · {ago(s.created_at)}</span>
                {s.positions.map((p) => (
                  <span key={p.id} className="chip" title={p.invalidation ?? ''}>
                    {p.direction === 'short' ? '▼' : '▲'} {p.ticker} {p.instrument !== 'equity' ? p.instrument : ''}{p.executed ? '' : ' (paper)'}
                  </span>
                ))}
              </div>
              <div style={{ marginTop: 2 }}>{s.thesis}</div>
              {open?.id === s.id && (
                <div className="hint" style={{ marginTop: 6, whiteSpace: 'pre-wrap' }}>
                  {(s.study?.consequence_chain ?? []).map((c: any, i: number) => (
                    <div key={i}>→ {c.actor}: {c.mechanism} ({c.direction}, ~{c.lag_days}d, p={c.confidence})</div>
                  ))}
                  {(s.study?.positions ?? []).map((p: any, i: number) => (
                    <div key={i} style={{ marginTop: 4 }}>
                      <b>{p.direction} {p.ticker}</b> via {p.instrument} · conviction {p.conviction} · {p.horizon_days}d
                      <div>why unseen: {p.why_unseen}</div>
                      <div>invalidation: {p.invalidation}</div>
                    </div>
                  ))}
                  {s.study?.albatross && (
                    <div style={{ marginTop: 6 }}><b>albatross:</b> {s.study.albatross.idea}
                      {s.study.albatross.ticker ? ` (${s.study.albatross.ticker})` : ''} — {s.study.albatross.why_market_misses_it}</div>
                  )}
                  {(s.study?.data_gaps ?? []).length > 0 && <div style={{ marginTop: 6 }}>gaps: {s.study.data_gaps.join('; ')}</div>}
                  {(s.study?.sources ?? []).length > 0 && (
                    <div style={{ marginTop: 4 }}>sources: {s.study.sources.map((u: string, i: number) =>
                      <a key={i} href={u} target="_blank" rel="noreferrer" style={{ marginRight: 6 }}>[{i + 1}]</a>)}</div>
                  )}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {events.map((ev) => (
        <div key={ev.id} className="card" style={{ padding: '8px 12px', display: 'grid', gridTemplateColumns: '84px 1fr', gap: 10, alignItems: 'start' }}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
            <span style={{ fontWeight: 700, color: LEVEL_TONE[ev.level] }}>L{ev.level}</span>
            <span className="hint" style={{ fontSize: 11 }}>{LEVEL_LABEL[ev.level]}</span>
            <span className="hint" style={{ fontSize: 11 }}>{ago(ev.seen_at)}</span>
          </div>
          <div style={{ minWidth: 0 }}>
            <div style={{ display: 'flex', gap: 8, alignItems: 'baseline', flexWrap: 'wrap' }}>
              <span className="hint">{ev.source}{ev.meta?.handle ? ` · @${ev.meta.handle}` : ''}</span>
              {ev.tickers.map((t) => <span key={t} className="chip">{t}</span>)}
              {ev.status !== 'new' && <span className="hint">· {ev.status}{ev.study_id ? ` #${ev.study_id}` : ''}</span>}
            </div>
            <div style={{ marginTop: 2, overflowWrap: 'anywhere' }}>
              {ev.url ? <a href={ev.url} target="_blank" rel="noreferrer">{ev.title}</a> : ev.title}
            </div>
            {ev.kind === 'post' && ev.text && ev.text.length > ev.title.length &&
              <div className="hint" style={{ marginTop: 2, whiteSpace: 'pre-wrap' }}>{ev.text}</div>}
          </div>
        </div>
      ))}

      {events.length === 0 &&
        <div className="card"><div className="empty">
          no events yet — the conductor's watchers fill this (RSS every 5 min, GDELT every 15, Bluesky live)
        </div></div>}
    </div>
  )
}

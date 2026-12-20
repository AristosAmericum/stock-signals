import { Fragment, useEffect, useMemo, useState } from 'react'
import { api, type LedgerRow } from '../lib/api'
import { useCollapse } from '../lib/useCollapse'
import Ticker from './Ticker'

// Local calendar day — the ledger's `day` column is the agent's local trading
// day, so "today" must be the browser's today, not UTC's.
function todayLocal(): string {
  const d = new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

function clock(ts: string): string {
  const t = Date.parse(ts)
  if (Number.isNaN(t)) return ts.slice(11, 16)
  return new Date(t).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

// "hold +2.3%" -> 0.023. The hold row's P&L only exists inside its `why`
// string (the ledger carries no per-row distance), so the group summary reads
// it back out to name the position closest to trouble.
function holdPnl(why: string): number | null {
  const m = /([+-]?\d+(?:\.\d+)?)%/.exec(why)
  return m ? Number(m[1]) / 100 : null
}

function open(key: string) {
  window.location.hash = `#dissect?key=${key}`
}

type Grouped = 'hold' | 'skip'
type Item =
  | { type: 'row'; row: LedgerRow }
  | { type: 'group'; kind: Grouped; id: string; ts: string; rows: LedgerRow[] }

// "not_top_n (cand #12 > top_n 10)" -> "not_top_n": the skip reason is the
// first word of its why string.
function skipReason(why: string): string {
  return (why || '').split(/[\s(]/)[0] || 'skip'
}

/**
 * What the machine did today, newest first. Every line is a decision the
 * Dissect tab can explain, so every line is a link into it.
 *
 * Holds and skips are the loud majority — one hold per position per risk
 * check, ~40 skips per trading cycle — so each collapses into one line per
 * run and expands on demand. Nothing else is aggregated: a buy, a reject and
 * an error each earn their own line.
 */
export default function ActivityFeed() {
  const [rows, setRows] = useState<LedgerRow[] | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [expanded, setExpanded] = useState<Record<string, boolean>>({})
  const { open: shown, toggle } = useCollapse('activity-feed')

  useEffect(() => {
    let alive = true
    const day = todayLocal()
    const load = () => api.ledger({ from: day, to: day, limit: 500 })
      .then((r) => { if (alive) { setRows(r.rows); setErr(null) } })
      .catch((e) => { if (alive) setErr(String(e.message || e)) })
    load()
    const t = setInterval(load, 60_000)
    return () => { alive = false; clearInterval(t) }
  }, [])

  const items = useMemo<Item[]>(() => {
    if (!rows) return []
    const sorted = [...rows].sort((a, b) => (a.ts < b.ts ? 1 : a.ts > b.ts ? -1 : 0))
    const out: Item[] = []
    const groups = new Map<string, Item & { type: 'group' }>()
    for (const r of sorted) {
      if (r.kind === 'hold' || r.kind === 'skip') {
        const id = `${r.kind}:${r.run_id ?? 'na'}:${r.status ?? ''}`
        const g = groups.get(id)
        if (g) { g.rows.push(r); continue }
        const fresh = { type: 'group' as const, kind: r.kind as Grouped, id, ts: r.ts, rows: [r] }
        groups.set(id, fresh)
        out.push(fresh)
      } else {
        out.push({ type: 'row', row: r })
      }
    }
    return out
  }, [rows])

  const body = () => {
    if (err) return <div className="empty">Activity unavailable — {err}</div>
    if (!rows) return <div className="empty">loading…</div>
    if (!items.length) return <div className="empty">Nothing decided today yet.</div>
    return (
      <div className="scrollx">
        <table className="ledger">
          <tbody>
            {items.map((it) => {
              if (it.type === 'row') {
                const r = it.row
                return (
                  <tr key={r.key} onClick={() => open(r.key)} title="Open in Dissect">
                    <td className="mono muted feed-when">{clock(r.ts)}</td>
                    <td><span className={`kind kind-${r.kind}`}>{r.kind}</span></td>
                    <td className="mono feed-tk">{r.ticker ? <Ticker symbol={r.ticker} /> : '—'}</td>
                    <td className="why">{r.why}</td>
                    <td className="mono muted feed-src">{r.source}</td>
                  </tr>
                )
              }
              const isOpen = !!expanded[it.id]
              let summary: string
              let title: string
              if (it.kind === 'hold') {
                const worst = it.rows
                  .map((r) => ({ r, p: holdPnl(r.why) }))
                  .filter((x) => x.p != null)
                  .sort((a, b) => (a.p as number) - (b.p as number))[0]
                summary = worst && worst.p != null
                  ? `worst ${worst.r.ticker} ${(worst.p * 100).toFixed(1)}%`
                  : it.rows.map((r) => r.ticker).filter(Boolean).join(' ')
                title = 'Every position the exit engine looked at in this check'
              } else {
                const byReason = new Map<string, number>()
                for (const r of it.rows) byReason.set(skipReason(r.why), (byReason.get(skipReason(r.why)) ?? 0) + 1)
                summary = [...byReason.entries()]
                  .sort((a, b) => b[1] - a[1])
                  .map(([k, n]) => `${n} ${k}`).join(' · ')
                title = 'Scored names this cycle passed over, and why'
              }
              return (
                <Fragment key={it.id}>
                  <tr onClick={() => setExpanded((s) => ({ ...s, [it.id]: !isOpen }))} title={title}>
                    <td className="mono muted feed-when">{clock(it.ts)}</td>
                    <td><span className={`kind kind-${it.kind}`}>{it.kind} ×{it.rows.length}</span></td>
                    <td className="mono feed-tk">{isOpen ? '▴' : '▾'}</td>
                    <td className="why">{summary}</td>
                    <td className="mono muted feed-src">{it.kind === 'hold' ? it.rows[0].status : it.rows[0].source}</td>
                  </tr>
                  {isOpen && it.rows.map((r) => (
                    <tr key={r.key} className="feed-child" onClick={() => open(r.key)} title="Open in Dissect">
                      <td className="mono muted feed-when"></td>
                      <td className="mono muted feed-when">↳</td>
                      <td className="mono feed-tk">{r.ticker ? <Ticker symbol={r.ticker} /> : '—'}</td>
                      <td className="why">{r.why}</td>
                      <td className="mono muted feed-src">{r.source}</td>
                    </tr>
                  ))}
                </Fragment>
              )
            })}
          </tbody>
        </table>
      </div>
    )
  }

  return (
    <div className="card">
      <div className="card-hd" onClick={toggle}>
        <h2>Today</h2>
        <span className="hint">every decision · click a line to dissect it</span>
        <button className="collapse-btn" aria-label={shown ? 'Collapse' : 'Expand'}>{shown ? '▴' : '▾'}</button>
      </div>
      {shown && body()}
    </div>
  )
}

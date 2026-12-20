import { useEffect, useState } from 'react'
import { api, type ConductorPlan, type ConductorSlot, type JobRun } from '../lib/api'
import { relTime } from '../lib/thermal'

function localDay(offsetDays = 0): string {
  const d = new Date()
  d.setDate(d.getDate() + offsetDays)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

// The plan's at_local is already formatted for the conductor's timezone; keep
// it verbatim rather than re-deriving a time the daemon disagrees with.
function slotTime(s: ConductorSlot): string {
  return s.at_local?.slice(11, 16) || s.at.slice(11, 16)
}

// Compact "how long until" for a future ISO timestamp (relTime only looks
// backwards).
function until(iso: string, now: number): string {
  const s = (Date.parse(iso) - now) / 1000
  if (!Number.isFinite(s) || s <= 0) return 'now'
  if (s < 60) return `${Math.floor(s)}s`
  if (s < 3600) return `${Math.floor(s / 60)}m`
  return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`
}

function argSummary(args: Record<string, unknown>): string {
  const parts = Object.entries(args || {})
    .filter(([, v]) => v !== null && v !== undefined && v !== false)
    .map(([k, v]) => (v === true ? k : `${k}=${v}`))
  return parts.join(' ')
}

/**
 * What the conductor does next, and how the last trading cycle went. The
 * schedule is autonomous, so this card is the only warning the operator gets
 * before the machine acts — it is deliberately a plain list of times.
 */
export default function UpNext() {
  const [today, setToday] = useState<ConductorPlan | null>(null)
  const [tomorrow, setTomorrow] = useState<ConductorPlan | null>(null)
  const [err, setErr] = useState<string | null>(null)
  // "now" is refreshed with the plan rather than read during render, so a
  // re-render can never reshuffle the list under the operator's cursor.
  const [now, setNow] = useState(0)

  useEffect(() => {
    let alive = true
    const load = () => {
      api.conductorPlan()
        .then((p) => { if (alive) { setToday(p); setNow(Date.now()); setErr(null) } })
        .catch((e) => { if (alive) setErr(String(e.message || e)) })
      api.conductorPlan(localDay(1))
        .then((p) => { if (alive) setTomorrow(p) })
        .catch(() => { /* tomorrow is a bonus; today's plan is the point */ })
    }
    load()
    const t = setInterval(load, 60_000)
    return () => { alive = false; clearInterval(t) }
  }, [])

  const remaining: ConductorSlot[] = (today?.slots ?? []).filter((s) => Date.parse(s.at) > now)
  // A run of the same job (study_cycle every 15 min, risk_check every 15 min)
  // is one line: first time, count, last time. Distinct jobs keep their own.
  type Run = { first: ConductorSlot; last: ConductorSlot; n: number }
  const runs: Run[] = []
  for (const s of remaining) {
    const prev = runs[runs.length - 1]
    if (prev && prev.last.job === s.job && argSummary(prev.last.args) === argSummary(s.args)) {
      prev.last = s; prev.n += 1
    } else {
      runs.push({ first: s, last: s, n: 1 })
    }
  }
  const first = tomorrow?.slots?.[0]
  const lastCycle: JobRun | undefined = (today?.recent_jobs ?? [])
    .filter((j) => j.job === 'trading_cycle')
    .sort((a, b) => (a.started_at < b.started_at ? 1 : -1))[0]

  return (
    <div className="card">
      <div className="card-hd">
        <h2>Up next</h2>
        <span className="hint">
          {today ? `${today.day} · ${today.kind}${today.local_tz ? ` · ${today.local_tz}` : ''}` : 'conductor plan'}
        </span>
      </div>
      <div className="card-body upnext">
        {err && <div className="empty">Plan unavailable — {err}</div>}
        {!err && !today && <div className="empty">loading…</div>}
        {today?.kill && (
          <div className="upnext-kill mono">KILL file present — the next cycle aborts before trading.</div>
        )}
        {today && remaining.length === 0 && (
          <div className="muted mono">Nothing left on today's plan.</div>
        )}
        {runs.map((r, i) => (
          <div className="upnext-row" key={`${r.first.at}-${i}`}>
            <span className="mono upnext-at">{slotTime(r.first)}</span>
            <span className="mono upnext-job">{r.first.job}</span>
            <span className="mono muted upnext-args">
              {r.n > 1 ? `×${r.n} until ${slotTime(r.last)}` : argSummary(r.first.args)}
            </span>
            <span className="mono muted upnext-in">in {until(r.first.at, now)}</span>
          </div>
        ))}
        {first && (
          <div className="upnext-row next-day">
            <span className="mono upnext-at">{localDay(1).slice(5)} {slotTime(first)}</span>
            <span className="mono upnext-job">{first.job}</span>
            <span className="mono muted upnext-args">{argSummary(first.args)}</span>
            <span className="mono muted upnext-in">tomorrow</span>
          </div>
        )}
        {lastCycle && (
          <div className="upnext-last mono muted">
            last trading_cycle · <span className={lastCycle.status === 'ok' ? 'gain' : 'loss'}>{lastCycle.status}</span>
            {' · '}{relTime(lastCycle.started_at)} ago · {Math.round(lastCycle.duration_s)}s
            {lastCycle.notes ? ` · ${lastCycle.notes}` : ''}
          </div>
        )}
      </div>
    </div>
  )
}

import { useEffect, useState } from 'react'
import { api, type AccountSummary, type LifecycleRow, type OpenOrder, type Score } from '../lib/api'
import { useCollapse } from '../lib/useCollapse'
import KpiStrip from '../components/KpiStrip'
import GuardrailRow from '../components/GuardrailRow'
import EquityCurve from '../components/EquityCurve'
import PositionsLifecycle from '../components/PositionsLifecycle'
import OpenOrdersTable from '../components/OpenOrdersTable'
import ActivityFeed from '../components/ActivityFeed'
import UpNext from '../components/UpNext'
import SignalTape from '../components/SignalTape'
import PriceChart from '../components/PriceChart'
import './account.css'

const POLL_MS = 60_000

/**
 * The account statement: one column, read top to bottom — what it is worth,
 * how much room the guardrails leave, the shape of the month, what is held,
 * what the machine did today and what it does next.
 *
 * The conductor trades on its own, so this view only reads. The single
 * exception is the per-position emergency sell inside `PositionsLifecycle`.
 */
export default function AccountView() {
  const [summary, setSummary] = useState<AccountSummary | null>(null)
  const [sumErr, setSumErr] = useState<string | null>(null)
  const [positions, setPositions] = useState<LifecycleRow[]>([])
  const [posErr, setPosErr] = useState<string | null>(null)
  const [orders, setOrders] = useState<OpenOrder[]>([])
  const [scores, setScores] = useState<Score[]>([])
  const [selected, setSelected] = useState('')
  const [nonce, setNonce] = useState(0)
  const tape = useCollapse('account-signal-tape', false)

  // Broker-backed state on a 60 s beat: fast enough to watch a cycle land,
  // slow enough not to hammer the RH token.
  useEffect(() => {
    let alive = true
    const load = () => {
      api.accountSummary()
        .then((s) => { if (alive) { setSummary(s); setSumErr(null) } })
        .catch((e) => { if (alive) setSumErr(String(e.message || e)) })
      api.accountPositions()
        .then((r) => { if (alive) { setPositions(r.positions); setPosErr(null) } })
        .catch((e) => { if (alive) setPosErr(String(e.message || e)) })
      api.openOrders()
        .then((r) => { if (alive) setOrders(r.orders) })
        .catch(() => { if (alive) setOrders([]) })
    }
    load()
    const t = setInterval(load, POLL_MS)
    return () => { alive = false; clearInterval(t) }
  }, [nonce])

  useEffect(() => {
    let alive = true
    api.scores()
      .then((r) => { if (alive) setScores(r.scores) })
      .catch(() => { /* the tape is context, not state — stay quiet */ })
    return () => { alive = false }
  }, [])

  // Nothing picked yet? Chart the first holding (else the top-ranked name).
  // Derived, not stored: an effect that seeds state would fight the click.
  const shown = selected || positions[0]?.ticker || scores[0]?.ticker || ''

  return (
    <div className="stack account-view">
      <KpiStrip summary={summary} error={sumErr} />
      <GuardrailRow g={summary?.guardrails ?? null} />
      <EquityCurve />
      <PositionsLifecycle
        rows={positions} error={posErr}
        dryRun={summary ? summary.dry_run : null}
        selected={shown} onSelect={setSelected}
        onChanged={() => setNonce((n) => n + 1)}
      />
      {orders.length > 0 && <OpenOrdersTable orders={orders} />}
      <ActivityFeed />
      <UpNext />
      <div className="card">
        <div className="card-hd" onClick={tape.toggle}>
          <h2>Today's ranking</h2>
          <span className="hint">composite scores · click a row to chart it</span>
          <button className="collapse-btn" aria-label={tape.open ? 'Collapse' : 'Expand'}>
            {tape.open ? '▴' : '▾'}
          </button>
        </div>
        {tape.open && <SignalTape scores={scores} selected={shown} onSelect={setSelected} />}
      </div>
      {shown && <PriceChart ticker={shown} />}
    </div>
  )
}

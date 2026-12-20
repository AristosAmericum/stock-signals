import { useState } from 'react'
import { api, type LifecycleRow } from '../lib/api'
import { usd, relTime } from '../lib/thermal'
import { useCollapse } from '../lib/useCollapse'
import Ticker from './Ticker'

// Fractional move (0.0123) as a signed percent; every distance column is
// "how far the price has to travel", so the sign carries the direction.
function fpct(n: number | null | undefined, d = 1): string {
  return n == null ? '—' : `${n >= 0 ? '+' : ''}${(n * 100).toFixed(d)}%`
}

function cls(n: number | null | undefined): string {
  return n == null ? 'muted' : n >= 0 ? 'gain' : 'loss'
}

// A distance is urgent when the price is within 2 % of firing the rule.
function nearCls(n: number | null | undefined): string {
  return n != null && Math.abs(n) <= 0.02 ? 'near' : ''
}

function sourceLabel(r: LifecycleRow): string {
  if (!r.agent_opened) return 'manual'
  if (r.study_id != null) return `study #${r.study_id}${r.family ? ` ${r.family}` : ''}`
  return r.source ?? 'agent'
}

/**
 * Every holding with the agent's lifecycle state on it: where the exit rules
 * currently stand for the ones it opened, and an explicit "manual" tag for the
 * ones it must never touch.
 *
 * The sell button is the console's ONE remaining write, and it exists for a
 * single reason: the operator getting out of a position the machine will not
 * exit on its own. It is offered only on agent-opened rows because
 * `manual_order`'s sells are still restricted to what the agent owns.
 */
export default function PositionsLifecycle({ rows, dryRun, error, selected, onSelect, onChanged }: {
  // `dryRun` is null when the account summary has not loaded (or failed). The
  // confirm dialog must never read that as "simulated": on the mini a real
  // market sell would follow the reassurance.
  rows: LifecycleRow[]; dryRun: boolean | null; error: string | null
  selected: string; onSelect: (t: string) => void; onChanged: () => void
}) {
  const { open, toggle } = useCollapse('positions-lifecycle')
  const [busy, setBusy] = useState<string | null>(null)
  const [sellErr, setSellErr] = useState<string | null>(null)

  async function sell(r: LifecycleRow) {
    const qty = r.quantity
    const warn = dryRun === null
      ? 'MODE UNKNOWN (account summary unavailable) — this MAY place a REAL sell order.'
      : dryRun
        ? 'This process is in DRY-RUN: the order is simulated.'
        : 'LIVE — this places a REAL sell order in the Robinhood account.'
    if (!window.confirm(`Sell ${qty} ${r.ticker}?\n\n${warn}`)) return
    setBusy(r.ticker)
    setSellErr(null)
    try {
      await api.manualOrder({ ticker: r.ticker, side: 'sell', confirm: true })
      onChanged()
    } catch (e) {
      setSellErr(`${r.ticker}: ${String((e as Error).message || e)}`)
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="card">
      <div className="card-hd" onClick={toggle}>
        <h2>Positions</h2>
        <span className="hint">{rows.length} held · exit distances are agent-opened only</span>
        <button className="collapse-btn" aria-label={open ? 'Collapse' : 'Expand'}>{open ? '▴' : '▾'}</button>
      </div>
      {open && (
        error && !rows.length ? <div className="empty">Positions unavailable — {error}</div>
        : rows.length === 0 ? <div className="empty">No open positions.</div>
        : (
          <>
            {sellErr && <div className="empty" style={{ color: 'var(--red)' }}>{sellErr}</div>}
            <div className="scrollx">
              <table className="tbl pos-tbl">
                <thead><tr>
                  <th>ticker</th>
                  <th>source</th>
                  <th className="mono">entry</th>
                  <th className="mono">last</th>
                  <th className="mono">P&L</th>
                  <th className="mono" title="drawdown from the high-water mark">hwm dd</th>
                  <th className="mono" title="price move to the hard stop">to stop</th>
                  <th className="mono" title="price move to the trailing stop (— until armed)">to trail</th>
                  <th className="mono" title="price move to the next unfired take-profit tier">to TP</th>
                  <th className="mono" title="days held / days left before max_holding_days">age</th>
                  <th className="mono" title="take-profit tiers already scaled out">tiers</th>
                  <th></th>
                </tr></thead>
                <tbody>{rows.map((r) => (
                  <tr key={r.ticker} className={selected === r.ticker ? 'sel-row' : ''}
                    onClick={() => onSelect(r.ticker)}>
                    <td className="mono"><Ticker symbol={r.ticker} /></td>
                    <td className="mono muted" title={r.entry_ts ? `opened ${r.entry_ts}` : 'not opened by the agent'}>
                      {sourceLabel(r)}
                    </td>
                    <td className="mono">
                      {usd(r.average_buy_price)}
                      {r.entry_ts && <span className="muted"> · {relTime(r.entry_ts)}</span>}
                    </td>
                    <td className="mono">{usd(r.price)}</td>
                    <td className={`mono ${cls(r.pnl_pct)}`}>{fpct(r.pnl_pct)}</td>
                    <td className={`mono ${cls(r.dd_from_hwm_pct)}`}>{fpct(r.dd_from_hwm_pct)}</td>
                    <td className={`mono ${nearCls(r.dist_stop_pct)}`}>{fpct(r.dist_stop_pct)}</td>
                    <td className={`mono ${nearCls(r.dist_trail_pct)}`}>{fpct(r.dist_trail_pct)}</td>
                    <td className={`mono ${nearCls(r.dist_tp_pct)}`}>{fpct(r.dist_tp_pct)}</td>
                    <td className="mono">
                      {r.held_days == null ? '—' : `${r.held_days}d`}
                      {r.days_to_max_age != null && <span className="muted"> / {r.days_to_max_age}d left</span>}
                    </td>
                    <td className="mono">{r.tiers_fired ?? '—'}</td>
                    <td onClick={(e) => e.stopPropagation()}>
                      {r.agent_opened ? (
                        <button className="btn btn-sm btn-danger" disabled={busy === r.ticker}
                          title="Emergency exit — sells the whole position at market"
                          onClick={() => sell(r)}>
                          {busy === r.ticker ? '…' : 'sell'}
                        </button>
                      ) : (
                        <span className="muted mono" style={{ fontSize: 11 }}>—</span>
                      )}
                    </td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
            <div className="muted mono pos-foot">
              Distances are fractional price moves: stop/trail ≤ 0 (down to the exit), TP ≥ 0 (up to the next tier).
              Manual holdings show no lifecycle — the agent never sells what it did not open.
            </div>
          </>
        )
      )}
    </div>
  )
}

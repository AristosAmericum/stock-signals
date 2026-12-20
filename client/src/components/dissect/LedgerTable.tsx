import type { LedgerRow } from '../../lib/api'
import Ticker from '../Ticker'
import {
  DASH, fmtDayTime, fmtPct, fmtTs, fmtUsd, outcomeHeaderTitle, rowOutcomeTitle, signClass,
} from './evidence'

// The trial month as one flat list: every trade, hold, skip, study and failed
// cycle, newest first. One row = one decision; the drawer explains it.

const HORIZONS: { n: number; label: string; get: (r: LedgerRow) => number | null }[] = [
  { n: 1, label: '+1d', get: (r) => r.outcome.r1 },
  { n: 5, label: '+5d', get: (r) => r.outcome.r5 },
  { n: 20, label: '+20d', get: (r) => r.outcome.r20 },
]

export default function LedgerTable({
  rows, total, page, pageSize, loading, error, selectedKey, onSelect, onPage,
}: {
  rows: LedgerRow[]
  total: number
  page: number
  pageSize: number
  loading: boolean
  error: string | null
  selectedKey: string | null
  onSelect: (key: string) => void
  onPage: (page: number) => void
}) {
  const first = total ? (page - 1) * pageSize + 1 : 0
  const last = Math.min(page * pageSize, total)
  const maxPage = Math.max(1, Math.ceil(total / pageSize))

  return (
    <div className="card">
      <div className="card-hd" style={{ cursor: 'default' }}>
        <h2>decision ledger</h2>
        <span className="hint">{loading ? 'loading…' : `${first}–${last} of ${total}`}</span>
      </div>
      {error ? (
        <div className="empty">ledger unavailable — {error}</div>
      ) : !rows.length ? (
        <div className="empty">{loading ? 'loading…' : 'no decisions match these filters'}</div>
      ) : (
        <div className="scrollx">
          <table className="ledger">
            <thead>
              <tr>
                <th className="mono">when</th>
                <th>kind</th>
                <th>ticker</th>
                <th>source</th>
                <th>why</th>
                {HORIZONS.map((h) => (
                  <th key={h.label} className="mono" style={{ textAlign: 'right' }}
                    title={outcomeHeaderTitle(h.n)}>{h.label}</th>
                ))}
                <th className="mono" style={{ textAlign: 'right' }}
                  title="Realized P&L of the closed lot(s) behind this row (FIFO).">realized</th>
                <th title="Your verdict / note on this decision">✎</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.key} className={r.key === selectedKey ? 'sel-row' : ''}
                  onClick={() => onSelect(r.key)}>
                  <td className="mono" title={fmtTs(r.ts)}>{fmtDayTime(r.ts)}</td>
                  <td><span className={`kind kind-${r.kind}`}>{r.kind}</span></td>
                  <td className="mono">{r.ticker ? <Ticker symbol={r.ticker} /> : DASH}</td>
                  <td className="mono" title={r.family ? `family ${r.family}` : undefined}>
                    {r.source}{r.family ? ` · ${r.family}` : ''}
                  </td>
                  <td className="why" title={r.why}>{r.why || DASH}</td>
                  {HORIZONS.map((h) => {
                    const v = h.get(r)
                    return (
                      <td key={h.label} className={`num ${signClass(v)}`}
                        title={rowOutcomeTitle(r, h.n)}>{fmtPct(v)}</td>
                    )
                  })}
                  <td className={`num ${signClass(r.outcome.realized_usd)}`}>
                    {fmtUsd(r.outcome.realized_usd)}
                  </td>
                  <td className="mono">
                    {r.verdict
                      ? <span className={`pill dsc-verdict-${r.verdict}`}>{r.verdict}</span>
                      : r.annotated ? '✎' : ''}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="dsc-pager">
        <button className="btn btn-sm" disabled={page <= 1 || loading}
          onClick={() => onPage(page - 1)}>← prev</button>
        <span className="muted mono">page {page} / {maxPage}</span>
        <button className="btn btn-sm" disabled={page >= maxPage || loading}
          onClick={() => onPage(page + 1)}>next →</button>
      </div>
    </div>
  )
}

import { useEffect, useState } from 'react'
import { api } from '../lib/api'
import { usd } from '../lib/thermal'
import { useCollapse } from '../lib/useCollapse'
import ResizableLayout from '../components/ResizableLayout'
import Ticker from '../components/Ticker'

export default function CongressView() {
  const [topTickers, setTopTickers] = useState<any[]>([])
  const [topTraders, setTopTraders] = useState<any[]>([])
  const [recent, setRecent] = useState<any[]>([])
  const [err, setErr] = useState<string | null>(null)
  const tickersCollapse = useCollapse('congress-tickers')
  const tradersCollapse = useCollapse('congress-traders')
  const recentCollapse = useCollapse('congress-recent')

  useEffect(() => {
    const run = async () => {
      try {
        const a = await api.refSql(
          'SELECT ticker, COUNT(*) n FROM trades GROUP BY ticker ORDER BY n DESC LIMIT 15')
        setTopTickers(a.rows)
        const b = await api.refSql(
          'SELECT m.full_name name, m.party party, m.chamber chamber, COUNT(*) n ' +
          'FROM trades t JOIN members m ON t.bioguide_id=m.bioguide_id ' +
          'GROUP BY t.bioguide_id ORDER BY n DESC LIMIT 12')
        setTopTraders(b.rows)
        const c = await api.refSql(
          'SELECT t.txn_date, t.ticker, t.txn_type, t.amount_min, t.amount_max, ' +
          't.disclosure_lag_days lag, m.full_name name FROM trades t ' +
          'LEFT JOIN members m ON t.bioguide_id=m.bioguide_id ORDER BY t.txn_date DESC LIMIT 25')
        setRecent(c.rows)
      } catch (e: any) { setErr(String(e.message || e)) }
    }
    run()
  }, [])

  if (err) return (
    <div className="card" style={{ marginTop: 16 }}>
      <div className="empty">
        Reference DB unavailable — {err}. Run <code>python -m src.dataset.build --source members --merge</code> to populate it.
      </div>
    </div>
  )

  const rail = (
    <>
      <div className="card">
        <div className="card-hd" onClick={tickersCollapse.toggle}>
          <h2>Most traded</h2>
          <span className="hint">by trade count</span>
          <button className="collapse-btn" aria-label={tickersCollapse.open ? 'Collapse' : 'Expand'}>
            {tickersCollapse.open ? '▴' : '▾'}
          </button>
        </div>
        {tickersCollapse.open && (
          <table className="tbl">
            <thead><tr><th>ticker</th><th className="mono">trades</th></tr></thead>
            <tbody>{topTickers.map((r) => (
              <tr key={r.ticker}><td className="mono"><Ticker symbol={r.ticker} /></td><td className="mono">{r.n}</td></tr>
            ))}</tbody>
          </table>
        )}
      </div>
      <div className="card">
        <div className="card-hd" onClick={tradersCollapse.toggle}>
          <h2>Top traders</h2>
          <span className="hint">most active members</span>
          <button className="collapse-btn" aria-label={tradersCollapse.open ? 'Collapse' : 'Expand'}>
            {tradersCollapse.open ? '▴' : '▾'}
          </button>
        </div>
        {tradersCollapse.open && (
          <table className="tbl">
            <thead><tr><th>member</th><th>party</th><th className="mono">n</th></tr></thead>
            <tbody>{topTraders.map((r, i) => (
              <tr key={i}><td>{r.name}</td>
                <td><span className="pill">{r.party}{r.chamber}</span></td>
                <td className="mono">{r.n}</td></tr>
            ))}</tbody>
          </table>
        )}
      </div>
    </>
  )

  const main = (
    <div className="card">
      <div className="card-hd" onClick={recentCollapse.toggle}>
        <h2>Recent disclosures</h2>
        <span className="hint">reference.sqlite · trades table</span>
        <button className="collapse-btn" aria-label={recentCollapse.open ? 'Collapse' : 'Expand'}>
          {recentCollapse.open ? '▴' : '▾'}
        </button>
      </div>
      {recentCollapse.open && (
        <>
          <div className="scrollx">
            <table className="tbl">
              <thead><tr>
                <th>date</th><th>member</th><th>ticker</th><th>type</th>
                <th className="mono">amount</th><th className="mono">lag</th>
              </tr></thead>
              <tbody>{recent.map((r, i) => (
                <tr key={i}>
                  <td className="mono">{r.txn_date}</td>
                  <td>{r.name ?? '—'}</td>
                  <td className="mono"><Ticker symbol={r.ticker} /></td>
                  <td><span className={`pill ${String(r.txn_type).toLowerCase().includes('s') ? 'sell' : 'buy'}`}>{r.txn_type}</span></td>
                  <td className="mono">{r.amount_min ? usd(r.amount_min) : '—'}{r.amount_max ? `–${usd(r.amount_max)}` : ''}</td>
                  <td className="mono" title="Days between transaction and public disclosure">{r.lag != null ? `${r.lag}d` : '—'}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
          {recent.length === 0 && (
            <div className="empty">
              No trades in reference.sqlite. Run <code>python -m src.dataset.build --source members --merge</code> to populate.
            </div>
          )}
        </>
      )}
    </div>
  )

  return <ResizableLayout rail={rail} main={main} />
}

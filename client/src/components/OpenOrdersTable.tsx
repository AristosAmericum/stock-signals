import { usd, relTime } from '../lib/thermal'
import { useCollapse } from '../lib/useCollapse'
import type { OpenOrder } from '../lib/api'
import Ticker from './Ticker'

export default function OpenOrdersTable({ orders }: { orders: OpenOrder[] }) {
  const { open, toggle } = useCollapse('open-orders')
  return (
    <div className="card">
      <div className="card-hd" onClick={toggle}>
        <h2>Open orders</h2>
        <span className="hint">Robinhood queue · read-only</span>
        <button className="collapse-btn" aria-label={open ? 'Collapse' : 'Expand'}>{open ? '▴' : '▾'}</button>
      </div>
      {open && (
        orders.length === 0
          ? <div className="empty">No pending orders in Robinhood. Submitted orders appear here until filled.</div>
          : (
            <div className="scrollx">
              <table className="tbl">
                <thead><tr>
                  <th>ticker</th>
                  <th>side</th>
                  <th className="mono">$</th>
                  <th>state</th>
                  <th className="mono">age</th>
                </tr></thead>
                <tbody>{orders.map((o, i) => (
                  <tr key={o.order_id ?? i}>
                    <td className="mono"><Ticker symbol={o.ticker} /></td>
                    <td><span className={`pill ${o.side === 'sell' ? 'sell' : 'buy'}`}>{o.side}</span></td>
                    <td className="mono">{o.notional_usd == null ? '—' : usd(o.notional_usd)}</td>
                    <td className="mono muted">{o.state}</td>
                    <td className="mono">{relTime(o.created_at)}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          )
      )}
    </div>
  )
}

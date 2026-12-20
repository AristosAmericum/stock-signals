import { useEffect, useState } from 'react'
import { api, type MemberDetail, type MemberRow } from '../lib/api'
import { thermal, usd } from '../lib/thermal'
import { useCollapse } from '../lib/useCollapse'
import ResizableLayout from '../components/ResizableLayout'
import Ticker from '../components/Ticker'

const PAGE = 50

function ScoreBar({ value, label }: { value: number | null; label?: string }) {
  if (value == null) return <span className="muted mono">—</span>
  const color = thermal(value / 50 - 1)
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
      <span style={{ width: 56, height: 6, background: 'var(--hairline)', borderRadius: 2 }}>
        <span style={{ display: 'block', width: `${Math.max(2, value)}%`, height: '100%', background: color, borderRadius: 2 }} />
      </span>
      <span className="mono" style={{ fontSize: 11 }}>{value.toFixed(0)}{label}</span>
    </span>
  )
}

function excessCell(excess: number | null, mature: number | null) {
  if (excess == null) return <span className="muted mono">·</span>
  const txt = `${excess >= 0 ? '+' : ''}${(excess * 100).toFixed(1)}%`
  const color = thermal(Math.max(-1, Math.min(1, excess * 4)))
  return <span className="mono" style={{ color, opacity: mature ? 1 : 0.45 }}>{mature ? txt : `~${txt}`}</span>
}

export default function MembersView() {
  const [rows, setRows] = useState<MemberRow[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(0)
  const [party, setParty] = useState('')
  const [chamber, setChamber] = useState('')
  const [q, setQ] = useState('')
  const [selected, setSelected] = useState<string | null>(null)
  const [detail, setDetail] = useState<MemberDetail | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const boardCollapse = useCollapse('members-board')
  const detailCollapse = useCollapse('members-detail')
  const tradesCollapse = useCollapse('members-trades')
  const sphereCollapse = useCollapse('members-sphere')

  useEffect(() => {
    api.members({ limit: PAGE, offset: page * PAGE, party, chamber, q })
      .then((r) => {
        setRows(r.rows); setTotal(r.total)
        // A giant empty detail pane on first load helps nobody — show the
        // top-ranked member until the user picks someone else.
        setSelected((cur) => cur ?? r.rows[0]?.bioguide_id ?? null)
      })
      .catch((e) => setErr(String(e.message || e)))
  }, [page, party, chamber, q])

  useEffect(() => {
    if (!selected) { setDetail(null); return }
    api.member(selected).then(setDetail).catch((e) => setErr(String(e.message || e)))
  }, [selected])

  if (err) return (
    <div className="card" style={{ marginTop: 16 }}>
      <div className="empty">
        Members unavailable — {err}. Run <code>python -m src.dataset.build --source scores</code> to compute scores.
      </div>
    </div>
  )

  const rail = (
    <div className="card">
      <div className="card-hd" onClick={(e) => {
        if ((e.target as Element).closest('button:not(.collapse-btn), input, select')) return
        boardCollapse.toggle()
      }}>
        <h2>Corruption board</h2>
        <div className="row-flex" onClick={(e) => e.stopPropagation()}>
          <button className="btn btn-sm" disabled={page === 0} onClick={() => setPage(page - 1)}>‹</button>
          <span className="muted mono" style={{ fontSize: 11 }}>
            {total ? `${page * PAGE + 1}–${Math.min((page + 1) * PAGE, total)} / ${total}` : '0'}</span>
          <button className="btn btn-sm" disabled={(page + 1) * PAGE >= total} onClick={() => setPage(page + 1)}>›</button>
        </div>
        <button className="collapse-btn" aria-label={boardCollapse.open ? 'Collapse' : 'Expand'}>
          {boardCollapse.open ? '▴' : '▾'}
        </button>
      </div>
      {boardCollapse.open && (
        <>
          <div className="card-body" style={{ display: 'flex', gap: 8, paddingBottom: 8 }}>
            <input placeholder="search member…" value={q}
              onChange={(e) => { setQ(e.target.value); setPage(0) }} style={{ flex: 1 }} />
            <select value={party} onChange={(e) => { setParty(e.target.value); setPage(0) }}>
              <option value="">party</option><option>D</option><option>R</option><option>I</option>
            </select>
            <select value={chamber} onChange={(e) => { setChamber(e.target.value); setPage(0) }}>
              <option value="">chamber</option><option value="H">House</option><option value="S">Senate</option>
            </select>
          </div>
          <div className="scrollx" style={{ maxHeight: 560, overflowY: 'auto' }}>
            <table className="tbl">
              <thead><tr>
                <th className="mono">#</th><th>member</th><th></th>
                <th>composite</th><th>trading</th><th>donations</th>
                <th className="mono">trades</th><th className="mono">hit</th>
              </tr></thead>
              <tbody>{rows.map((r, i) => (
                <tr key={r.bioguide_id} className={selected === r.bioguide_id ? 'sel' : ''}
                  style={{ cursor: 'pointer' }} onClick={() => setSelected(r.bioguide_id)}>
                  <td className="mono muted">{page * PAGE + i + 1}</td>
                  <td style={{ whiteSpace: 'nowrap' }}>{r.full_name ?? r.bioguide_id}</td>
                  <td><span className="pill"
                    title={`${r.party === 'D' ? 'Democrat' : r.party === 'R' ? 'Republican' : r.party} · ${r.chamber === 'H' ? 'House' : 'Senate'} · ${r.state}`}>
                    {r.party}{r.chamber}·{r.state}</span></td>
                  <td><ScoreBar value={r.composite} /></td>
                  <td><ScoreBar value={r.trading_score} /></td>
                  <td><ScoreBar value={r.donation_score} /></td>
                  <td className="mono">{r.trades_scored}/{r.trades_total}</td>
                  <td className="mono">{r.hit_rate == null ? '—' : `${(r.hit_rate * 100).toFixed(0)}%`}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
          {rows.length === 0 && (
            <div className="empty">
              No scored members. Run <code>python -m src.dataset.build --source scores</code> to compute.
            </div>
          )}
        </>
      )}
    </div>
  )

  const detailContent = !detail
    ? <div className="card"><div className="empty">Select a member from the left to view their trading history and corruption score.</div></div>
    : (
      <>
        <div className="card">
          <div className="card-hd" onClick={detailCollapse.toggle}>
            <h2>{detail.member.full_name ?? detail.member.bioguide_id}</h2>
            <span className="hint">{detail.member.bioguide_id}</span>
            <button className="collapse-btn" aria-label={detailCollapse.open ? 'Collapse' : 'Expand'}>
              {detailCollapse.open ? '▴' : '▾'}
            </button>
          </div>
          {detailCollapse.open && (
            <div className="card-body">
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 10 }}>
                <span className="pill">{detail.member.party}{detail.member.chamber}·{detail.member.state}</span>
                {detail.sectors.map((s) => (
                  <span key={s} className="pill" title="Privileged-knowledge sector via committee assignments">{s}</span>
                ))}
              </div>
              {detail.score ? (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                    <span className="muted">composite suspicion</span><ScoreBar value={detail.score.composite} /></div>
                  <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                    <span className="muted">trading (excess vs SPY)</span><ScoreBar value={detail.score.trading_score} /></div>
                  <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                    <span className="muted">donations (FEC receipts{detail.score.total_receipts != null ? ` ${usd(detail.score.total_receipts)}` : ''})</span>
                    <ScoreBar value={detail.score.donation_score} /></div>
                  <span className="hint" style={{ marginTop: 4 }}>
                    Estimated from disclosed trade ranges, close-to-close vs SPY ·{' '}
                    {detail.score.trades_scored}/{detail.score.trades_total} trades scored · heuristic only, not validated
                  </span>
                </div>
              ) : <div className="empty">No score — no scoreable trades for this member.</div>}
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-hd" onClick={tradesCollapse.toggle}>
            <h2>Trades</h2>
            <span className="hint">~ = horizon immature</span>
            <button className="collapse-btn" aria-label={tradesCollapse.open ? 'Collapse' : 'Expand'}>
              {tradesCollapse.open ? '▴' : '▾'}
            </button>
          </div>
          {tradesCollapse.open && (
            <>
              <div className="scrollx" style={{ maxHeight: 260, overflowY: 'auto' }}>
                <table className="tbl">
                  <thead><tr><th>date</th><th>ticker</th><th>type</th>
                    <th className="mono">amount</th><th className="mono">exc 30d</th><th className="mono">exc 90d</th></tr></thead>
                  <tbody>{detail.trades.map((t, i) => (
                    <tr key={i}>
                      <td className="mono">{t.txn_date}</td>
                      <td className="mono"><Ticker symbol={t.ticker} /></td>
                      <td><span className={`pill ${String(t.txn_type).toLowerCase().includes('s') ? 'sell' : 'buy'}`}>{t.txn_type}</span></td>
                      <td className="mono">{t.amount_min ? usd(t.amount_min) : '—'}{t.amount_max ? `–${usd(t.amount_max)}` : ''}</td>
                      <td>{excessCell(t.excess_30, t.mature_30)}</td>
                      <td>{excessCell(t.excess_90, t.mature_90)}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
              {detail.trades.length === 0 && <div className="empty">No disclosed trades for this member.</div>}
            </>
          )}
        </div>

        {detail.contacts.length > 0 && (
          <div className="card">
            <div className="card-hd" onClick={sphereCollapse.toggle}>
              <h2>Sphere</h2>
              <span className="hint">top contacts by interaction</span>
              <button className="collapse-btn" aria-label={sphereCollapse.open ? 'Collapse' : 'Expand'}>
                {sphereCollapse.open ? '▴' : '▾'}
              </button>
            </div>
            {sphereCollapse.open && (
              <table className="tbl">
                <thead><tr><th>who</th><th>via</th><th className="mono">n</th><th className="mono">last</th></tr></thead>
                <tbody>{detail.contacts.map((c, i) => (
                  <tr key={i}><td>{c.counterparty_name ?? '—'}</td>
                    <td><span className="pill">{c.source}</span></td>
                    <td className="mono">{c.interaction_count}</td>
                    <td className="mono">{c.last_seen ?? '—'}</td></tr>
                ))}</tbody>
              </table>
            )}
          </div>
        )}
      </>
    )

  return <ResizableLayout rail={rail} main={detailContent} />
}

import { useEffect, useState } from 'react'
import {
  api, type FamilyMember, type PrincipalFiling, type FamilyTrade,
} from '../lib/api'
import { usd } from '../lib/thermal'
import Ticker from '../components/Ticker'

const PAGE = 50

function sideClass(txn: string | null): 'buy' | 'sell' {
  return String(txn).toLowerCase().includes('s') ? 'sell' : 'buy'
}

function SourcePills({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const opts: [string, string][] = [['', 'All'], ['oge', 'OGE'], ['sec', 'SEC']]
  return (
    <div className="row-flex" style={{ gap: 6 }}>
      {opts.map(([v, label]) => (
        <button key={v || 'all'} className={`btn btn-sm ${value === v ? 'btn-cold' : ''}`}
          onClick={() => onChange(v)}>{label}</button>
      ))}
    </div>
  )
}

function PersonSelect({ members, value, onChange }:
  { members: FamilyMember[]; value: string; onChange: (v: string) => void }) {
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">all people</option>
      {members.map((m) => (
        <option key={m.principal_id} value={m.principal_id}>{m.name ?? m.principal_id}</option>
      ))}
    </select>
  )
}

export default function FamilyView() {
  const [members, setMembers] = useState<FamilyMember[]>([])
  const [filings, setFilings] = useState<PrincipalFiling[]>([])
  const [filTotal, setFilTotal] = useState(0)
  const [filPage, setFilPage] = useState(0)
  const [filPerson, setFilPerson] = useState('')
  const [filSource, setFilSource] = useState('')
  const [trades, setTrades] = useState<FamilyTrade[]>([])
  const [trTotal, setTrTotal] = useState(0)
  const [trPage, setTrPage] = useState(0)
  const [trPerson, setTrPerson] = useState('')
  const [err, setErr] = useState<string | null>(null)

  useEffect(() => {
    api.familySummary().then(setMembers).catch((e) => setErr(String(e.message || e)))
  }, [])

  useEffect(() => {
    api.familyFilings({ person: filPerson, source: filSource, limit: PAGE, offset: filPage * PAGE })
      .then((r) => { setFilings(r.rows); setFilTotal(r.total) })
      .catch((e) => setErr(String(e.message || e)))
  }, [filPerson, filSource, filPage])

  useEffect(() => {
    api.familyTrades({ person: trPerson, limit: PAGE, offset: trPage * PAGE })
      .then((r) => { setTrades(r.rows); setTrTotal(r.total) })
      .catch((e) => setErr(String(e.message || e)))
  }, [trPerson, trPage])

  const nameOf = (pid: string | null) =>
    members.find((m) => m.principal_id === pid)?.name ?? pid ?? '—'

  if (err) return (
    <div className="card" style={{ marginTop: 16 }}>
      <div className="empty">
        Family tracker unavailable — {err}. Run{' '}
        <code>python -m src.dataset.build --source oge_disclosures --source sec_person_filings --merge</code>{' '}
        to populate it.
      </div>
    </div>
  )

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12, marginTop: 4 }}>
      {/* summary cards */}
      <div className="row-flex" style={{ alignItems: 'stretch' }}>
        {members.map((m) => (
          <div key={m.principal_id} className="card" style={{ flex: '1 1 220px', minWidth: 220 }}>
            <div className="card-hd"><h2>{m.name ?? m.principal_id}</h2>
              <span className="hint">{m.role ?? ''}</span></div>
            <div className="card-body" style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <div className="row-flex" style={{ gap: 6 }}>
                {m.cik && <span className="pill" title="SEC reporting-owner CIK">CIK {m.cik}</span>}
                <span className="pill">{m.filings_count} filings</span>
                <span className="pill">{m.trades_count} trades</span>
              </div>
              {m.socials.length > 0 && (
                <div className="row-flex" style={{ gap: 6 }}>
                  {m.socials.map((s) => (
                    <span key={s.platform} className="pill" title={s.platform}>
                      {s.handle ?? s.platform}
                    </span>
                  ))}
                </div>
              )}
              {m.latest_filing ? (
                <div className="mono" style={{ fontSize: 11 }}>
                  <span className="muted">latest: </span>
                  {m.latest_filing.url
                    ? <a href={m.latest_filing.url} target="_blank" rel="noreferrer">
                        {m.latest_filing.form ?? 'filing'} · {m.latest_filing.filed_date ?? 'undated'}
                      </a>
                    : <>{m.latest_filing.form ?? 'filing'} · {m.latest_filing.filed_date ?? 'undated'}</>}
                </div>
              ) : <span className="hint">no filings yet</span>}
            </div>
          </div>
        ))}
        {members.length === 0 && (
          <div className="card" style={{ flex: 1 }}>
            <div className="empty">No tracked principals in reference.sqlite.</div>
          </div>
        )}
      </div>

      {/* filings table */}
      <div className="card">
        <div className="card-hd">
          <h2>Filings</h2>
          <span className="hint">OGE 278/278-T · SEC 3/4/5</span>
          <div className="row-flex" style={{ marginLeft: 'auto', gap: 8 }}>
            <SourcePills value={filSource} onChange={(v) => { setFilSource(v); setFilPage(0) }} />
            <PersonSelect members={members} value={filPerson}
              onChange={(v) => { setFilPerson(v); setFilPage(0) }} />
            <button className="btn btn-sm" disabled={filPage === 0} onClick={() => setFilPage(filPage - 1)}>‹</button>
            <span className="muted mono" style={{ fontSize: 11 }}>
              {filTotal ? `${filPage * PAGE + 1}–${Math.min((filPage + 1) * PAGE, filTotal)} / ${filTotal}` : '0'}</span>
            <button className="btn btn-sm" disabled={(filPage + 1) * PAGE >= filTotal} onClick={() => setFilPage(filPage + 1)}>›</button>
          </div>
        </div>
        <div className="scrollx">
          <table className="tbl">
            <thead><tr>
              <th>date</th><th>person</th><th>form</th><th>title</th><th>source</th>
            </tr></thead>
            <tbody>{filings.map((f) => (
              <tr key={f.id}>
                <td className="mono">{f.filed_date ?? '—'}</td>
                <td>{nameOf(f.principal_id)}</td>
                <td><span className="pill">{f.form ?? '—'}</span></td>
                <td>{f.url
                  ? <a href={f.url} target="_blank" rel="noreferrer">{f.title ?? f.url}</a>
                  : (f.title ?? '—')}</td>
                <td><span className="pill">{f.source ?? '—'}</span></td>
              </tr>
            ))}</tbody>
          </table>
        </div>
        {filings.length === 0 && <div className="empty">No filings match this filter.</div>}
      </div>

      {/* trades table */}
      <div className="card">
        <div className="card-hd">
          <h2>Trades</h2>
          <span className="hint">Quiver principal_trades + Form 4</span>
          <div className="row-flex" style={{ marginLeft: 'auto', gap: 8 }}>
            <PersonSelect members={members} value={trPerson}
              onChange={(v) => { setTrPerson(v); setTrPage(0) }} />
            <button className="btn btn-sm" disabled={trPage === 0} onClick={() => setTrPage(trPage - 1)}>‹</button>
            <span className="muted mono" style={{ fontSize: 11 }}>
              {trTotal ? `${trPage * PAGE + 1}–${Math.min((trPage + 1) * PAGE, trTotal)} / ${trTotal}` : '0'}</span>
            <button className="btn btn-sm" disabled={(trPage + 1) * PAGE >= trTotal} onClick={() => setTrPage(trPage + 1)}>›</button>
          </div>
        </div>
        <div className="scrollx">
          <table className="tbl">
            <thead><tr>
              <th>date</th><th>person</th><th>ticker</th><th>side</th>
              <th className="mono">amount</th><th>detail</th>
            </tr></thead>
            <tbody>{trades.map((t, i) => (
              <tr key={i}>
                <td className="mono">{t.date ?? '—'}</td>
                <td>{nameOf(t.principal_id)}</td>
                <td className="mono">{t.ticker ? <Ticker symbol={t.ticker} /> : '—'}</td>
                <td>{t.txn_type
                  ? <span className={`pill ${sideClass(t.txn_type)}`}>{t.txn_type}</span>
                  : <span className="muted">—</span>}</td>
                <td className="mono">{t.amount != null ? usd(t.amount) : '—'}</td>
                <td>
                  <span className="pill" title="record source">{t.src}</span>
                  {t.detail && <span className="muted" style={{ marginLeft: 6, fontSize: 12 }}>{t.detail}</span>}
                </td>
              </tr>
            ))}</tbody>
          </table>
        </div>
        {trades.length === 0 && <div className="empty">No trades match this filter.</div>}
      </div>
    </div>
  )
}

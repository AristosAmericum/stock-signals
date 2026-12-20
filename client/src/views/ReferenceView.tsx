import { useEffect, useState } from 'react'
import { api, type RefTable } from '../lib/api'
import { useCollapse } from '../lib/useCollapse'
import ResizableLayout from '../components/ResizableLayout'

export default function ReferenceView() {
  const [tables, setTables] = useState<RefTable[]>([])
  const [active, setActive] = useState<string>('')
  const [grid, setGrid] = useState<{ columns: string[]; rows: any[]; total: number } | null>(null)
  const [page, setPage] = useState(0)
  const [sql, setSql] = useState('SELECT ticker, close, date FROM security_prices ORDER BY date DESC LIMIT 20')
  const [sqlOut, setSqlOut] = useState<{ columns: string[]; rows: any[] } | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const tablesCollapse = useCollapse('ref-tables')
  const sqlCollapse = useCollapse('ref-sql')
  const PAGE = 50

  useEffect(() => { api.refTables().then((r) => setTables(r.tables)).catch((e) => setErr(String(e.message || e))) }, [])
  useEffect(() => {
    if (!active) return
    api.refTable(active, PAGE, page * PAGE).then(setGrid).catch((e) => setErr(String(e.message || e)))
  }, [active, page])

  async function runSql() {
    setErr(null)
    try { setSqlOut(await api.refSql(sql)) }
    catch (e: any) { setErr(String(e.message || e)) }
  }

  const rail = (
    <div className="card">
      <div className="card-hd" onClick={tablesCollapse.toggle}>
        <h2>Tables</h2>
        <span className="hint">{tables.length} tables</span>
        <button className="collapse-btn" aria-label={tablesCollapse.open ? 'Collapse' : 'Expand'}>
          {tablesCollapse.open ? '▴' : '▾'}
        </button>
      </div>
      {tablesCollapse.open && (
        <div style={{ maxHeight: 520, overflowY: 'auto' }}>
          {tables.map((t) => (
            <div key={t.name} className={`row ${active === t.name ? 'sel' : ''}`}
              style={{ gridTemplateColumns: '1fr auto' }}
              onClick={() => { setActive(t.name); setPage(0) }}>
              <span className="mono">{t.name}</span>
              <span className="muted mono" style={{ fontSize: 11 }}>{t.rows.toLocaleString()}</span>
            </div>
          ))}
          {tables.length === 0 && <div className="empty">No tables — is reference.sqlite built?</div>}
        </div>
      )}
    </div>
  )

  const main = (
    <>
      {err && <div className="card"><div className="empty" style={{ color: 'var(--red)' }}>{err}</div></div>}

      {grid && (
        <div className="card">
          <div className="card-hd">
            <h2>{active}</h2>
            <div className="row-flex">
              <button className="btn btn-sm" disabled={page === 0} onClick={() => setPage(page - 1)}>‹</button>
              <span className="muted mono" style={{ fontSize: 11 }}>
                {page * PAGE + 1}–{Math.min((page + 1) * PAGE, grid.total)} / {grid.total.toLocaleString()}</span>
              <button className="btn btn-sm" disabled={(page + 1) * PAGE >= grid.total} onClick={() => setPage(page + 1)}>›</button>
            </div>
          </div>
          <div className="scrollx" style={{ maxHeight: 360, overflowY: 'auto' }}>
            <table className="tbl">
              <thead><tr>{grid.columns.map((c) => <th key={c} className="mono">{c}</th>)}</tr></thead>
              <tbody>{grid.rows.map((r, i) => (
                <tr key={i}>{grid.columns.map((c) => <td key={c} className="mono">{fmt(r[c])}</td>)}</tr>
              ))}</tbody>
            </table>
          </div>
        </div>
      )}

      <div className="card">
        <div className="card-hd" onClick={(e) => {
          if ((e.target as Element).closest('button:not(.collapse-btn), textarea')) return
          sqlCollapse.toggle()
        }}>
          <h2>SQL console</h2>
          <span className="hint">read-only · SELECT / WITH</span>
          <button className="collapse-btn" aria-label={sqlCollapse.open ? 'Collapse' : 'Expand'}>
            {sqlCollapse.open ? '▴' : '▾'}
          </button>
        </div>
        {sqlCollapse.open && (
          <div className="card-body" style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <div className="muted mono" style={{ fontSize: 11 }}>
              Write any SELECT or WITH query against reference.sqlite. Results are read-only — no writes permitted.
            </div>
            <textarea rows={3} value={sql} onChange={(e) => setSql(e.target.value)} />
            <button className="btn btn-cold" onClick={runSql} style={{ alignSelf: 'flex-start' }}>run query</button>
            {sqlOut && (
              <div className="scrollx" style={{ maxHeight: 320, overflowY: 'auto' }}>
                <table className="tbl">
                  <thead><tr>{sqlOut.columns.map((c) => <th key={c} className="mono">{c}</th>)}</tr></thead>
                  <tbody>{sqlOut.rows.map((r, i) => (
                    <tr key={i}>{sqlOut.columns.map((c) => <td key={c} className="mono">{fmt(r[c])}</td>)}</tr>
                  ))}</tbody>
                </table>
                {sqlOut.rows.length === 0 && <div className="empty">Query returned 0 rows.</div>}
              </div>
            )}
          </div>
        )}
      </div>
    </>
  )

  return <ResizableLayout rail={rail} main={main} />
}

function fmt(v: any) {
  if (v == null) return '·'
  if (typeof v === 'number') return Number.isInteger(v) ? v : v.toFixed(4)
  const s = String(v)
  return s.length > 60 ? s.slice(0, 60) + '…' : s
}

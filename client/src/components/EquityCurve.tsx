import { useEffect, useMemo, useRef, useState } from 'react'
import {
  createChart, LineSeries, createSeriesMarkers,
  ColorType, LineStyle, type IChartApi, type ISeriesApi, type Time, type UTCTimestamp,
} from 'lightweight-charts'
import { api, type AccountCurve } from '../lib/api'
import { useCollapse } from '../lib/useCollapse'

type Span = 'trial' | '1w' | '1m'
const SPANS: Span[] = ['trial', '1w', '1m']
const WINDOW_DAYS: Record<Span, number | null> = { trial: null, '1w': 7, '1m': 30 }

const secs = (iso: string): UTCTimestamp =>
  Math.floor(Date.parse(iso.length === 10 ? `${iso}T00:00:00Z` : iso) / 1000) as UTCTimestamp

// lightweight-charts requires strictly ascending, unique times; the snapshot
// trail can hold two rows for one second (cycle + study in the same job).
function dedupe<T extends { time: UTCTimestamp }>(rows: T[]): T[] {
  const out: T[] = []
  for (const r of rows.sort((a, b) => a.time - b.time)) {
    if (out.length && out[out.length - 1].time === r.time) out[out.length - 1] = r
    else out.push(r)
  }
  return out
}

/**
 * The account's equity trail against a SPY line rebased to the first point of
 * the window, with a marker on every agent order. The curve is the ONLY place
 * the month's story is visible as a shape rather than a number.
 *
 * The whole trial is fetched once; the span buttons filter client-side so
 * switching windows costs no request.
 */
export default function EquityCurve() {
  const box = useRef<HTMLDivElement>(null)
  const chart = useRef<IChartApi | null>(null)
  const equity = useRef<ISeriesApi<'Line'> | null>(null)
  const spy = useRef<ISeriesApi<'Line'> | null>(null)
  const [curve, setCurve] = useState<AccountCurve | null>(null)
  const [span, setSpan] = useState<Span>('trial')
  const [err, setErr] = useState<string | null>(null)
  const { open, toggle } = useCollapse('equity-curve')

  useEffect(() => {
    let cancelled = false
    api.accountCurve()
      .then((c) => { if (!cancelled) { setCurve(c); setErr(null) } })
      .catch((e) => { if (!cancelled) setErr(String(e.message || e)) })
    return () => { cancelled = true }
  }, [])

  // build the chart once the card is open (the box does not exist while collapsed)
  useEffect(() => {
    if (!open || !box.current) return
    const c = createChart(box.current, {
      layout: {
        background: { type: ColorType.Solid, color: 'transparent' },
        textColor: '#76828E', fontFamily: 'JetBrains Mono, monospace',
      },
      grid: { vertLines: { color: '#1A232C' }, horzLines: { color: '#1A232C' } },
      rightPriceScale: { borderColor: '#26303A' },
      timeScale: { borderColor: '#26303A', timeVisible: true, secondsVisible: false },
      crosshair: { vertLine: { color: '#54606B' }, horzLine: { color: '#54606B' } },
      height: 300,
      autoSize: true,
    })
    equity.current = c.addSeries(LineSeries, { color: '#FF8A3D', lineWidth: 2, title: 'equity' })
    spy.current = c.addSeries(LineSeries, {
      color: '#4DA8C7', lineWidth: 1, lineStyle: LineStyle.Dashed, title: 'SPY (rebased)',
    })
    chart.current = c
    return () => { c.remove(); chart.current = null; equity.current = null; spy.current = null }
  }, [open])

  const view = useMemo(() => {
    if (!curve) return null
    // The span is measured back from the NEWEST snapshot, not from wall-clock
    // now: over a weekend "1w" should still show the week that was traded.
    const all = dedupe(
      curve.points
        .map((p) => ({ time: secs(p.ts), value: p.portfolio_value }))
        .filter((p) => Number.isFinite(p.value))
    )
    const days = WINDOW_DAYS[span]
    const last = all.length ? all[all.length - 1].time : 0
    const cutoff = days == null ? 0 : last - days * 86400
    const points = all.filter((p) => p.time >= cutoff)
    if (!points.length) return { points, spy: [], markers: [] }
    const first = points[0]
    // SPY is rebased to the window's first equity point so the two lines start
    // together — the gap between them IS the month's alpha.
    const closes = curve.spy
      .map((r) => ({ time: secs(r.date), value: r.close }))
      .filter((r) => Number.isFinite(r.value) && r.value > 0)
      .sort((a, b) => a.time - b.time)
    const baseRow = [...closes].reverse().find((r) => r.time <= first.time)
      ?? closes.find((r) => r.time >= first.time)
    const scale = baseRow ? first.value / baseRow.value : null
    const spyLine = scale == null ? [] : dedupe(
      closes.filter((r) => r.time >= first.time).map((r) => ({ time: r.time, value: r.value * scale }))
    )
    const markers = curve.markers
      .map((m) => ({ ...m, t: secs(m.ts) }))
      .filter((m) => m.t >= first.time)
      .sort((a, b) => a.t - b.t)
      .map((m) => ({
        time: m.t as Time,
        position: (m.side === 'buy' ? 'belowBar' : 'aboveBar') as 'belowBar' | 'aboveBar',
        color: m.side === 'buy' ? '#FF8A3D' : '#4DA8C7',
        shape: (m.side === 'buy' ? 'arrowUp' : 'arrowDown') as 'arrowUp' | 'arrowDown',
        text: `${m.side === 'buy' ? '+' : '−'}${m.ticker}`,
      }))
    return { points, spy: spyLine, markers }
  }, [curve, span])

  useEffect(() => {
    if (!open || !view || !equity.current || !spy.current) return
    equity.current.setData(view.points.map((p) => ({ time: p.time as Time, value: p.value })))
    spy.current.setData(view.spy.map((p) => ({ time: p.time as Time, value: p.value })))
    createSeriesMarkers(equity.current, view.markers)
    chart.current?.timeScale().fitContent()
  }, [open, view])

  const empty = !err && curve && (!view || view.points.length === 0)

  return (
    <div className="card">
      <div className="card-hd" onClick={(e) => {
        if ((e.target as Element).closest('button:not(.collapse-btn)')) return
        toggle()
      }}>
        <h2>Equity curve</h2>
        <span className="hint">account_snapshots · SPY rebased</span>
        <div className="row-flex" onClick={(e) => e.stopPropagation()}>
          {SPANS.map((s) => (
            <button key={s} className={`btn btn-sm ${s === span ? 'btn-cold' : ''}`}
              onClick={() => setSpan(s)}>{s}</button>
          ))}
        </div>
        <button className="collapse-btn" aria-label={open ? 'Collapse' : 'Expand'}>{open ? '▴' : '▾'}</button>
      </div>
      {open && (
        <div className="card-body">
          {err && <div className="empty">No equity curve — {err}</div>}
          {empty && <div className="empty">No snapshots in this window yet — the trail starts at the first cycle.</div>}
          <div ref={box} style={{ width: '100%', height: 300 }} />
          <div className="muted mono" style={{ fontSize: 11, marginTop: 6 }}>
            Orange = portfolio value at every broker login · dashed blue = SPY rebased to the first point ·
            ▲ buy / ▼ sell markers = agent orders
          </div>
        </div>
      )}
    </div>
  )
}

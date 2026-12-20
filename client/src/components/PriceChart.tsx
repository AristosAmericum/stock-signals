import { useEffect, useRef, useState } from 'react'
import {
  createChart, CandlestickSeries, HistogramSeries, createSeriesMarkers,
  ColorType, type IChartApi, type ISeriesApi, type Time,
} from 'lightweight-charts'
import { api, type Order } from '../lib/api'
import { useCollapse } from '../lib/useCollapse'
import Ticker from './Ticker'

const SPANS = ['1m', '3m', '6m', '1y', '5y']

export default function PriceChart({ ticker }: { ticker: string }) {
  const box = useRef<HTMLDivElement>(null)
  const chart = useRef<IChartApi | null>(null)
  const candle = useRef<ISeriesApi<'Candlestick'> | null>(null)
  const vol = useRef<ISeriesApi<'Histogram'> | null>(null)
  const [span, setSpan] = useState('1y')
  const [err, setErr] = useState<string | null>(null)
  const { open, toggle } = useCollapse('price-chart')

  // build chart once
  useEffect(() => {
    if (!box.current) return
    const c = createChart(box.current, {
      layout: { background: { type: ColorType.Solid, color: 'transparent' }, textColor: '#76828E', fontFamily: 'JetBrains Mono, monospace' },
      grid: { vertLines: { color: '#1A232C' }, horzLines: { color: '#1A232C' } },
      rightPriceScale: { borderColor: '#26303A' },
      timeScale: { borderColor: '#26303A' },
      crosshair: { vertLine: { color: '#54606B' }, horzLine: { color: '#54606B' } },
      height: 360,
      autoSize: true,
    })
    candle.current = c.addSeries(CandlestickSeries, {
      upColor: '#FF8A3D', downColor: '#4DA8C7', borderVisible: false,
      wickUpColor: '#FF8A3D', wickDownColor: '#4DA8C7',
    })
    vol.current = c.addSeries(HistogramSeries, {
      priceFormat: { type: 'volume' }, priceScaleId: 'vol',
    })
    c.priceScale('vol').applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } })
    chart.current = c
    return () => { c.remove(); chart.current = null }
  }, [])

  // load data when ticker/span changes
  useEffect(() => {
    if (!ticker) return
    let cancelled = false
    setErr(null)
    Promise.all([api.prices(ticker, span), api.orders(ticker).catch(() => ({ orders: [] as Order[] }))])
      .then(([p, o]) => {
        if (cancelled || !candle.current || !vol.current) return
        candle.current.setData(p.bars.map((b) => ({
          time: b.date as Time, open: b.open, high: b.high, low: b.low, close: b.close,
        })))
        vol.current.setData(p.bars.map((b) => ({
          time: b.date as Time, value: b.volume,
          color: b.close >= b.open ? 'rgba(255,138,61,0.35)' : 'rgba(77,168,199,0.35)',
        })))
        const markers = o.orders
          .filter((x) => x.status === 'submitted' || x.status === 'filled')
          .map((x) => ({
            time: (x.created_at.slice(0, 10)) as Time,
            position: (x.side === 'buy' ? 'belowBar' : 'aboveBar') as 'belowBar' | 'aboveBar',
            color: x.side === 'buy' ? '#FF8A3D' : '#4DA8C7',
            shape: (x.side === 'buy' ? 'arrowUp' : 'arrowDown') as 'arrowUp' | 'arrowDown',
            text: `${x.side.toUpperCase()} ${x.dry_run ? '(dry)' : ''}`,
          }))
        createSeriesMarkers(candle.current, markers)
        chart.current?.timeScale().fitContent()
      })
      .catch((e) => !cancelled && setErr(String(e.message || e)))
    return () => { cancelled = true }
  }, [ticker, span])

  return (
    <div className="card">
      <div className="card-hd" onClick={(e) => {
        if ((e.target as Element).closest('button:not(.collapse-btn)')) return
        toggle()
      }}>
        <h2>{ticker ? <Ticker symbol={ticker} /> : '—'} · price</h2>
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
          {err && <div className="empty">No price data — {err}</div>}
          <div ref={box} style={{ width: '100%', height: 360 }} />
          <div className="muted mono" style={{ fontSize: 11, marginTop: 6 }}>
            Daily OHLCV from reference.sqlite · ▲ buy / ▼ sell markers = agent orders · click a position in the table above to chart it
          </div>
        </div>
      )}
    </div>
  )
}

import { useEffect, useRef } from 'react'
import {
  ColorType, LineSeries, createChart, createSeriesMarkers,
  type IChartApi, type IPriceLine, type ISeriesApi, type Time, type UTCTimestamp,
} from 'lightweight-charts'
import type { LedgerRow } from '../../lib/api'
import { Section } from './Kv'
import { outcomeMeaning } from './evidence'

// What happened next. Daily closes around the decision (-10 … +30 trading days)
// plus every intraday price the risk checks saw, with the decision itself
// marked and the levels that mattered (cost, HWM, stop) drawn as price lines.
//
// Both series use UNIX timestamps so a daily close and a 15-minute risk check
// can share one time scale.

const day = (d: string): UTCTimestamp => (Date.parse(`${d}T00:00:00Z`) / 1000) as UTCTimestamp
const stamp = (ts: string): UTCTimestamp =>
  (Date.parse(/[zZ]|[+-]\d\d:?\d\d$/.test(ts) ? ts : `${ts}Z`) / 1000) as UTCTimestamp

export default function PricePath({ daily, intraday, row, avgPrice, hwm, stop }: {
  daily: { date: string; close: number }[]
  intraday: { ts: string; price: number | null }[]
  row: LedgerRow
  avgPrice?: number | null
  hwm?: number | null
  stop?: number | null
}) {
  const box = useRef<HTMLDivElement>(null)
  const chart = useRef<IChartApi | null>(null)
  const line = useRef<ISeriesApi<'Line'> | null>(null)
  const tick = useRef<ISeriesApi<'Line'> | null>(null)
  const lines = useRef<IPriceLine[]>([])

  useEffect(() => {
    if (!box.current) return
    const c = createChart(box.current, {
      layout: {
        background: { type: ColorType.Solid, color: 'transparent' },
        textColor: '#76828E', fontFamily: 'JetBrains Mono, monospace',
      },
      grid: { vertLines: { color: '#1A232C' }, horzLines: { color: '#1A232C' } },
      rightPriceScale: { borderColor: '#26303A' },
      timeScale: { borderColor: '#26303A', timeVisible: true, secondsVisible: false },
      crosshair: { vertLine: { color: '#54606B' }, horzLine: { color: '#54606B' } },
      height: 240,
      autoSize: true,
    })
    line.current = c.addSeries(LineSeries, { color: '#EAE6DC', lineWidth: 2, priceLineVisible: false })
    tick.current = c.addSeries(LineSeries, {
      color: '#F0B43C', lineWidth: 1, priceLineVisible: false, lastValueVisible: false,
    })
    chart.current = c
    return () => { c.remove(); chart.current = null; line.current = null; tick.current = null }
  }, [])

  useEffect(() => {
    const series = line.current
    if (!series || !tick.current || !chart.current) return
    for (const l of lines.current) series.removePriceLine(l)
    lines.current = []

    series.setData(daily.map((b) => ({ time: day(b.date) as Time, value: b.close })))
    tick.current.setData(
      intraday
        .filter((p): p is { ts: string; price: number } => typeof p.price === 'number')
        .map((p) => ({ time: stamp(p.ts) as Time, value: p.price })))

    if (row.day) {
      const buy = row.kind === 'buy' || row.kind === 'skip' || row.kind === 'reject'
      createSeriesMarkers(series, [{
        time: day(row.day) as Time,
        position: (buy ? 'belowBar' : 'aboveBar') as 'belowBar' | 'aboveBar',
        color: buy ? '#FF8A3D' : '#4DA8C7',
        shape: (buy ? 'arrowUp' : 'arrowDown') as 'arrowUp' | 'arrowDown',
        text: row.kind.toUpperCase(),
      }])
    }
    const levels: [number | null | undefined, string, string][] = [
      [avgPrice, 'cost', '#76828E'],
      [hwm, 'HWM', '#5FB87A'],
      [stop, 'stop', '#D9544D'],
    ]
    for (const [price, title, color] of levels) {
      if (price === null || price === undefined || !Number.isFinite(price)) continue
      lines.current.push(series.createPriceLine({
        price, color, lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title,
      }))
    }
    chart.current.timeScale().fitContent()
  }, [daily, intraday, row.day, row.kind, avgPrice, hwm, stop])

  const meaning = outcomeMeaning(row.kind, row.instrument, 5)
  return (
    <Section title="price path" hint={row.ticker ?? undefined}>
      {!row.ticker ? (
        <div className="muted mono dsc-note">this decision has no ticker</div>
      ) : (
        <>
          <div ref={box} className="dsc-chart" />
          {!daily.length && (
            <div className="muted mono dsc-note">
              no daily closes for {row.ticker} in reference.sqlite around {row.day}
            </div>
          )}
          <div className="muted mono dsc-note">
            {meaning} Amber = intraday prices the risk checks recorded.
          </div>
        </>
      )}
    </Section>
  )
}

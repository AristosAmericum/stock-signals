import { useState } from 'react'
import { api, type Security } from '../lib/api'

// Hoverable ticker symbol: shows a company card (full name + sector/industry +
// the prose "main service or product" description, CEO/HQ/founded) on hover.
// The profile is fetched once per symbol and memoized module-wide, so a page
// full of repeated tickers makes at most one request each.
const cache = new Map<string, Security>()
const inflight = new Map<string, Promise<Security>>()

function load(sym: string): Promise<Security> {
  const k = sym.toUpperCase()
  const hit = cache.get(k)
  if (hit) return Promise.resolve(hit)
  const flying = inflight.get(k)
  if (flying) return flying
  const p = api.security(k)
    .then((s) => { cache.set(k, s); inflight.delete(k); return s })
    .catch((e) => { inflight.delete(k); throw e })
  inflight.set(k, p)
  return p
}

function fmtCap(n: number | null): string | null {
  if (!n) return null
  if (n >= 1e12) return `$${(n / 1e12).toFixed(2)}T`
  if (n >= 1e9) return `$${(n / 1e9).toFixed(1)}B`
  if (n >= 1e6) return `$${(n / 1e6).toFixed(0)}M`
  return `$${n.toFixed(0)}`
}

export default function Ticker({ symbol, className = '' }: {
  symbol: string; className?: string
}) {
  const [open, setOpen] = useState(false)
  const [data, setData] = useState<Security | null>(() => cache.get(symbol.toUpperCase()) ?? null)
  const [err, setErr] = useState(false)

  function onEnter() {
    setOpen(true)
    if (data || err) return
    load(symbol).then(setData).catch(() => setErr(true))
  }

  const cap = data ? fmtCap(data.market_cap) : null
  const subline = data ? [data.sector, data.industry].filter(Boolean).join(' · ') : ''
  const meta = data ? [
    data.ceo,
    data.headquarters_city &&
      `${data.headquarters_city}${data.headquarters_state ? ', ' + data.headquarters_state : ''}`,
    data.year_founded && `founded ${data.year_founded}`,
  ].filter(Boolean).join(' · ') : ''

  return (
    <span className={`ticker ${className}`}
      onMouseEnter={onEnter} onMouseLeave={() => setOpen(false)}>
      <span className="tk-sym">{symbol}</span>
      {open && (
        <span className="ticker-tip" role="tooltip">
          {data ? (
            <>
              <span className="tip-head">
                <span className="tip-sym">{data.ticker}</span>
                {data.name && <span className="tip-name">{data.name}</span>}
              </span>
              {subline && <span className="tip-sub">{subline}</span>}
              {data.description && <span className="tip-desc">{data.description}</span>}
              {(meta || cap) && (
                <span className="tip-meta">
                  {[meta, cap && `cap ${cap}`].filter(Boolean).join('  ·  ')}
                </span>
              )}
              {!data.name && !data.description && (
                <span className="tip-sub">no company profile</span>
              )}
            </>
          ) : err ? (
            <span className="tip-sub">no company data</span>
          ) : (
            <span className="tip-sub">loading…</span>
          )}
        </span>
      )}
    </span>
  )
}

import type { Attribution, AttributionBucket } from '../../lib/api'
import { DASH, TRIAL_START, fmtPct, fmtUsd, signClass, todayLocal } from './evidence'

// The headline question of the trial month: which decision SOURCE made or lost
// the money, and what the roads not taken would have done. The date range lives
// here because it governs both this header and the ledger below it (spec 10.3).

function bucketName(b: AttributionBucket): string {
  return b.family ? `${b.source} · ${b.family}` : b.source
}

function Tile({ label, main, mainCls, lines, title }: {
  label: string; main: string; mainCls?: string; lines: string[]; title?: string
}) {
  return (
    <div className="stat-tile dsc-tile" title={title}>
      <span className="stat-label">{label}</span>
      <span className={`stat-val ${mainCls ?? ''}`}>{main}</span>
      {lines.map((l) => <span className="dsc-tile-line mono" key={l}>{l}</span>)}
    </div>
  )
}

function BucketTile({ b }: { b: AttributionBucket }) {
  const pnl = (b.realized_usd ?? 0) + (b.unrealized_usd ?? 0)
  const lines = [
    `${b.n_buys} buy · ${b.n_sells} sell · ${b.n_open} open · ${b.n_closed} closed`,
    `realized ${fmtUsd(b.realized_usd)} · unreal ${fmtUsd(b.unrealized_usd)}`,
    `mean +5d ${fmtPct(b.mean_r5)} · hit ${b.hit_rate_r5 == null ? DASH : `${(b.hit_rate_r5 * 100).toFixed(0)}%`}`,
    b.would_be.n
      ? `not taken ${b.would_be.n} · mean +5d ${fmtPct(b.would_be.mean_r5)}`
      : '',
  ].filter(Boolean)
  return (
    <Tile
      label={bucketName(b)}
      main={fmtUsd(pnl)}
      mainCls={signClass(pnl)}
      lines={lines}
      title={`P&L = realized + unrealized for decisions sourced from ${bucketName(b)}. `
        + '"not taken" = guardrail rejects and broker errors, scored as if they had traded.'}
    />
  )
}

export default function AttributionHeader({ data, loading, error, from, to, onRange }: {
  data: Attribution | null
  loading: boolean
  error: string | null
  from: string
  to: string
  onRange: (next: { from?: string; to?: string }) => void
}) {
  const skips = data?.skips
  return (
    <div className="card">
      <div className="card-hd" style={{ cursor: 'default' }}>
        <h2>attribution</h2>
        <div className="row-flex" onClick={(e) => e.stopPropagation()}>
          <input type="date" value={from} max={to} aria-label="from day"
            onChange={(e) => onRange({ from: e.target.value })} />
          <span className="muted mono">→</span>
          <input type="date" value={to} min={from} aria-label="to day"
            onChange={(e) => onRange({ to: e.target.value })} />
          <button className="btn btn-sm"
            title="The trial month: the first autonomous cycle onwards"
            onClick={() => onRange({ from: TRIAL_START, to: todayLocal() })}>trial</button>
          <button className="btn btn-sm"
            onClick={() => onRange({ from: todayLocal(), to: todayLocal() })}>today</button>
        </div>
      </div>
      <div className="card-body">
        {error && <div className="empty">attribution unavailable — {error}</div>}
        {!error && loading && !data && <div className="empty">loading attribution…</div>}
        {!error && data && (
          <>
            <div className="stat-tiles">
              {data.buckets.map((b) => <BucketTile b={b} key={`${b.source}:${b.family ?? ''}`} />)}
              {skips && (
                <Tile
                  label="skips"
                  main={fmtPct(skips.mean_r5)}
                  mainCls={signClass(skips.mean_r5)}
                  lines={[
                    `${skips.n} scored-but-not-bought`,
                    skips.best ? `best ${skips.best.ticker} ${fmtPct(skips.best.r5)}` : '',
                  ].filter(Boolean)}
                  title="Mean +5d return of the names the agent scored and did NOT buy — the cost of the filters."
                />
              )}
              <Tile
                label="llm spend"
                main={fmtUsd(data.llm_spend_usd)}
                lines={[`research ladder, ${from} → ${to}`]}
                title="Research-ladder spend over the range (llm_spend ledger)."
              />
            </div>
            {!data.buckets.length && (
              <div className="empty">no trades in this range</div>
            )}
            {Array.isArray(data.twins) && data.twins.length > 0 && (
              <div className="dsc-twins mono">
                paper twins ·{' '}
                {data.twins.map((t) => (
                  <span key={`${t.family ?? t.level}`} className="dsc-twin">
                    {t.family ?? `L${t.level}`} n={t.n} abn{' '}
                    <b className={signClass(t.mean_abn)}>{fmtPct(t.mean_abn)}</b>
                  </span>
                ))}
              </div>
            )}
          </>
        )}
      </div>
    </div>
  )
}

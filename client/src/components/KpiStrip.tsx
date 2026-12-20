import type { AccountSummary } from '../lib/api'
import { usd, relTime } from '../lib/thermal'

// Signed percentage from a FRACTION (0.0123 -> "+1.23%"). Null-safe: every
// month number is null until the trial has a base snapshot to compare against.
function spct(n: number | null | undefined, d = 2): string {
  return n == null ? '—' : `${n >= 0 ? '+' : ''}${(n * 100).toFixed(d)}%`
}

function signCls(n: number | null | undefined): string {
  return n == null ? 'muted' : n >= 0 ? 'gain' : 'loss'
}

function Kpi({ label, value, sub, cls, title }: {
  label: string; value: string; sub?: string; cls?: string; title?: string
}) {
  return (
    <div className="kpi" title={title}>
      <span className="kpi-label">{label}</span>
      <span className={`kpi-val ${cls ?? ''}`}>{value}</span>
      {sub && <span className="kpi-sub">{sub}</span>}
    </div>
  )
}

/**
 * The five numbers that answer "what is the account worth and how is the trial
 * going" in one glance. `source: "snapshot"` means the broker read failed, so
 * every figure is as stale as the last stored snapshot — that has to be said
 * loudly rather than shown as if it were live.
 */
export default function KpiStrip({ summary, error }: {
  summary: AccountSummary | null; error: string | null
}) {
  if (error && !summary) {
    return <div className="card"><div className="empty">Account summary unavailable — {error}</div></div>
  }
  if (!summary) return <div className="card"><div className="empty">loading account…</div></div>

  const s = summary
  const vsSpy = s.month_pnl_pct != null && s.spy_month_pct != null
    ? s.month_pnl_pct - s.spy_month_pct
    : null

  return (
    <div>
      {s.source === 'snapshot' && (
        <div className="kpi-stale mono">
          RH unreachable · last snapshot {relTime(s.as_of)} ago
        </div>
      )}
      {error && s && (
        <div className="kpi-stale mono">refresh failed — {error}</div>
      )}
      <div className="kpi-strip">
        <Kpi
          label="equity"
          value={usd(s.portfolio_value)}
          sub={`month ${spct(s.month_pnl_pct)}`}
          cls={signCls(s.month_pnl_pct)}
          title="Portfolio value as the broker reports it; month % is against the first trial snapshot"
        />
        <Kpi
          label="cash"
          value={usd(s.buying_power)}
          sub="buying power"
          title="What the next buy can spend before the guardrail caps bite"
        />
        <Kpi
          label="exposure"
          value={usd(s.exposure_usd)}
          sub={`${s.n_positions} position${s.n_positions === 1 ? '' : 's'}`}
          title="Market value of everything held"
        />
        <Kpi
          label="month P&L"
          value={usd(s.month_pnl_usd)}
          sub={`SPY ${spct(s.spy_month_pct)} · ${vsSpy == null ? '—' : `${spct(vsSpy)} vs SPY`}`}
          cls={signCls(s.month_pnl_usd)}
          title="Trial-to-date change in portfolio value, and the same window for SPY"
        />
        <Kpi
          label="realized / unrealized"
          value={usd(s.realized_usd)}
          sub={`open ${usd(s.unrealized_usd)}`}
          cls={signCls(s.realized_usd)}
          title="Closed round-trips (FIFO over the order trail) vs mark-to-market on what is still held"
        />
      </div>
    </div>
  )
}

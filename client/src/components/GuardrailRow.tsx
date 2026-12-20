import type { GuardrailState } from '../lib/api'
import { usd } from '../lib/thermal'

// A meter's colour is headroom, not preference: cold while there is room,
// amber past 70 %, hot when the cap is reached (the next buy is blocked).
function fillCls(used: number, cap: number): string {
  if (!cap) return 'ok'
  const r = used / cap
  return r >= 1 ? 'hot' : r >= 0.7 ? 'warn' : 'ok'
}

function Meter({ label, used, cap, fmt, title }: {
  label: string; used: number; cap: number
  fmt?: (n: number) => string; title: string
}) {
  const f = fmt ?? ((n: number) => String(n))
  const r = cap ? Math.min(used / cap, 1) : 0
  return (
    <div className="g" title={title}>
      <div className="g-top">
        <span className="g-label">{label}</span>
        <span className="g-val">{f(used)} <span className="cap">/ {f(cap)}</span></span>
      </div>
      <div className="track"><div className={`fill ${fillCls(used, cap)}`} style={{ width: `${r * 100}%` }} /></div>
    </div>
  )
}

/**
 * The last line of defence, shown as headroom. These are the same caps
 * `Guardrails.vet` enforces on every buy — the strip is read-only reporting,
 * it never changes them.
 */
export default function GuardrailRow({ g }: { g: GuardrailState | null }) {
  if (!g) return null
  return (
    <div className="card">
      <div className="guard-row">
        <Meter
          label="trades today" used={g.trades_today} cap={g.max_trades}
          title="Buys placed today vs risk.max_trades_per_day"
        />
        <Meter
          label="spend today" used={g.spent_today} cap={g.max_daily_spend} fmt={usd}
          title="Dollars committed today vs risk.max_daily_spend_usd"
        />
        <Meter
          label="open positions" used={g.open_positions} cap={g.max_open_positions}
          title="Held names vs risk.max_open_positions"
        />
      </div>
    </div>
  )
}

import type { Json } from '../../lib/api'
import { KvGrid, Section } from './Kv'
import { fmtInt, fmtNum, fmtPct, fmtTs, fmtUsd, num, obj, str } from './evidence'

// Evidence behind a score-driven order: where the name ranked, what the parts
// of its composite were, why the vet let it through (or did not), and what the
// broker did with it.

/** Per-signal contributions, drawn diverging from zero in [-1, 1]. */
export function SubscoreBars({ subscores }: { subscores: Record<string, Json> }) {
  const entries = Object.entries(subscores)
    .map(([k, v]) => [k, num(v)] as const)
    .filter((e): e is readonly [string, number] => e[1] !== null)
    .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]))
  if (!entries.length) return <div className="muted mono dsc-note">no per-signal scores stored for this run</div>
  return (
    <div className="dsc-subs">
      {entries.map(([k, v]) => (
        <div className="dsc-sub" key={k}>
          <span className="dsc-sub-k mono">{k}</span>
          <span className="dsc-sub-bar">
            <i className={`dsc-sub-fill ${v >= 0 ? 'pos' : 'neg'}`}
              style={{ width: `${Math.min(Math.abs(v), 1) * 50}%` }} />
          </span>
          <span className={`dsc-sub-v mono ${v >= 0 ? 'pos' : 'neg'}`}>{v.toFixed(3)}</span>
        </div>
      ))}
    </div>
  )
}

export default function ScoreEvidence({ ev }: { ev: Record<string, Json> }) {
  const order = obj(ev.order)
  const proposal = obj(ev.proposal)
  const summary = obj(ev.run_summary)
  const rank = num(ev.rank)
  return (
    <>
      <Section title="signal" hint="the ranking that produced this order">
        <KvGrid rows={[
          { k: 'rank', v: rank === null ? null : `#${fmtInt(rank)}`,
            title: 'Position in that run\'s persisted score table (1 = strongest composite)' },
          { k: 'composite', v: num(ev.composite) === null ? null : fmtNum(num(ev.composite), 4) },
          { k: 'threshold / vet', v: str(ev.buy_threshold_reason) },
        ]} />
        <SubscoreBars subscores={obj(ev.subscores)} />
      </Section>

      <Section title="order">
        <KvGrid rows={[
          { k: 'side', v: str(order.side) },
          { k: 'status', v: str(order.status) },
          { k: 'type', v: str(order.order_type) },
          { k: 'quantity', v: fmtNum(num(order.quantity)) },
          { k: 'est price', v: fmtUsd(num(order.est_price)) },
          { k: 'est cost', v: fmtUsd(num(order.est_cost)) },
          { k: 'fill price', v: order.fill_price === null || order.fill_price === undefined ? null : fmtUsd(num(order.fill_price)) },
          { k: 'fill qty', v: order.fill_qty === null || order.fill_qty === undefined ? null : fmtNum(num(order.fill_qty)) },
          { k: 'filled at', v: order.filled_at ? fmtTs(str(order.filled_at)) : null },
          { k: 'broker state', v: str(order.broker_state) },
          { k: 'dry run', v: num(order.dry_run) ? 'yes' : 'no' },
          { k: 'reason', v: str(order.reason) },
          { k: 'rh order id', v: str(order.rh_order_id) },
        ]} />
      </Section>

      {Object.keys(proposal).length > 0 && (
        <Section title="proposal" hint="what the strategy asked for, before the guardrails">
          <KvGrid rows={[
            { k: 'target', v: fmtUsd(num(proposal.target_usd)) },
            { k: 'approved', v: proposal.approved_usd === null || proposal.approved_usd === undefined ? null : fmtUsd(num(proposal.approved_usd)) },
            { k: 'est price', v: fmtUsd(num(proposal.est_price)) },
            { k: 'status', v: str(proposal.status) },
            { k: 'vet reason', v: str(proposal.vet_reason) },
          ]} />
        </Section>
      )}

      {Object.keys(summary).length > 0 && (
        <Section title="run" hint="the cycle this decision belongs to">
          <KvGrid rows={Object.entries(summary).map(([k, v]) => ({
            k,
            v: typeof v === 'number'
              ? (k.endsWith('_pct') ? fmtPct(v) : fmtNum(v, 2))
              : typeof v === 'string' ? v : JSON.stringify(v),
          }))} />
        </Section>
      )}
    </>
  )
}

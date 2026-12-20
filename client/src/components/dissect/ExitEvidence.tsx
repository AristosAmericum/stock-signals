import type { Json } from '../../lib/api'
import { KvGrid, Section } from './Kv'
import { DASH, fmtInt, fmtNum, fmtPct, fmtTs, fmtUsd, num, obj, signClass, str } from './evidence'

// Evidence behind an exit decision — a sell that fired, or a HOLD, which is the
// same evaluation with no rule triggered. Both read the exit_checks row: the
// distances are what the position had left before each rule would have fired.

function checkRows(c: Record<string, Json>) {
  const dstop = num(c.dist_stop_pct)
  const dtrail = num(c.dist_trail_pct)
  const dtp = num(c.dist_tp_pct)
  return [
    { k: 'price', v: fmtUsd(num(c.price)) },
    { k: 'avg cost', v: fmtUsd(num(c.avg_price)) },
    { k: 'quantity', v: fmtNum(num(c.quantity)) },
    { k: 'P&L', v: fmtPct(num(c.pnl_pct)), cls: signClass(num(c.pnl_pct)) },
    { k: 'HWM', v: fmtUsd(num(c.hwm)), title: 'High-water mark: the ratchet the trailing stop hangs from' },
    { k: 'from HWM', v: fmtPct(num(c.dd_from_hwm_pct)), cls: signClass(num(c.dd_from_hwm_pct)) },
    { k: 'to stop', v: dstop === null ? DASH : fmtPct(dstop), cls: signClass(dstop),
      title: 'Price move still available before the hard stop fires (negative = downside room)' },
    { k: 'to trail', v: dtrail === null ? 'not armed' : fmtPct(dtrail), cls: signClass(dtrail),
      title: 'Move to the trailing stop; NULL until the trail is armed' },
    { k: 'to next TP', v: dtp === null ? 'none left' : fmtPct(dtp), cls: signClass(dtp),
      title: 'Move up to the next unfired take-profit tier' },
    { k: 'held', v: c.held_days === null || c.held_days === undefined ? null : `${fmtInt(num(c.held_days))}d` },
    { k: 'to max age', v: c.days_to_max_age === null || c.days_to_max_age === undefined ? null
      : `${fmtInt(num(c.days_to_max_age))}d` },
    { k: 'composite', v: c.composite === null || c.composite === undefined ? null : fmtNum(num(c.composite), 4) },
    { k: 'missed runs', v: c.missed_runs === null || c.missed_runs === undefined ? null : fmtInt(num(c.missed_runs)) },
    { k: 'tiers fired', v: c.tiers_fired === null || c.tiers_fired === undefined ? null : fmtInt(num(c.tiers_fired)) },
    { k: 'evaluated', v: `${fmtTs(str(c.ts))} ${num(c.intraday) ? '(risk check)' : '(daily cycle)'}` },
  ]
}

export default function ExitEvidence({ ev, kind }: { ev: Record<string, Json>; kind: string }) {
  const order = obj(ev.order)
  const check = obj(kind === 'hold' ? ev.exit_check : ev.last_exit_check)
  const state = obj(ev.position_state)
  const entry = obj(ev.entry_order)
  const rule = str(ev.exit_rule) ?? str(check.rule_fired)

  return (
    <>
      {kind === 'sell' ? (
        <Section title="exit" hint={rule ?? 'rule not parsed from the reason'}>
          <KvGrid rows={[
            { k: 'rule', v: rule ?? DASH,
              title: 'The exit rule that fired: hard stop, trailing stop, TP tier, signal loss, max age or composite exit' },
            { k: 'status', v: str(order.status) },
            { k: 'quantity', v: fmtNum(num(order.quantity)) },
            { k: 'est price', v: fmtUsd(num(order.est_price)) },
            { k: 'fill price', v: order.fill_price == null ? null : fmtUsd(num(order.fill_price)) },
            { k: 'filled at', v: order.filled_at ? fmtTs(str(order.filled_at)) : null },
            { k: 'broker state', v: str(order.broker_state) },
            { k: 'reason', v: str(order.reason) },
          ]} />
        </Section>
      ) : (
        <Section title="held" hint="no rule fired at this evaluation">
          <div className="muted mono dsc-note">
            The exit engine looked at this position and kept it. The distances below are
            how much room each rule still had.
          </div>
        </Section>
      )}

      {Object.keys(check).length > 0 ? (
        <Section title="exit check" hint={str(check.ticker) ?? undefined}>
          <KvGrid rows={checkRows(check)} />
        </Section>
      ) : (
        <div className="muted mono dsc-note">
          no exit_checks row at or before this decision — instrumentation started 2026-09-08.
        </div>
      )}

      {Object.keys(state).length > 0 && (
        <Section title="position state" hint="the ratchets the engine carries between runs">
          {/* Column names are position_state's own (db.py): opened_at,
              high_water_mark, hwm_date, tp_tiers_fired, missed_score_runs.
              The entry PRICE is not in this table — it lives on the entry
              order below. */}
          <KvGrid rows={[
            { k: 'entry date', v: fmtTs(str(state.opened_at)),
              title: 'First run that saw this position held — the clock max_holding_days counts' },
            { k: 'HWM', v: fmtUsd(num(state.high_water_mark)) },
            { k: 'HWM set', v: str(state.hwm_date) },
            { k: 'tiers fired', v: fmtInt(num(state.tp_tiers_fired)) },
            { k: 'score misses', v: fmtInt(num(state.missed_score_runs)),
              title: 'Consecutive runs the ticker fell out of the ranking (signal-loss counter)' },
            { k: 'updated', v: fmtTs(str(state.updated_at)) },
          ]} />
        </Section>
      )}

      {Object.keys(entry).length > 0 && (
        <Section title="entry" hint="the buy this position came from">
          <KvGrid rows={[
            { k: 'when', v: fmtTs(str(entry.created_at)) },
            { k: 'status', v: str(entry.status) },
            { k: 'quantity', v: fmtNum(num(entry.quantity)) },
            { k: 'est price', v: fmtUsd(num(entry.est_price)) },
            { k: 'est cost', v: fmtUsd(num(entry.est_cost)) },
            { k: 'reason', v: str(entry.reason) },
          ]} />
        </Section>
      )}
    </>
  )
}

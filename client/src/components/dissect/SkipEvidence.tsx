import type { Json } from '../../lib/api'
import { KvGrid, Section } from './Kv'
import { SubscoreBars } from './ScoreEvidence'
import { DASH, fmtInt, fmtNum, fmtUsd, num, obj, str } from './evidence'

// A skip is a decision too: the name scored, and something stopped it short of
// a proposal. `reason` mirrors decide() exactly, so this panel is the audit of
// the filter, not a guess at it.

const REASONS: Record<string, string> = {
  below_threshold: 'The composite did not clear strategy.buy_threshold.',
  already_held: 'The account already holds this name; the strategy does not add.',
  not_top_n: 'It cleared the threshold but ranked outside strategy.top_n candidates.',
  no_price: 'No usable price was available, so no order could be sized.',
}

export default function SkipEvidence({ ev }: { ev: Record<string, Json> }) {
  const skip = obj(ev.skip)
  const summary = obj(ev.run_summary)
  const reason = str(skip.reason) ?? ''
  return (
    <>
      <Section title="skip" hint={reason || undefined}>
        <KvGrid rows={[
          { k: 'rank', v: skip.rank === undefined ? null : `#${fmtInt(num(skip.rank))}` },
          { k: 'composite', v: fmtNum(num(skip.composite), 4) },
          { k: 'reason', v: reason || DASH, title: REASONS[reason] },
          { k: 'detail', v: str(skip.detail) },
          { k: 'price', v: skip.price == null ? null : fmtUsd(num(skip.price)) },
          { k: 'reconstructed', v: num(skip.backfilled) ? 'yes — rebuilt by the backfill script' : 'no' },
        ]} />
        {REASONS[reason] && <div className="muted dsc-note">{REASONS[reason]}</div>}
        <SubscoreBars subscores={obj(ev.subscores)} />
      </Section>

      {Object.keys(summary).length > 0 && (
        <Section title="run">
          <KvGrid rows={Object.entries(summary).map(([k, v]) => ({
            k,
            v: typeof v === 'number' ? fmtNum(v, 2)
              : typeof v === 'string' ? v : JSON.stringify(v),
          }))} />
        </Section>
      )}
    </>
  )
}

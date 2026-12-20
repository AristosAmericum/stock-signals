import { useEffect, useState } from 'react'
import { api, type AccountSnapshot } from '../../lib/api'
import { KvGrid, Section } from './Kv'
import { DASH, errMsg, fmtInt, fmtTs, fmtUsd } from './evidence'

// The account as the agent saw it when it decided. Guardrail headroom is the
// half of the context that never survives in the order row, so the day's buys
// are counted back out of the ledger itself rather than guessed at.

export default function AccountThen({ snap, day }: { snap: AccountSnapshot | null; day: string | null }) {
  // Stamped with the day it answered, so switching decisions never shows the
  // previous day's spend and no state is set synchronously inside the effect.
  const [spend, setSpend] =
    useState<{ day: string; n: number; usd: number; err: string | null } | null>(null)

  useEffect(() => {
    if (!day) return
    let alive = true
    api.ledger({ kinds: 'buy', from: day, to: day, limit: 500 })
      .then((r) => {
        if (alive) setSpend({
          day, n: r.rows.length,
          usd: r.rows.reduce((a, x) => a + (x.amount_usd ?? 0), 0), err: null,
        })
      })
      .catch((e) => { if (alive) setSpend({ day, n: 0, usd: 0, err: errMsg(e) }) })
    return () => { alive = false }
  }, [day])

  const today = spend && spend.day === day ? spend : null

  const positions = snap?.positions ?? {}
  const held = Object.entries(positions)

  return (
    <Section title="account then" hint={snap ? fmtTs(snap.ts) : 'no snapshot'}>
      {!snap ? (
        <div className="muted mono dsc-note">
          No account snapshot at or before this decision — snapshots start with the
          instrumentation deploy.
        </div>
      ) : (
        <KvGrid rows={[
          { k: 'portfolio', v: fmtUsd(snap.portfolio_value) },
          { k: 'buying power', v: fmtUsd(snap.buying_power) },
          { k: 'positions', v: fmtInt(snap.n_positions) },
          { k: 'snapshot', v: `${snap.kind}${snap.dry_run ? ' · dry-run' : ''}` },
          { k: 'buys that day', v: !today ? 'counting…'
            : today.err ? `unavailable — ${today.err}`
            : `${today.n} · ${fmtUsd(today.usd)}`,
            title: 'Agent buy rows in the ledger on this day, and what they committed' },
        ]} />
      )}
      {held.length > 0 && (
        <div className="dsc-holdings mono">
          {held.map(([t, p]) => (
            <span className="dsc-holding" key={t}>
              {t} <b>{fmtUsd(p.equity ?? null)}</b>
            </span>
          ))}
        </div>
      )}
      {snap && !held.length && <div className="muted mono dsc-note">{DASH} flat</div>}
    </Section>
  )
}

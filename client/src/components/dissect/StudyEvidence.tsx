import { useState } from 'react'
import type { Json } from '../../lib/api'
import { KvGrid, Section } from './Kv'
import { DASH, fmtNum, fmtTs, fmtUsd, num, obj, objArr, str } from './evidence'

// Evidence behind a research-ladder decision: the hypothesis, the causal chain
// the model traced, the positions it proposed (with what would falsify them),
// what validation threw away, the paper twins, and what it cost.

function ChainRow({ link, i }: { link: Record<string, Json>; i: number }) {
  const dir = str(link.direction) ?? 'mixed'
  return (
    <li className="dsc-chain-link">
      <span className={`dsc-chain-dir dir-${dir}`}>{dir}</span>
      <span className="dsc-chain-actor mono">{str(link.actor) ?? DASH}</span>
      <span className="dsc-chain-mech">{str(link.mechanism) ?? ''}</span>
      <span className="dsc-chain-meta mono">
        +{fmtNum(num(link.lag_days), 0)}d · conf {fmtNum(num(link.confidence), 2)}
      </span>
      <span className="dsc-chain-i mono">{i + 1}</span>
    </li>
  )
}

export default function StudyEvidence({ ev }: { ev: Record<string, Json> }) {
  const [memoOpen, setMemoOpen] = useState(false)
  const study = obj(ev.study)
  const body = obj(study.study)
  const event = obj(ev.event)
  const twins = objArr(ev.twins)
  const orders = objArr(ev.orders)
  const notes = ev.notes === undefined ? study.notes : ev.notes
  const noteList = Array.isArray(notes) ? notes.map((n) => str(n)).filter(Boolean) : []
  const memo = str(study.memo)

  if (!Object.keys(study).length) {
    return <div className="empty">the study behind this decision is missing from the audit DB</div>
  }

  return (
    <>
      <Section title="hypothesis" hint={str(study.family) ?? undefined}>
        <p className="dsc-prose">{str(study.thesis) ?? DASH}</p>
        <KvGrid rows={[
          { k: 'study', v: `#${fmtNum(num(study.id), 0)}` },
          { k: 'level', v: study.level === undefined ? null : `L${fmtNum(num(study.level), 0)}` },
          { k: 'status', v: str(study.status) },
          { k: 'model', v: str(study.model) },
          { k: 'cost', v: fmtUsd(num(study.cost_usd)) },
          { k: 'created', v: fmtTs(str(study.created_at)) },
        ]} />
        {str(body.event_summary) && str(body.event_summary) !== str(study.thesis) && (
          <p className="dsc-prose muted">{str(body.event_summary)}</p>
        )}
      </Section>

      {objArr(body.consequence_chain).length > 0 && (
        <Section title="consequence chain" hint="the causal path the model traced">
          <ol className="dsc-chain">
            {objArr(body.consequence_chain).map((l, i) => (
              <ChainRow link={l} i={i} key={`${str(l.actor)}-${i}`} />
            ))}
          </ol>
        </Section>
      )}

      {objArr(body.positions).length > 0 && (
        <Section title="positions" hint="conviction · horizon · what would falsify it">
          {objArr(body.positions).map((p, i) => (
            <div className="dsc-pos" key={`${str(p.ticker)}-${i}`}>
              <div className="dsc-pos-hd mono">
                <b>{str(p.ticker) ?? DASH}</b>
                <span className={`pill ${str(p.direction) === 'short' ? 'sell' : 'buy'}`}>
                  {str(p.direction) ?? '?'} {str(p.instrument) ?? ''}
                </span>
                <span className="muted">
                  conviction {fmtNum(num(p.conviction), 2)} · {fmtNum(num(p.horizon_days), 0)}d
                </span>
              </div>
              {str(p.invalidation) && (
                <div className="dsc-pos-line"><span className="dsc-pos-k">invalidated by</span> {str(p.invalidation)}</div>
              )}
              {str(p.why_unseen) && (
                <div className="dsc-pos-line"><span className="dsc-pos-k">why unpriced</span> {str(p.why_unseen)}</div>
              )}
            </div>
          ))}
        </Section>
      )}

      {noteList.length > 0 && (
        <Section title="validation notes" hint="what never became a trade">
          <ul className="dsc-notes">{noteList.map((n, i) => <li key={`${n}-${i}`}>{n}</li>)}</ul>
        </Section>
      )}

      {orders.length > 0 && (
        <Section title="orders">
          <KvGrid rows={orders.map((o) => ({
            k: `${str(o.ticker) ?? DASH} ${str(o.side) ?? ''}`,
            v: `${str(o.status) ?? DASH} · ${fmtUsd(num(o.est_cost))} · ${str(o.reason) ?? ''}`,
          }))} />
        </Section>
      )}

      {twins.length > 0 && (
        <Section title="paper twins" hint="the same thesis, marked at its horizon">
          <div className="scrollx">
            <table className="ledger">
              <thead><tr>
                <th>ticker</th><th>instr</th><th>dir</th><th className="mono">entry</th>
                <th className="mono">horizon</th><th className="mono">exit</th><th>reason</th>
              </tr></thead>
              <tbody>
                {twins.map((t) => (
                  <tr key={String(t.id)} style={{ cursor: 'default' }}>
                    <td className="mono">{str(t.ticker)}</td>
                    <td className="mono">{str(t.instrument)}</td>
                    <td className="mono">{str(t.direction)}</td>
                    <td className="mono">{str(t.entry_date)} {fmtUsd(num(t.entry_price))}</td>
                    <td className="mono">{fmtNum(num(t.horizon_days), 0)}d → {str(t.horizon_end)}</td>
                    <td className="mono">{t.exit_price == null ? DASH : fmtUsd(num(t.exit_price))}</td>
                    <td className="mono">{str(t.exit_reason) ?? (num(t.executed) ? 'executed' : 'open')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Section>
      )}

      {Object.keys(event).length > 0 && (
        <Section title="source event" hint={`level ${fmtNum(num(event.level), 0)}`}>
          <p className="dsc-prose">{str(event.title) ?? DASH}</p>
          <KvGrid rows={[
            { k: 'source', v: str(event.source) },
            { k: 'kind', v: str(event.kind) },
            { k: 'published', v: fmtTs(str(event.published_at)) },
            { k: 'seen', v: fmtTs(str(event.seen_at)) },
            { k: 'link', v: str(event.url)
              ? <a href={str(event.url) ?? '#'} target="_blank" rel="noreferrer">open</a> : null },
          ]} />
        </Section>
      )}

      {str(obj(body.albatross).idea) && (
        <Section title="albatross" hint="the asymmetric tail the model flagged">
          <p className="dsc-prose">{str(obj(body.albatross).idea)}</p>
          <KvGrid rows={[
            { k: 'ticker', v: str(obj(body.albatross).ticker) },
            { k: 'payoff guess', v: obj(body.albatross).payoff_multiple_guess === null ? null
              : `${fmtNum(num(obj(body.albatross).payoff_multiple_guess), 1)}x` },
            { k: 'why missed', v: str(obj(body.albatross).why_market_misses_it) },
          ]} />
        </Section>
      )}

      {Array.isArray(body.data_gaps) && body.data_gaps.length > 0 && (
        <Section title="data gaps" hint="what the model knew it did not know">
          <ul className="dsc-notes">
            {body.data_gaps.map((g, i) => <li key={`${str(g)}-${i}`}>{str(g)}</li>)}
          </ul>
        </Section>
      )}

      {memo && (
        <Section title="memo">
          <button className="btn btn-sm" onClick={() => setMemoOpen(!memoOpen)}>
            {memoOpen ? 'hide' : 'show'} full memo ({memo.length} chars)
          </button>
          {memoOpen && <pre className="dsc-pre">{memo}</pre>}
        </Section>
      )}

      <div className="muted mono dsc-note">
        Paper twins are marked at their horizon by study_eval; a family with no edge is
        gated to paper-only, which is why a study can exist with no order behind it.
      </div>
    </>
  )
}

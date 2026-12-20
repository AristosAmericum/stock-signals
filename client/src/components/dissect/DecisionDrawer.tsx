import { useCallback, useEffect, useMemo, useState } from 'react'
import { api, type DecisionDetail } from '../../lib/api'
import Ticker from '../Ticker'
import AccountThen from './AccountThen'
import CycleEvidence from './CycleEvidence'
import ExitEvidence from './ExitEvidence'
import PricePath from './PricePath'
import ScoreEvidence from './ScoreEvidence'
import SkipEvidence from './SkipEvidence'
import StudyEvidence from './StudyEvidence'
import VerdictForm from './VerdictForm'
import { DASH, errMsg, fmtTs, fmtUsd, num, obj } from './evidence'

// Everything behind one ledger row, in the order an audit reads it: what the
// agent knew (kind-specific evidence), the account it decided under, what the
// price did next, and finally the operator's verdict.

function Evidence({ detail }: { detail: DecisionDetail }) {
  const { row, evidence } = detail
  if (row.kind === 'skip') return <SkipEvidence ev={evidence} />
  if (row.kind === 'cycle') return <CycleEvidence ev={evidence} />
  if (row.kind === 'study') return <StudyEvidence ev={evidence} />
  if (row.kind === 'sell' || row.kind === 'hold') return <ExitEvidence ev={evidence} kind={row.kind} />
  // buy / reject / error: the study ladder and the score ranking keep different books
  return row.source === 'study' ? <StudyEvidence ev={evidence} /> : <ScoreEvidence ev={evidence} />
}

export default function DecisionDrawer({ dkey, onClose }: { dkey: string; onClose: () => void }) {
  // The fetch stamps the request it answered (key + reload nonce); the drawer
  // never sets state synchronously inside the effect, and a stale row's detail
  // can never be painted under a new row's header.
  const [nonce, setNonce] = useState(0)
  const [state, setState] =
    useState<{ q: string; detail: DecisionDetail | null; err: string | null }>(
      { q: '', detail: null, err: null })
  const reqKey = `${dkey}#${nonce}`
  const reload = useCallback(() => setNonce((n) => n + 1), [])

  useEffect(() => {
    let alive = true
    api.decision(dkey)
      .then((d) => { if (alive) setState({ q: reqKey, detail: d, err: null }) })
      .catch((e) => { if (alive) setState({ q: reqKey, detail: null, err: errMsg(e) }) })
    return () => { alive = false }
  }, [dkey, reqKey])

  const detail = state.detail && state.detail.row.key === dkey ? state.detail : null
  const err = state.q === reqKey ? state.err : null
  const loading = state.q !== reqKey

  // `price_path` is typed against the wire shape, so these read straight
  // through; the fallbacks only cover the not-yet-loaded drawer.
  const path = detail?.price_path
  const daily = useMemo(() => path?.daily ?? [], [path])
  const intraday = useMemo(() => path?.intraday ?? [], [path])

  const row = detail?.row
  const check = obj(
    row?.kind === 'hold' ? detail?.evidence.exit_check : detail?.evidence.last_exit_check)
  const checkPrice = num(check.price)
  const distStop = num(check.dist_stop_pct)
  const stop = checkPrice !== null && distStop !== null ? checkPrice * (1 + distStop) : null

  const [refKind, refIdRaw] = dkey.split(':')
  const refId = Number(refIdRaw)

  return (
    <div className="drawer">
      <div className="drawer-hd">
        {row ? (
          <>
            <span className={`kind kind-${row.kind}`}>{row.kind}</span>
            <h3>{row.ticker ? <Ticker symbol={row.ticker} /> : DASH}</h3>
            <span className="hint">{fmtTs(row.ts)}</span>
            <span className="hint">{row.source}{row.family ? ` · ${row.family}` : ''}</span>
            <span className="hint">{row.status}</span>
            {row.amount_usd !== null && <span className="hint">{fmtUsd(row.amount_usd)}</span>}
          </>
        ) : (
          <h3>{loading ? 'loading…' : 'decision'}</h3>
        )}
        <button className="collapse-btn" aria-label="Close" title="Close" onClick={onClose}>✕</button>
      </div>
      <div className="drawer-body">
        {err && <div className="empty">could not load {dkey} — {err}</div>}
        {!err && loading && !detail && <div className="empty">loading decision…</div>}
        {!err && detail && row && (
          <>
            <div className="dsc-why">{row.why || DASH}</div>
            <Evidence detail={detail} />
            <AccountThen snap={detail.account_then} day={row.day} />
            <PricePath
              daily={daily} intraday={intraday} row={row}
              avgPrice={num(check.avg_price)} hwm={num(check.hwm)} stop={stop}
            />
            {Number.isFinite(refId) && (
              <VerdictForm refKind={refKind} refId={refId}
                annotations={detail.annotations} onSaved={reload} />
            )}
          </>
        )}
      </div>
    </div>
  )
}

import { useEffect, useState } from 'react'
import { api, type Attribution, type LedgerRow } from '../lib/api'
import AttributionHeader from '../components/dissect/AttributionHeader'
import DecisionDrawer from '../components/dissect/DecisionDrawer'
import LedgerFilters from '../components/dissect/LedgerFilters'
import LedgerTable from '../components/dissect/LedgerTable'
import { TRIAL_START, errMsg, todayLocal } from '../components/dissect/evidence'
import { useHashParams } from '../lib/hashParams'
import './dissect.css'

// The dissection tool for the trial month (spec 10.3): attribution on top, the
// decision ledger below it, the evidence drawer beside it.
//
// Every piece of view state — filters, page, the selected decision — lives in
// the hash params, so '#dissect?key=order:23' opens that decision on load and
// the Account tab's activity feed can link straight at one row.

const PAGE = 100

export default function DissectView() {
  const [params, update] = useHashParams()

  const from = params.from || TRIAL_START
  const to = params.to || todayLocal()
  const kindsCsv = params.kinds || ''
  const sourcesCsv = params.sources || ''
  const ticker = params.ticker || ''
  const annotated = params.annotated === '1'
  const selKey = params.key || ''
  const page = Math.max(1, Math.floor(Number(params.page)) || 1)

  // Each request stamps the query it answered; "loading" is that stamp not yet
  // matching the current query. Nothing calls setState synchronously in an
  // effect, so a filter change costs one render, not a cascade.
  const attrQuery = `${from}|${to}`
  const ledgerQuery = `${attrQuery}|${kindsCsv}|${sourcesCsv}|${ticker}|${annotated}|${page}`
  const [attrState, setAttrState] =
    useState<{ q: string; data: Attribution | null; err: string | null }>({ q: '', data: null, err: null })
  const [ledgerState, setLedgerState] =
    useState<{ q: string; rows: LedgerRow[]; total: number; err: string | null }>(
      { q: '', rows: [], total: 0, err: null })

  useEffect(() => {
    let alive = true
    api.attribution({ from, to })
      .then((data) => { if (alive) setAttrState({ q: attrQuery, data, err: null }) })
      .catch((e) => { if (alive) setAttrState({ q: attrQuery, data: null, err: errMsg(e) }) })
    return () => { alive = false }
  }, [from, to, attrQuery])

  useEffect(() => {
    let alive = true
    api.ledger({
      kinds: kindsCsv || undefined,
      sources: sourcesCsv || undefined,
      ticker: ticker || undefined,
      from, to,
      annotated: annotated || undefined,
      limit: PAGE,
      offset: (page - 1) * PAGE,
    })
      .then((r) => { if (alive) setLedgerState({ q: ledgerQuery, rows: r.rows, total: r.total, err: null }) })
      .catch((e) => { if (alive) setLedgerState({ q: ledgerQuery, rows: [], total: 0, err: errMsg(e) }) })
    return () => { alive = false }
  }, [from, to, kindsCsv, sourcesCsv, ticker, annotated, page, ledgerQuery])

  const attrLoading = attrState.q !== attrQuery
  const attr = attrState.data
  const attrErr = attrLoading ? null : attrState.err
  const ledgerLoading = ledgerState.q !== ledgerQuery
  const rows = ledgerState.rows
  const total = ledgerState.total
  const ledgerErr = ledgerLoading ? null : ledgerState.err

  const table = (
    <LedgerTable
      rows={rows} total={total} page={page} pageSize={PAGE}
      loading={ledgerLoading} error={ledgerErr} selectedKey={selKey || null}
      onSelect={(key) => update({ key }, { push: true })}
      onPage={(p) => update({ page: p > 1 ? p : null })}
    />
  )

  return (
    <div className="dsc-view">
      <AttributionHeader
        data={attr} loading={attrLoading} error={attrErr} from={from} to={to}
        onRange={(r) => update({ ...r, page: null })}
      />
      <LedgerFilters
        kinds={kindsCsv ? kindsCsv.split(',') : []}
        sources={sourcesCsv ? sourcesCsv.split(',') : []}
        ticker={ticker} annotated={annotated} from={from} to={to}
        total={ledgerErr ? null : total}
        onChange={(patch) => update({ ...patch, page: null })}
      />
      {selKey ? (
        <div className="drawer-split">
          {table}
          <DecisionDrawer dkey={selKey} onClose={() => update({ key: null })} />
        </div>
      ) : table}
    </div>
  )
}

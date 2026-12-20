import type { LedgerKind } from '../../lib/api'

// Filter chips over the ledger union. Everything here is a URL param, not
// component state, so any view of the ledger is a link (spec 10.3.2) — the
// day range is set once in the attribution header above and governs both.

const KINDS: LedgerKind[] = ['buy', 'sell', 'reject', 'error', 'hold', 'skip', 'study', 'cycle']
const KIND_TITLES: Record<LedgerKind, string> = {
  buy: 'Orders the agent placed to open or add to a position',
  sell: 'Exits: the exit engine, a study sell, or an emergency manual sell',
  reject: 'Proposals the guardrails refused',
  error: 'Orders the broker refused or that errored / were cancelled after submission',
  hold: 'A managed position evaluated by the exit engine and kept',
  skip: 'Scored but never proposed — below threshold, already held, outside the top N, no price',
  study: 'A research-ladder action study, whether or not it produced a trade',
  cycle: 'A conductor job or run that failed, timed out or was killed',
}
const SOURCES = ['score', 'study', 'exit', 'manual', 'conductor']
const SOURCE_TITLES: Record<string, string> = {
  score: 'The composite signal ranking',
  study: 'The research ladder (LLM action study)',
  exit: 'The exit-rule engine',
  manual: 'An operator order through the API',
  conductor: 'The scheduler itself (job failures)',
}

function toggle(list: string[], v: string): string[] {
  return list.includes(v) ? list.filter((x) => x !== v) : [...list, v]
}

export default function LedgerFilters({
  kinds, sources, ticker, annotated, from, to, total, onChange,
}: {
  kinds: string[]
  sources: string[]
  ticker: string
  annotated: boolean
  from: string
  to: string
  total: number | null
  onChange: (patch: { kinds?: string | null; sources?: string | null; ticker?: string | null; annotated?: boolean }) => void
}) {
  // Uncontrolled + keyed on the committed value: typing does not refetch, and a
  // ticker arriving from the hash (deep link) remounts the box with it.
  const commitTicker = (raw: string) => {
    const next = raw.trim().toUpperCase()
    if (next !== ticker) onChange({ ticker: next || null })
  }
  const anyFilter = kinds.length || sources.length || ticker || annotated

  return (
    <div className="card">
      <div className="card-hd" style={{ cursor: 'default' }}>
        <h2>ledger filters</h2>
        <span className="hint">
          {from} → {to}{total !== null ? ` · ${total} row${total === 1 ? '' : 's'}` : ''}
        </span>
      </div>
      <div className="card-body dsc-filters">
        <div className="dsc-chiprow">
          <span className="dsc-chiplabel">kind</span>
          {KINDS.map((k) => (
            <button key={k} title={KIND_TITLES[k]}
              className={`dsc-chip kind-${k} ${kinds.includes(k) ? 'on' : ''}`}
              aria-pressed={kinds.includes(k)}
              onClick={() => onChange({ kinds: toggle(kinds, k).join(',') || null })}>
              {k}
            </button>
          ))}
        </div>
        <div className="dsc-chiprow">
          <span className="dsc-chiplabel">source</span>
          {SOURCES.map((s) => (
            <button key={s} title={SOURCE_TITLES[s]}
              className={`dsc-chip ${sources.includes(s) ? 'on' : ''}`}
              aria-pressed={sources.includes(s)}
              onClick={() => onChange({ sources: toggle(sources, s).join(',') || null })}>
              {s}
            </button>
          ))}
        </div>
        <div className="dsc-chiprow">
          <span className="dsc-chiplabel">ticker</span>
          <input
            key={ticker} defaultValue={ticker} placeholder="all" aria-label="ticker filter"
            style={{ width: 90 }}
            onBlur={(e) => commitTicker(e.currentTarget.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') commitTicker(e.currentTarget.value) }}
          />
          <button className={`dsc-chip ${annotated ? 'on' : ''}`}
            aria-pressed={annotated}
            title="Only decisions you have already annotated or given a verdict"
            onClick={() => onChange({ annotated: !annotated })}>
            annotated only
          </button>
          {anyFilter ? (
            <button className="btn btn-sm"
              onClick={() => onChange({ kinds: null, sources: null, ticker: null, annotated: false })}>
              clear
            </button>
          ) : null}
        </div>
      </div>
    </div>
  )
}

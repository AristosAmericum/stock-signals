// Shared reading + formatting helpers for the dissect drawer.
//
// The API types every evidence payload as opaque JSON (the shape differs per
// decision kind, spec 9.2), so every panel narrows the fields it wants through
// these accessors instead of casting: a missing or renamed field renders as
// '—' rather than crashing the drawer.
import type { Json, LedgerKind, LedgerRow } from '../../lib/api'

export type JsonObj = { [key: string]: Json }

export function isObj(v: Json | undefined): v is JsonObj {
  return typeof v === 'object' && v !== null && !Array.isArray(v)
}
export function obj(v: Json | undefined): JsonObj {
  return isObj(v) ? v : {}
}
/** `obj()` for a field that may still be a JSON *string* on the wire (some
 *  evidence branches hand back a raw sqlite TEXT column unparsed). */
export function parsedObj(v: Json | undefined): JsonObj {
  if (typeof v === 'string') {
    try {
      const parsed: unknown = JSON.parse(v)
      return isObj(parsed as Json) ? (parsed as JsonObj) : {}
    } catch {
      return {}
    }
  }
  return obj(v)
}
export function arr(v: Json | undefined): Json[] {
  return Array.isArray(v) ? v : []
}
export function objArr(v: Json | undefined): JsonObj[] {
  return arr(v).filter(isObj)
}
export function str(v: Json | undefined): string | null {
  if (typeof v === 'string') return v || null
  if (typeof v === 'number') return String(v)
  return null
}
export function num(v: Json | undefined): number | null {
  if (typeof v === 'number') return Number.isFinite(v) ? v : null
  if (typeof v === 'string' && v.trim() !== '' && Number.isFinite(Number(v))) return Number(v)
  return null
}

// ------------------------------------------------------------------ formatting
export const DASH = '—'

export function fmtUsd(n: number | null | undefined, dp = 2): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return DASH
  return `${n < 0 ? '-' : ''}$${Math.abs(n).toFixed(dp)}`
}
/** Fractional move -> percent ('+1.23%'). The API speaks fractions everywhere. */
export function fmtPct(f: number | null | undefined, dp = 2): string {
  if (f === null || f === undefined || !Number.isFinite(f)) return DASH
  return `${f >= 0 ? '+' : ''}${(f * 100).toFixed(dp)}%`
}
export function fmtNum(n: number | null | undefined, dp = 4): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return DASH
  const s = n.toFixed(dp)
  return s.includes('.') ? s.replace(/0+$/, '').replace(/\.$/, '') : s
}
export function fmtInt(n: number | null | undefined): string {
  return n === null || n === undefined || !Number.isFinite(n) ? DASH : String(Math.round(n))
}
/** ISO-8601 UTC -> '2026-09-08 15:42' (no seconds: the ledger is not a log). */
// Timestamps are stored in UTC; the operator reads them in the browser's
// local time, the same clock the Account feed and the conductor plan use.
function localParts(ts: string): { y: string; m: string; d: string; hm: string } | null {
  const t = Date.parse(ts)
  if (Number.isNaN(t)) return null
  const x = new Date(t)
  const p = (n: number) => String(n).padStart(2, '0')
  return { y: String(x.getFullYear()), m: p(x.getMonth() + 1), d: p(x.getDate()),
           hm: `${p(x.getHours())}:${p(x.getMinutes())}` }
}
export function fmtTs(ts: string | null | undefined): string {
  if (!ts) return DASH
  const l = localParts(ts)
  if (!l) return ts.replace('T', ' ').replace(/(\.\d+)?Z?$/, '').slice(0, 16)
  return `${l.y}-${l.m}-${l.d} ${l.hm}`
}
export function fmtDayTime(ts: string | null | undefined): string {
  if (!ts) return DASH
  const l = localParts(ts)
  if (!l) return `${ts.slice(5, 10)} ${ts.slice(11, 16)}`
  return `${l.m}-${l.d} ${l.hm}`
}
export function signClass(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return ''
  return n > 0 ? 'pos' : n < 0 ? 'neg' : ''
}
export function errMsg(e: unknown): string {
  return e instanceof Error ? e.message : String(e)
}

// ------------------------------------------------------------------- outcomes
/**
 * What a forward return MEANS for this row. The number is always the
 * underlying's long return (puts are already sign-flipped by the API), so the
 * reading changes with the kind: an entry is judged by what the long did next,
 * an exit by what it did after the agent got out.
 */
export function outcomeMeaning(kind: LedgerKind, instrument: string | null, n: number): string {
  const horizon = `${n} trading day${n === 1 ? '' : 's'}`
  if (instrument === 'put') {
    return `${horizon} after the decision, SIGN FLIPPED: positive = the underlying fell, i.e. the put thesis paid.`
  }
  if (kind === 'sell') {
    return `What the underlying did over the ${horizon} AFTER the exit: positive = selling was early, negative = the exit saved money.`
  }
  if (kind === 'skip' || kind === 'reject' || kind === 'error') {
    return `What the long WOULD have done over the ${horizon} after the decision — the road not taken.`
  }
  return `What the long did over the ${horizon} after the decision.`
}
/** Column header tooltip: the same meaning, before a row is known. */
export function outcomeHeaderTitle(n: number): string {
  return `Underlying's long return ${n} trading day${n === 1 ? '' : 's'} after the decision. `
    + 'buy / hold / skip / reject / error = what the long did after; sell = what it did after the exit; '
    + 'put rows are sign-flipped (positive = the put thesis paid). "—" = not enough later closes yet.'
}
export function rowOutcomeTitle(row: LedgerRow, n: number): string {
  return outcomeMeaning(row.kind, row.instrument, n)
}

// ---------------------------------------------------------------------- dates
export const TRIAL_START = '2026-09-08'

/** Today in the operator's own timezone — the ledger's default upper bound. */
export function todayLocal(): string {
  const d = new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

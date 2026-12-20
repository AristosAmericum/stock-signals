// The URL hash carries two independent things: the router's tab (App.tsx owns
// everything before '?') and the active view's own state (everything after it,
// owned by the view). '#dissect?key=order:23&kinds=buy' therefore deep-links a
// single decision without the router ever parsing a view param — and a view can
// rewrite its filters without looking like a tab change.
import { useCallback, useEffect, useState } from 'react'

export type HashParams = Record<string, string>
/** null / undefined / '' all REMOVE a key — filters are absent, never blank. */
export type HashPatch = Record<string, string | number | boolean | null | undefined>

function split(hash: string): [string, string] {
  const raw = hash.replace(/^#/, '')
  const i = raw.indexOf('?')
  return i < 0 ? [raw, ''] : [raw.slice(0, i), raw.slice(i + 1)]
}

/** The params after '?' in the hash, as a plain object (blank values dropped). */
export function readHashParams(hash: string = window.location.hash): HashParams {
  const out: HashParams = {}
  for (const [k, v] of new URLSearchParams(split(hash)[1])) if (v !== '') out[k] = v
  return out
}

/** The tab part of the hash — kept so a param write cannot lose the route. */
export function readHashTab(hash: string = window.location.hash): string {
  return split(hash)[0]
}

/**
 * Merge `patch` into the hash params, preserving the '#tab' prefix.
 *
 * History is REPLACED by default: filter twiddling should not fill the back
 * stack. Pass `push` for a navigation the operator would expect to undo with
 * the back button (selecting a decision).
 */
export function writeHashParams(patch: HashPatch, opts: { push?: boolean } = {}): HashParams {
  const tab = readHashTab()
  const next: HashParams = { ...readHashParams() }
  for (const [k, v] of Object.entries(patch)) {
    if (v === null || v === undefined || v === '' || v === false) delete next[k]
    else next[k] = String(v)
  }
  const qs = new URLSearchParams(next).toString()
  const url = `#${tab}${qs ? `?${qs}` : ''}`
  if (url !== window.location.hash) {
    if (opts.push) window.history.pushState(null, '', url)
    else window.history.replaceState(null, '', url)
  }
  return next
}

/**
 * `[params, update]` over the hash's query part. Re-reads on hashchange and
 * popstate (a deep link from another tab, or the back button); our own writes
 * fire neither event, so the state is updated in place.
 */
export function useHashParams(): [HashParams, (patch: HashPatch, opts?: { push?: boolean }) => void] {
  const [params, setParams] = useState<HashParams>(() => readHashParams())

  useEffect(() => {
    const sync = () => setParams(readHashParams())
    window.addEventListener('hashchange', sync)
    window.addEventListener('popstate', sync)
    return () => {
      window.removeEventListener('hashchange', sync)
      window.removeEventListener('popstate', sync)
    }
  }, [])

  const update = useCallback((patch: HashPatch, opts?: { push?: boolean }) => {
    setParams(writeHashParams(patch, opts))
  }, [])

  return [params, update]
}

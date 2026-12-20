// Thermal diverging color scale, ported from web/dashboard.html.
// Maps a score in [-1, 1] to an RGB string: cold (bearish) -> slate -> hot (bullish).
const COLD = [53, 107, 134], COLDB = [77, 168, 199], SLATE = [91, 107, 120],
      HOT = [255, 138, 61], HOTB = [184, 94, 38]

function lerp(a: number[], b: number[], t: number) {
  return [0, 1, 2].map((i) => Math.round(a[i] + (b[i] - a[i]) * t))
}

export function thermal(score: number): string {
  const s = Math.max(-1, Math.min(1, score || 0))
  let rgb: number[]
  if (s < -0.5) rgb = lerp(COLD, COLDB, (s + 1) / 0.5)
  else if (s < 0) rgb = lerp(COLDB, SLATE, (s + 0.5) / 0.5)
  else if (s < 0.5) rgb = lerp(SLATE, HOT, s / 0.5)
  else rgb = lerp(HOT, HOTB, (s - 0.5) / 0.5)
  return `rgb(${rgb[0]}, ${rgb[1]}, ${rgb[2]})`
}

export const usd = (n: number | null | undefined) =>
  n == null ? '—' : `$${n.toLocaleString(undefined, { maximumFractionDigits: 2 })}`
export const pct = (n: number) => `${(n * 100).toFixed(0)}%`
export const fixed = (n: number | null | undefined, d = 2) =>
  n == null ? '—' : n.toFixed(d)

// "2026-06-01T10:00:00Z" -> "3d" / "5h" / "2mo" — compact relative timestamp
// for the social stream. Falls back to the raw date for far-past/invalid input.
export function relTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const t = Date.parse(iso)
  if (Number.isNaN(t)) return String(iso)
  const s = Math.max(0, (Date.now() - t) / 1000)
  if (s < 60) return `${Math.floor(s)}s`
  if (s < 3600) return `${Math.floor(s / 60)}m`
  if (s < 86400) return `${Math.floor(s / 3600)}h`
  if (s < 86400 * 30) return `${Math.floor(s / 86400)}d`
  if (s < 86400 * 365) return `${Math.floor(s / (86400 * 30))}mo`
  return iso.slice(0, 10)
}

import type { ReactNode } from 'react'

// Every evidence panel is, underneath, a list of labelled facts. One grid
// component keeps the drawer visually flat: no panel invents its own layout.
export type KvRow = { k: string; v: ReactNode; cls?: string; title?: string }

export function KvGrid({ rows }: { rows: KvRow[] }) {
  const shown = rows.filter((r) => r.v !== null && r.v !== undefined && r.v !== '')
  if (!shown.length) return null
  return (
    <dl className="dsc-kv">
      {shown.map((r) => (
        <div className="dsc-kv-row" key={r.k} title={r.title}>
          <dt>{r.k}</dt>
          <dd className={`mono ${r.cls ?? ''}`}>{r.v}</dd>
        </div>
      ))}
    </dl>
  )
}

export function Section({ title, hint, children }: {
  title: string; hint?: string; children: ReactNode
}) {
  return (
    <section className="dsc-sec">
      <h4>{title}{hint && <span className="dsc-sec-hint">{hint}</span>}</h4>
      {children}
    </section>
  )
}

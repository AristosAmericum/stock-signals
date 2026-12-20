import { thermal, fixed } from '../lib/thermal'
import type { Score } from '../lib/api'
import Ticker from './Ticker'

// Fixed per-signal hues for the stacked contribution bar (fall back to slate).
const SIG_COLORS: Record<string, string> = {
  gov: '#FF8A3D', offexchange: '#4DA8C7', congress: '#F0B43C',
  insiders: '#5FB87A', attention: '#B48EAD', scotus: '#D9544D',
  legislation: '#8FA1B3', gov_calendar: '#C0A36E',
}

// Ranked composite scores with a diverging bar + per-signal sub-scores —
// the "signal tape" from the prototype, driven by live data. The bar is
// STACKED by each present signal's share of the composite, so a row driven
// by one lone saturated signal is visibly different from a cross-confirmed
// one (which also gets called out by the n-signals chip).
export default function SignalTape({ scores, selected, onSelect }: {
  scores: Score[]; selected: string; onSelect: (t: string) => void
}) {
  if (!scores.length) return (
    <div className="empty">
      No signal scores yet. Click "run propose cycle" in the left panel to fetch signals and rank stocks.
    </div>
  )
  const subKeys = Array.from(
    scores.reduce((s, r) => { Object.keys(r.subscores).forEach((k) => s.add(k)); return s }, new Set<string>())
  ).slice(0, 4)

  return (
    <div>
      {scores.map((r, i) => {
        const c = thermal(r.composite)
        const w = Math.min(Math.abs(r.composite), 1) * 50
        const present = Object.entries(r.subscores).filter(([, v]) => v != null && v === v)
        const absSum = present.reduce((s, [, v]) => s + Math.abs(v as number), 0)
        const pos = r.composite >= 0
        let offset = 0
        return (
          <div key={r.ticker} className={`row ${selected === r.ticker ? 'sel' : ''}`}
            style={{ gridTemplateColumns: '28px 70px 64px 1fr 46px 70px' }}
            onClick={() => onSelect(r.ticker)}>
            <span className="rank">{i + 1}</span>
            <Ticker symbol={r.ticker} />
            <span className="score" style={{ color: c }}>{r.composite >= 0 ? '+' : ''}{fixed(r.composite, 2)}</span>
            <div className="bar">
              {present.length > 1 && absSum > 0 ? present.map(([k, v]) => {
                const segW = (Math.abs(v as number) / absSum) * w
                const seg = (
                  <div key={k} className={`bar-fill seg ${pos ? 'pos' : 'neg'}`} title={`${k} ${(v as number).toFixed(2)}`}
                    style={{
                      width: `${segW}%`,
                      [pos ? 'left' : 'right']: `${50 + offset}%`,
                      background: SIG_COLORS[k] ?? '#5B6B78',
                    } as React.CSSProperties} />
                )
                offset += segW
                return seg
              }) : (
                <div className={`bar-fill ${pos ? 'pos' : 'neg'}`}
                  style={{ width: `${w}%`, background: c }} />
              )}
            </div>
            <span className={`nsig ${present.length < 2 ? 'lone' : ''}`}
              title={present.length < 2
                ? 'Single-signal score — no cross-confirmation; treat with suspicion'
                : `${present.length} signals contribute`}>
              {present.length}sig
            </span>
            <div className="subs">
              {subKeys.map((k) => {
                const v = r.subscores[k]
                return (
                  <div key={k} className="sub" title={k}
                    style={{ opacity: v == null ? 0.3 : 1 }}>
                    <span className="sub-k">{k.slice(0, 3)}</span>
                    <span className="sub-v" style={{ color: v == null ? 'var(--muted-2)' : thermal(v) }}>
                      {v == null ? '·' : (v >= 0 ? '+' : '') + v.toFixed(1)}
                    </span>
                  </div>
                )
              })}
            </div>
          </div>
        )
      })}
    </div>
  )
}

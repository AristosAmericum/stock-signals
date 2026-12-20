import { useEffect, useState } from 'react'
import { api, type ArmState, type Health, type RhTokenStatus } from './lib/api'
import ArmLiveToggle from './components/ArmLiveToggle'
import AccountView from './views/AccountView'
import DissectView from './views/DissectView'
import EventsView from './views/EventsView'
import HealthView from './views/HealthView'
import CongressView from './views/CongressView'
import MembersView from './views/MembersView'
import FamilyView from './views/FamilyView'
import StreamView from './views/StreamView'
import ReferenceView from './views/ReferenceView'

// The conductor trades autonomously, so the console has two operating tabs
// (TRADE: what the account holds, what it decided) and two SYSTEM tabs. The
// read-only study tabs collapse behind one "Research" toggle — they are not
// operating surface and should not compete for attention.
const TABS = [
  { id: 'account',   label: 'Account',   group: 'trade' },
  { id: 'dissect',   label: 'Dissect',   group: 'trade' },
  { id: 'events',    label: 'Events',    group: 'system' },
  { id: 'health',    label: 'Health',    group: 'system' },
  { id: 'congress',  label: 'Congress',  group: 'research' },
  { id: 'members',   label: 'Members',   group: 'research' },
  { id: 'family',    label: 'Family',    group: 'research' },
  { id: 'stream',    label: 'Stream',    group: 'research' },
  { id: 'reference', label: 'Reference', group: 'research' },
] as const
type TabId = typeof TABS[number]['id']

const GROUP_OF = Object.fromEntries(TABS.map((t) => [t.id, t.group])) as Record<TabId, string>
const RESEARCH_FIRST = TABS.findIndex((t) => t.group === 'research')

const TAB_DESCS: Record<TabId, string> = {
  account:   'Read-only statement of the live account: equity and month P&L vs SPY, guardrail headroom, the equity curve, every held position with its exit distances, what the machine did today and what it does next.',
  dissect:   'Every decision of the trial month — buys, sells, guardrail rejects, broker errors, holds, skips, studies and failed cycles — with the evidence the agent had at the time, what happened afterwards, and your verdict.',
  events:    'What the watchers saw: news RSS, GDELT and Bluesky outlet/member posts plus loader completions, deduplicated and triaged 1 (wire item) to 5 (named official + company + money). The research ladder consumes these.',
  health:    'Data freshness across every store: per-source pull + data recency in reference.sqlite, Quiver cache age vs signal weights, agent run recency, and stalest-entity drill-downs.',
  congress:  'Disclosed trades by Congress members pulled from reference.sqlite — a read-only study of who trades what.',
  members:   'Corruption suspicion leaderboard: ranked by excess return vs SPY on disclosed trades + FEC donation size. Click a row for the full member card.',
  family:    'Trump-family disclosure tracker: OGE 278/278-T filing events, SEC filings by Donald Trump Jr. and Eric Trump, and their trades (Quiver + Form 4).',
  stream:    'Live Bluesky posts from tracked Congress members. Requires seeded handles — run `bluesky_resolve` first.',
  reference: 'Run read-only SQL queries directly against reference.sqlite (the knowledge base).',
}

// The active tab lives in the URL hash so a deep link survives a reload and the
// Account tab's activity feed can jump straight at one decision. Everything
// after '?' belongs to the VIEW ('#dissect?key=order:23'), not to the router.
function tabFromHash(): TabId {
  const id = window.location.hash.replace(/^#/, '').split('?')[0]
  return TABS.some((t) => t.id === id) ? (id as TabId) : 'account'
}

// RH's OAuth token is the single point of failure for every broker read; the
// masthead shows how long it has left (amber under an hour, red when gone).
function tokenState(rh: RhTokenStatus | null): { cls: string; text: string } {
  if (!rh || !rh.tokens_present) return { cls: 'bad', text: 'RH TOKEN MISSING' }
  const s = rh.remaining_s
  if (s == null) return { cls: '', text: 'RH TOKEN OK' }
  if (s <= 0) return { cls: 'bad', text: 'RH TOKEN EXPIRED' }
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  return { cls: s < 3600 ? 'warn' : '', text: `RH TOKEN ${h ? `${h}h ` : ''}${m}m` }
}

export default function App() {
  const [tab, setTab] = useState<TabId>(tabFromHash)
  const [researchOpen, setResearchOpen] = useState(() => GROUP_OF[tabFromHash()] === 'research')
  const [arm, setArm] = useState<ArmState | null>(null)
  const [health, setHealth] = useState<Health | null>(null)
  const [kill, setKill] = useState(false)
  const [rh, setRh] = useState<RhTokenStatus | null>(null)
  const [apiUp, setApiUp] = useState<boolean | null>(null)
  const [fontScale, setFontScale] = useState(() => {
    try { return Number(localStorage.getItem('ui-font-scale')) || 1 } catch { return 1 }
  })

  const refreshArm = () => api.armState().then(setArm).catch(() => {})
  useEffect(() => { refreshArm() }, [])

  useEffect(() => {
    const onHash = () => {
      const t = tabFromHash()
      setTab(t)
      if (GROUP_OF[t] === 'research') setResearchOpen(true)
    }
    window.addEventListener('hashchange', onHash)
    window.addEventListener('popstate', onHash)
    return () => {
      window.removeEventListener('hashchange', onHash)
      window.removeEventListener('popstate', onHash)
    }
  }, [])

  // The masthead reports the machine, not vibes: API dot (green = /api/health
  // ok, red = unreachable, amber = still finding out), the process's mode, the
  // KILL flag and the RH token clock — all on one 60 s poll.
  useEffect(() => {
    let alive = true
    const check = () => {
      api.health()
        .then((h) => { if (alive) { setHealth(h); setApiUp(h.ok) } })
        .catch(() => { if (alive) setApiUp(false) })
      api.conductorPlan()
        .then((p) => { if (alive) setKill(!!p.kill) })
        .catch(() => { /* plan unavailable: leave the KILL badge alone */ })
      api.rhToken()
        .then((t) => { if (alive) setRh(t) })
        .catch(() => { if (alive) setRh(null) })
    }
    check()
    const t = setInterval(check, 60_000)
    return () => { alive = false; clearInterval(t) }
  }, [])

  useEffect(() => {
    document.documentElement.style.setProperty('--font-scale', String(fontScale))
    try { localStorage.setItem('ui-font-scale', String(fontScale)) } catch { /* private mode */ }
  }, [fontScale])

  // Selecting a tab drops any view params ('#dissect?key=…'): a fresh view.
  // pushState (not `location.hash =`) so the hash is rewritten without a
  // same-document navigation; the popstate listener covers the back button.
  const select = (id: TabId) => {
    setTab(id)
    if (GROUP_OF[id] === 'research') setResearchOpen(true)
    if (window.location.hash !== `#${id}`) window.history.pushState(null, '', `#${id}`)
  }

  const token = tokenState(rh)

  return (
    <div className="shell">
      <header className="masthead">
        <div className="brand">
          <span className="brand-mark">QUIVER<span className="slash">//</span>DESK</span>
          <span className="brand-tag">trading console</span>
        </div>
        <span className={`live-dot ${apiUp == null ? '' : apiUp ? 'ok' : 'down'}`}
          title={apiUp == null ? 'checking API…' : apiUp ? 'API up' : 'API unreachable'} />
        {health && (
          <span className={`badge ${health.dry_run ? 'badge-dry' : 'badge-live'}`}
            title={health.dry_run ? 'Writes are simulated' : 'This process places REAL orders'}>
            {health.dry_run ? 'DRY-RUN' : 'LIVE'}
          </span>
        )}
        <ArmLiveToggle arm={arm} onChange={refreshArm} />
        {kill && (
          <span className="badge badge-kill" title="KILL file present — the next cycle aborts before trading">
            KILL
          </span>
        )}
        <span className={`meta-stat ${token.cls}`} title="Robinhood OAuth token lifetime; every broker read needs it">
          {token.text}
        </span>
        <div className="scale-control" title="Adjust UI text size">
          <span>Aa</span>
          <input
            type="range" min={0.8} max={1.4} step={0.05} value={fontScale}
            onChange={(e) => setFontScale(Number(e.target.value))}
          />
        </div>
      </header>

      <nav className="tabs">
        {TABS.map((t, i) => {
          if (t.group === 'research' && !researchOpen) {
            return i === RESEARCH_FIRST ? (
              <button key="research-toggle" className="tab tab-group-toggle"
                onClick={() => setResearchOpen(true)}
                title="Read-only study tabs: Congress, Members, Family, Stream, Reference">
                Research ▾
              </button>
            ) : null
          }
          return (
            <span key={t.id} style={{ display: 'contents' }}>
              {(i === 0 || TABS[i - 1].group !== t.group) && (
                <span className="tab-group">{t.group}</span>
              )}
              <button className="tab" aria-selected={tab === t.id} onClick={() => select(t.id)}>
                {t.label}
              </button>
            </span>
          )
        })}
      </nav>
      <div className="tab-desc">{TAB_DESCS[tab]}</div>

      {tab === 'account'   && <AccountView />}
      {tab === 'dissect'   && <DissectView />}
      {tab === 'events'    && <EventsView />}
      {tab === 'health'    && <HealthView />}
      {tab === 'congress'  && <CongressView />}
      {tab === 'members'   && <MembersView />}
      {tab === 'family'    && <FamilyView />}
      {tab === 'stream'    && <StreamView />}
      {tab === 'reference' && <ReferenceView />}
    </div>
  )
}

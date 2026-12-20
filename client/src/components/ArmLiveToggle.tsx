import { api, type ArmState } from '../lib/api'

// ARM-LIVE: the operator's pause switch on top of the broker's dry_run. A live
// process (DRY_RUN=false) boots ARMED; a pause persists across restarts.
// Hidden (and a no-op) unless the server process itself is live.
export default function ArmLiveToggle({ arm, onChange }: {
  arm: ArmState | null; onChange: () => void
}) {
  if (!arm) return null
  async function toggle() {
    await api.setArm(!arm!.armed)
    onChange()
  }
  if (arm.dry_run) {
    return <span className="badge badge-dry">DRY-RUN · writes simulated</span>
  }
  return (
    <button className={`badge ${arm.armed ? 'badge-armed' : 'badge-live'}`} onClick={toggle}
      title="Live process. Armed permits REAL orders (per-order confirm still required). Click to pause/resume; persists across restarts.">
      {arm.armed ? '● ARMED — real orders' : '○ PAUSED · click to ARM'}
    </button>
  )
}

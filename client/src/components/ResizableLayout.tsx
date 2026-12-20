import { useRef, useState, type ReactNode } from 'react'

const STORAGE_KEY = 'ui-rail-w'
const DEFAULT_W = 320
const MIN_W = 180
const MAX_W = 640

export default function ResizableLayout({ rail, main }: { rail: ReactNode; main: ReactNode }) {
  const [railW, setRailW] = useState(() => {
    try { return Number(localStorage.getItem(STORAGE_KEY)) || DEFAULT_W }
    catch { return DEFAULT_W }
  })
  const dragging = useRef(false)
  const startX = useRef(0)
  const startW = useRef(0)
  const liveW = useRef(railW)

  function onPointerDown(e: React.PointerEvent<HTMLDivElement>) {
    dragging.current = true
    startX.current = e.clientX
    startW.current = liveW.current
    e.currentTarget.setPointerCapture(e.pointerId)
    e.preventDefault()
  }

  function onPointerMove(e: React.PointerEvent<HTMLDivElement>) {
    if (!dragging.current) return
    const next = Math.max(MIN_W, Math.min(MAX_W, startW.current + e.clientX - startX.current))
    liveW.current = next
    setRailW(next)
  }

  function onPointerUp() {
    if (!dragging.current) return
    dragging.current = false
    try { localStorage.setItem(STORAGE_KEY, String(liveW.current)) } catch {}
  }

  return (
    <div
      className="r-layout"
      style={{ '--rail-w': `${railW}px` } as React.CSSProperties}
    >
      <div className="r-rail">{rail}</div>
      <div
        className="r-handle"
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        title="Drag to resize panels"
      />
      <div className="r-main">{main}</div>
    </div>
  )
}

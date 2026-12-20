import { useState } from 'react'

export function useCollapse(id: string, defaultOpen = true) {
  const [open, setOpen] = useState(() => {
    try {
      const v = localStorage.getItem(`panel-${id}`)
      return v !== null ? v === 'true' : defaultOpen
    } catch {
      return defaultOpen
    }
  })

  function toggle() {
    const next = !open
    setOpen(next)
    try { localStorage.setItem(`panel-${id}`, String(next)) } catch {}
  }

  return { open, toggle }
}

"use client"

import { useEffect, useState } from "react"

const pad = (value: number) => String(value).padStart(2, "0")

/** Running stream time as hh:mm:ss. Ticks on its own so the page does not re-render every second. */
export function LiveTimer({ since }: { since: number }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    setNow(Date.now())
    const timer = window.setInterval(() => setNow(Date.now()), 250)
    return () => window.clearInterval(timer)
  }, [since])
  const seconds = Math.max(0, Math.floor((now - since) / 1000))
  return (
    <span role="timer" aria-label="Live time" className="relative top-px text-xs leading-none font-normal tabular-nums text-muted-foreground">
      {pad(Math.floor(seconds / 3600))}:{pad(Math.floor(seconds / 60) % 60)}:{pad(seconds % 60)}
    </span>
  )
}

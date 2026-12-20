"use client"

import { useEffect, useState } from "react"

// OBS browser source (1920x1080): shows the overlay selected in Admin -> Overlay.
const VALID_OVERLAY_URL = /^\/img\/overlay\/[a-z0-9-]+\.png\?v=\d+$/

export default function StreamOverlayPage() {
  const [url, setUrl] = useState<string | null>(null)

  useEffect(() => {
    const root = document.documentElement
    const previousZoom = root.style.zoom
    root.style.zoom = "1"
    return () => {
      root.style.zoom = previousZoom
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    const refresh = async () => {
      try {
        const response = await fetch("/api/stream-overlay/active", { cache: "no-store" })
        if (!response.ok) return
        const result = await response.json()
        const next = result?.overlay?.rendered_url
        if (!cancelled) setUrl(typeof next === "string" && VALID_OVERLAY_URL.test(next) ? next : null)
      } catch {
        // keep the current overlay until the backend answers again
      }
    }
    void refresh()
    const interval = window.setInterval(() => void refresh(), 3000)
    return () => {
      cancelled = true
      window.clearInterval(interval)
    }
  }, [])

  return (
    <main data-stream-overlay aria-label="Stream overlay" className="fixed inset-0">
      {url && (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={url} alt="" className="h-full w-full object-fill" />
      )}
    </main>
  )
}

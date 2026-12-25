"use client"

import { useEffect, useRef } from "react"
import { io } from "socket.io-client"
import { siteArt } from "@/components/site-art"

interface JumpscareEvent {
  job_id?: unknown
  image_url?: unknown
  audio_url?: unknown
  hold_seconds?: unknown
  fade_seconds?: unknown
}

const VALID_JUMPSCARE_IMAGE = /^\/img\/jumpscare\/[0-9a-f]{64}\.(?:jpg|png|gif|webp|bmp)$/
const VALID_JUMPSCARE_AUDIO = /^\/sounds\/jumpscare\/[a-z-]+\.mp3$/

export default function JumpscareOverlayPage() {
  const overlayRef = useRef<HTMLElement>(null)
  const cleanupTimers = useRef(new Map<string, number>())
  const playedEvents = useRef(new Set<string>())

  useEffect(() => {
    const root = document.documentElement
    const previousZoom = root.style.zoom
    root.style.zoom = "1"
    return () => {
      root.style.zoom = previousZoom
    }
  }, [])

  useEffect(() => {
    const timers = cleanupTimers.current
    const played = playedEvents.current
    const socket = io(window.location.origin, {
      transports: ["polling", "websocket"],
      autoConnect: false,
    })
    socket.on("connect", () => {
      socket.emit("join_jumpscare_overlay", (result: unknown) => {
        if (
          !result
          || typeof result !== "object"
          || !("status" in result)
          || result.status !== "ok"
        ) {
          console.error("Could not join the Jumpscare overlay.")
        }
      })
    })
    const handleJumpscare = (
      event: JumpscareEvent,
      acknowledge?: (result: { played: boolean }) => void,
    ) => {
      const reject = () => acknowledge?.({ played: false })
      if (
        typeof event?.job_id !== "string"
        || !/^[0-9a-f]{24}$/i.test(event.job_id)
        || typeof event.image_url !== "string"
        || !VALID_JUMPSCARE_IMAGE.test(event.image_url)
        || typeof event.audio_url !== "string"
        || !VALID_JUMPSCARE_AUDIO.test(event.audio_url)
        || typeof event.hold_seconds !== "number"
        || !Number.isFinite(event.hold_seconds)
        || Math.abs(event.hold_seconds * 10 - Math.round(event.hold_seconds * 10)) > 1e-6
        || event.hold_seconds < 0
        || event.hold_seconds > 60
        || typeof event.fade_seconds !== "number"
        || !Number.isFinite(event.fade_seconds)
        || Math.abs(event.fade_seconds * 10 - Math.round(event.fade_seconds * 10)) > 1e-6
        || event.fade_seconds < 0
        || event.fade_seconds > 30
      ) {
        reject()
        return
      }
      if (played.has(event.job_id)) {
        acknowledge?.({ played: true })
        return
      }

      const image = new Image()
      image.onload = () => {
        const id = event.job_id as string
        const fadeSeconds = event.fade_seconds as number
        const holdSeconds = event.hold_seconds as number
        const overlay = overlayRef.current
        if (!overlay) {
          reject()
          return
        }

        played.add(id)
        image.className = "jumpscare-overlay-image"
        image.alt = ""
        image.draggable = false
        image.style.setProperty("--jumpscare-hold", `${holdSeconds}s`)
        image.style.setProperty("--jumpscare-fade", `${fadeSeconds}s`)
        overlay.appendChild(image)

        const priorTimer = timers.get(id)
        if (priorTimer !== undefined) window.clearTimeout(priorTimer)
        const timer = window.setTimeout(() => {
          image.remove()
          timers.delete(id)
        }, (holdSeconds + fadeSeconds) * 1000 + 150)
        timers.set(id, timer)

        const audio = new Audio(siteArt("jumpscare-sound"))
        void audio.play().catch((error: unknown) => {
          console.error("Could not play the OBS jumpscare audio:", error)
        })
        acknowledge?.({ played: true })
      }
      image.onerror = () => {
        console.error("Could not load the temporary OBS jumpscare photo.")
        reject()
      }
      image.src = event.image_url
    }

    socket.on("jumpscare", handleJumpscare)
    socket.connect()
    return () => {
      socket.off("jumpscare", handleJumpscare)
      socket.disconnect()
      timers.forEach((timer) => window.clearTimeout(timer))
      timers.clear()
      overlayRef.current?.replaceChildren()
      played.clear()
    }
  }, [])

  return (
    <main
      ref={overlayRef}
      data-jumpscare-overlay
      aria-label="Jumpscare overlay"
      className="jumpscare-overlay"
    />
  )
}

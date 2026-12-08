"use client"

import { useEffect, useRef, useState, type CSSProperties } from "react"
import { io } from "socket.io-client"

interface RunningMemeEvent {
  asset_ref?: unknown
  display_name?: unknown
  speed_modifier?: unknown
  request_id?: unknown
}

interface RunningMemeAnimation {
  id: number
  src: string
  displayName: string
  startY: number
  duration: number
  wave: number
  stationary: boolean
}

const VALID_RUNNING_MEME_ASSET = /^img\/run\/[A-Za-z0-9_][A-Za-z0-9._-]{0,127}\.(?:jpe?g|png|gif)$/i
const IMAGE_SIZE = 100
const BASE_DURATION_SECONDS = 6

export default function RunningMemeOverlayPage() {
  const [animations, setAnimations] = useState<RunningMemeAnimation[]>([])
  const nextAnimationId = useRef(0)

  useEffect(() => {
    const root = document.documentElement
    const previousZoom = root.style.zoom
    root.style.zoom = "1"
    return () => {
      root.style.zoom = previousZoom
    }
  }, [])

  useEffect(() => {
    const socket = io(window.location.origin, {
      transports: ["websocket", "polling"],
    })
    const handleRunningMeme = (event: RunningMemeEvent) => {
      if (
        typeof event?.asset_ref !== "string"
        || !VALID_RUNNING_MEME_ASSET.test(event.asset_ref)
      ) return

      const id = ++nextAnimationId.current
      const overlayHeight = document.querySelector<HTMLElement>("[data-running-meme-overlay]")?.clientHeight
        ?? window.innerHeight
      const safeHeight = Math.max(IMAGE_SIZE, overlayHeight)
      const maxSway = Math.max(0, (safeHeight - IMAGE_SIZE) / 2)
      const waveMagnitude = Math.min(
        window.innerHeight * 0.07 * (0.5 + Math.random()),
        maxSway,
      )
      const startY = waveMagnitude
        + Math.random() * Math.max(0, safeHeight - IMAGE_SIZE - waveMagnitude * 2)
      const speedModifier = typeof event.speed_modifier === "number"
        && Number.isFinite(event.speed_modifier)
        && event.speed_modifier >= 0
        && event.speed_modifier <= 10
        ? event.speed_modifier
        : 1
      const stationary = speedModifier === 0
      const speed = (0.5 + Math.random()) * speedModifier

      setAnimations((current) => [
        ...current,
        {
          id,
          src: `/${event.asset_ref}`,
          displayName: typeof event.display_name === "string" ? event.display_name : "Running meme",
          startY,
          duration: stationary ? BASE_DURATION_SECONDS : BASE_DURATION_SECONDS / speed,
          wave: waveMagnitude * (Math.random() < 0.5 ? -1 : 1),
          stationary,
        },
      ])
    }

    socket.on("runningmeme", handleRunningMeme)
    return () => {
      socket.off("runningmeme", handleRunningMeme)
      socket.disconnect()
    }
  }, [])

  return (
    <main
      data-running-meme-overlay
      aria-label="Running meme overlay"
      className="running-meme-overlay"
    >
      {animations.map((animation) => (
        <img
          key={animation.id}
          src={animation.src}
          alt={animation.displayName}
          className="running-meme-overlay-image"
          style={{
            top: `${animation.startY}px`,
            "--running-meme-duration": `${animation.duration}s`,
            "--running-meme-wave": `${animation.wave}px`,
            animationName: animation.stationary
              ? "running-meme-stationary"
              : "running-meme-wave-traverse",
          } as CSSProperties}
          onAnimationEnd={() => {
            setAnimations((current) => current.filter((item) => item.id !== animation.id))
          }}
        />
      ))}
    </main>
  )
}

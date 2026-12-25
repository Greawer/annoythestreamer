"use client"

import { useState } from "react"
import { CasinoDrawer } from "@/components/casino-game"
import { ClickerDrawer } from "@/components/clicker-game"
import { GardenDrawer } from "@/components/garden-game"
import { siteArt } from "@/components/site-art"

const ATTENTION_IMAGE = siteArt("clicker-cursor")

type Game = "clicker" | "garden" | "casino"
const TABS: { id: Game; label: string }[] = [
  { id: "clicker", label: "Clicker" },
  { id: "garden", label: "Garden" },
  { id: "casino", label: "Casino" },
]

export function GameDrawers({ username, isStreaming }: { username: string; isStreaming: boolean }) {
  const [game, setGame] = useState<Game | null>(null)
  // opening and closing slides; swapping one game for another happens in place
  const [animate, setAnimate] = useState(true)
  const [gardenAttention, setGardenAttention] = useState(false)
  if (!username) return null
  const show = (next: Game | null) => {
    setAnimate(game === null || next === null)
    setGame(next)
  }
  const change = (id: Game) => (open: boolean) => show(open ? id : null)
  return (
    <>
      {/* the tabs stay on the edge of the open drawer, which has the same width */}
      <div
        data-game-tabs
        className={`pointer-events-none fixed left-0 top-1/2 z-40 grid -translate-y-1/2 auto-rows-fr gap-2 transition-transform duration-200 ease-in-out motion-reduce:transition-none ${game ? "translate-x-[min(22rem,calc(100vw_-_2rem))]" : ""}`}
      >
        {TABS.map(({ id, label }) => {
          const attention = id === "garden" && gardenAttention && game !== "garden"
          return (
            <button
              key={id}
              type="button"
              onClick={() => show(game === id ? null : id)}
              aria-label={attention ? `${label}, a flower needs you` : label}
              aria-expanded={game === id}
              aria-controls={`${id}-drawer`}
              className="pointer-events-auto relative flex items-center justify-center rounded-r-md border border-l-0 bg-card px-1.5 py-3 text-xs font-semibold text-foreground shadow-md transition-colors hover:bg-muted aria-expanded:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <span style={{ writingMode: "vertical-rl" }}>{label}</span>
              {attention && (
                <img src={ATTENTION_IMAGE} alt="" aria-hidden="true" draggable={false} className="pointer-events-none absolute -right-3 -top-2 w-4 max-w-none" />
              )}
            </button>
          )
        })}
      </div>
      <ClickerDrawer username={username} isStreaming={isStreaming} open={game === "clicker"} animate={animate} onOpenChange={change("clicker")} />
      <GardenDrawer username={username} open={game === "garden"} animate={animate} onOpenChange={change("garden")} onAttentionChange={setGardenAttention} />
      <CasinoDrawer username={username} open={game === "casino"} animate={animate} onOpenChange={change("casino")} />
    </>
  )
}

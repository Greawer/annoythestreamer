"use client"

import type React from "react"
import { useId, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react"
import { createPortal } from "react-dom"
import type { LucideIcon } from "lucide-react"
import {
  Archive, Aperture, Camera, CircleDot, Dices, Egg, AtSign, Award, Ban, BarChart3, Coins, Flame, Ghost, Gift, ExternalLink, Film, Footprints, Image as ImageGlyph, Info,
  BookOpen, Flower2, Grid3x3, Leaf, MessageSquare, Mic, MousePointerClick, Package, Palette, Shield, Smile, Spade, Sprout, Star, Trophy, Tv, Users, Volume2,
} from "lucide-react"
import { siteArt } from "@/components/site-art"
import { formatPoints } from "@/lib/utils"

export type AchievementDefinition = {
  id: string
  category: string
  tier: "common" | "rare" | "super_rare" | "platinum"
  name: string
  default_name: string
  description: string
  glyph: string
  number: string
  reward: number
}

export const ACHIEVEMENT_CHECK_EVENT = "ats-achievements-check"

/** Reports something only the browser knows about, such as an opened link; the server decides what counts. */
export function trackActivity(kind: "chat_popout" | "link_visit" | "sound_preview" | "theme_preview", subject = "") {
  void fetch("/api/activity", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ kind, subject }),
    keepalive: true,
  })
    .then((response) => (response.ok ? response.json() : null))
    .then((body) => {
      if (body?.unlocked?.length) window.dispatchEvent(new Event(ACHIEVEMENT_CHECK_EVENT))
    })
    .catch(() => undefined)
}

const SOUND_URL = siteArt("achievement-sound")
const TOAST_MS = 5000

// ---- icon -------------------------------------------------------------
const TIERS = {
  common:     { rim: "#6e3c15", face1: "#f0b27a", face2: "#c27a3d", ink: "#3a1a05", iri: false },
  rare:       { rim: "#4f5866", face1: "#ffffff", face2: "#b4bdc9", ink: "#1f252e", iri: false },
  super_rare: { rim: "#7d5800", face1: "#ffe680", face2: "#e2a812", ink: "#3d2900", iri: false },
  platinum:   { rim: "#33506b", face1: "#ffffff", face2: "#bfe3f5", ink: "#16283a", iri: true },
} as const

export const TIER_LABELS: Record<AchievementDefinition["tier"], string> = {
  common: "Common",
  rare: "Rare",
  super_rare: "Super rare",
  platinum: "Platinum",
}

const LUCIDE_GLYPHS: Record<string, LucideIcon> = {
  archive: Archive, aperture: Aperture, camera: Camera, "circle-dot": CircleDot, dices: Dices, egg: Egg, "at-sign": AtSign, award: Award, ban: Ban, "bar-chart-3": BarChart3,
  "book-open": BookOpen, flower: Flower2, "grid-3x3": Grid3x3, leaf: Leaf, package: Package, spade: Spade, sprout: Sprout,
  coins: Coins, flame: Flame, ghost: Ghost, gift: Gift,
  "external-link": ExternalLink, film: Film, footprints: Footprints, image: ImageGlyph, info: Info,
  "message-square": MessageSquare, mic: Mic, "mouse-pointer-click": MousePointerClick, palette: Palette,
  shield: Shield, smile: Smile, star: Star, trophy: Trophy, tv: Tv, users: Users, "volume-2": Volume2,
}

// Brand marks, same paths as the toolbar links (filled, not stroked).
const BRAND_GLYPHS: Record<string, { viewBox: string; d: string }> = {
  github: { viewBox: "0 0 24 24", d: "M12 .5C5.65 .5.5 5.65.5 12c0 5.1 3.29 9.42 7.86 10.96.58.1.79-.25.79-.56 0-.28-.01-1.02-.02-2.01-3.2.7-3.88-1.54-3.88-1.54-.53-1.34-1.28-1.7-1.28-1.7-1.05-.72.08-.71.08-.71 1.16.08 1.77 1.2 1.77 1.2 1.03 1.77 2.7 1.26 3.36.96.1-.75.4-1.26.73-1.55-2.55-.29-5.23-1.27-5.23-5.65 0-1.25.45-2.27 1.19-3.07-.12-.29-.52-1.45.11-3.02 0 0 .97-.31 3.17 1.17.92-.26 1.9-.39 2.87-.39.97 0 1.95.13 2.87.39 2.2-1.48 3.17-1.17 3.17-1.17.63 1.57.23 2.73.11 3.02.74.8 1.19 1.82 1.19 3.07 0 4.39-2.69 5.36-5.26 5.64.41.36.78 1.06.78 2.14 0 1.55-.01 2.8-.01 3.18 0 .31.21.57.8.47 4.56-1.53 7.85-5.85 7.85-10.95C23.5 5.65 18.35.5 12 .5Z" },
  plex: { viewBox: "0 0 32 32", d: "M15.527 0H6.24l10.239 16L6.24 32h9.287L25.76 16 15.527 0z" },
  discord: { viewBox: "0 0 24 24", d: "M20.317 4.3698a19.7913 19.7913 0 0 0-4.8851-1.5152.0741.0741 0 0 0-.0785.0371c-.211.3753-.4447.8648-.6083 1.2495-1.8447-.2762-3.68-.2762-5.4868 0-.1636-.3933-.4058-.8742-.6177-1.2495a.077.077 0 0 0-.0785-.037 19.7363 19.7363 0 0 0-4.8852 1.515.0699.069 0 0 0-.0321.0277C.5334 9.0458-.319 13.5799.0992 18.0578a.0824.0824 0 0 0 .0312.0561c2.0528 1.5076 4.0413 2.4228 5.9929 3.0294a.0777.0777 0 0 0 .0842-.0276c.4616-.6304.8731-1.2952 1.226-1.9942a.076.076 0 0 0-.0416-.1057c-.6528-.2476-1.2743-.5495-1.8722-.8923a.077.077 0 0 1-.0076-.1277c.1258-.0943.2517-.1923.3718-.2914a.0743.0743 0 0 1 .0776-.0105c3.9278 1.7933 8.18 1.7933 12.0614 0a.0739.0739 0 0 1 .0785.0095c.1202.099.246.1981.3728.2924a.077.077 0 0 1-.0066.1276 12.2986 12.2986 0 0 1-1.873.8914.0766.0766 0 0 0-.0407.1067c.3604.698.7719 1.3628 1.225 1.9932a.076.076 0 0 0 .0842.0286c1.961-.6067 3.9495-1.5219 6.0023-3.0294a.077.077 0 0 0 .0313-.0552c.5004-5.177-.8382-9.6739-3.5485-13.6604a.061.061 0 0 0-.0312-.0286zM8.02 15.3312c-1.1825 0-2.1569-1.0857-2.1569-2.419 0-1.3332.9555-2.4189 2.157-2.4189 1.2108 0 2.1757 1.0952 2.1568 2.419 0 1.3332-.9555 2.4189-2.1569 2.4189zm7.9748 0c-1.1825 0-2.1569-1.0857-2.1569-2.419 0-1.3332.9554-2.4189 2.1569-2.4189 1.2108 0 2.1757 1.0952 2.1568 2.419 0 1.3332-.946 2.4189-2.1568 2.4189z" },
}

const hexPoints = (r: number) =>
  Array.from({ length: 6 }, (_, i) => {
    const a = -Math.PI / 2 + (Math.PI / 3) * i
    return `${(24 + r * Math.cos(a)).toFixed(2)},${(24 + r * Math.sin(a)).toFixed(2)}`
  }).join(" ")
const OUTER = hexPoints(24)
const INNER = hexPoints(20)

export function AchievementIcon({
  achievement, size = 40, locked = false,
}: { achievement: Pick<AchievementDefinition, "id" | "tier" | "glyph" | "number">; size?: number; locked?: boolean }) {
  const t = TIERS[achievement.tier] ?? TIERS.common
  // useId keeps gradient ids unique when the same achievement is drawn twice
  // (grid + unlock popup); duplicate ids make browsers paint from a hidden copy.
  const id = `ach-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}-${achievement.id}`
  const num = achievement.number
  const glyphSize = num ? 24 : 28
  const g = num ? 21 : 24
  const brand = BRAND_GLYPHS[achievement.glyph]
  const Glyph = LUCIDE_GLYPHS[achievement.glyph] ?? Trophy
  const fontSize = num.length >= 4 ? 11 : num.length === 3 ? 13 : 15
  const tagW = Math.min(46, num.length * fontSize * 0.72 + 8)
  return (
    <svg
      viewBox="0 0 48 48"
      width={size}
      height={size}
      aria-hidden="true"
      className={locked ? "opacity-40 grayscale brightness-75" : undefined}
    >
      <defs>
        <linearGradient id={`${id}-f`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={t.face1} />
          <stop offset="1" stopColor={t.face2} />
        </linearGradient>
        {t.iri && (
          <linearGradient id={`${id}-i`} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#ffc8ef" stopOpacity=".55" />
            <stop offset=".5" stopColor="#c8f0ff" stopOpacity=".1" />
            <stop offset="1" stopColor="#d9c8ff" stopOpacity=".6" />
          </linearGradient>
        )}
      </defs>
      <polygon points={OUTER} fill={t.rim} stroke={t.rim} strokeWidth="2" strokeLinejoin="round" />
      <polygon points={INNER} fill={`url(#${id}-f)`} stroke={`url(#${id}-f)`} strokeWidth="1.5" strokeLinejoin="round" />
      {t.iri && <polygon points={INNER} fill={`url(#${id}-i)`} />}
      {achievement.glyph === "points" ? (
        <text
          x={g} y={g + 1} dominantBaseline="central" textAnchor="middle"
          fontFamily="Arial, sans-serif" fontWeight={700} fontSize={glyphSize * 1.05} fill={t.ink}
        >
          ❖
        </text>
      ) : brand ? (
        <svg x={g - glyphSize / 2 + 2} y={g - glyphSize / 2 + 2} width={glyphSize - 4} height={glyphSize - 4} viewBox={brand.viewBox}>
          <path d={brand.d} fill={t.ink} />
        </svg>
      ) : (
        <Glyph x={g - glyphSize / 2} y={g - glyphSize / 2} width={glyphSize} height={glyphSize} color={t.ink} strokeWidth={2.6} />
      )}
      {num && (
        <>
          <rect x={47 - tagW} y={31} width={tagW} height={16} rx={4} fill={t.ink} stroke={t.face1} strokeWidth={1.5} />
          <text
            x={47 - tagW / 2} y={39} dominantBaseline="central" textAnchor="middle"
            textLength={tagW - 8} lengthAdjust="spacingAndGlyphs"
            fontFamily="Arial Black, Arial, sans-serif" fontWeight={900} fontSize={fontSize} fill="#fff"
          >
            {num}
          </text>
        </>
      )}
    </svg>
  )
}

// ---- grid with two-row tooltip ----------------------------------------
// The tooltip is portalled to <body> with fixed positioning so the panel's
// overflow never clips it or adds a scrollbar.
const GRID_ICON_SIZE = 34
const TOOLTIP_MARGIN = 8
const TOOLTIP_MAX_WIDTH = 224

function FloatingTooltip({ anchor, achievement, children }: { anchor: DOMRect; achievement: AchievementDefinition; children?: React.ReactNode }) {
  const ref = useRef<HTMLDivElement | null>(null)
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const { width, height } = el.getBoundingClientRect()
    const vw = window.innerWidth
    const center = anchor.left + anchor.width / 2
    const left = Math.min(Math.max(center - width / 2, TOOLTIP_MARGIN), vw - width - TOOLTIP_MARGIN)
    const above = anchor.top - height - 6
    const top = above >= TOOLTIP_MARGIN ? above : anchor.bottom + 6
    // Measured in screen pixels, but the page's own zoom applies to left and top again.
    const zoom = el.currentCSSZoom ?? width / el.offsetWidth
    setPos({ left: left / zoom, top: top / zoom })
  }, [anchor])
  return createPortal(
    <div
      ref={ref}
      role="tooltip"
      style={{ position: "fixed", left: pos?.left ?? -9999, top: pos?.top ?? -9999, maxWidth: children ? TOOLTIP_MAX_WIDTH * 1.5 : TOOLTIP_MAX_WIDTH }}
      className="pointer-events-none z-[200] w-max rounded-md border bg-popover px-2.5 py-1.5 text-left text-xs text-popover-foreground shadow-md"
    >
      <span className="block font-bold">{achievement.name}</span>
      <span className="block font-normal">{achievement.description}</span>
      {children}
    </div>,
    document.body,
  )
}

export function AchievementGrid({
  definitions, unlocked, size = GRID_ICON_SIZE, className = "gap-1 pt-2", details,
}: {
  definitions: AchievementDefinition[]
  unlocked: Record<string, string>
  size?: number
  className?: string
  details?: (achievement: AchievementDefinition) => React.ReactNode
}) {
  const [active, setActive] = useState<{ id: string; rect: DOMRect } | null>(null)
  useEffect(() => {
    if (!active) return
    const close = () => setActive(null)
    window.addEventListener("scroll", close, true)
    window.addEventListener("resize", close)
    return () => {
      window.removeEventListener("scroll", close, true)
      window.removeEventListener("resize", close)
    }
  }, [active])
  const show = (id: string) => (event: React.SyntheticEvent<HTMLElement>) =>
    setActive({ id, rect: event.currentTarget.getBoundingClientRect() })
  const hide = () => setActive(null)
  const activeItem = active ? definitions.find((item) => item.id === active.id) : undefined
  return (
    <div className={`flex flex-wrap justify-center ${className}`}>
      {definitions.map((achievement) => {
        const unlockedAt = unlocked[achievement.id]
        return (
          <span
            key={achievement.id}
            tabIndex={0}
            aria-label={`${achievement.name}. ${achievement.description}${unlockedAt ? "" : " (locked)"}`}
            onMouseEnter={show(achievement.id)}
            onMouseLeave={hide}
            onFocus={show(achievement.id)}
            onBlur={hide}
            className="inline-flex rounded-md outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <AchievementIcon achievement={achievement} size={size} locked={!unlockedAt} />
          </span>
        )
      })}
      {active && activeItem && <FloatingTooltip anchor={active.rect} achievement={activeItem}>{details?.(activeItem)}</FloatingTooltip>}
    </div>
  )
}

// ---- collapsible per-user list ----------------------------------------
/** `inspecting`: shown to an admin who looked the user up, which counts as an inspection. */
export function AchievementsDetails({ username, className = "", inspecting = false }: { username: string; className?: string; inspecting?: boolean }) {
  const [open, setOpen] = useState(false)
  const [data, setData] = useState<{ definitions: AchievementDefinition[]; unlocked: Record<string, string> } | null>(null)
  const [error, setError] = useState("")

  const load = useCallback(async () => {
    try {
      const response = await fetch(`/api/achievements/user/${encodeURIComponent(username)}${inspecting ? "?inspect=1" : ""}`, { cache: "no-store" })
      const body = await response.json().catch(() => ({}))
      if (!response.ok) throw new Error(body.message || "Could not load achievements")
      setData(body)
      setError("")
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : "Could not load achievements")
    }
  }, [username, inspecting])

  useEffect(() => {
    setData(null)
    void load()
  }, [username]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const refresh = () => void load()
    window.addEventListener(ACHIEVEMENT_CHECK_EVENT, refresh)
    return () => window.removeEventListener(ACHIEVEMENT_CHECK_EVENT, refresh)
  }, [load])

  const count = data ? Object.keys(data.unlocked).length : null
  return (
    <details
      className={className}
      onToggle={(event) => {
        const isOpen = (event.currentTarget as HTMLDetailsElement).open
        setOpen(isOpen)
        if (isOpen) void load()
      }}
    >
      <summary className="cursor-pointer font-medium">
        Achievements{data && ` (${count}/${data.definitions.length})`}
      </summary>
      {error && <p role="alert" className="pt-2 text-destructive">{error}</p>}
      {data && <AchievementGrid definitions={data.definitions} unlocked={data.unlocked} />}
    </details>
  )
}

// ---- unlock popups -----------------------------------------------------
export function AchievementToaster({ username }: { username: string }) {
  const [queue, setQueue] = useState<AchievementDefinition[]>([])
  const [current, setCurrent] = useState<AchievementDefinition | null>(null)
  const [visible, setVisible] = useState(false)
  const known = useRef(new Set<string>())
  const audio = useRef<HTMLAudioElement | null>(null)

  const fetchPending = useCallback(async () => {
    try {
      const response = await fetch("/api/achievements/pending", { cache: "no-store" })
      if (!response.ok) return
      const body = await response.json()
      const byId = new Map<string, AchievementDefinition>(
        (body.definitions as AchievementDefinition[]).map((item) => [item.id, item]),
      )
      const fresh = (body.pending as string[])
        .filter((id) => !known.current.has(id) && byId.has(id))
        .map((id) => byId.get(id) as AchievementDefinition)
      fresh.forEach((item) => known.current.add(item.id))
      if (fresh.length) setQueue((items) => [...items, ...fresh])
    } catch {
      // try again on the next check
    }
  }, [])

  useEffect(() => {
    known.current = new Set()
    setQueue([])
    setCurrent(null)
    if (!username) return
    void fetchPending()
    const check = () => void fetchPending()
    window.addEventListener(ACHIEVEMENT_CHECK_EVENT, check)
    return () => window.removeEventListener(ACHIEVEMENT_CHECK_EVENT, check)
  }, [username, fetchPending])

  useEffect(() => {
    if (current || !queue.length) return
    const [next, ...rest] = queue
    setQueue(rest)
    setCurrent(next)
  }, [current, queue])

  useEffect(() => {
    if (!current) return
    void fetch("/api/achievements/seen", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids: [current.id] }),
      keepalive: true,
    }).catch(() => undefined)
    if (!audio.current) audio.current = new Audio(SOUND_URL)
    audio.current.currentTime = 0
    void audio.current.play().catch(() => undefined) // blocked until the user has interacted
    const show = window.setTimeout(() => setVisible(true), 30)
    const hide = window.setTimeout(() => setVisible(false), TOAST_MS)
    const done = window.setTimeout(() => setCurrent(null), TOAST_MS + 350)
    return () => {
      window.clearTimeout(show)
      window.clearTimeout(hide)
      window.clearTimeout(done)
    }
  }, [current])

  if (!current) return null
  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-4 z-[100] flex justify-center px-3" aria-live="polite">
      <div
        role="status"
        className={`flex max-w-sm items-center gap-3 rounded-lg border bg-card px-4 py-3 text-card-foreground shadow-lg transition-all duration-300 motion-reduce:transition-none ${
          visible ? "translate-y-0 opacity-100" : "translate-y-6 opacity-0"
        }`}
      >
        <AchievementIcon achievement={current} size={48} />
        <div className="min-w-0 text-sm">
          <p className="text-xs text-muted-foreground">Achievement unlocked · {TIER_LABELS[current.tier]}</p>
          <p className="font-bold">{current.name}</p>
          <p className="text-xs">{current.description}</p>
          <p className="text-xs font-medium text-primary">+{formatPoints(current.reward)}❖</p>
        </div>
      </div>
    </div>
  )
}

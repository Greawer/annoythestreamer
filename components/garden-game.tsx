"use client"

import type React from "react"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { Pause, Play } from "lucide-react"
import { GameInfo } from "@/components/game-info"
import { Button } from "@/components/ui/button"
import { GameConfigForm, useGameConfigChange, type ConfigGroup } from "@/components/clicker-game"
import { gameSprite, siteArt } from "@/components/site-art"
import { createRequestId, formatPoints } from "@/lib/utils"

const spriteUrl = (name: string) => gameSprite("garden", name)
const ATTENTION_IMAGE = siteArt("clicker-cursor")
const BELL_SOUND = siteArt("garden-sound")
const BELL_STORAGE_KEY = "ats-garden-bell"
const BELL_PAUSE_MS = 15_000

const HEARTBEAT_MS = 60_000
const MESSAGE_MS = 3000
const ACTION_TIMEOUT_MS = 5000
const ACTION_TRIES = 3
const DIRT_VARIANTS = 3
const SIZE = 3
// One art pixel is drawn as SCALE screen pixels on tiles and as PLANT_SCALE on plants and
// planters, which would otherwise hide the tiles behind them. All sizes below are art pixels.
const SCALE = 3
const PLANT_SCALE = 2
const TILE_W = 30
const TILE_H = 27
const FACE_H = 16
const HEADROOM = 24
const SCENE_W = TILE_W * SIZE
const SCENE_H = HEADROOM + FACE_H * SIZE + (TILE_H - FACE_H)
const PLANT_W = 16
const PLANT_H = 32
const PLANTER_H = 47

const FLOWER_ART: Record<number, { w: number; h: number; base: number }> = {
  1: { w: 15, h: 29, base: 7 },
  2: { w: 28, h: 43, base: 13 },
  3: { w: 20, h: 31, base: 10 },
  4: { w: 17, h: 32, base: 10 },
  5: { w: 17, h: 30, base: 10 },
}
// soil: distance from the bottom of the sprite to the middle of the soil
const PLANTER_ART: Record<string, { file: string; w: number; h: number; soil: number }> = {
  oil_barrel: { file: "planter-oil-barrel", w: 20, h: 25, soil: 18 },
  pot: { file: "planter-pot", w: 16, h: 21, soil: 16 },
  rubber_tire: { file: "planter-rubber-tire", w: 24, h: 21, soil: 13 },
  toilet: { file: "planter-toilet", w: 22, h: 45, soil: 18 },
}
const GROWN = 3
const PLANT_STATES = ["planted", "small", "almost", "wilted", "small-wilted"]
const SPRITES = [
  "tile-short", "flower-seeds", "tool-rake", "tool-watering-can", "bell",
  ...[1, 2, 3, 4].map((variant) => `tile-tall-${variant}`),
  ...[1, 2, 3].flatMap((variant) => [`tile-dirt-${variant}`, `tile-dirt-${variant}-wet`]),
  ...PLANT_STATES.map((plant) => `plant-${plant}`),
  ...Object.values(PLANTER_ART).flatMap(({ file }) =>
    ["", "-planted-wet", "-small-wet", "-almost-wet", ...PLANT_STATES.map((plant) => `-${plant}`)].map((suffix) => file + suffix)),
]

type Flower = {
  level: number
  name: string
  stage: number
  watered: boolean
  wilted: boolean
  color: string | null
  worth: number | null
  next: "water" | "grow" | "gather" | null
  remaining_ms: number | null
}
type Tile = {
  unlocked: boolean
  can_unlock: boolean
  ground: "tall" | "short" | "dirt"
  variant: number
  planter: string | null
  refund: number | null
  plantable: boolean
  flower: Flower | null
  regrow_ms: number | null
}
type GardenState = {
  version: number
  points: number
  paused: boolean
  tile_price: number | null
  tiles: Tile[]
  seeds: { level: number; name: string; colors: string[]; price: number; phase_ms: number }[]
  planters: { type: string; name: string; price: number }[]
  payouts: number[]
  collected: string[]
}
type Selection =
  | { kind: "rake" }
  | { kind: "water" }
  | { kind: "seed"; level: number }
  | { kind: "planter"; type: string }
  | { kind: "sell" }
  | { kind: "unlock"; tile: number }

const price = (points: number) => `${formatPoints(points)}❖`
// every price button of the shop has the same width
const PRICE_BUTTON = "w-24 shrink-0 px-2"

const NO_ANSWER = "The garden did not respond. Try again."
const randomSoil = () => 1 + Math.floor(Math.random() * DIRT_VARIANTS)

const needsAttention = (tile: Tile) => tile.flower?.next === "water" || tile.flower?.next === "gather"
// One entry for every "!" the bell rings for; the next "!" of the same flower is a different
// entry. A flower that was just planted (stage 0) is left out: whoever planted it knows.
const bellMarks = (tiles: Tile[]) => tiles.flatMap((tile, index) =>
  needsAttention(tile) && tile.flower?.stage ? [`${index}:${tile.flower?.stage}:${tile.flower?.next}`] : [])

function formatTime(ms: number) {
  const total = Math.max(0, Math.ceil(ms / 1000))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const seconds = total % 60
  const two = (value: number) => String(value).padStart(2, "0")
  if (hours) return `${hours}h ${two(minutes)}m ${two(seconds)}s`
  return minutes ? `${minutes}m ${two(seconds)}s` : `${seconds}s`
}

// A click that is on its way to the server. `at` is when it was made.
type Action = { id: string; action: string; body: Record<string, unknown>; at: number }

// Shows a click before the server has answered. The server still decides: its answer replaces
// this. Safe to apply to a garden that already contains the action. `received` is when that
// garden arrived, because remaining times count from there.
function applyAction(state: GardenState, { action, body, at }: Action, received: number): GardenState {
  if (action === "pause" || action === "resume") return { ...state, paused: action === "pause" }
  const index = body.tile as number
  const tile = state.tiles[index]
  if (!tile || state.paused) return state
  const { flower } = tile
  const passed = Math.max(0, at - received)
  const phase = (level: number) => (state.seeds.find((seed) => seed.level === level)?.phase_ms ?? 0) + passed
  const change = (next: Partial<Tile>, spent = 0): GardenState => ({
    ...state,
    points: state.points - spent,
    tiles: state.tiles.map((old, other) => (other === index ? { ...old, ...next } : old)),
  })
  const soil = { ground: "dirt" as const, variant: body.variant as number, regrow_ms: null }
  if (action === "rake" && !flower && !tile.planter && tile.ground !== "dirt") {
    return change({ ...soil, plantable: true })
  }
  if (action === "plant" && tile.plantable) {
    const seed = state.seeds.find(({ level }) => level === body.level)
    if (!seed || state.points < seed.price) return state
    return change({
      plantable: false,
      flower: {
        level: seed.level, name: seed.name, stage: 0, watered: false, wilted: false, color: null, worth: null,
        next: "water", remaining_ms: phase(seed.level),
      },
    }, seed.price)
  }
  if (action === "water" && flower?.next === "water") {
    return change({ flower: { ...flower, watered: true, next: "grow", remaining_ms: phase(flower.level) } })
  }
  if (action === "gather" && flower && (flower.wilted || flower.next === "gather")) {
    return change({ flower: null, plantable: true, ...(tile.planter ? {} : soil) })
  }
  if (action === "place_planter" && !tile.planter) {
    const planter = state.planters.find(({ type }) => type === body.planter)
    if (!planter || state.points < planter.price) return state
    return change({ planter: planter.type, plantable: !flower }, planter.price)
  }
  return state
}

function Sprite({ name, w, h, style, className = "" }: {
  name: string
  w: number
  h: number
  style?: React.CSSProperties
  className?: string
}) {
  return (
    <img
      decoding="sync"
      src={spriteUrl(name)}
      alt=""
      aria-hidden="true"
      draggable={false}
      className={`pointer-events-none max-w-none select-none object-contain ${className}`}
      style={{ width: w, height: h, imageRendering: "pixelated", ...style }}
    />
  )
}

// A sprite inside the scene, placed by its bottom centre in screen pixels.
function SceneSprite({ name, w, h, x, bottom, base = w / 2, scale = PLANT_SCALE }: {
  name: string
  w: number
  h: number
  x: number
  bottom: number
  base?: number
  scale?: number
}) {
  return (
    <Sprite
      name={name}
      w={w * scale}
      h={h * scale}
      className="absolute"
      style={{ left: x - base * scale, top: bottom - h * scale }}
    />
  )
}

// tile positions inside the scene, in screen pixels
const tileLeft = (index: number) => (SIZE - 1 + (index % SIZE) - Math.floor(index / SIZE)) * (TILE_W / 2) * SCALE
const tileTop = (index: number) => (HEADROOM + ((index % SIZE) + Math.floor(index / SIZE)) * (FACE_H / 2)) * SCALE
const tileCentre = (index: number) => tileLeft(index) + (TILE_W / 2) * SCALE
const tileMiddle = (index: number) => tileTop(index) + (FACE_H / 2) * SCALE
// how far below the middle of the tile a planter stands
const PLANTER_DROP = 14

function TileArt({ tile, index }: { tile: Tile; index: number }) {
  const { flower, planter } = tile
  const x = tileCentre(index)
  const middle = tileMiddle(index)
  const wet = Boolean(flower?.watered) && !flower?.wilted
  const block = tile.ground === "short"
    ? "tile-short"
    : `tile-${tile.ground}-${tile.variant}${tile.ground === "dirt" && wet && !planter ? "-wet" : ""}`
  const art = planter ? PLANTER_ART[planter] : null
  const grown = flower && flower.stage === GROWN && !flower.wilted && flower.color ? FLOWER_ART[flower.level] : null
  const plant = !flower || grown
    ? ""
    : flower.wilted
      ? flower.stage < 2 ? "small-wilted" : "wilted"
      : ["planted", "small", "almost"][flower.stage]
  const planterBottom = middle + PLANTER_DROP
  return (
    <>
      <div className={tile.unlocked ? "" : tile.can_unlock ? "brightness-50" : "brightness-[.25]"}>
        <SceneSprite name={block} w={TILE_W} h={TILE_H} x={x} bottom={tileTop(index) + TILE_H * SCALE} scale={SCALE} />
      </div>
      {art && (
        <SceneSprite
          name={`${art.file}${plant ? `-${plant}` : ""}${wet && flower && flower.stage < GROWN ? "-wet" : ""}`}
          w={art.w}
          h={PLANTER_H}
          x={x}
          bottom={planterBottom}
        />
      )}
      {!art && plant && (
        <SceneSprite
          name={`plant-${plant}`}
          w={PLANT_W}
          h={PLANT_H}
          x={x}
          bottom={middle + ({ planted: 7, small: 5 }[plant] ?? 2) * PLANT_SCALE}
        />
      )}
      {grown && flower && (
        <SceneSprite
          name={`flower-${flower.level}-${flower.color}`}
          w={grown.w}
          h={grown.h}
          base={grown.base}
          x={x}
          bottom={art ? planterBottom - (art.soil - 2) * PLANT_SCALE : middle + 3 * PLANT_SCALE}
        />
      )}
    </>
  )
}

const plantTop = (tile: Tile, index: number) => {
  const middle = tileMiddle(index)
  const art = tile.planter ? PLANTER_ART[tile.planter] : null
  const soil = art ? middle + PLANTER_DROP - art.soil * PLANT_SCALE : middle
  const height = !tile.flower ? 0 : tile.flower.stage === GROWN ? FLOWER_ART[tile.flower.level].h : [4, 8, 30][tile.flower.stage]
  return Math.min(soil - height * PLANT_SCALE, art ? middle + PLANTER_DROP - art.h * PLANT_SCALE : middle)
}

function describeTile(tile: Tile, state: GardenState, elapsed: number): string[] {
  const time = (ms: number | null) => formatTime((ms ?? 0) - elapsed)
  if (!tile.unlocked) {
    return tile.can_unlock && state.tile_price !== null
      ? ["Locked", `Unlock for ${price(state.tile_price)}`]
      : ["Locked", "Unlock a tile next to it first"]
  }
  const { flower } = tile
  if (flower) {
    if (flower.wilted) return [flower.name, "Wilted"]
    if (flower.next === "gather") {
      return [`${flower.name}, ${flower.color}`, `Worth ${price(flower.worth ?? 0)}`, `Wilts in ${time(flower.remaining_ms)}`]
    }
    return [
      flower.name,
      flower.next === "grow" ? `${flower.stage === GROWN - 1 ? "Fully grown" : "Next watering"} in ${time(flower.remaining_ms)}` : `Needs water, wilts in ${time(flower.remaining_ms)}`,
    ]
  }
  if (tile.planter) {
    return [state.planters.find((planter) => planter.type === tile.planter)?.name ?? "Planter", "Ready for planting"]
  }
  if (tile.ground === "dirt") return ["Ready for planting", ...(tile.regrow_ms === null ? [] : [`Grass in ${time(tile.regrow_ms)}`])]
  return [tile.ground === "tall" ? "Tall grass" : "Short grass", "Rake it before planting"]
}

export function GardenDrawer({ username, open, animate, onOpenChange, onAttentionChange }: {
  username: string
  open: boolean
  animate: boolean
  onOpenChange: (open: boolean) => void
  onAttentionChange: (attention: boolean) => void
}) {
  const [server, setServer] = useState<GardenState | null>(null)
  // clicks the server has not answered yet, oldest first
  const [waiting, setWaiting] = useState<Action[]>([])
  const [selection, setSelection] = useState<Selection | null>(null)
  const [view, setView] = useState<"seeds" | "planters" | "encyclopedia">("seeds")
  const [message, setMessage] = useState("")
  const [hovered, setHovered] = useState<number | null>(null)
  const [pointing, setPointing] = useState(false)
  const [bell, setBell] = useState(false)
  const [, setTick] = useState(0)
  const receivedRef = useRef(0)
  const versionRef = useRef(-1)
  const waitingRef = useRef<Action[]>([])
  const sendingRef = useRef(false)
  const sceneRef = useRef<HTMLDivElement>(null)
  const state = useMemo(
    () => server && waiting.reduce((garden, action) => applyAction(garden, action, receivedRef.current), server),
    [server, waiting],
  )

  // Answers can arrive out of order; an older garden never replaces a newer one.
  const receive = useCallback((next: GardenState) => {
    if (next.version < versionRef.current) return
    versionRef.current = next.version
    receivedRef.current = performance.now()
    setServer(next)
  }, [])

  const load = useCallback(async () => {
    try {
      const response = await fetch("/api/garden/state", { cache: "no-store" })
      if (response.ok) receive(await response.json())
    } catch {
      // The next report tries again.
    }
  }, [receive])

  // Reporting in is what keeps the garden's clock running while the site is open.
  useEffect(() => {
    versionRef.current = -1
    void load()
    const timer = window.setInterval(() => void load(), HEARTBEAT_MS)
    const visible = () => {
      if (document.visibilityState === "visible") void load()
    }
    document.addEventListener("visibilitychange", visible)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener("visibilitychange", visible)
    }
  }, [username, load])

  useGameConfigChange("garden", load)

  useEffect(() => {
    if (open) void load()
    else setSelection(null)
  }, [open, load])

  // Load every sprite when the garden is first opened, so plants never appear late.
  const preloadedRef = useRef<HTMLImageElement[]>([])
  useEffect(() => {
    if (!open || !state || preloadedRef.current.length) return
    const flowers = state.seeds.flatMap((seed) => seed.colors.map((color) => `flower-${seed.level}-${color}`))
    preloadedRef.current = [...new Set([...SPRITES, ...flowers].map(spriteUrl))].map((url) => {
      const image = new Image()
      image.src = url
      return image
    })
  }, [open, state])

  // Ask again the moment something in the garden is due to change.
  useEffect(() => {
    if (!server || server.paused) return
    const due = server.tiles.flatMap((tile) => [tile.flower?.remaining_ms, tile.regrow_ms]).filter((ms): ms is number => typeof ms === "number")
    if (!due.length) return
    const wait = Math.min(...due) + 500
    if (wait > HEARTBEAT_MS) return
    const timer = window.setTimeout(() => void load(), Math.max(1000, wait))
    return () => window.clearTimeout(timer)
  }, [server, load])

  useEffect(() => {
    if (!open || hovered === null) return
    const timer = window.setInterval(() => setTick((value) => value + 1), 1000)
    return () => window.clearInterval(timer)
  }, [open, hovered])

  const attention = Boolean(state && !state.paused && state.tiles.some(needsAttention))
  useEffect(() => onAttentionChange(attention), [attention, onAttentionChange])

  // The bell is remembered in this browser; it starts turned off.
  useEffect(() => {
    try {
      setBell(window.localStorage.getItem(BELL_STORAGE_KEY) === "on")
    } catch {
      // Without storage the bell only lasts until the page is closed.
    }
  }, [])
  const toggleBell = () => {
    setBell(!bell)
    try {
      window.localStorage.setItem(BELL_STORAGE_KEY, bell ? "off" : "on")
    } catch {
      // see above
    }
  }

  // Rings once when a new "!" appears, and then not again for a while, so flowers that grow
  // together ring together. The ones already there when the site opens stay silent.
  const marksRef = useRef<string[] | null>(null)
  const bellAudioRef = useRef<HTMLAudioElement | null>(null)
  const lastRingRef = useRef(-BELL_PAUSE_MS)
  useEffect(() => {
    marksRef.current = null
  }, [username])
  useEffect(() => {
    if (!state) return
    const before = marksRef.current
    const marks = bellMarks(state.tiles)
    marksRef.current = marks
    if (!bell || !before || marks.every((mark) => before.includes(mark))) return
    if (performance.now() - lastRingRef.current < BELL_PAUSE_MS) return
    lastRingRef.current = performance.now()
    const audio = bellAudioRef.current ??= new Audio(BELL_SOUND)
    audio.currentTime = 0
    void audio.play().catch(() => undefined) // blocked until the page has been clicked once
  }, [state, bell])

  useEffect(() => {
    if (!message) return
    const timer = window.setTimeout(() => setMessage(""), MESSAGE_MS)
    return () => window.clearTimeout(timer)
  }, [message])

  // Buying is only finished on a tile: a click anywhere else cancels it.
  const buying = selection !== null && selection.kind !== "rake" && selection.kind !== "water"
  useEffect(() => {
    if (!buying) return
    const cancel = (event: PointerEvent) => {
      if (event.target instanceof Element && event.target.closest("[data-garden-keep]")) return
      setSelection(null)
    }
    document.addEventListener("pointerdown", cancel, true)
    return () => document.removeEventListener("pointerdown", cancel, true)
  }, [buying])

  // One at a time and in order, so quick clicks never compete. A request that hangs is sent
  // again; the server counts the same id only once.
  const post = async ({ id, action, body }: Action) => {
    for (let attempt = 1; ; attempt++) {
      try {
        const response = await fetch("/api/garden/action", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action, request_id: id, ...body }),
          signal: AbortSignal.timeout(ACTION_TIMEOUT_MS),
        })
        const result = await response.json().catch(() => null)
        if (result && response.ok) return { result: result as GardenState & { earned?: number }, error: "" }
        if (response.status < 500) return { result: null, error: String(result?.message || NO_ANSWER) }
      } catch {
        // no connection or no answer in time
      }
      if (attempt === ACTION_TRIES) return { result: null, error: NO_ANSWER }
      await new Promise((resolve) => window.setTimeout(resolve, 300 * attempt))
    }
  }

  const sendWaiting = async () => {
    if (sendingRef.current) return
    sendingRef.current = true
    while (waitingRef.current.length) {
      const { result, error } = await post(waitingRef.current[0])
      if (result) receive(result)
      else await load()
      waitingRef.current = waitingRef.current.slice(1)
      setWaiting(waitingRef.current)
      if (error) setMessage(error)
      else if (result?.earned) setMessage(`+${price(result.earned)}`)
    }
    sendingRef.current = false
  }

  const act = (action: string, body: Record<string, unknown> = {}) => {
    waitingRef.current = [...waitingRef.current, { id: createRequestId(), action, body, at: performance.now() }]
    setWaiting(waitingRef.current)
    setMessage("")
    void sendWaiting()
  }

  const clickTile = (index: number) => {
    setHovered(index)
    if (!state || state.paused) return
    const tile = state.tiles[index]
    if (!tile.unlocked) {
      setSelection(tile.can_unlock ? { kind: "unlock", tile: index } : null)
      return
    }
    if (selection?.kind === "seed") {
      if (!tile.plantable) return setMessage("Choose raked soil or an empty planter")
      setSelection(null)
      return act("plant", { tile: index, level: selection.level })
    }
    if (selection?.kind === "planter") {
      if (tile.planter) return setMessage("Choose a tile without a planter")
      setSelection(null)
      return act("place_planter", { tile: index, planter: selection.type })
    }
    if (selection?.kind === "sell") {
      if (!tile.planter) return setMessage("Choose a tile with a planter")
      if (tile.flower) return setMessage("Gather the flower in this planter first")
      setSelection(null)
      return act("sell_planter", { tile: index })
    }
    if (selection?.kind === "unlock") setSelection(null)
    const { flower } = tile
    if (flower && (flower.wilted || flower.next === "gather")) return act("gather", { tile: index, variant: randomSoil() })
    if (flower) {
      if (flower.next !== "water") return setMessage("Already watered")
      if (selection?.kind !== "water") return setMessage("Pick up the watering can first")
      return act("water", { tile: index })
    }
    if (tile.planter || tile.ground === "dirt") return setMessage("Choose seeds to plant here")
    if (selection?.kind !== "rake") return setMessage("Pick up the rake first")
    act("rake", { tile: index, variant: randomSoil() })
  }

  const moveCursor = (event: React.PointerEvent) => {
    const scene = sceneRef.current
    if (!scene || event.pointerType !== "mouse") return
    // the page can be zoomed, so convert to the scene's own pixels
    const box = scene.getBoundingClientRect()
    const zoom = box.width / scene.offsetWidth || 1
    // moved directly: rendering the whole garden for every mouse movement would be wasteful
    scene.style.setProperty("--held-x", `${(event.clientX - box.left) / zoom}px`)
    scene.style.setProperty("--held-y", `${(event.clientY - box.top) / zoom}px`)
    setPointing(true)
  }

  const elapsed = state && !state.paused ? performance.now() - receivedRef.current : 0
  const canPlant = Boolean(state?.tiles.some((tile) => tile.plantable))
  const canPlace = Boolean(state?.tiles.some((tile) => tile.unlocked && !tile.planter))
  const hasPlanter = Boolean(state?.tiles.some((tile) => tile.planter))
  const paused = state?.paused ?? false
  const points = state?.points ?? 0
  const toggle = (next: Selection) => setSelection((current) =>
    JSON.stringify(current) === JSON.stringify(next) ? null : next)
  const chosen = (kind: Selection["kind"], value?: number | string) =>
    selection?.kind === kind && (value === undefined
      || (selection.kind === "seed" && selection.level === value)
      || (selection.kind === "planter" && selection.type === value))

  const held = selection?.kind === "rake"
    ? { name: "tool-rake", w: 40, h: 39 }
    : selection?.kind === "water"
      ? { name: "tool-watering-can", w: 46, h: 34 }
      : selection?.kind === "seed"
        ? { name: "flower-seeds", w: 32, h: 32 }
        : selection?.kind === "planter"
          ? { name: PLANTER_ART[selection.type].file, w: PLANTER_ART[selection.type].w * PLANT_SCALE, h: PLANTER_H * PLANT_SCALE }
          : null
  const tooltip = state && hovered !== null ? { tile: state.tiles[hovered], lines: describeTile(state.tiles[hovered], state, elapsed) } : null
  // neighbours further down the screen are drawn over the ones behind them
  const order = Array.from({ length: SIZE * SIZE }, (_, index) => index).sort((a, b) => tileTop(a) - tileTop(b))
  const hint = selection?.kind === "seed"
    ? "Choose raked soil or an empty planter"
    : selection?.kind === "planter"
      ? "Choose a tile for the planter"
      : selection?.kind === "sell" ? "Choose the planter to sell" : ""

  if (!username) return null

  return (
    <aside
      id="garden-drawer"
      aria-label="Garden"
      aria-hidden={!open}
      inert={!open}
      onKeyDown={(event) => {
        if (event.key !== "Escape") return
        if (selection) setSelection(null)
        else onOpenChange(false)
      }}
      className={`fixed left-0 top-0 z-50 flex h-[var(--app-dvh,100dvh)] w-[min(22rem,calc(100vw_-_2rem))] flex-col gap-4 overflow-y-auto overflow-x-hidden border-r bg-card p-4 ${animate ? "transition-transform duration-200 ease-in-out motion-reduce:transition-none" : ""} ${open ? "translate-x-0 shadow-xl" : "-translate-x-full"}`}
    >
      <div className="relative z-30 flex items-center justify-between">
        <h2 className="text-base font-semibold">Garden</h2>
        <div className="flex items-center gap-1">
          <GameInfo label="About the garden">
            <p>Plant seeds, water your flowers and gather them to gain extra points.</p>
            <p>
              After planting a flower, water it and wait a set amount of time for it to grow a little. After it grows,
              you will have the same amount of time to water it again. When it grows fully, you will have 3× the time to
              gather it. Miss one of those times and the flower will wilt. Unless the flower wilts, you will always be
              guaranteed a profit.
            </p>
            <p>Each flower comes in four colors, each color has its rarity — the rarer the color, the bigger the gains.</p>
            <p>You can turn on the bell to play a sound when your flowers need watering or gathering.</p>
            <p>
              You can always pause the garden. When paused, flowers don&apos;t grow, but also won&apos;t wilt. Your garden
              is automatically paused when you close the site and automatically unpaused when you open it. If you paused
              it yourself, it stays paused until you unpause it.
            </p>
          </GameInfo>
          <Button type="button" variant="ghost" size="sm" onClick={() => onOpenChange(false)} aria-label="Close garden">
            ✕
          </Button>
        </div>
      </div>

      {!state && <p className="text-sm text-muted-foreground">Loading...</p>}
      {state && (
        <>
          <div className="relative flex shrink-0 flex-col items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="icon"
              className="absolute right-0 top-0 z-10"
              aria-label={paused ? "Resume the garden" : "Pause the garden"}
              title={paused ? "Resume" : "Pause"}
              onClick={(event) => {
                // after a mouse click, a later Space or Enter must not press it again
                if (event.detail) event.currentTarget.blur()
                setSelection(null)
                act(paused ? "resume" : "pause")
              }}
            >
              {paused ? <Play /> : <Pause />}
            </Button>
            <div
              ref={sceneRef}
              data-garden-scene
              className={`relative shrink-0 select-none ${held ? "[&_button]:cursor-none" : ""}`}
              style={{ width: SCENE_W * SCALE, height: SCENE_H * SCALE }}
              onPointerMove={moveCursor}
              onPointerLeave={() => {
                setPointing(false)
                setHovered(null)
              }}
            >
              <div className={paused ? "opacity-60 grayscale" : ""}>
                {order.map((index) => <TileArt key={index} tile={state.tiles[index]} index={index} />)}
              </div>
              {!paused && order.map((index) => needsAttention(state.tiles[index]) && (
                <img
                  key={index}
                  src={ATTENTION_IMAGE}
                  alt=""
                  aria-hidden="true"
                  draggable={false}
                  className="pointer-events-none absolute w-4"
                  style={{
                    left: tileCentre(index) - 8,
                    top: Math.max(-24, plantTop(state.tiles[index], index) - 26),
                  }}
                />
              ))}
              {order.map((index) => (
                <button
                  key={index}
                  type="button"
                  data-garden-keep
                  data-control-size-exempt
                  aria-label={`Tile ${index + 1}: ${describeTile(state.tiles[index], state, elapsed).join(", ")}`}
                  onClick={() => clickTile(index)}
                  onPointerEnter={() => setHovered(index)}
                  onFocus={() => setHovered(index)}
                  onBlur={() => setHovered(null)}
                  className={`absolute outline-none hover:bg-white/20 focus-visible:bg-white/30 ${selection?.kind === "unlock" && selection.tile === index ? "bg-white/30" : ""}`}
                  style={{
                    left: tileLeft(index),
                    top: tileTop(index),
                    width: TILE_W * SCALE,
                    height: FACE_H * SCALE,
                    clipPath: "polygon(50% 0, 100% 50%, 50% 100%, 0 50%)",
                  }}
                />
              ))}
              {held && pointing && (
                <Sprite name={held.name} w={held.w} h={held.h} className="absolute z-10" style={{ left: `calc(var(--held-x) - ${held.w / 2}px)`, top: `calc(var(--held-y) - ${held.h * 0.8}px)` }} />
              )}
              {tooltip && hovered !== null && (
                <div
                  role="status"
                  className="pointer-events-none absolute z-20 w-max max-w-[13rem] -translate-x-1/2 rounded-md border bg-popover px-2 py-1 text-center text-xs text-popover-foreground shadow-md"
                  style={{
                    left: Math.min(Math.max(tileCentre(hovered), 85), SCENE_W * SCALE - 85),
                    top: tileTop(hovered) + FACE_H * SCALE + 6,
                  }}
                >
                  {tooltip.lines.map((line, index) => (
                    <div key={line} className={index ? "text-muted-foreground" : "font-medium"}>{line}</div>
                  ))}
                </div>
              )}
            </div>

            <div className="mt-4 flex gap-2">
              {([["rake", "Rake", 24, 23], ["water", "Watering can", 28, 21]] as const).map(([kind, label, w, h]) => (
                <Button
                  key={kind}
                  type="button"
                  variant={chosen(kind) ? "default" : "outline"}
                  aria-pressed={chosen(kind)}
                  disabled={paused}
                  onClick={() => toggle({ kind })}
                >
                  <Sprite name={kind === "rake" ? "tool-rake" : "tool-watering-can"} w={w} h={h} /> {label}
                </Button>
              ))}
              <Button
                type="button"
                variant={bell ? "default" : "outline"}
                size="icon"
                aria-label="Bell"
                aria-pressed={bell}
                title={bell ? "Bell: on" : "Bell: off"}
                onClick={toggleBell}
              >
                <Sprite name="bell" w={20} h={24} />
              </Button>
            </div>

            {/* always as tall as the unlock button with space around it, so nothing moves when it appears */}
            <div className="-mb-2 flex h-12 items-center justify-center">
            {selection?.kind === "unlock" && state.tile_price !== null ? (
              <Button
                type="button"
                data-garden-keep
                disabled={points < state.tile_price}
                onClick={() => {
                  setSelection(null)
                  act("unlock", { tile: selection.tile })
                }}
              >
                Unlock tile for {price(state.tile_price)}
              </Button>
            ) : (
              <p role="status" className="min-h-4 text-center text-xs text-muted-foreground">
                {message || hint || (paused ? "The garden is paused" : "")}
              </p>
            )}
            </div>
          </div>

          <div className="grid shrink-0 grid-cols-3 gap-2" role="group" aria-label="Garden sections">
            {(["seeds", "planters", "encyclopedia"] as const).map((name) => (
              <Button
                key={name}
                type="button"
                size="sm"
                variant={view === name ? "default" : "outline"}
                aria-pressed={view === name}
                className="px-1 text-xs capitalize"
                onClick={() => setView(name)}
              >
                {name}
              </Button>
            ))}
          </div>

          {view === "seeds" && (
            <div className="flex flex-col gap-2">
              {state.seeds.map((seed) => (
                <div key={seed.level} className="flex items-center gap-2 rounded-md border p-2 text-sm">
                  <Sprite name="flower-seeds" w={32} h={32} />
                  <div className="min-w-0 flex-1">
                    <div className="font-medium">{seed.name}</div>
                    <div className="text-xs text-muted-foreground">Water every {formatTime(seed.phase_ms).replace(/( 00[ms])+$/, "")}</div>
                  </div>
                  <Button
                    type="button"
                    size="sm"
                    data-garden-keep
                    className={PRICE_BUTTON}
                    variant={chosen("seed", seed.level) ? "outline" : "default"}
                    disabled={paused || !canPlant || points < seed.price}
                    onClick={() => toggle({ kind: "seed", level: seed.level })}
                  >
                    {chosen("seed", seed.level) ? "Cancel" : price(seed.price)}
                  </Button>
                </div>
              ))}
            </div>
          )}

          {view === "planters" && (
            <div className="flex flex-col gap-2">
              {state.planters.map((planter) => {
                const art = PLANTER_ART[planter.type]
                return (
                  <div key={planter.type} className="flex items-center gap-2 rounded-md border p-2 text-sm">
                    <div className="flex h-12 w-8 items-end justify-center overflow-hidden">
                      <Sprite name={art.file} w={art.w} h={PLANTER_H} />
                    </div>
                    <div className="min-w-0 flex-1 font-medium">{planter.name}</div>
                    <Button
                      type="button"
                      size="sm"
                      data-garden-keep
                      className={PRICE_BUTTON}
                      variant={chosen("planter", planter.type) ? "outline" : "default"}
                      disabled={paused || !canPlace || points < planter.price}
                      onClick={() => toggle({ kind: "planter", type: planter.type })}
                    >
                      {chosen("planter", planter.type) ? "Cancel" : price(planter.price)}
                    </Button>
                  </div>
                )
              })}
              <Button
                type="button"
                variant="outline"
                data-garden-keep
                disabled={paused || !hasPlanter}
                onClick={() => toggle({ kind: "sell" })}
              >
                {chosen("sell") ? "Cancel" : "Sell planter"}
              </Button>
            </div>
          )}

          {view === "encyclopedia" && (
            <div className="flex flex-col gap-1">
              <p className="text-xs text-muted-foreground">
                {state.collected.length} / {state.seeds.reduce((sum, seed) => sum + seed.colors.length, 0)} gathered
              </p>
              {state.seeds.map((seed) => {
                const art = FLOWER_ART[seed.level]
                return (
                  <div key={seed.level} className="flex items-center gap-1 rounded-md border px-2 py-0.5">
                    <div className="w-20 shrink-0 text-sm font-medium">{seed.name}</div>
                    <div className="grid flex-1 grid-cols-4">
                      {seed.colors.map((color, index) => {
                        const found = state.collected.includes(`${seed.level}:${index + 1}`)
                        return (
                          <div key={color} className={`flex flex-col items-center justify-end ${found ? "" : "text-muted-foreground"}`}>
                            <Sprite
                              name={`flower-${seed.level}-${color}`}
                              w={art.w}
                              h={art.h}
                              className={found ? "" : "opacity-40 brightness-75 grayscale"}
                            />
                            <span className="text-[11px] leading-3 capitalize">{color}</span>
                          </div>
                        )
                      })}
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </>
      )}
    </aside>
  )
}

const LEVELS = [1, 2, 3, 4, 5]
const NAME_FIELDS = LEVELS.map((level) => ({ key: `flower_name_${level}`, label: `Flower ${level}`, step: "any", text: true }))
const perFlower = (prefix: string) =>
  LEVELS.map((level) => ({ key: `${prefix}_${level}`, label: `Flower ${level}`, labelKey: `flower_name_${level}`, step: "1" }))
const perTier = (prefix: string) => ["Tier 1", "Tier 2", "Tier 3", "Tier 4"].map((label, index) => ({ key: `${prefix}_${index + 1}`, label, step: "1" }))

const PRICE_GROUPS: ConfigGroup[] = [
  {
    title: "Garden tiles",
    fields: [
      { key: "tile_base_price", label: "Base price", step: "1" },
      { key: "tile_price_multiplier", label: "Price multiplier", step: "any" },
    ],
  },
  { title: "Seed prices", fields: perFlower("seed_price") },
  {
    title: "Planter prices",
    fields: [
      { key: "planter_price_oil_barrel", label: "Oil Barrel", step: "1" },
      { key: "planter_price_pot", label: "Pot", step: "1" },
      { key: "planter_price_rubber_tire", label: "Rubber Tire", step: "1" },
      { key: "planter_price_toilet", label: "Toilet", step: "1" },
      { key: "planter_refund_percent", label: "Refund when sold (%)", step: "1" },
    ],
  },
  { title: "Payout reward (%)", fields: perTier("payout") },
]
const GAME_GROUPS: ConfigGroup[] = [
  { title: "Phase time (s)", fields: perFlower("phase_seconds") },
  { title: "Color odds (%)", fields: perTier("odds") },
  { title: "Grass", fields: [{ key: "regrow_seconds", label: "Time per step (s)", step: "1" }] },
]

export function GardenAdminPanel() {
  return <GameConfigForm endpoint="/api/admin/garden" name="garden" groups={[{ title: "Flower names", fields: NAME_FIELDS }, ...PRICE_GROUPS, ...GAME_GROUPS]} />
}

export function GardenPricingPanel({ saveRef }: { saveRef: React.MutableRefObject<(() => Promise<void>) | null> }) {
  return <GameConfigForm endpoint="/api/admin/garden" name="garden" groups={PRICE_GROUPS} saveRef={saveRef} />
}

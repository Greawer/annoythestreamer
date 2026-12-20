import type React from "react"
"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { createRequestId, formatPoints } from "@/lib/utils"

const HEAD_IMAGE = "/img/clicker/clicker-button-placeholder.png"
const EXCLAMATION_IMAGE = "/img/clicker/clicker-cursor-placeholder.png"
const MAX_VISIBLE_EXCLAMATIONS = 12
const AUTO_TICK_MS = 200
const AUTO_MAX_DELTA_MS = 5000
const POOL_KEY_PREFIX = "ats-clicker-pool:"

type ClickerConfig = {
  max_exclamations: number
  max_speed_upgrades: number
  exclamation_interval_ms: number
  exclamation_base_price: number
  exclamation_price_multiplier: number
  speed_base_price: number
  speed_price_multiplier: number
  speed_additional_multiplier: number
  min_click_interval_ms: number
  max_power_upgrades: number
  power_base_price: number
  power_price_multiplier: number
  power_additional_clicks: number
}

type ClickerState = {
  pool_manual: number
  pool_auto: number
  config: ClickerConfig
  streaming: boolean
  points: number
  exclamations: number
  speed_level: number
  power_level: number
  click_power: number
  next_power_price: number | null
  effective_interval_ms: number
  speed_factor: number
  next_exclamation_price: number | null
  next_speed_price: number | null
}

type Inflight = { manual: number; auto: number; rid: string }
type Pool = { manual: number; auto: number; inflight: Inflight | null }

const emptyPool: Pool = { manual: 0, auto: 0, inflight: null }

function readPool(key: string): Pool | null {
  try {
    const raw = JSON.parse(window.localStorage.getItem(key) || "null")
    if (!raw || typeof raw !== "object") return null
    const count = (value: unknown) => (Number.isSafeInteger(value) && (value as number) >= 0 ? (value as number) : 0)
    const inflight = raw.inflight && typeof raw.inflight.rid === "string"
      ? { manual: count(raw.inflight.manual), auto: count(raw.inflight.auto), rid: raw.inflight.rid }
      : null
    return { manual: count(raw.manual), auto: count(raw.auto), inflight }
  } catch {
    return null
  }
}

export function ClickerDrawer({ username, isStreaming }: { username: string; isStreaming: boolean }) {
  const poolKey = `${POOL_KEY_PREFIX}${username}`
  const [open, setOpen] = useState(false)
  const [state, setState] = useState<ClickerState | null>(null)
  const [pool, setPool] = useState<Pool>({ ...emptyPool })
  const [message, setMessage] = useState("")
  const [busy, setBusy] = useState(false)
  const [pressed, setPressed] = useState(false)
  const [cursor, setCursor] = useState<{ x: number; y: number } | null>(null)
  const poolRef = useRef<Pool>(pool)
  const stateRef = useRef<ClickerState | null>(null)
  const streamingRef = useRef(isStreaming)
  const lastCountedRef = useRef(0)
  const busyRef = useRef(false)
  const autoRemainderRef = useRef(0)
  const lastAutoTickRef = useRef(0)

  streamingRef.current = isStreaming
  stateRef.current = state

  const updatePool = useCallback((change: (current: Pool) => Pool) => {
    const next = change(poolRef.current)
    poolRef.current = next
    setPool(next)
    try {
      window.localStorage.setItem(poolKey, JSON.stringify(next))
    } catch {
      // Storage can be unavailable; the pool then lives only in memory.
    }
  }, [poolKey])

  const loadState = useCallback(async () => {
    try {
      const response = await fetch("/api/clicker/state", { cache: "no-store" })
      const result = await response.json()
      if (response.ok) {
        setState(result)
        return result as ClickerState
      }
    } catch {
      // The drawer stays usable with the previous state.
    }
    return null
  }, [])

  // Restore the pool: this browser's copy first, otherwise the one saved in the database.
  useEffect(() => {
    const stored = readPool(poolKey)
    poolRef.current = stored ?? { ...emptyPool }
    setPool(poolRef.current)
    void loadState().then((loaded) => {
      if (!stored && loaded && (loaded.pool_manual || loaded.pool_auto)) {
        updatePool((current) => ({ ...current, manual: loaded.pool_manual, auto: loaded.pool_auto }))
      }
    })
  }, [poolKey, loadState, updatePool])

  useEffect(() => {
    setState((current) => (current ? { ...current, streaming: isStreaming } : current))
  }, [isStreaming])

  const sendInflight = useCallback(async (keepalive = false) => {
    const inflight = poolRef.current.inflight
    if (!inflight) return
    const response = await fetch("/api/clicker/cashout", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ manual: inflight.manual, auto: inflight.auto, request_id: inflight.rid }),
      keepalive,
    })
    const result = await response.json().catch(() => ({}))
    if (response.ok) {
      updatePool((current) => ({ ...current, inflight: null }))
      setState(result)
      return result as ClickerState & { credited?: number }
    }
    if (response.status === 400) {
      updatePool((current) => ({ ...current, inflight: null }))
    }
    throw new Error(result.message || "Cash-out failed")
  }, [updatePool])

  const cashOut = useCallback(async () => {
    if (busyRef.current) return
    busyRef.current = true
    setBusy(true)
    setMessage("")
    try {
      if (!poolRef.current.inflight && (poolRef.current.manual || poolRef.current.auto)) {
        updatePool((current) => ({
          manual: 0,
          auto: 0,
          inflight: { manual: current.manual, auto: current.auto, rid: createRequestId() },
        }))
      }
      await sendInflight()
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Cash-out failed")
    } finally {
      busyRef.current = false
      setBusy(false)
    }
  }, [sendInflight, updatePool])

  // Retry a cash-out the user started that was interrupted; nothing is cashed automatically.
  useEffect(() => {
    if (poolRef.current.inflight) void sendInflight().catch(() => undefined)
  }, [poolKey, sendInflight])

  // Save the uncashed pool to the database in batches and when the page is left.
  const savedPoolRef = useRef("")
  const savePool = useCallback((keepalive: boolean) => {
    if (busyRef.current) return
    const current = poolRef.current
    const manual = current.manual + (current.inflight?.manual ?? 0)
    const auto = current.auto + (current.inflight?.auto ?? 0)
    const signature = `${poolKey}:${manual}:${auto}`
    if (signature === savedPoolRef.current) return
    savedPoolRef.current = signature
    void fetch("/api/clicker/pool", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ manual, auto }),
      keepalive,
    }).catch(() => {
      savedPoolRef.current = ""
    })
  }, [poolKey])

  useEffect(() => {
    const timer = window.setInterval(() => savePool(false), 15000)
    const leave = () => savePool(true)
    window.addEventListener("pagehide", leave)
    return () => {
      window.clearInterval(timer)
      window.removeEventListener("pagehide", leave)
    }
  }, [savePool])

  const owned = state?.exclamations ?? 0
  const intervalMs = state?.effective_interval_ms ?? 5000

  // Exclamation points click on their own while the stream is live.
  useEffect(() => {
    if (!owned) return
    lastAutoTickRef.current = performance.now()
    const timer = window.setInterval(() => {
      const now = performance.now()
      const delta = Math.min(now - lastAutoTickRef.current, AUTO_MAX_DELTA_MS)
      lastAutoTickRef.current = now
      if (!streamingRef.current) return
      autoRemainderRef.current += (delta * owned) / intervalMs
      const whole = Math.floor(autoRemainderRef.current)
      if (whole > 0) {
        autoRemainderRef.current -= whole
        updatePool((current) => ({ ...current, auto: current.auto + whole }))
      }
    }, AUTO_TICK_MS)
    return () => window.clearInterval(timer)
  }, [owned, intervalMs, updatePool])

  const headClick = (event: React.MouseEvent) => {
    if (!event.isTrusted || !streamingRef.current) return
    setPressed(true)
    window.setTimeout(() => setPressed(false), 90)
    const minInterval = stateRef.current?.config.min_click_interval_ms ?? 1000
    const now = performance.now()
    if (now - lastCountedRef.current < minInterval) return
    lastCountedRef.current = now
    updatePool((current) => ({ ...current, manual: current.manual + 1 }))
  }

  const buy = async (item: "exclamation" | "speed" | "power") => {
    if (busyRef.current) return
    busyRef.current = true
    setBusy(true)
    setMessage("")
    try {
      const response = await fetch("/api/clicker/purchase", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ item, request_id: createRequestId() }),
      })
      const result = await response.json().catch(() => ({}))
      if (response.ok) setState(result)
      else setMessage(result.message || "Purchase failed")
    } catch {
      setMessage("Purchase failed")
    } finally {
      busyRef.current = false
      setBusy(false)
    }
  }

  if (!username) return null

  const power = state?.click_power ?? 1
  const pending = (pool.manual + (pool.inflight?.manual ?? 0)) * power + pool.auto + (pool.inflight?.auto ?? 0)
  const config = state?.config
  const rows: { item: "exclamation" | "speed" | "power"; label: string; count: number; max: number; price: number | null; note?: string }[] = [
    { item: "power", label: "Clicking power", count: (state?.power_level ?? 0) + 1, max: config?.max_power_upgrades ?? 1, price: state?.next_power_price ?? null, note: `${formatPoints(power)} per click` },
    { item: "exclamation", label: "Exclamation point", count: state?.exclamations ?? 0, max: config?.max_exclamations ?? 0, price: state?.next_exclamation_price ?? null },
    { item: "speed", label: "Exclamation point speed", count: state?.speed_level ?? 0, max: config?.max_speed_upgrades ?? 0, price: state?.next_speed_price ?? null, note: `${Number((state?.speed_factor ?? 1).toFixed(2))}x multiplier` },
  ]
  const visibleMarks = Math.min(owned, MAX_VISIBLE_EXCLAMATIONS)

  return (
    <>
      <button
        type="button"
        onClick={() => {
          setOpen((value) => !value)
          if (!open) void loadState()
        }}
        aria-expanded={open}
        aria-controls="clicker-drawer"
        className="fixed left-0 top-1/2 z-40 -translate-y-1/2 rounded-r-md border border-l-0 bg-card px-1.5 py-3 text-xs font-semibold text-foreground shadow-md transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        style={{ writingMode: "vertical-rl" }}
      >
        Clicker
      </button>
      <aside
        id="clicker-drawer"
        aria-label="Clicker"
        aria-hidden={!open}
        inert={!open}
        onKeyDown={(event) => {
          if (event.key === "Escape") setOpen(false)
        }}
        className={`fixed left-0 top-0 z-50 flex h-dvh w-[min(22rem,100vw)] flex-col gap-4 overflow-y-auto border-r bg-card p-4 shadow-xl transition-transform duration-200 ease-in-out motion-reduce:transition-none ${open ? "translate-x-0" : "-translate-x-full"}`}
      >
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold">Clicker</h2>
          <Button type="button" variant="ghost" size="sm" onClick={() => setOpen(false)} aria-label="Close clicker">
            ✕
          </Button>
        </div>

        <div className="flex flex-col items-center gap-2">
          <div className="relative select-none" style={{ width: 176, height: 200 }}>
            {Array.from({ length: visibleMarks }, (_, index) => {
              const angle = visibleMarks === 1 ? 0 : -60 + (120 * index) / (visibleMarks - 1)
              const radians = (angle * Math.PI) / 180
              return (
                <img
                  key={index}
                  src={EXCLAMATION_IMAGE}
                  alt=""
                  aria-hidden="true"
                  draggable={false}
                  className="pointer-events-none absolute z-10 w-6"
                  style={{
                    left: 88 + Math.sin(radians) * 70 - 12,
                    top: 18 - Math.cos(radians) * 14,
                    animation: !isStreaming ? "none" : `clicker-tick ${Math.max(intervalMs, 300)}ms ease-out ${(index * intervalMs) / Math.max(visibleMarks, 1)}ms infinite`,
                  }}
                />
              )
            })}
            <img
              src={HEAD_IMAGE}
              alt="Click"
              draggable={false}
              onClick={headClick}
              onMouseMove={(event) => setCursor({ x: event.clientX, y: event.clientY })}
              onMouseLeave={() => setCursor(null)}
              className={`absolute bottom-0 left-1/2 w-40 -translate-x-1/2 transition-transform duration-75 ${state?.streaming ? "cursor-none" : "opacity-50 grayscale"} ${pressed ? "scale-95" : ""}`}
            />
          </div>
          <div className="text-center text-sm">
            <div>{formatPoints(pending)}</div>
          </div>
          <Button type="button" disabled={busy || pending === 0} onClick={() => void cashOut()}>
            Cash out
          </Button>
          {message && <p role="status" className="text-xs text-muted-foreground">{message}</p>}
        </div>

        <div className="flex flex-col gap-2">
          {rows.map((row) => (
            <div key={row.item} className="flex items-center justify-between gap-2 rounded-md border p-2 text-sm">
              <div>
                <div className="font-medium">{row.label}</div>
                <div className="text-xs text-muted-foreground">{row.count} / {row.max}{row.note ? ` · ${row.note}` : ""}</div>
              </div>
              <Button
                type="button"
                size="sm"
                disabled={busy || row.price === null || (state?.points ?? 0) < row.price}
                onClick={() => void buy(row.item)}
              >
                {row.price === null ? "Max" : formatPoints(row.price)}
              </Button>
            </div>
          ))}
        </div>
      </aside>
      {cursor && open && state?.streaming && (
        <img
          src={EXCLAMATION_IMAGE}
          alt=""
          aria-hidden="true"
          draggable={false}
          className="pointer-events-none fixed z-[60] w-6"
          style={{ left: cursor.x - 12, top: cursor.y - 30 }}
        />
      )}
      <style>{`@keyframes clicker-tick{0%{transform:translateY(-6px) scale(1.25)}30%,100%{transform:none}}@media (prefers-reduced-motion:reduce){#clicker-drawer img{animation:none!important}}`}</style>
    </>
  )
}

type ConfigField = { key: keyof ClickerConfig; label: string; step: string; scale?: number }
type ConfigGroup = { title: string; fields: ConfigField[] }

const SETTINGS_GROUPS: ConfigGroup[] = [
  {
    title: "Exclamation point",
    fields: [
      { key: "max_exclamations", label: "Max", step: "1" },
      { key: "exclamation_interval_ms", label: "Click interval (s)", step: "0.1", scale: 1000 },
      { key: "exclamation_base_price", label: "Base price", step: "1" },
      { key: "exclamation_price_multiplier", label: "Price multiplier", step: "any" },
    ],
  },
  {
    title: "Exclamation point speed",
    fields: [
      { key: "max_speed_upgrades", label: "Max", step: "1" },
      { key: "speed_additional_multiplier", label: "Additional multiplier", step: "any" },
      { key: "speed_base_price", label: "Base price", step: "1" },
      { key: "speed_price_multiplier", label: "Price multiplier", step: "any" },
    ],
  },
  {
    title: "Clicking power",
    fields: [
      { key: "max_power_upgrades", label: "Max", step: "1" },
      { key: "power_additional_clicks", label: "Additional clicks", step: "1" },
      { key: "power_base_price", label: "Base price", step: "1" },
      { key: "power_price_multiplier", label: "Price multiplier", step: "any" },
    ],
  },
  {
    title: "Click limit",
    fields: [{ key: "min_click_interval_ms", label: "Min click interval (ms)", step: "1" }],
  },
]

const PRICING_GROUPS: ConfigGroup[] = [
  {
    title: "Exclamation point",
    fields: [
      { key: "exclamation_base_price", label: "Base price", step: "1" },
      { key: "exclamation_price_multiplier", label: "Price multiplier", step: "any" },
    ],
  },
  {
    title: "Exclamation point speed",
    fields: [
      { key: "speed_base_price", label: "Base price", step: "1" },
      { key: "speed_price_multiplier", label: "Price multiplier", step: "any" },
    ],
  },
  {
    title: "Clicking power",
    fields: [
      { key: "power_base_price", label: "Base price", step: "1" },
      { key: "power_price_multiplier", label: "Price multiplier", step: "any" },
    ],
  },
]

function ClickerConfigForm({ groups, saveRef }: { groups: ConfigGroup[]; saveRef?: React.MutableRefObject<(() => Promise<void>) | null> }) {
  const fields = groups.flatMap((group) => group.fields)
  const [draft, setDraft] = useState<Record<string, string> | null>(null)
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")
  const [saving, setSaving] = useState(false)

  const toDraft = (config: ClickerConfig) =>
    Object.fromEntries(fields.map((field) => [field.key, String(config[field.key] / (field.scale ?? 1))]))

  useEffect(() => {
    let cancelled = false
    void (async () => {
      try {
        const response = await fetch("/api/admin/clicker", { cache: "no-store" })
        const result = await response.json()
        if (!response.ok) throw new Error(result.message || "Could not load clicker settings")
        if (!cancelled) setDraft(toDraft(result.config))
      } catch (loadError) {
        if (!cancelled) setError(loadError instanceof Error ? loadError.message : "Could not load clicker settings")
      }
    })()
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const persist = async () => {
    if (!draft) return
    {
      const body = Object.fromEntries(
        fields.map((field) => {
          const value = Number(draft[field.key])
          return [field.key, field.scale ? Math.round(value * field.scale) : value]
        }),
      )
      const response = await fetch("/api/admin/clicker", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not save clicker settings")
      setDraft(toDraft(result.config))
    }
  }

  // When a parent owns the Save button it calls this instead of showing its own.
  if (saveRef) saveRef.current = persist
  useEffect(() => () => {
    if (saveRef) saveRef.current = null
  }, [saveRef])

  const save = async () => {
    setSaving(true)
    setError("")
    setNotice("")
    try {
      await persist()
      setNotice("Saved")
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "Could not save clicker settings")
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="flex flex-col gap-3">
      {!draft && !error && <p className="text-sm text-muted-foreground">Loading...</p>}
      {draft && groups.map((group, index) => (
        <section key={group.title} className={`space-y-2 ${index ? "border-t pt-3" : ""}`}>
          <h3 className="text-sm font-semibold">{group.title}</h3>
          <div className="grid grid-cols-2 gap-2">
            {group.fields.map((field) => (
              <label key={field.key} className="space-y-1 text-xs">
                <span>{field.label}</span>
                <Input
                  type="number"
                  step={field.step}
                  min="0"
                  value={draft[field.key]}
                  onChange={(event) => setDraft({ ...draft, [field.key]: event.target.value })}
                  className="[appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                />
              </label>
            ))}
          </div>
        </section>
      ))}
      {draft && !saveRef && (
        <Button type="button" disabled={saving} onClick={() => void save()}>
          Save
        </Button>
      )}
      {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
      {notice && <p role="status" className="text-xs text-muted-foreground">{notice}</p>}
    </div>
  )
}

export function ClickerAdminPanel() {
  return <ClickerConfigForm groups={SETTINGS_GROUPS} />
}

export function ClickerPricingPanel({ saveRef }: { saveRef: React.MutableRefObject<(() => Promise<void>) | null> }) {
  return <ClickerConfigForm groups={PRICING_GROUPS} saveRef={saveRef} />
}

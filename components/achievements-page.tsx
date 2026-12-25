"use client"

import type React from "react"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { ArrowDown, ArrowLeft, ArrowUp } from "lucide-react"
import {
  ACHIEVEMENT_CHECK_EVENT, AchievementGrid, AchievementIcon, AchievementToaster, TIER_LABELS, trackActivity, type AchievementDefinition,
} from "@/components/achievements"
import { SiteToolbar, useAccountTheme } from "@/components/site-toolbar"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { formatPoints } from "@/lib/utils"

type Progress = { value: number; target: number; unit: string }
type PageData = {
  username: string
  definitions: AchievementDefinition[]
  unlocked: Record<string, string>
  progress: Record<string, Progress>
  people: Record<string, number>
  closeness: Record<string, number>
}
type View = "grid" | "list" | "categories" | "rarity" | "completion" | "close"
type Show = "all" | "open" | "completed"

const VIEWS: { id: View; label: string }[] = [
  { id: "grid", label: "Default" },
  { id: "list", label: "List" },
  { id: "categories", label: "Categories" },
  { id: "rarity", label: "By rarity" },
  { id: "completion", label: "By completion" },
  { id: "close", label: "Close to completion" },
]
const CLOSE_FROM = 0.8
const TIER_ORDER: AchievementDefinition["tier"][] = ["platinum", "super_rare", "rare", "common"]
const CATEGORY_LABELS: Record<string, string> = {
  start: "Start", chat: "Chat", stream: "Streams", points: "Points", spending: "Spending", chaos: "Send Your Chaos",
  store: "Store", theme: "Themes", badge: "Badges", clicker: "Clicker", garden: "Garden", casino: "Casino",
  archive: "Archive", button: "Button", misc: "Misc", meta: "Collecting", custom: "Other",
}
const GRID_SIZE = 96
const ROW_SIZE = 88

const share = (value: number, total: number) => value >= total ? "100%" : `${(Math.round(value / total * 1000) / 10).toFixed(1)}%`

function amount(value: number, unit: string) {
  if (unit !== "minutes") return formatPoints(value)
  const hours = Math.floor(value / 60)
  const minutes = value % 60
  return [hours > 0 && `${hours} h`, (minutes > 0 || !hours) && `${minutes} min`].filter(Boolean).join(" ")
}

const progressText = ({ value, target, unit }: Progress) => `${amount(value, unit)}/${amount(target, unit)} (${share(value, target)})`

const peopleText = (count: number) => count === 0 ? "Nobody has it yet" : count === 1 ? "1 person has it" : `${formatPoints(count)} people have it`

function unlockedText(date: string) {
  // the server sends UTC, not always with a time zone
  const time = new Date(/(Z|[+-]\d\d:\d\d)$/.test(date) ? date : `${date}Z`)
  return `Unlocked ${time.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}`
}

function parse(text: string) {
  try {
    return JSON.parse(text)
  } catch {
    return null
  }
}

function Row({ achievement, data }: { achievement: AchievementDefinition; data: PageData }) {
  const unlockedAt = data.unlocked[achievement.id]
  const progress = data.progress[achievement.id]
  return (
    <li className="flex items-center gap-4 rounded-xl border bg-card p-4 text-card-foreground">
      <span className="shrink-0"><AchievementIcon achievement={achievement} size={ROW_SIZE} locked={!unlockedAt} /></span>
      <div className="flex min-w-0 flex-1 flex-col gap-x-6 gap-y-2 sm:flex-row sm:items-center">
        <div className="min-w-0 flex-1">
          <h3 className="break-words text-lg font-bold leading-tight">{achievement.name}</h3>
          <p className={`break-words text-sm ${unlockedAt ? "" : "text-muted-foreground"}`}>{achievement.description}</p>
          {progress && (
            <div className="mt-2 max-w-md">
              <p className="mb-1 text-sm text-muted-foreground">{progressText(progress)}</p>
              <div aria-hidden="true" className="h-1.5 overflow-hidden rounded-full bg-foreground/15">
                <div className="h-full rounded-full bg-primary" style={{ width: `${Math.min(100, progress.value / progress.target * 100)}%` }} />
              </div>
            </div>
          )}
        </div>
        <div className="shrink-0 text-sm text-muted-foreground sm:w-56 sm:text-right">
          <p>{TIER_LABELS[achievement.tier]}</p>
          <p>{peopleText(data.people[achievement.id] ?? 0)}</p>
          {unlockedAt && <p className="text-card-foreground">{unlockedText(unlockedAt)}</p>}
        </div>
      </div>
    </li>
  )
}

const REFRESH_MS = 5000

export function AchievementsPage() {
  const { theme, picker, accept } = useAccountTheme()
  const [username, setUsername] = useState("")
  const [data, setData] = useState<PageData | null>(null)
  const [error, setError] = useState("")
  const [lookup, setLookup] = useState("")
  const [searching, setSearching] = useState(false)
  const [view, setView] = useState<View>("grid")
  const [ascending, setAscending] = useState(false)
  // "Close to completion" starts without the completed ones and remembers its own choice
  const [shows, setShows] = useState<{ close: Show; other: Show }>({ close: "open", other: "all" })
  const showKey = view === "close" ? "close" : "other"
  const show = shows[showKey]
  const toggleShow = (value: Show) => setShows((current) => ({ ...current, [showKey]: current[showKey] === value ? "all" : value }))
  const [completedOnTop, setCompletedOnTop] = useState(false)
  const shown = useRef("")
  const shownText = useRef("")
  const ownUnlocks = useRef<number | null>(null)
  const request = useRef(0)

  const load = useCallback(async (name: string) => {
    const current = ++request.current
    setSearching(true)
    try {
      const response = await fetch(`/api/achievements/user/${encodeURIComponent(name)}?details=1`, { cache: "no-store" })
      const text = await response.text()
      const body = parse(text)
      if (current !== request.current) return
      if (!response.ok || !body) throw new Error(body?.message || "Could not load achievements")
      setData(body)
      setError("")
      shown.current = body.username
      shownText.current = text
    } catch (loadError) {
      if (current === request.current) setError(loadError instanceof Error ? loadError.message : "Could not load achievements")
    } finally {
      if (current === request.current) setSearching(false)
    }
  }, [])

  // Brings the page up to date in the background. Never disturbs a search or shows an error.
  const refresh = useCallback(async () => {
    if (!shown.current) return
    const current = request.current
    try {
      const response = await fetch(`/api/achievements/user/${encodeURIComponent(shown.current)}?details=1&refresh=1`, { cache: "no-store" })
      const text = await response.text()
      if (!response.ok || current !== request.current || text === shownText.current) return
      const body = parse(text)
      if (!body) return
      shownText.current = text
      setData(body)
    } catch {
      // the next refresh tries again
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    const get = async (url: string) => {
      const response = await fetch(url, { cache: "no-store", signal: controller.signal })
      return response.ok ? response.json() : null
    }
    void get("/api/auth/session").then((account) => {
      if (!account) throw new Error()
      if (!account.authenticated) {
        window.location.replace("/?returnTo=%2Fachievements")
        return
      }
      setUsername(account.username)
      trackActivity("link_visit", "achievements")
      void load(account.username)
    }).catch(() => { if (!controller.signal.aborted) setError("Could not check your session.") })
    void get("/api/account/theme").then(accept).catch(() => undefined)
    return () => controller.abort()
  }, [load, accept])

  useEffect(() => {
    const update = () => { if (document.visibilityState === "visible") void refresh() }
    const timer = window.setInterval(update, REFRESH_MS)
    window.addEventListener(ACHIEVEMENT_CHECK_EVENT, update)
    document.addEventListener("visibilitychange", update)
    return () => {
      window.clearInterval(timer)
      window.removeEventListener(ACHIEVEMENT_CHECK_EVENT, update)
      document.removeEventListener("visibilitychange", update)
    }
  }, [refresh])

  // Something was unlocked while the page was open: let the pop-up show it.
  useEffect(() => {
    if (!data || data.username !== username) return
    const count = Object.keys(data.unlocked).length
    if (ownUnlocks.current !== null && count > ownUnlocks.current) window.dispatchEvent(new Event(ACHIEVEMENT_CHECK_EVENT))
    ownUnlocks.current = count
  }, [data, username])

  const items = useMemo(() => {
    if (!data) return []
    const people = (item: AchievementDefinition) => data.people[item.id] ?? 0
    const close = (item: AchievementDefinition) => data.closeness[item.id] ?? 0
    const part = (item: AchievementDefinition) => {
      const progress = data.progress[item.id]
      return progress ? progress.value / progress.target : 0
    }
    // sorting keeps the normal order between equal ones
    const sorted = data.definitions.filter((item) => view !== "close" || part(item) >= CLOSE_FROM)
    if (view === "rarity") sorted.sort((a, b) => TIER_ORDER.indexOf(a.tier) - TIER_ORDER.indexOf(b.tier) || people(a) - people(b))
    if (view === "completion") sorted.sort((a, b) => people(a) - people(b) || close(a) - close(b))
    if (view === "close") sorted.sort((a, b) => part(b) - part(a) || people(a) - people(b))
    if (ascending) sorted.reverse()
    const done = sorted.filter((item) => data.unlocked[item.id])
    const open = sorted.filter((item) => !data.unlocked[item.id])
    if (show === "completed") return done
    if (show === "open") return open
    return completedOnTop ? [...done, ...open] : sorted
  }, [data, view, ascending, show, completedOnTop])

  const groups = useMemo(() => {
    if (!data || view !== "categories") return []
    const order = [...new Set(data.definitions.map((item) => item.category))]
    if (ascending) order.reverse()
    return order
      .map((category) => ({ category, items: items.filter((item) => item.category === category) }))
      .filter((group) => group.items.length > 0)
  }, [data, items, view, ascending])

  const own = data?.username === username
  const search = (event: React.FormEvent) => {
    event.preventDefault()
    if (lookup.trim()) void load(lookup.trim())
  }
  const toggle = (label: string, pressed: boolean, onClick: () => void) => (
    <Button type="button" size="sm" variant={pressed ? "default" : "outline"} aria-pressed={pressed} onClick={onClick}>{label}</Button>
  )
  const list = (achievements: AchievementDefinition[]) => (
    <ul className="flex flex-col gap-2">
      {achievements.map((achievement) => <Row key={achievement.id} achievement={achievement} data={data as PageData} />)}
    </ul>
  )

  return (
    <div data-archive-page className="relative isolate min-h-screen p-2 sm:p-4" style={theme ? { background: theme.primary_color } : undefined}>
      {theme?.background_image_exists && theme.url && (
        <img aria-hidden="true" alt="" src={theme.url} className="pointer-events-none fixed inset-0 z-0 h-full w-full object-cover object-center" style={{ opacity: theme.background_opacity }} />
      )}
      <main className="relative z-10 mx-auto max-w-[2000px]">
        <header className="relative mb-6 min-h-10 text-center">
          <a href="/" className="absolute left-0 top-0 hidden items-center gap-2 rounded-md p-2 hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:inline-flex">
            <ArrowLeft className="h-4 w-4" /> Main page
          </a>
          <h1 className="text-2xl font-bold sm:text-4xl">Achievements</h1>
          {data && (
            <p className="mt-2 text-lg">
              {data.username}: {Object.keys(data.unlocked).length}/{data.definitions.length} ({share(Object.keys(data.unlocked).length, data.definitions.length)})
            </p>
          )}
          <SiteToolbar current="achievements" loggedIn={Boolean(username)} picker={picker} />
        </header>

        <section aria-label="View and filters" className="mx-auto mb-6 flex max-w-5xl flex-col items-center gap-3 rounded-xl border bg-card p-4 text-card-foreground">
          <div className="flex flex-wrap justify-center gap-2" role="group" aria-label="View">
            {VIEWS.map((item) => <span key={item.id} className="contents">{toggle(item.label, view === item.id, () => setView(item.id))}</span>)}
          </div>
          <div className="flex flex-wrap justify-center gap-2" role="group" aria-label="Order and filters">
            <Button type="button" size="sm" variant="outline" title="Change the sort order" className="w-32" onClick={() => setAscending((value) => !value)}>
              {ascending ? <ArrowUp aria-hidden="true" /> : <ArrowDown aria-hidden="true" />} {ascending ? "Ascending" : "Descending"}
            </Button>
            {toggle("Hide completed", show === "open", () => toggleShow("open"))}
            {toggle("Completed only", show === "completed", () => toggleShow("completed"))}
            {toggle("Completed on top", completedOnTop, () => setCompletedOnTop((value) => !value))}
          </div>
          <form onSubmit={search} className="flex flex-wrap items-center justify-center gap-2">
            <Input name="achievements-user" autoComplete="off" value={lookup} onChange={(event) => setLookup(event.target.value)} placeholder="Another user's name" aria-label="Another user's name" className="w-52" />
            <Button type="submit" size="sm" variant="outline" disabled={!lookup.trim() || searching}>Show</Button>
            {data && !own && <Button type="button" size="sm" variant="outline" onClick={() => { setLookup(""); void load(username) }}>Back to mine</Button>}
          </form>
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        </section>

        {!data && !error && <p role="status" className="text-center">Loading...</p>}
        {data && items.length === 0 && <p className="text-center">{view === "close" ? "Nothing is at 80% or more right now." : "Nothing to show here."}</p>}
        {data && view === "grid" && (
          <AchievementGrid
            definitions={items}
            unlocked={data.unlocked}
            size={GRID_SIZE}
            className="gap-3 pb-6"
            details={(achievement) => {
              const progress = data.progress[achievement.id]
              const unlockedAt = data.unlocked[achievement.id]
              return (
                <span className="mt-1 block text-muted-foreground">
                  {progress && <span className="block">{progressText(progress)}</span>}
                  <span className="block">{peopleText(data.people[achievement.id] ?? 0)}</span>
                  {unlockedAt && <span className="block">{unlockedText(unlockedAt)}</span>}
                </span>
              )
            }}
          />
        )}
        {data && view !== "grid" && (
          <div className="mx-auto flex max-w-5xl flex-col gap-8 pb-6">
            {view !== "categories" ? list(items) : groups.map((group) => {
              const all = data.definitions.filter((item) => item.category === group.category)
              return (
                <section key={group.category}>
                  <h2 className="mb-3 text-2xl font-semibold">
                    {CATEGORY_LABELS[group.category] ?? group.category} <span className="text-base font-normal">{all.filter((item) => data.unlocked[item.id]).length}/{all.length}</span>
                  </h2>
                  {list(group.items)}
                </section>
              )
            })}
          </div>
        )}
      </main>
      {username && <AchievementToaster username={username} />}
    </div>
  )
}

"use client"

import { useEffect, useRef, useState } from "react"
import { ArrowLeft, Download, Eraser, Home, Trash2 } from "lucide-react"
import Link from "next/link"
import { io } from "socket.io-client"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { AchievementToaster, ACHIEVEMENT_CHECK_EVENT } from "@/components/achievements"
import { applySiteTheme, contrastingTextColor, type SiteTheme } from "@/lib/site-theme"
import { createRequestId, formatPoints } from "@/lib/utils"

type Kind = "facememe" | "imagememe"
type Feature = "access" | "download"
type AccountTheme = SiteTheme & { asset_id: string }
type Account = {
  authenticated: boolean
  username: string
  rank: string
  points: number
  permissions?: { capabilities?: { admin_console?: boolean } }
}
type SectionStatus = {
  access: boolean
  download: boolean
  access_price: number
  download_price: number
}
type Sections = Record<Kind, SectionStatus>
type Rank = { rank: string; color: string | null }

const labels: Record<Kind, string> = { facememe: "Face Meme", imagememe: "Image Meme" }
const kinds: Kind[] = ["facememe", "imagememe"]

function validSections(value: unknown): value is Sections {
  if (!value || typeof value !== "object") return false
  const sections = value as Record<string, unknown>
  return kinds.every((kind) => {
    const section = sections[kind]
    if (!section || typeof section !== "object") return false
    const item = section as Record<string, unknown>
    return typeof item.access === "boolean" && typeof item.download === "boolean"
      && typeof item.access_price === "number" && Number.isSafeInteger(item.access_price) && item.access_price >= -1
      && typeof item.download_price === "number" && Number.isSafeInteger(item.download_price) && item.download_price >= -1
  })
}

function loginFor(path: string) {
  window.location.replace(`/?returnTo=${encodeURIComponent(path)}`)
}

function EasterEgg({ loggedIn }: { loggedIn: boolean }) {
  const [revealed, setRevealed] = useState(false)
  const reveal = () => {
    if (revealed) return
    setRevealed(true)
    const audio = new Audio("/sounds/easter-egg/easter-egg-placeholder.mp3")
    audio.volume = 0.6
    void audio.play().catch(() => undefined)
    if (!loggedIn) return
    void fetch("/api/activity", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind: "easter_egg", subject: "archive" }),
      keepalive: true,
    })
      .then((response) => (response.ok ? response.json() : null))
      .then((body) => { if (body?.unlocked?.length) window.dispatchEvent(new Event(ACHIEVEMENT_CHECK_EVENT)) })
      .catch(() => undefined)
  }
  return (
    <img
      src="/img/easter-egg/easter-egg-placeholder.png"
      alt=""
      aria-hidden="true"
      draggable={false}
      onClick={reveal}
      className="fixed bottom-0 left-0 z-20 h-auto w-[160px] select-none transition-transform duration-700 ease-out sm:w-[200px]"
      style={{
        cursor: revealed ? "default" : "pointer",
        transform: revealed ? "translate(0, 0)" : "translate(-78%, 92%)",
      }}
    />
  )
}

export function ArchivePage({ kind }: { kind?: Kind }) {
  const [theme, setTheme] = useState<SiteTheme | null>(null)
  const [files, setFiles] = useState<string[]>([])
  const [credits, setCredits] = useState<Record<string, string | null>>({})
  const [filesLoaded, setFilesLoaded] = useState(false)
  const [error, setError] = useState("")
  const [selected, setSelected] = useState<string | null>(null)
  const [canDelete, setCanDelete] = useState(false)
  const [deleting, setDeleting] = useState<string | null>(null)
  const [account, setAccount] = useState<Account | null>(null)
  const [ranks, setRanks] = useState<Rank[]>([])
  const [sections, setSections] = useState<Sections | null>(null)
  const [purchasing, setPurchasing] = useState<string | null>(null)
  const [loggingOut, setLoggingOut] = useState(false)
  const pendingRequests = useRef<Record<string, string>>({})
  const dialogRef = useRef<HTMLDialogElement>(null)
  const lastTrigger = useRef<HTMLButtonElement | null>(null)
  const path = kind ? `/archive/${kind}` : "/archive"

  useEffect(() => {
    const controller = new AbortController()
    async function load() {
      try {
        const session = await fetch("/api/auth/session", { cache: "no-store", signal: controller.signal })
        if (!session.ok) throw new Error("Could not check your session.")
        const account = await session.json()
        if (!account.authenticated) {
          loginFor(path)
          return
        }
        setAccount(account)
        setCanDelete(account.permissions?.capabilities?.admin_console === true)
        const statusResponse = await fetch("/api/archive/status", { cache: "no-store", signal: controller.signal })
        if (statusResponse.status === 401) {
          loginFor(path)
          return
        }
        if (!statusResponse.ok) throw new Error("Could not load archive prices and access.")
        const status = await statusResponse.json()
        if (!validSections(status.sections)) throw new Error("The archive returned invalid purchase information.")
        setSections(status.sections)
        if (kind && !status.sections[kind].access) {
          window.location.replace("/archive")
          return
        }
        const ranksResponse = await fetch("/api/admin/ranks", { cache: "no-store", signal: controller.signal })
        if (!ranksResponse.ok) throw new Error("Could not load rank colors.")
        const rankData = await ranksResponse.json()
        if (!Array.isArray(rankData.ranks)) throw new Error("Could not load rank colors.")
        setRanks(rankData.ranks)
        const themeResponse = await fetch("/api/account/theme", { cache: "no-store", signal: controller.signal })
        if (themeResponse.status === 401) {
          loginFor(path)
          return
        }
        if (!themeResponse.ok) throw new Error("Could not load your theme.")
        const data = await themeResponse.json()
        const active: AccountTheme | undefined = Array.isArray(data.themes)
          ? data.themes.find((item: AccountTheme) => item.asset_id === data.selected_theme_id)
          : undefined
        if (!active) throw new Error("Could not find your selected theme.")
        applySiteTheme(active)
        setTheme(active)
        if (kind) {
          const response = await fetch(`/api/archive/${kind}/files`, { cache: "no-store", signal: controller.signal })
          if (response.status === 401) {
            loginFor(path)
            return
          }
          if (response.status === 403) {
            window.location.replace("/archive")
            return
          }
          if (!response.ok) throw new Error("Could not load the archive.")
          const result = await response.json()
          if (!Array.isArray(result.files) || !result.files.every((name: unknown) => typeof name === "string")) {
            throw new Error("The archive returned an invalid file list.")
          }
          setFiles(result.files)
          setCredits(result.credits && typeof result.credits === "object" ? result.credits : {})
          setFilesLoaded(true)
        }
      } catch (reason) {
        if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : "Could not load the archive.")
      }
    }
    void load()
    return () => controller.abort()
  }, [kind, path])

  useEffect(() => {
    if (!account?.username) return
    const socket = io(window.location.origin, {
      query: { username: account.username },
      transports: ["polling", "websocket"],
    })
    const refreshAccount = async () => {
      try {
        const response = await fetch("/api/auth/session", { cache: "no-store" })
        if (!response.ok) throw new Error("Could not refresh account.")
        const updated: Account = await response.json()
        if (!updated.authenticated) {
          loginFor(path)
          return
        }
        setAccount(updated)
        setCanDelete(updated.permissions?.capabilities?.admin_console === true)
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : "Could not refresh account.")
      }
    }
    socket.on("points_changed", refreshAccount)
    socket.on("rank_changed", refreshAccount)
    return () => { socket.disconnect() }
  }, [account?.username, path])

  useEffect(() => {
    const dialog = dialogRef.current
    if (selected && dialog && !dialog.open) dialog.showModal()
  }, [selected])

  const imageUrl = (name: string) => `/img/meme/${kind}/archive/${encodeURIComponent(name)}`

  const buy = async (section: Kind, feature: Feature) => {
    if (!account || !sections || purchasing) return
    const assetId = `${section}_${feature}`
    const storageKey = `ats-archive-purchase:${account.username}:${assetId}`
    let requestId = pendingRequests.current[assetId]
    try {
      requestId ||= sessionStorage.getItem(storageKey) || ""
    } catch {
      // The in-memory request ID still protects retries during this page session.
    }
    if (!requestId) requestId = createRequestId()
    pendingRequests.current[assetId] = requestId
    try {
      sessionStorage.setItem(storageKey, requestId)
    } catch {
      // Storage is optional; the backend remains authoritative.
    }
    const clearRequest = () => {
      delete pendingRequests.current[assetId]
      try {
        sessionStorage.removeItem(storageKey)
      } catch {
        // The backend still prevents duplicate purchases.
      }
    }
    setPurchasing(assetId)
    setError("")
    try {
      const response = await fetch("/api/archive/purchase", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          asset_id: assetId,
          request_id: requestId,
          expected_price: sections[section][`${feature}_price`],
        }),
      })
      if (response.status === 401) {
        loginFor(path)
        return
      }
      const result = await response.json()
      if (!response.ok || result.status !== "ok") {
        if ([402, 403, 404].includes(response.status) || ["price_changed", "request_id_conflict"].includes(result.code)) {
          clearRequest()
        }
        if (typeof result.points === "number") setAccount((current) => current && { ...current, points: result.points })
        if (result.code === "price_changed") {
          const updated = await fetch("/api/archive/status", { cache: "no-store" })
          if (!updated.ok) throw new Error("The price changed; refresh the page to see the new price.")
          const status = await updated.json()
          if (!validSections(status.sections)) throw new Error("The archive returned invalid purchase information.")
          setSections(status.sections)
        }
        throw new Error(result.message || "Purchase could not be completed.")
      }
      if (typeof result.points === "number") setAccount((current) => current && { ...current, points: result.points })
      const updated = await fetch("/api/archive/status", { cache: "no-store" })
      if (!updated.ok) throw new Error("Purchase completed, but access could not be refreshed. Retry or refresh the page.")
      const status = await updated.json()
      if (!validSections(status.sections)) throw new Error("The archive returned invalid purchase information.")
      setSections(status.sections)
      clearRequest()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Purchase could not be completed.")
    } finally {
      setPurchasing(null)
    }
  }

  const logout = async () => {
    setLoggingOut(true)
    setError("")
    try {
      const response = await fetch("/api/auth/logout", { method: "POST" })
      if (!response.ok) throw new Error("Logout failed.")
      const result = await response.json()
      if (result.status !== "ok") throw new Error(result.message || "Logout failed.")
      document.cookie = "ats_username=; Max-Age=0; path=/"
      window.location.replace("/")
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Logout failed.")
      setLoggingOut(false)
    }
  }

  const clearImage = async (name: string) => {
    if (!kind || deleting || !window.confirm(`Clear ${name}? Its archive image${kind === "facememe" ? "s" : ""} and thumbnail will be removed, but the source picture and database records stay, so the meme can be archived again.`)) return
    setDeleting(name)
    setError("")
    try {
      const response = await fetch(`/api/archive/${kind}/files/${encodeURIComponent(name)}/clear`, { method: "POST" })
      if (response.status === 401) {
        loginFor(path)
        return
      }
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not clear the meme.")
      setFiles((current) => current.filter((file) => file !== name))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not clear the meme.")
    } finally {
      setDeleting(null)
    }
  }

  const deleteImage = async (name: string) => {
    if (!kind || deleting || !window.confirm(`Permanently delete ${name}, its thumbnail, its associated ${kind === "facememe" ? "transparent image" : "unshared base images"} and its database records?`)) return
    setDeleting(name)
    setError("")
    try {
      const response = await fetch(`/api/archive/${kind}/files/${encodeURIComponent(name)}`, { method: "DELETE" })
      if (response.status === 401) {
        loginFor(path)
        return
      }
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not delete the meme.")
      setFiles((current) => current.filter((file) => file !== name))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not delete the meme.")
    } finally {
      setDeleting(null)
    }
  }

  return (
    <div data-archive-page className="relative isolate min-h-screen p-2 sm:p-4" style={theme ? { background: theme.primary_color } : undefined}>
      {theme?.background_image_exists && theme.url && (
        <img aria-hidden="true" alt="" src={theme.url} className="pointer-events-none fixed inset-0 z-0 h-full w-full object-cover object-center" style={{ opacity: theme.background_opacity }} />
      )}
      <main className="relative z-10 mx-auto max-w-[2000px]">
        <header className="relative mb-6 min-h-10 pt-10 text-center sm:pt-0">
          <a href={kind ? "/archive" : "/"} className="absolute left-0 top-0 inline-flex items-center gap-2 rounded-md p-2 hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
            <ArrowLeft className="h-4 w-4" /> {kind ? "Archive" : "Main page"}
          </a>
          <h1 className="text-center text-2xl font-bold sm:text-4xl">{kind ? `${labels[kind]} Archive` : "Archive"}</h1>
          <Link href="/" aria-label="Main page" title="Main page" className="absolute right-0 top-0 flex h-8 w-8 items-center justify-center rounded-md text-foreground/80 transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"><Home className="h-5 w-5" /></Link>
          {account && theme && (
            <div className="mt-2 flex flex-col items-center">
              <div className="flex flex-wrap items-center justify-center gap-1 text-sm text-muted-foreground sm:text-base">
                <span>Welcome, <span className="font-semibold" style={{ color: ranks.find((rank) => rank.rank.toLowerCase() === account.rank.toLowerCase())?.color || undefined }}>{account.username}</span></span>
                <Badge className="ml-2" style={{
                  backgroundColor: ranks.find((rank) => rank.rank.toLowerCase() === account.rank.toLowerCase())?.color || undefined,
                  color: contrastingTextColor(ranks.find((rank) => rank.rank.toLowerCase() === account.rank.toLowerCase())?.color || theme.panel_color),
                }}>{canDelete ? "Admin" : account.rank}</Badge>
                <Button variant="outline" size="sm" onClick={() => void logout()} disabled={loggingOut} className="ml-2 h-7 px-2">
                  {loggingOut ? "Logging out..." : "Log out"}
                </Button>
              </div>
              <div className="text-xs text-muted-foreground" aria-live="polite">{formatPoints(account.points)}❖</div>
            </div>
          )}
        </header>
        {error && <p role="alert" className="text-center text-destructive">{error}</p>}
        {!theme && !error && <p role="status" className="text-center">Loading...</p>}
        {theme && sections && !kind && (
          <div className="flex flex-wrap justify-center gap-4">
            {kinds.map((section) => (
              <section key={section} className="card-hover flex w-full max-w-[320px] flex-col gap-4 rounded-xl border bg-card p-6 text-card-foreground">
                <h2 className="text-xl font-semibold">{labels[section]}</h2>
                {sections[section].access ? (
                  <a className="rounded-md bg-primary p-2 text-center text-primary-foreground" href={`/archive/${section}`}>Open gallery</a>
                ) : (
                  <button type="button" className="rounded-md bg-primary p-2 text-center text-primary-foreground disabled:opacity-50" disabled={purchasing !== null || sections[section].access_price < 0 || !account || account.points < sections[section].access_price} onClick={() => void buy(section, "access")}>
                    {purchasing === `${section}_access` ? "Buying..." : sections[section].access_price < 0 ? "Access unavailable" : `Buy access: ${formatPoints(sections[section].access_price)}❖`}
                  </button>
                )}
                {sections[section].download ? (
                  <a className="inline-flex items-center justify-center gap-2 rounded-md border p-2 hover:bg-muted" href={`/archive/${section}/download`}><Download className="h-4 w-4" /> Download all</a>
                ) : (
                  <button type="button" className="inline-flex items-center justify-center gap-2 rounded-md border p-2 hover:bg-muted disabled:opacity-50" disabled={purchasing !== null || !sections[section].access || sections[section].download_price < 0 || !account || account.points < sections[section].download_price} title={!sections[section].access ? "Unlock the gallery first" : undefined} onClick={() => void buy(section, "download")}>
                    <Download className="h-4 w-4" /> {purchasing === `${section}_download` ? "Buying..." : sections[section].download_price < 0 ? "Download unavailable" : `Buy download: ${formatPoints(sections[section].download_price)}❖`}
                  </button>
                )}
              </section>
            ))}
          </div>
        )}
        {theme && kind && (
          <>
            {!error && !filesLoaded && <p role="status" className="text-center">Loading images...</p>}
            {!error && filesLoaded && files.length === 0 && <p className="text-center text-muted-foreground">No images found.</p>}
            <div className="archive-grid">
              {files.map((name) => (
                <div key={name} className="archive-card relative">
                  <button type="button" className="card-hover w-full overflow-hidden rounded-xl border bg-card focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" aria-label={`Open ${name}`} onClick={(event) => { lastTrigger.current = event.currentTarget; setSelected(name) }}>
                    <img src={`/api/archive/${kind}/thumbnail/${encodeURIComponent(name)}`} alt={name} loading="lazy" className="aspect-[4/3] w-full object-contain" />
                  </button>
                  <p className="truncate px-1 pt-1 text-center text-xs text-muted-foreground">Credit: {credits[name] || "Unknown"}</p>
                  {canDelete && <button type="button" aria-label={`Clear ${name}`} title="Clear generated image and thumbnail" disabled={deleting !== null} onClick={() => void clearImage(name)} className="archive-delete absolute right-12 top-2 rounded-md bg-card p-2 shadow transition-colors hover:bg-primary hover:text-primary-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"><Eraser className="h-4 w-4" /></button>}
                  {canDelete && <button type="button" aria-label={`Delete ${name}`} title="Delete meme" disabled={deleting !== null} onClick={() => void deleteImage(name)} className="archive-delete absolute right-2 top-2 rounded-md bg-card p-2 text-destructive shadow transition-colors hover:bg-destructive hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"><Trash2 className="h-4 w-4" /></button>}
                </div>
              ))}
            </div>
          </>
        )}
        <dialog ref={dialogRef} aria-label="Full quality image" onClose={() => { setSelected(null); lastTrigger.current?.focus() }} onClick={(event) => { if (!(event.target instanceof HTMLImageElement)) dialogRef.current?.close() }} className="m-auto max-h-[100dvh] max-w-full cursor-pointer bg-transparent p-2 backdrop:bg-black/90">
          <div className="flex flex-col items-center">
            {selected && <img src={imageUrl(selected)} alt={selected} className="max-h-[calc(100dvh-1rem)] max-w-full cursor-default object-contain" />}
          </div>
        </dialog>
      </main>
      {theme && !kind && <EasterEgg loggedIn={Boolean(account?.username)} />}
      {account?.username && <AchievementToaster username={account.username} />}
    </div>
  )
}

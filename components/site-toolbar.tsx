"use client"

import { useCallback, useEffect, useState, useSyncExternalStore } from "react"
import { Archive, ChevronDown, Home, Info, Trophy } from "lucide-react"
import { trackActivity } from "@/components/achievements"
import { Button } from "@/components/ui/button"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { applySiteTheme, type SiteTheme } from "@/lib/site-theme"

export type ToolbarTheme = SiteTheme & { asset_id: string; name: string; owned?: boolean }
export type ThemePickerProps = {
  themes: ToolbarTheme[]
  activeTheme: ToolbarTheme
  activeId: string
  savedId: string
  open: boolean
  saving: boolean
  error: string
  onOpenChange: (open: boolean) => void
  onPick: (id: string) => void
  onSave: () => void
}
type SitePage = "home" | "credits" | "achievements" | "archive" | "gallery"

const LINK_CLASS = "flex h-8 w-8 items-center justify-center rounded-md text-foreground/80 transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"

const EXTERNAL_LINKS = [
  {
    id: "discord", label: "Discord", href: "https://discord.gg/npQhVDSE6G", icon: (
      <svg aria-hidden="true" viewBox="0 0 24 24" className="h-5 w-5 fill-current">
        <path d="M20.317 4.3698a19.7913 19.7913 0 0 0-4.8851-1.5152.0741.0741 0 0 0-.0785.0371c-.211.3753-.4447.8648-.6083 1.2495-1.8447-.2762-3.68-.2762-5.4868 0-.1636-.3933-.4058-.8742-.6177-1.2495a.077.077 0 0 0-.0785-.037 19.7363 19.7363 0 0 0-4.8852 1.515.0699.069 0 0 0-.0321.0277C.5334 9.0458-.319 13.5799.0992 18.0578a.0824.0824 0 0 0 .0312.0561c2.0528 1.5076 4.0413 2.4228 5.9929 3.0294a.0777.0777 0 0 0 .0842-.0276c.4616-.6304.8731-1.2952 1.226-1.9942a.076.076 0 0 0-.0416-.1057c-.6528-.2476-1.2743-.5495-1.8722-.8923a.077.077 0 0 1-.0076-.1277c.1258-.0943.2517-.1923.3718-.2914a.0743.0743 0 0 1 .0776-.0105c3.9278 1.7933 8.18 1.7933 12.0614 0a.0739.0739 0 0 1 .0785.0095c.1202.099.246.1981.3728.2924a.077.077 0 0 1-.0066.1276 12.2986 12.2986 0 0 1-1.873.8914.0766.0766 0 0 0-.0407.1067c.3604.698.7719 1.3628 1.225 1.9932a.076.076 0 0 0 .0842.0286c1.961-.6067 3.9495-1.5219 6.0023-3.0294a.077.077 0 0 0 .0313-.0552c.5004-5.177-.8382-9.6739-3.5485-13.6604a.061.061 0 0 0-.0312-.0286zM8.02 15.3312c-1.1825 0-2.1569-1.0857-2.1569-2.419 0-1.3332.9555-2.4189 2.157-2.4189 1.2108 0 2.1757 1.0952 2.1568 2.419 0 1.3332-.9555 2.4189-2.1569 2.4189zm7.9748 0c-1.1825 0-2.1569-1.0857-2.1569-2.419 0-1.3332.9554-2.4189 2.1569-2.4189 1.2108 0 2.1757 1.0952 2.1568 2.419 0 1.3332-.946 2.4189-2.1568 2.4189z" />
      </svg>
    ),
  },
  {
    id: "plex", label: "Plex", href: "https://app.plex.tv/desktop", icon: (
      <svg aria-hidden="true" viewBox="0 0 32 32" className="h-5 w-5 fill-current">
        <path d="M15.527 0H6.24l10.239 16L6.24 32h9.287L25.76 16 15.527 0z" />
      </svg>
    ),
  },
  {
    id: "github", label: "GitHub", href: "https://github.com/Greawer", icon: (
      <svg aria-hidden="true" viewBox="0 0 24 24" className="h-5 w-5 fill-current">
        <path d="M12 .5C5.65 .5.5 5.65.5 12c0 5.1 3.29 9.42 7.86 10.96.58.1.79-.25.79-.56 0-.28-.01-1.02-.02-2.01-3.2.7-3.88-1.54-3.88-1.54-.53-1.34-1.28-1.7-1.28-1.7-1.05-.72.08-.71.08-.71 1.16.08 1.77 1.2 1.77 1.2 1.03 1.77 2.7 1.26 3.36.96.1-.75.4-1.26.73-1.55-2.55-.29-5.23-1.27-5.23-5.65 0-1.25.45-2.27 1.19-3.07-.12-.29-.52-1.45.11-3.02 0 0 .97-.31 3.17 1.17.92-.26 1.9-.39 2.87-.39.97 0 1.95.13 2.87.39 2.2-1.48 3.17-1.17 3.17-1.17.63 1.57.23 2.73.11 3.02.74.8 1.19 1.82 1.19 3.07 0 4.39-2.69 5.36-5.26 5.64.41.36.78 1.06.78 2.14 0 1.55-.01 2.8-.01 3.18 0 .31.21.57.8.47 4.56-1.53 7.85-5.85 7.85-10.95C23.5 5.65 18.35.5 12 .5Z" />
      </svg>
    ),
  },
]
// `account`: only for people who are logged in, like the pages themselves.
const PAGE_LINKS: { id: SitePage; label: string; href: string; icon: typeof Info; account?: boolean }[] = [
  { id: "credits", label: "Credits", href: "/credits", icon: Info },
  { id: "achievements", label: "Achievements", href: "/achievements", icon: Trophy, account: true },
  { id: "archive", label: "Archive", href: "/archive", icon: Archive, account: true },
  { id: "home", label: "Main page", href: "/", icon: Home },
]

export function ThemeSwatch({ theme, className }: { theme: SiteTheme; className: string }) {
  return (
    <span
      aria-hidden="true"
      className={`relative isolate inline-block flex-shrink-0 ${className}`}
      style={{ borderColor: "var(--popover-foreground)" }}
    >
      <span
        className="absolute inset-0 overflow-hidden rounded-[inherit]"
        style={{ background: `linear-gradient(135deg, ${theme.panel_color} 50%, ${theme.accent_color} 50%)` }}
      >
        {theme.background_image_exists && theme.url && (
          <img
            src={theme.url}
            alt=""
            className="pointer-events-none absolute inset-0 h-full w-full rounded-[inherit] object-cover"
            style={{ opacity: theme.background_opacity }}
          />
        )}
      </span>
      <span
        className="absolute -right-[4px] -top-[4px] z-10 h-3 w-3 rounded-full border border-card"
        style={{ backgroundColor: theme.primary_color }}
      />
    </span>
  )
}

function ThemePicker({ themes, activeTheme, activeId, savedId, open, saving, error, onOpenChange, onPick, onSave }: ThemePickerProps) {
  return (
    <Popover open={open} onOpenChange={onOpenChange}>
      <PopoverTrigger asChild>
        <Button type="button" variant="outline" size="icon" data-control-size-exempt className="bg-transparent" aria-label="Choose theme" title="Choose theme">
          <ThemeSwatch theme={activeTheme} className="h-5 w-5 rounded-sm border" />
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-64 space-y-3">
        <h2 className="text-sm font-semibold">Choose a theme</h2>
        <div className="theme-picker-scrollbar max-h-56 overflow-x-hidden overflow-y-auto">
          <div className="grid grid-cols-5 gap-1">
            {themes.filter((theme) => theme.owned).map((theme) => (
              <button
                key={theme.asset_id}
                type="button"
                disabled={saving}
                title={theme.name}
                aria-label={theme.name}
                aria-pressed={activeId === theme.asset_id}
                onClick={() => onPick(theme.asset_id)}
                className={`relative flex aspect-square w-full min-w-0 items-center justify-center rounded-xl border-2 p-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${
                  activeId === theme.asset_id ? "border-popover-foreground" : "border-transparent"
                }`}
              >
                <ThemeSwatch theme={theme} className="h-7 w-7 rounded-sm border" />
              </button>
            ))}
          </div>
        </div>
        {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
        <Button type="button" className="w-full" disabled={saving || activeId === savedId} onClick={onSave}>
          {saving ? "Saving..." : "Save Changes"}
        </Button>
      </PopoverContent>
    </Popover>
  )
}

// From this width on, all icons fit next to the title of every page.
const WIDE_SCREEN = "(min-width: 1024px)"
function watchWidth(onChange: () => void) {
  const query = window.matchMedia(WIDE_SCREEN)
  query.addEventListener("change", onChange)
  return () => query.removeEventListener("change", onChange)
}

/**
 * The icons in the top right of every page. The page you are on is left out.
 * On narrow screens they are in a tray behind one button, so they never cover the title.
 */
export function SiteToolbar({ current, loggedIn, picker }: { current: SitePage; loggedIn: boolean; picker: ThemePickerProps | null }) {
  // null until the width is known, so the wrong version never flashes up
  const wide = useSyncExternalStore<boolean | null>(watchWidth, () => window.matchMedia(WIDE_SCREEN).matches, () => null)
  const [trayOpen, setTrayOpen] = useState(false)
  useEffect(() => {
    if (wide) setTrayOpen(false)
  }, [wide])
  if (wide === null) return null
  const icons = (
    <div role="group" aria-label="Quick links and theme settings" className="flex items-center gap-1">
      {EXTERNAL_LINKS.map(({ id, label, href, icon }) => (
        <a key={id} href={href} onClick={() => { if (loggedIn) trackActivity("link_visit", id) }} target="_blank" rel="noreferrer" aria-label={label} title={label} className={LINK_CLASS}>
          {icon}
        </a>
      ))}
      {PAGE_LINKS.filter(({ id, account }) => id !== current && (loggedIn || !account)).map(({ id, label, href, icon: Icon }) => (
        <a key={id} href={href} aria-label={label} title={label} className={LINK_CLASS}>
          <Icon aria-hidden="true" className="h-5 w-5" />
        </a>
      ))}
      {loggedIn && picker && <ThemePicker {...picker} />}
    </div>
  )
  if (wide) return <div className="absolute right-0 top-0 z-20">{icons}</div>
  return (
    <Popover
      open={trayOpen}
      onOpenChange={(open) => {
        if (!open && picker?.open) picker.onOpenChange(false)
        setTrayOpen(open)
      }}
    >
      <PopoverTrigger asChild>
        <button type="button" aria-label="Links and theme" title="Links and theme" className={`absolute right-0 top-0 z-20 ${LINK_CLASS}`}>
          <ChevronDown aria-hidden="true" className={`h-5 w-5 transition-transform motion-reduce:transition-none ${trayOpen ? "rotate-180" : ""}`} />
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-auto p-2">{icons}</PopoverContent>
    </Popover>
  )
}

/** The account's theme on the pages next to the main page: applies it and drives the theme picker. */
export function useAccountTheme() {
  const [themes, setThemes] = useState<ToolbarTheme[]>([])
  const [savedId, setSavedId] = useState("")
  const [activeId, setActiveId] = useState("")
  const [open, setOpen] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  const theme = themes.find((item) => item.asset_id === activeId) ?? null

  useEffect(() => {
    if (theme) applySiteTheme(theme)
  }, [theme])

  /** Takes the answer of /api/account/theme; false when it has no selected theme. */
  const accept = useCallback((data: { themes?: ToolbarTheme[]; selected_theme_id?: string } | null) => {
    const selected = data?.selected_theme_id
    if (!selected || !Array.isArray(data.themes) || !data.themes.some((item) => item.asset_id === selected)) return false
    setThemes(data.themes)
    setSavedId(selected)
    setActiveId(selected)
    return true
  }, [])

  const save = async () => {
    setSaving(true)
    setError("")
    try {
      const response = await fetch("/api/account/theme", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ theme_id: activeId }),
      })
      const result = await response.json().catch(() => ({}))
      if (!response.ok || result.selected_theme_id !== activeId) throw new Error(result.message || "Could not save the selected theme")
      setSavedId(activeId)
      setOpen(false)
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "Could not save the selected theme")
    } finally {
      setSaving(false)
    }
  }

  const picker: ThemePickerProps | null = theme && {
    themes, activeTheme: theme, activeId, savedId, open, saving, error,
    // closing without saving goes back to the saved theme
    onOpenChange: (next) => { setError(""); setActiveId(savedId); setOpen(next) },
    onPick: setActiveId,
    onSave: () => void save(),
  }
  return { theme, picker, accept }
}

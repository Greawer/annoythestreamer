"use client"

import { useEffect, useState } from "react"
import { ArrowLeft, ExternalLink } from "lucide-react"
import { AchievementToaster, trackActivity } from "@/components/achievements"
import { creditLinksFile } from "@/components/site-art"
import { SiteToolbar, useAccountTheme } from "@/components/site-toolbar"

// The links are not in the repository. They are read from public/credits-links.json, by the
// `id` below; items without a link only show their name (see "Credits" in docs/CONFIGURATION.md).
const SECTIONS = [
  { title: "Clicker", items: [{ id: "clicker-head", label: "Head and exclamation point" }] },
  {
    title: "Garden",
    items: [
      { id: "garden-flowers", label: "Fully grown flowers" },
      { id: "garden-planters", label: "Planters and growing/wilted flowers" },
      { id: "garden-tiles", label: "Tiles" },
      { id: "garden-tools", label: "Gardening tools" },
      { id: "garden-bell", label: "Bell" },
    ],
  },
  {
    title: "Casino",
    items: [
      { id: "casino-coin", label: "Coin" },
      { id: "casino-dice", label: "Dice" },
      { id: "casino-cards", label: "Cards" },
    ],
  },
]

type CreditLink = { name: string; url: string }

export function CreditsPage() {
  const [links, setLinks] = useState<Record<string, CreditLink>>({})
  const { theme, picker, accept } = useAccountTheme()
  const [username, setUsername] = useState("")

  useEffect(() => {
    const controller = new AbortController()
    const load = async (url: string) => {
      const response = await fetch(url, { cache: "no-store", signal: controller.signal }).catch(() => null)
      return response?.ok ? response.json().catch(() => null) : null
    }
    const linksFile = creditLinksFile()
    if (linksFile) {
      void load(linksFile).then((data) => {
        if (data && typeof data === "object") setLinks(data)
      })
    }
    void load("/api/auth/session").then((account) => {
      if (!account?.authenticated) return
      setUsername(account.username)
      trackActivity("link_visit", "credits")
    })
    // visitors who are not logged in see the default colors
    void load("/api/account/theme").then(accept)
    return () => controller.abort()
  }, [accept])

  return (
    <div className="relative isolate min-h-screen p-2 sm:p-4" style={theme ? { background: theme.primary_color } : undefined}>
      {theme?.background_image_exists && theme.url && (
        <img aria-hidden="true" alt="" src={theme.url} className="pointer-events-none fixed inset-0 z-0 h-full w-full object-cover object-center" style={{ opacity: theme.background_opacity }} />
      )}
      <main className="relative z-10 mx-auto max-w-[2000px]">
        <header className="relative mb-6 min-h-10 text-center">
          <a href="/" className="absolute left-0 top-0 hidden items-center gap-2 rounded-md p-2 hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:inline-flex">
            <ArrowLeft className="h-4 w-4" /> Main page
          </a>
          <h1 className="text-2xl font-bold sm:text-4xl">Credits</h1>
          <SiteToolbar current="credits" loggedIn={Boolean(username)} picker={picker} />
        </header>
        <div className="mx-auto flex max-w-2xl flex-col gap-4">
          {SECTIONS.map((section) => (
            <section key={section.title} className="rounded-xl border bg-card p-6 text-card-foreground">
              <h2 className="mb-3 text-xl font-semibold">{section.title}</h2>
              <dl className="flex flex-col gap-3">
                {section.items.map(({ id, label }) => {
                  const link = links[id]
                  return (
                    <div key={id} className="flex flex-col gap-x-4 sm:flex-row sm:justify-between">
                      <dt className="text-muted-foreground">{label}</dt>
                      <dd className="min-w-0 break-words sm:text-right">
                        {link?.url?.startsWith("https://") && (
                          <a href={link.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 rounded-sm underline underline-offset-4 hover:no-underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                            {link.name || link.url} <ExternalLink aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />
                          </a>
                        )}
                      </dd>
                    </div>
                  )
                })}
              </dl>
            </section>
          ))}
        </div>
      </main>
      {username && <AchievementToaster username={username} />}
    </div>
  )
}

"use client"
import type React from "react"

import { useEffect, useState } from "react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { GripVertical } from "lucide-react"
import { AchievementIcon, TIER_LABELS, type AchievementDefinition } from "@/components/achievements"

type ActivityRow = {
  kind: string
  subject: string
  count: number
  first: string | null
  last: string | null
}

const formatDate = (value: string | null) => (value ? new Date(value).toLocaleString() : "")

function ActivityLookup() {
  const [lookup, setLookup] = useState("")
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState("")
  const [result, setResult] = useState<{ username: string; events: ActivityRow[] } | null>(null)

  const load = async (event: React.FormEvent) => {
    event.preventDefault()
    const target = lookup.trim()
    if (!target) return
    setLoading(true)
    setError("")
    try {
      const response = await fetch(`/api/admin/activity/${encodeURIComponent(target)}`, { cache: "no-store" })
      const data = await response.json().catch(() => ({}))
      if (!response.ok) throw new Error(data.message || "Could not load activity")
      setResult(data)
    } catch (loadError) {
      setResult(null)
      setError(loadError instanceof Error ? loadError.message : "Could not load activity")
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="space-y-3">
      <form data-bwignore="true" autoComplete="off" onSubmit={load} className="flex gap-2">
        <Input
          data-bwignore="true"
          type="search"
          name="admin-activity-lookup"
          autoComplete="off"
          value={lookup}
          onChange={(event) => setLookup(event.target.value)}
          placeholder="Find account"
          aria-label="Account to look up"
        />
        <Button type="submit" variant="outline" disabled={!lookup.trim() || loading}>
          Confirm
        </Button>
      </form>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {result && (
        <div className="space-y-2 border-t pt-3 text-sm">
          <p className="font-semibold">{result.username}</p>
          {result.events.length ? (
            <ul className="divide-y">
              {result.events.map((row) => (
                <li key={`${row.kind}:${row.subject}`} className="py-1.5">
                  <div className="flex justify-between gap-2">
                    <span className="min-w-0 truncate">
                      {row.kind}
                      {row.subject && <span className="text-muted-foreground"> · {row.subject}</span>}
                    </span>
                    <span className="font-medium">{row.count}</span>
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {formatDate(row.first)}
                    {row.last && row.last !== row.first && ` – ${formatDate(row.last)}`}
                  </p>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-muted-foreground">None</p>
          )}
        </div>
      )}
    </div>
  )
}

type AdminAchievement = AchievementDefinition & {
  unlocked_count: number
  metric: string
  threshold: number | "all"
  enabled: boolean
  order: number
}
type MetricChoice = { id: string; label: string; unit: string; all?: boolean; subjects?: string[] }
type Options = { metrics: MetricChoice[]; glyphs: string[]; categories: string[]; tiers: AchievementDefinition["tier"][] }
type Draft = {
  name: string
  description: string
  tier: AchievementDefinition["tier"]
  category: string
  metric: string
  subject: string
  threshold: string
  glyph: string
  number: string
  enabled: boolean
}

const UNIT_HINT: Record<string, string> = { count: "times", points: "points", minutes: "minutes", none: "" }
const fieldClass = "h-8 w-full rounded-md border bg-background px-2 text-sm"

const toDraft = (item?: AdminAchievement): Draft => {
  const [metric, subject = ""] = (item?.metric ?? "admin_grant").split(":")
  return {
    name: item?.name ?? "",
    description: item?.description ?? "",
    tier: item?.tier ?? "common",
    category: item?.category ?? "custom",
    metric,
    subject,
    threshold: String(item?.threshold ?? 1),
    glyph: item?.glyph ?? "trophy",
    number: item?.number ?? "",
    enabled: item?.enabled ?? true,
  }
}

async function send(url: string, method: string, body: unknown) {
  const response = await fetch(url, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
  const data = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(data.message || "Request failed")
  return data
}

function AchievementEditor({
  item, options, onDone, onCancel, onDeleted,
}: {
  item?: AdminAchievement
  options: Options
  onDone: (item: AdminAchievement) => void
  onCancel: () => void
  onDeleted?: (id: string) => void
}) {
  const [draft, setDraft] = useState<Draft>(() => toDraft(item))
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  const [grantName, setGrantName] = useState("")
  const [grantNotice, setGrantNotice] = useState("")
  const metric = options.metrics.find((choice) => choice.id === draft.metric)
  const set = <K extends keyof Draft>(key: K, value: Draft[K]) => setDraft((current) => ({ ...current, [key]: value }))
  const noThreshold = metric?.unit === "none"

  const save = async (event: React.FormEvent) => {
    event.preventDefault()
    setSaving(true)
    setError("")
    try {
      const threshold = noThreshold ? 1 : draft.threshold.trim().toLowerCase() === "all" ? "all" : Number(draft.threshold)
      const body = {
        name: draft.name, description: draft.description, tier: draft.tier, category: draft.category,
        metric: metric?.subjects ? `${draft.metric}:${draft.subject || metric.subjects[0]}` : draft.metric,
        threshold, glyph: draft.glyph, number: draft.number, enabled: draft.enabled,
      }
      const data = item
        ? await send(`/api/admin/achievements/${encodeURIComponent(item.id)}`, "PUT", body)
        : await send("/api/admin/achievements", "POST", body)
      onDone({ unlocked_count: item?.unlocked_count ?? 0, ...data.achievement })
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "Could not save")
    } finally {
      setSaving(false)
    }
  }

  const remove = async () => {
    if (!item || !window.confirm(`Delete the achievement "${item.name}"? Points already paid for it are kept.`)) return
    setSaving(true)
    setError("")
    try {
      const response = await fetch(`/api/admin/achievements/${encodeURIComponent(item.id)}`, { method: "DELETE" })
      const data = await response.json().catch(() => ({}))
      if (!response.ok) throw new Error(data.message || "Could not delete")
      onDeleted?.(item.id)
    } catch (deleteError) {
      setError(deleteError instanceof Error ? deleteError.message : "Could not delete")
      setSaving(false)
    }
  }

  const grant = async () => {
    if (!item) return
    setGrantNotice("")
    try {
      const data = await send(`/api/admin/achievements/${encodeURIComponent(item.id)}/grant`, "POST", { username: grantName })
      setGrantNotice(`Granted to ${data.username}`)
      setGrantName("")
    } catch (grantError) {
      setGrantNotice(grantError instanceof Error ? grantError.message : "Could not grant")
    }
  }

  const preview = { ...(item ?? { id: "preview", default_name: "", reward: 0 }), ...draft } as AchievementDefinition
  return (
    <form onSubmit={save} data-bwignore="true" autoComplete="off" className="space-y-2 rounded-md border p-3 text-xs">
      <div className="flex items-center gap-2">
        <AchievementIcon achievement={preview} size={40} />
        <Input value={draft.name} onChange={(e) => set("name", e.target.value)} placeholder="Name" aria-label="Name" maxLength={60} className="h-8" />
      </div>
      <Input value={draft.description} onChange={(e) => set("description", e.target.value)} placeholder="Description" aria-label="Description" maxLength={200} className="h-8" />
      <div className="grid grid-cols-2 gap-2">
        <label className="space-y-1">
          <span>Tier</span>
          <select className={fieldClass} value={draft.tier} onChange={(e) => set("tier", e.target.value as Draft["tier"])}>
            {options.tiers.map((tier) => <option key={tier} value={tier}>{TIER_LABELS[tier]}</option>)}
          </select>
        </label>
        <label className="space-y-1">
          <span>Category</span>
          <select className={fieldClass} value={draft.category} onChange={(e) => set("category", e.target.value)}>
            {options.categories.map((category) => <option key={category} value={category}>{category}</option>)}
          </select>
        </label>
      </div>
      <label className="block space-y-1">
        <span>Trigger</span>
        <select className={fieldClass} value={draft.metric} onChange={(e) => setDraft((current) => ({ ...current, metric: e.target.value, subject: "" }))}>
          {options.metrics.map((choice) => <option key={choice.id} value={choice.id}>{choice.label}</option>)}
        </select>
      </label>
      <div className="grid grid-cols-2 gap-2">
        {metric?.subjects && (
          <label className="space-y-1">
            <span>Which</span>
            <select className={fieldClass} value={draft.subject || metric.subjects[0]} onChange={(e) => set("subject", e.target.value)}>
              {metric.subjects.map((subject) => <option key={subject} value={subject}>{subject}</option>)}
            </select>
          </label>
        )}
        {!noThreshold && (
          <label className="space-y-1">
            <span>Threshold {UNIT_HINT[metric?.unit ?? "count"] && `(${UNIT_HINT[metric?.unit ?? "count"]})`}{metric?.all && ' or "all"'}</span>
            <Input value={draft.threshold} onChange={(e) => set("threshold", e.target.value)} aria-label="Threshold" className="h-8" />
          </label>
        )}
        <label className={`space-y-1 ${[metric?.subjects, !noThreshold].filter(Boolean).length % 2 === 0 ? "col-span-2" : ""}`}>
          <span>Corner label</span>
          <Input value={draft.number} onChange={(e) => set("number", e.target.value.toUpperCase())} maxLength={6} placeholder="none" aria-label="Corner label" className="h-8" />
        </label>
      </div>
      <label className="block space-y-1">
        <span>Icon</span>
        <select className={fieldClass} value={draft.glyph} onChange={(e) => set("glyph", e.target.value)}>
          {options.glyphs.map((glyph) => <option key={glyph} value={glyph}>{glyph}</option>)}
        </select>
      </label>
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={draft.enabled} onChange={(e) => set("enabled", e.target.checked)} />
        <span>Enabled</span>
      </label>
      {error && <p role="alert" className="text-destructive">{error}</p>}
      <div className={`grid gap-2 ${item ? "grid-cols-3" : "grid-cols-2"}`}>
        <Button type="submit" size="sm" disabled={saving || !draft.name.trim() || !draft.description.trim()}>
          {saving ? "Saving..." : item ? "Save" : "Add"}
        </Button>
        <Button type="button" size="sm" variant="outline" onClick={onCancel}>Cancel</Button>
        {item && (
          <Button type="button" size="sm" variant="destructive" disabled={saving} onClick={() => void remove()}>Delete</Button>
        )}
      </div>
      {item && item.metric === "admin_grant" && draft.metric === "admin_grant" && (
        <div className="space-y-1 border-t pt-2">
          <div className="flex gap-2">
            <Input value={grantName} onChange={(e) => setGrantName(e.target.value)} placeholder="Username" aria-label="Grant to username" className="h-8" />
            <Button type="button" size="sm" variant="outline" disabled={!grantName.trim() || !item.enabled} onClick={() => void grant()}>Grant</Button>
          </div>
          {grantNotice && <p role="status" className="text-muted-foreground">{grantNotice}</p>}
        </div>
      )}
    </form>
  )
}

function AchievementRow({
  item, position, name, options, onName, onSaved, onDeleted, dragProps,
}: {
  item: AdminAchievement
  position: number
  name: string
  options: Options
  onName: (name: string) => void
  onSaved: (item: AdminAchievement) => void
  onDeleted: (id: string) => void
  dragProps: React.HTMLAttributes<HTMLLIElement> & { draggable: boolean }
}) {
  const [editing, setEditing] = useState(false)
  const [dragEnabled, setDragEnabled] = useState(false)
  return (
    <li {...dragProps} draggable={dragEnabled} className={`space-y-1 py-2 ${item.enabled ? "" : "opacity-50"} ${dragProps.className ?? ""}`}>
      <div className="flex items-center gap-1">
        <span className="w-6 shrink-0 text-right text-xs text-muted-foreground">{position + 1}</span>
        <AchievementIcon achievement={item} size={32} />
        <Input
          value={name}
          onChange={(event) => onName(event.target.value)}
          placeholder={item.default_name}
          aria-label={`Name of ${item.default_name}`}
          maxLength={60}
          className="h-8 min-w-0 flex-1"
        />
      </div>
      <p className="pl-7 text-xs text-muted-foreground">
        {item.description} · {item.unlocked_count} unlocked{!item.enabled && " · disabled"}
      </p>
      <div className="flex items-center gap-1 pl-7">
        <Button type="button" variant="outline" size="sm" className="h-7 flex-1" onClick={() => setEditing((value) => !value)}>
          {editing ? "Close" : "Edit"}
        </Button>
        <span
          role="button"
          aria-label="Drag to reorder"
          title="Drag to reorder"
          className="flex h-7 w-9 cursor-grab items-center justify-center rounded-md border active:cursor-grabbing"
          onMouseDown={() => setDragEnabled(true)}
          onMouseUp={() => setDragEnabled(false)}
          onTouchStart={() => setDragEnabled(true)}
        >
          <GripVertical className="h-4 w-4" />
        </span>
      </div>
      {editing && (
        <AchievementEditor
          item={item}
          options={options}
          onCancel={() => setEditing(false)}
          onDone={(saved) => { onSaved(saved); setEditing(false) }}
          onDeleted={onDeleted}
        />
      )}
    </li>
  )
}

export function AchievementsAdminPanel() {
  const [items, setItems] = useState<AdminAchievement[] | null>(null)
  const [names, setNames] = useState<Record<string, string>>({})
  const [savedOrder, setSavedOrder] = useState<string[]>([])
  const [options, setOptions] = useState<Options | null>(null)
  const [adding, setAdding] = useState(false)
  const [saving, setSaving] = useState(false)
  const [notice, setNotice] = useState("")
  const [error, setError] = useState("")
  const [dragging, setDragging] = useState<string | null>(null)
  const [dropTarget, setDropTarget] = useState<string | null>(null)
  const [search, setSearch] = useState("")
  const query = search.trim().toLowerCase()
  const matches = (item: AdminAchievement) => !query || [names[item.id] ?? item.name, item.name, item.default_name, item.description, item.category]
    .some((text) => text?.toLowerCase().includes(query))

  const apply = (list: AdminAchievement[]) => {
    setItems(list)
    setNames(Object.fromEntries(list.map((item) => [item.id, item.name])))
    setSavedOrder(list.map((item) => item.id))
  }

  useEffect(() => {
    void (async () => {
      try {
        const response = await fetch("/api/admin/achievements", { cache: "no-store" })
        const data = await response.json().catch(() => ({}))
        if (!response.ok) throw new Error(data.message || "Could not load achievements")
        apply(data.achievements)
        setOptions({ metrics: data.metrics, glyphs: data.glyphs, categories: data.categories, tiers: data.tiers })
      } catch (loadError) {
        setError(loadError instanceof Error ? loadError.message : "Could not load achievements")
      }
    })()
  }, [])

  const dirty = Boolean(items) && (
    items!.some((item) => (names[item.id] ?? item.name) !== item.name)
    || items!.map((item) => item.id).join() !== savedOrder.join()
  )

  const saveAll = async () => {
    if (!items) return
    setSaving(true)
    setError("")
    setNotice("")
    try {
      const changedNames = Object.fromEntries(items.filter((item) => names[item.id] !== item.name).map((item) => [item.id, names[item.id]]))
      const data = await send("/api/admin/achievements/bulk", "POST", { names: changedNames, order: items.map((item) => item.id) })
      apply(data.achievements)
      setNotice("Saved")
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "Could not save")
    } finally {
      setSaving(false)
    }
  }

  const dropOn = (targetId: string) => {
    if (!dragging || dragging === targetId) return
    setItems((list) => {
      if (!list) return list
      const moving = list.find((item) => item.id === dragging)!
      const rest = list.filter((item) => item.id !== dragging)
      const index = rest.findIndex((item) => item.id === targetId)
      const from = list.findIndex((item) => item.id === dragging)
      const to = list.findIndex((item) => item.id === targetId)
      rest.splice(from < to ? index + 1 : index, 0, moving)
      return rest
    })
  }

  const replaceItem = (saved: AdminAchievement) => {
    setItems((list) => list?.map((entry) => (entry.id === saved.id ? { ...entry, ...saved } : entry)) ?? null)
    setNames((current) => ({ ...current, [saved.id]: saved.name }))
  }

  return (
    <div className="space-y-3">
      {!items && !error && <p className="text-sm text-muted-foreground">Loading...</p>}
      {options && (adding ? (
        <AchievementEditor
          options={options}
          onCancel={() => setAdding(false)}
          onDone={(created) => {
            setItems((list) => [...(list ?? []), created])
            setNames((current) => ({ ...current, [created.id]: created.name }))
            setSavedOrder((order) => [...order, created.id])
            setAdding(false)
          }}
        />
      ) : (
        <Button type="button" variant="outline" className="w-full" onClick={() => setAdding(true)}>Add achievement</Button>
      ))}
      {items && (
        <Input
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="Search achievements..."
          aria-label="Search achievements"
          className="h-7 w-full text-xs sm:h-8 sm:text-sm"
        />
      )}
      {items && options && query && !items.some(matches) && (
        <p className="text-sm text-muted-foreground">No achievements found.</p>
      )}
      {items && options && (
        <ul className="divide-y">
          {items.map((item, index) => matches(item) && (
            <AchievementRow
              key={item.id}
              item={item}
              position={index}
              name={names[item.id] ?? item.name}
              options={options}
              onName={(name) => setNames((current) => ({ ...current, [item.id]: name }))}
              onSaved={replaceItem}
              onDeleted={(id) => {
                setItems((list) => list?.filter((entry) => entry.id !== id) ?? null)
                setSavedOrder((order) => order.filter((entry) => entry !== id))
              }}
              dragProps={{
                draggable: true,
                className: dragging === item.id ? "opacity-40" : dropTarget === item.id && dragging ? "border-t-2 border-t-primary" : "",
                onDragStart: (event) => { event.dataTransfer.effectAllowed = "move"; setDragging(item.id) },
                onDragOver: (event) => { event.preventDefault(); setDropTarget(item.id) },
                onDragEnd: () => { setDragging(null); setDropTarget(null) },
                onDrop: (event) => { event.preventDefault(); dropOn(item.id); setDragging(null); setDropTarget(null) },
              }}
            />
          ))}
        </ul>
      )}
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {notice && !dirty && <p role="status" className="text-sm text-muted-foreground">{notice}</p>}
      {items && (
        <Button type="button" className="w-full" disabled={!dirty || saving} onClick={() => void saveAll()}>
          {saving ? "Saving..." : "Save"}
        </Button>
      )}
      <details className="rounded-md border">
        <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">Activity</summary>
        <div className="px-3 pb-3">
          <ActivityLookup />
        </div>
      </details>
    </div>
  )
}

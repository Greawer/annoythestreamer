"use client"

import type React from "react"
import { useState, useEffect, useRef, useCallback, useLayoutEffect } from "react"
import { io, type Socket } from "socket.io-client"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { ScrollArea } from "@/components/ui/scroll-area"
import { Badge } from "@/components/ui/badge"
import { FaceMemeArtwork } from "@/components/facememe-artwork"
import { ImageMemeArtwork } from "@/components/imagememe-artwork"
import { ClickerAdminPanel, ClickerDrawer, ClickerPricingPanel } from "@/components/clicker-game"
import { AchievementsAdminPanel } from "@/components/achievements-admin"
import { ACHIEVEMENT_CHECK_EVENT, AchievementToaster, AchievementsDetails } from "@/components/achievements"
import { applySiteTheme, contrastingTextColor } from "@/lib/site-theme"
import { createRequestId, formatPoints } from "@/lib/utils"
import {
  Aperture,
  MessageSquare,
  ImageIcon,
  Mic,
  Volume2,
  Music,
  Users,
  Send,
  Smile,
  Star,
  X,
  Palette,
  Upload,
  Trash2,
  Shield,
  Award,
  BarChart3,
  MousePointerClick,
  SlidersHorizontal,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  Footprints,
  Film,
  Archive,
  Trophy,
} from "lucide-react"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"

function returnToArchive() {
  const destination = new URLSearchParams(window.location.search).get("returnTo")
  if (destination === "/archive" || destination === "/archive/facememe" || destination === "/archive/imagememe") {
    window.location.replace(destination)
  }
}

const naturalNameCollator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" })
const compareNaturalNames = (left: string, right: string) =>
  naturalNameCollator.compare(left, right) || left.localeCompare(right)
type ChatMessage = {
  message: string
  literal_emojis?: string[]
  id?: string
  deleted?: boolean
  badge?: BadgeAsset | null
  mention_ranks?: Record<string, { rank: string; rank_color: string | null }>
} & (
  | { system: true; actor?: string; rainbow?: boolean; user?: never; rank?: never; rank_color?: never }
  | { system?: false; user: string; rank?: string; rank_color?: string | null; actor?: never }
)

type PaidUseResult = {
  status?: string
  code?: string
  message?: string
  points?: number
  normalmeme_archive?: {
    request_id: string
    image: string
    toptext: string
    bottomtext: string
  }

  facememe_archive?: {
    request_id: string
    toptext: string
    bottomtext: string
  }
}

type PendingFaceMemeArchive = {
  request_id: string
  toptext: string
  bottomtext: string
}

type ChatEvent = {
  id: string
  kind: "poll" | "bet"
  question: string
  choices: { id: string; label: string }[]
  multiple_choice: boolean
  status: "active" | "closed" | "settling" | "resolved" | "rolling_back" | "rolled_back"
  expires_at: string
  votes: Record<string, number>
  stakes: Record<string, number>
  my_vote: string[] | null
  my_stake: { choice_id: string; amount: number; state: string } | null
  settlement: { outcome: string; void: boolean; state: string } | null
}

interface ManagedUser {
  username: string
  rank: string
  rank_id: string | null
  staff: boolean | null
  rank_immutable: boolean
  points: number
  chat_timeout_until: string | null
  registered_at: string | null
  message_count: number
  email: string | null
  banned: boolean
  badges: BadgeAsset[]
  visible_badge_id: string | null
}

interface BadgeAsset {
  asset_id: string
  name: string
  file: string
  url: string
}

interface RankOption {
  id: string
  rank: string
  color: string
  staff: boolean | null
  rank_immutable: boolean
}

interface RolePermissions {
  rank_id: string
  staff: boolean | null
  capabilities: Record<string, unknown>
}

interface StreamPointSettings {
  points_per_interval: string
  interval_seconds: string
}

interface PointPricing {
  send_your_chaos: Record<string, number>
  archive: {
    facememe_access: number
    imagememe_access: number
    facememe_download: number
    imagememe_download: number
  }
  catalog: {
    emoji: {
      default: number
      categories: Record<string, number>
      items: Record<string, number>
    }
    theme: {
      default: number
      categories: Record<string, number>
      items: Record<string, number>
    }
    sound: {
      default: number
      categories: Record<string, number>
      items: Record<string, number>
      play_default: number
      play_items: Record<string, number>
    }
    button: {
      press: number
    }
    running_meme: {
      purchase_default: number
      purchase_items: Record<string, number>
      use_default: number
      use_items: Record<string, number>
      random: { purchase: -1; use: number; discount_percent: number; favorite_discount_percent: number }
    }
  }
  proposal_rewards: Record<string, {
    default: number
    exclusive: number
    items: Record<string, number>
  }>
  asset_limits: {
    emoji: { max_px: number; max_px_admin: number }
    sound: { max_length: number; max_length_admin: number }
  }
  obs_rewards: {
    prices: Record<
      | "resize"
      | "flip_horizontal"
      | "flip_vertical"
      | "rotate"
      | "camera_off"
      | "camera_filter"
      | "camera_filter_preset"
      | "camera_filter_custom"
      | "jumpscare"
      | "jumpscare_preset"
      | "jumpscare_custom"
      | "video_show"
      | "video_hide"
      | "video_show_all"
      | "video_hide_all"
      | "mic_filter_preset"
      | "mic_filter_custom"
      | "mic_power",
      number
    >
    duration_seconds: number
    camera_effect_durations: Record<"zoom" | "flip" | "rotate" | "power" | "filter", number>
    mic_effect_durations: Record<"filter" | "off", number>
    minimum_x_ratio: number
    maximum_x_ratio: number
    minimum_y_ratio: number
    maximum_y_ratio: number
    jumpscare_hold_seconds: number
    jumpscare_fade_seconds: number
    jumpscare_use_items: Record<string, number>
  }
}

interface SoundAsset {
  asset_id: string
  name: string
  file: string
  title: string
  display_name: string
  loudness: number
  price: number
  favorite: boolean
  play_cost: number
  url: string
}

interface EmojiAsset {
  asset_id: string
  name: string
  file: string
  price: number
  url: string
}

interface RunningMemePositionDraft {
  display_name: string
  purchase_price: string
  use_price: string
}

interface RunningMemePosition {
  id: string
  display_name: string
  asset_id: string | null
  filename: string
  asset_ref: string | null
  url: string | null
  asset_exists: boolean
  purchase_price: number
  use_price: number
}

interface UsableRunningMeme {
  id: string
  asset_id: string
  name: string
  display_name: string
  asset_ref: string
  url: string
  effective_use_price: number
  favorite: boolean
}

interface RunningMemeRandom {
  id: "random" | "random_favorite"
  available: boolean
  effective_use_price: number
}

function RunningMemeRandomPreview({ items }: { items: UsableRunningMeme[] }) {
  const [index, setIndex] = useState(0)

  useEffect(() => {
    if (items.length < 2) return
    const interval = window.setInterval(() => {
      setIndex((current) => (current + 1) % items.length)
    }, 100)
    return () => window.clearInterval(interval)
  }, [items.length])

  const item = items[index % items.length]
  if (!item) return null

  return (
    <img
      src={item.url}
      alt=""
      aria-hidden="true"
      draggable={false}
      className="h-8 w-8 flex-shrink-0 object-fill"
    />
  )
}

interface ShopAsset {
  asset_id: string
  name: string
  title?: string
  price: number
  owned: boolean
  status: "owned" | "available" | "unavailable"
  loudness?: number
  url: string
  favorite?: boolean
  asset_exists?: boolean
}

interface ThemeOption extends ShopAsset {
  primary_color: string
  panel_color: string
  accent_color: string
  background_image_exists: boolean
  background_opacity: number
  background_image_name: string | null
  is_standard: boolean
  price_overridden?: boolean
}

interface AdminThemeDraft {
  name: string
  primary_color: string
  panel_color: string
  accent_color: string
  price: string
  background_url: string
  background_opacity: string
  background_file: File | null
  remove_background: boolean
}

interface ShopCatalog {
  emoji: ShopAsset[]
  sound: ShopAsset[]
  theme: ThemeOption[]
  running_meme: ShopAsset[]
  obs_rewards: ObsReward[]
  obs_videos: ObsVideo[]
  obs_filter_presets: ObsFilterPreset[]
  obs_mic?: {
    presets: string[]
    semitone_range?: [number, number]
    rewards: {
      id: "mic_filter" | "mic_filter_custom" | "mic_off" | "mic_on"
      price: number
      duration_seconds: number | null
      status: string
    }[]
  }
  jumpscare_presets: JumpscarePreset[]
  button_price: number | null
  proposal_prices?: Record<"emoji" | "sound", {
    default: number
    exclusive: number
    items: Record<string, number>
  }>
}

interface JumpscarePreset {
  name: string
  url: string
  hold_seconds: number
  fade_seconds: number
  use_price: number
  use_price_exception: boolean
  price?: number
}

interface ObsReward {
  id: "resize" | "flip_horizontal" | "flip_vertical" | "rotate" | "camera_off" | "camera_on" | "camera_filter" | "jumpscare" | "video_show" | "video_hide" | "video_show_all" | "video_hide_all"
  title: string
  price: number
  duration_seconds: number | null
  hold_seconds: number | null
  fade_seconds: number | null
  status: "available" | "unavailable"
  minimum_x_ratio: number
  maximum_x_ratio: number
  minimum_y_ratio: number
  maximum_y_ratio: number
  preset_price: number | null
  custom_price: number | null
}

interface ObsFilterParameters {
  gamma: number
  contrast: number
  brightness: number
  saturation: number
  hue_shift: number
  opacity: number
  color: string
  color_add: string
}

interface ObsFilterPreset {
  name: string
  settings: ObsFilterParameters
}

interface ObsVideo {
  slug: string
  display_name: string
  target: ObsCameraItem & { input_kind: string }
  visible?: boolean
  available?: boolean
}

interface ObsCameraItem {
  scene_name: string
  scene_item_id: number
  source_name: string
  input_kind: string
}

interface AdminAsset {
  asset_id: string
  name: string
  file: string
  display_name?: string
  loudness?: number
  price: number
  default_price: number
  price_exception: number | null
  play_default_price?: number
  play_price_exception?: number | null
  url: string
}

interface AdminAssetDraft {
  name: string
  display_name: string
  loudness: string
  price: string
  play_price: string
}

type ProposalDraft = {
  name: string
  sourceUrl: string
  loudness: string
  exclusive: boolean
}

type ShopCategory = "emoji" | "sound" | "theme" | "running_meme" | "button" | "add"

const STANDARD_THEME_ID = "65f0a0000000000000000001"
const DEFAULT_OBS_FILTER_PARAMETERS: ObsFilterParameters = {
  gamma: 0,
  contrast: 0,
  brightness: 0,
  saturation: 0,
  hue_shift: 0,
  opacity: 1,
  color: "#FFFFFF",
  color_add: "#000000",
}

const OBS_FILTER_NUMBER_FIELDS = [
  ["gamma", "Gamma", -3, 3, 0.1],
  ["contrast", "Contrast", -4, 4, 0.1],
  ["brightness", "Brightness", -1, 1, 0.05],
  ["saturation", "Saturation", -1, 5, 0.1],
  ["hue_shift", "Hue Shift", -180, 180, 1],
  ["opacity", "Opacity", 0, 1, 0.05],
] as const

function ObsFilterNumberField({
  label,
  ariaLabel,
  min,
  max,
  step,
  value,
  onChange,
}: {
  label: string
  ariaLabel: string
  min: number
  max: number
  step: number
  value: number
  onChange: (value: number) => void
}) {
  const [text, setText] = useState(String(value))
  useEffect(() => {
    setText((current) => (Number(current) === value ? current : String(value)))
  }, [value])
  return (
    <label className="space-y-1 text-xs">
      <span>{label}</span>
      <Input
        aria-label={ariaLabel}
        type="number"
        min={min}
        max={max}
        step={step}
        value={text}
        className="h-7 text-xs sm:h-8 sm:text-sm"
        onChange={(event) => {
          setText(event.target.value)
          if (Number.isFinite(event.target.valueAsNumber)) onChange(event.target.valueAsNumber)
        }}
        onBlur={() => {
          if (!Number.isFinite(Number(text)) || text.trim() === "") {
            setText(String(value))
            return
          }
          const clamped = Math.min(max, Math.max(min, Number(text)))
          if (clamped !== Number(text)) {
            setText(String(clamped))
            onChange(clamped)
          }
        }}
      />
    </label>
  )
}

function ObsFilterFields({
  value,
  onChange,
  ariaPrefix,
  showRanges = true,
}: {
  value: ObsFilterParameters
  onChange: (value: ObsFilterParameters) => void
  ariaPrefix: string
  showRanges?: boolean
}) {
  return (
    <div className="grid grid-cols-2 gap-2">
      {OBS_FILTER_NUMBER_FIELDS.map(([field, label, min, max, step]) => (
        <ObsFilterNumberField
          key={field}
          label={showRanges ? `${label} (${min}–${max})` : label}
          ariaLabel={`${ariaPrefix} ${label}`}
          min={min}
          max={max}
          step={step}
          value={value[field]}
          onChange={(next) => onChange({ ...value, [field]: next })}
        />
      ))}
      {([
        ["color", "Color Multiply"],
        ["color_add", "Color Add"],
      ] as const).map(([field, label]) => (
        <label key={field} className="space-y-1 text-xs">
          <span>{label}</span>
          <Input
            aria-label={`${ariaPrefix} ${label}`}
            type="color"
            value={value[field]}
            className="h-7 p-1 sm:h-8"
            onChange={(event) => onChange({ ...value, [field]: event.target.value })}
          />
        </label>
      ))}
    </div>
  )
}

function renderObsFilterPreview(
  canvas: HTMLCanvasElement,
  image: HTMLImageElement,
  settings: ObsFilterParameters,
) {
  const width = Math.min(image.naturalWidth, 720)
  const height = Math.round(image.naturalHeight * width / image.naturalWidth)
  canvas.width = width
  canvas.height = height
  const context = canvas.getContext("2d", { willReadFrequently: true })
  if (!context) throw new Error("Canvas is unavailable.")
  context.drawImage(image, 0, 0, width, height)
  const pixels = context.getImageData(0, 0, width, height)
  const srgbToLinear = (value: number) =>
    value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4
  const linearToSrgb = (value: number) => {
    const clamped = Math.min(1, Math.max(0, value))
    return clamped <= 0.0031308 ? clamped * 12.92 : 1.055 * clamped ** (1 / 2.4) - 0.055
  }
  const parseColor = (value: string) =>
    (value.match(/[0-9a-f]{2}/gi) ?? ["ff", "ff", "ff"]).map((part) => srgbToLinear(parseInt(part, 16) / 255))
  const multiply = parseColor(settings.color)
  const add = parseColor(settings.color_add)

  // Mirrors OBS's Color Correction filter: gamma first, then the combined
  // contrast, brightness, saturation, hue and colour matrix, in linear light.
  const gammaExponent = settings.gamma < 0 ? -settings.gamma + 1 : 1 / (settings.gamma + 1)
  const contrast = settings.contrast < 0 ? 1 / (1 - settings.contrast) : settings.contrast + 1
  const saturation = settings.saturation + 1
  const halfAngle = 0.5 * (settings.hue_shift * Math.PI / 180)
  const quaternion = 0.57735 * Math.sin(halfAngle)
  const quaternionW = Math.cos(halfAngle)
  const square = quaternion * quaternion
  const hueA = square + quaternion * quaternionW
  const hueB = square - quaternion * quaternionW
  const hueDiagonal = 1 - 4 * square
  const hueMatrix = [
    [hueDiagonal, 2 * hueB, 2 * hueA],
    [2 * hueA, hueDiagonal, 2 * hueB],
    [2 * hueB, 2 * hueA, hueDiagonal],
  ]
  const weights = [0.299, 0.587, 0.114]
  const saturationMatrix = weights.map((weight, row) => weights.map((_, column) =>
    (1 - saturation) * weights[row] + (row === column ? saturation : 0),
  ))
  // Rows act on the colour channels; the fourth row is the constant term.
  const multiplyMatrices = (left: number[][], right: number[][]) =>
    left.map((row) => right[0].map((_, column) =>
      row.reduce((total, value, index) => total + value * right[index][column], 0),
    ))
  const contrastMatrix = [
    [contrast, 0, 0, 0],
    [0, contrast, 0, 0],
    [0, 0, contrast, 0],
    [0, 0, 0, 1],
  ]
  const brightnessMatrix = [
    [1, 0, 0, 0],
    [0, 1, 0, 0],
    [0, 0, 1, 0],
    [settings.brightness, settings.brightness, settings.brightness, 1],
  ]
  const toFourByFour = (matrix: number[][], opacity = 1) => [
    [...matrix[0], 0],
    [...matrix[1], 0],
    [...matrix[2], 0],
    [0, 0, 0, opacity],
  ]
  const colorMatrix = [
    [multiply[0], 0, 0, 0],
    [0, multiply[1], 0, 0],
    [0, 0, multiply[2], 0],
    [add[0], add[1], add[2], 1],
  ]
  const finalMatrix = [
    contrastMatrix,
    brightnessMatrix,
    toFourByFour(saturationMatrix),
    toFourByFour(hueMatrix, settings.opacity),
    colorMatrix,
  ].reduce((product, matrix) => multiplyMatrices(product, matrix))

  for (let index = 0; index < pixels.data.length; index += 4) {
    const input = [0, 1, 2].map((channel) => srgbToLinear(pixels.data[index + channel] / 255) ** gammaExponent)
    const output = [0, 1, 2].map((column) =>
      input[0] * finalMatrix[0][column]
      + input[1] * finalMatrix[1][column]
      + input[2] * finalMatrix[2][column]
      + finalMatrix[3][column],
    )
    for (let channel = 0; channel < 3; channel += 1) {
      pixels.data[index + channel] = Math.round(linearToSrgb(output[channel]) * 255)
    }
    const alpha = input[0] * finalMatrix[0][3]
      + input[1] * finalMatrix[1][3]
      + input[2] * finalMatrix[2][3]
      + finalMatrix[3][3]
    pixels.data[index + 3] = Math.round(pixels.data[index + 3] * Math.min(1, Math.max(0, alpha)))
  }
  context.putImageData(pixels, 0, 0)
}

const STANDARD_THEME: ThemeOption = {
  asset_id: STANDARD_THEME_ID,
  name: "Streamerling",
  title: "Streamerling",
  price: 0,
  owned: true,
  status: "owned",
  primary_color: "#000000",
  panel_color: "#171717",
  accent_color: "#f9a8d4",
  background_image_exists: false,
  background_opacity: 0,
  background_image_name: null,
  is_standard: true,
  url: "",
}

const MEME_PRICING_ACTIONS = [
  { key: "facemememe", label: "Face Meme" },
  { key: "normalmeme", label: "Image Meme" },
] as const

const ARCHIVE_PRICING_FIELDS = [
  { key: "facememe_access", label: "Face Meme archive access" },
  { key: "imagememe_access", label: "Image Meme archive access" },
  { key: "facememe_download", label: "Face Meme archive download" },
  { key: "imagememe_download", label: "Image Meme archive download" },
] as const

function isValidPointBalance(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0
}

function parsePointPrice(value: string): number | null {
  const normalized = value.trim()
  if (!/^(?:-1|\d+)$/.test(normalized)) return null
  const price = Number(normalized)
  return Number.isSafeInteger(price) && price >= -1 ? price : null
}

function formatBanUntil(value: string) {
  const date = new Date(value)
  if (!Number.isFinite(date.getTime())) return "Unknown"
  const parts = new Intl.DateTimeFormat("en-GB", {
    day: "2-digit",
    month: "2-digit",
    year: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  }).formatToParts(date)
  const part = (type: Intl.DateTimeFormatPartTypes) =>
    parts.find((item) => item.type === type)?.value ?? ""
  return `${part("day")}.${part("month")}.${part("year")} ${part("hour")}:${part("minute")}:${part("second")}`
}

export default function AnnoyTheStreamer() {
  const [isChatOnly, setIsChatOnly] = useState(false)
  const [chatPopoutBlocked, setChatPopoutBlocked] = useState(false)
  const [username, setUsername] = useState<string>("")
  const [sessionRestored, setSessionRestored] = useState(false)
  const [usernameInput, setUsernameInput] = useState("")
  const [emailInput, setEmailInput] = useState("")
  const [passwordInput, setPasswordInput] = useState("")
  const [passwordConfirmation, setPasswordConfirmation] = useState("")
  const [registrationUsername, setRegistrationUsername] = useState("")
  const [registrationPassword, setRegistrationPassword] = useState("")
  const [showRegistrationForm, setShowRegistrationForm] = useState(false)
  const [passwordResetMode, setPasswordResetMode] = useState(false)
  const [passwordResetUsername, setPasswordResetUsername] = useState("")
  const [passwordResetToken, setPasswordResetToken] = useState("")
  const [passwordResetAccount, setPasswordResetAccount] = useState<{
    username: string
    recoveryType: "password" | "email"
  } | null>(null)
  const [resetPasswordInput, setResetPasswordInput] = useState("")
  const [resetPasswordConfirmation, setResetPasswordConfirmation] = useState("")
  const [resetEmailInput, setResetEmailInput] = useState("")
  const [authError, setAuthError] = useState("")
  const [logoutError, setLogoutError] = useState("")
  const [isLoggingOut, setIsLoggingOut] = useState(false)
  const [currentRank, setCurrentRank] = useState("User")
  const [currentPermissions, setCurrentPermissions] = useState<RolePermissions | null>(null)
  const [currentPoints, setCurrentPoints] = useState<number | null>(null)
  const [pointAnimations, setPointAnimations] = useState<Array<{ id: number; amount: number }>>([])
  const [usageCosts, setUsageCosts] = useState<Record<string, number>>({})
  const [actionError, setActionError] = useState("")
  const [pointsLoading, setPointsLoading] = useState(true)
  const [pointsError, setPointsError] = useState(false)
  const [adminView, setAdminView] = useState<"users" | "admin" | "polls" | "pricing" | "obs" | "video" | "running-memes" | "soundboard" | "emoji" | "themes" | "badges" | "filters" | "jumpscares" | "clicker" | "achievements" | "overlay">("users")
  const [lookupUsername, setLookupUsername] = useState("")
  const [managedUser, setManagedUser] = useState<ManagedUser | null>(null)
  const [adminBadges, setAdminBadges] = useState<BadgeAsset[]>([])
  const [adminBadgeName, setAdminBadgeName] = useState("")
  const [adminBadgeFile, setAdminBadgeFile] = useState<File | null>(null)
  const [adminBadgeUrl, setAdminBadgeUrl] = useState("")
  const [adminBadgeDrafts, setAdminBadgeDrafts] = useState<Record<string, { name: string }>>({})
  const [adminBadgeReplacementFiles, setAdminBadgeReplacementFiles] = useState<Record<string, File | null>>({})
  const [adminBadgeReplacementUrls, setAdminBadgeReplacementUrls] = useState<Record<string, string>>({})
  const [adminBadgeError, setAdminBadgeError] = useState("")
  const [adminBadgeNotice, setAdminBadgeNotice] = useState("")
  const [adminBadgeSaving, setAdminBadgeSaving] = useState(false)
  const [adminBadgeLookup, setAdminBadgeLookup] = useState("")
  const [selectedAdminBadgeId, setSelectedAdminBadgeId] = useState<string | null>(null)
  const adminBadgeManageRef = useRef<HTMLElement | null>(null)
  const [adminBadgeGrantName, setAdminBadgeGrantName] = useState("")
  const [adminBadgeGranting, setAdminBadgeGranting] = useState(false)
  const [showUserInfoPanel, setShowUserInfoPanel] = useState(false)
  const userInfoPanelBodyRef = useRef<HTMLDivElement>(null)
  const onlineUsersScrollRef = useRef<HTMLDivElement>(null)
  const userInfoPanelRef = useRef({ open: false, username: "" })
  const [userInfo, setUserInfo] = useState<ManagedUser | null>(null)
  const managedUserRef = useRef<ManagedUser | null>(null)
  const [userInfoLoading, setUserInfoLoading] = useState(false)
  const [userInfoError, setUserInfoError] = useState("")
  const [userBadgeSelection, setUserBadgeSelection] = useState("")
  const [userBadgeSaving, setUserBadgeSaving] = useState(false)
  const [userRecoveryToken, setUserRecoveryToken] = useState("")
  const [userRecoveryError, setUserRecoveryError] = useState("")
  const [userRecoveryNotice, setUserRecoveryNotice] = useState("")
  const [userRecoveryCopyNotice, setUserRecoveryCopyNotice] = useState("")
  useLayoutEffect(() => {
    const card = userInfoPanelBodyRef.current?.closest<HTMLElement>("[data-user-info-panel]")
    const body = userInfoPanelBodyRef.current
    if (!card || !body) return

    const desktop = window.matchMedia("(orientation: landscape)").matches
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches
    const content = body.querySelector<HTMLElement>("[data-user-info-content]")
    if (content) content.style.overflowY = "hidden"
    let animationTimeout = 0

    if (showUserInfoPanel) {
      const closedCardHeight = Math.max(
        0,
        card.getBoundingClientRect().height - body.getBoundingClientRect().height,
      )
      const maxHeight = Number.parseFloat(getComputedStyle(card).maxHeight)
      const targetCardHeight = desktop
        ? Math.max(closedCardHeight, Math.min(375, Number.isFinite(maxHeight) ? maxHeight : 375))
        : closedCardHeight + (body.querySelector<HTMLElement>("[data-user-info-content]")?.scrollHeight ?? 0)
      const targetBodyHeight = targetCardHeight - closedCardHeight

      card.style.height = `${closedCardHeight}px`
      body.style.height = "0px"
      void card.offsetHeight

      if (reducedMotion) {
        card.style.height = desktop ? `${targetCardHeight}px` : "auto"
        body.style.height = desktop ? `${targetBodyHeight}px` : "auto"
        if (content) content.style.overflowY = "auto"
      } else {
        animationTimeout = window.setTimeout(() => {
          card.style.height = `${targetCardHeight}px`
          body.style.height = `${targetBodyHeight}px`
        }, 16)
      }
    } else {
      const currentCardHeight = card.getBoundingClientRect().height
      const currentBodyHeight = body.getBoundingClientRect().height
      const closedCardHeight = Math.max(0, currentCardHeight - currentBodyHeight)

      card.style.height = `${currentCardHeight}px`
      body.style.height = `${currentBodyHeight}px`
      void card.offsetHeight

      if (reducedMotion) {
        card.style.height = "auto"
        body.style.height = "0px"
        if (content) content.style.overflowY = "auto"
      } else {
        animationTimeout = window.setTimeout(() => {
          card.style.height = `${closedCardHeight}px`
          body.style.height = "0px"
        }, 16)
      }
    }

    return () => window.clearTimeout(animationTimeout)
  }, [showUserInfoPanel])
  const [currentModerationStatus, setCurrentModerationStatus] = useState<{
    chat_timeout_until: string | null
  } | null>(null)
  const [timeoutClock, setTimeoutClock] = useState(() => Date.now())
  const [rankOptions, setRankOptions] = useState<RankOption[]>([])
  const [rankSelection, setRankSelection] = useState("")
  const [pointsAdjustment, setPointsAdjustment] = useState("")
  const [timeoutDurationSeconds, setTimeoutDurationSeconds] = useState("")
  const [adminError, setAdminError] = useState("")
  const [adminNotice, setAdminNotice] = useState("")
  const [runningMemeSpeedNotice, setRunningMemeSpeedNotice] = useState("")
  const [memeArchiveBackfillRunning, setMemeArchiveBackfillRunning] = useState(false)
  const [memeArchiveBackfillNotice, setMemeArchiveBackfillNotice] = useState("")
  const [confirmingPasswordReset, setConfirmingPasswordReset] = useState(false)
  const [confirmingEmailReset, setConfirmingEmailReset] = useState(false)
  const [adminIssuedRecoveryToken, setAdminIssuedRecoveryToken] = useState("")
  const [adminRecoveryCopyNotice, setAdminRecoveryCopyNotice] = useState("")
  const [pointPricing, setPointPricing] = useState<PointPricing | null>(null)
  const [obsDurationDrafts, setObsDurationDrafts] = useState<Record<string, string>>({})
  const [obsResetError, setObsResetError] = useState("")
  const [obsResetNotice, setObsResetNotice] = useState("")
  const [overlays, setOverlays] = useState<{ id: string; name: string; frame_id: string | null; frame_name: string | null; base_url: string; rendered_url: string }[]>([])
  const [overlayFrames, setOverlayFrames] = useState<{ id: string; name: string; url: string; used_by: number }[]>([])
  const [activeOverlayId, setActiveOverlayId] = useState<string | null>(null)
  const [selectedOverlayId, setSelectedOverlayId] = useState("")
  const [overlayName, setOverlayName] = useState("")
  const [overlayBaseFile, setOverlayBaseFile] = useState<File | null>(null)
  const [overlayFrameId, setOverlayFrameId] = useState("")
  const [overlayEditing, setOverlayEditing] = useState<{ kind: "overlay" | "frame"; id: string } | null>(null)
  const [overlayEditName, setOverlayEditName] = useState("")
  const [overlayManageKind, setOverlayManageKind] = useState<"overlay" | "frame">("overlay")
  const [overlayManageLookup, setOverlayManageLookup] = useState("")
  const [overlayManageError, setOverlayManageError] = useState("")
  const [selectedFrameId, setSelectedFrameId] = useState("")
  const [frameName, setFrameName] = useState("")
  const [frameFile, setFrameFile] = useState<File | null>(null)
  const [overlayBaseUrl, setOverlayBaseUrl] = useState("")
  const [frameUrl, setFrameUrl] = useState("")
  const [overlaySaving, setOverlaySaving] = useState(false)
  const [overlayError, setOverlayError] = useState("")
  const [overlayNotice, setOverlayNotice] = useState("")
  const [obsMicSources, setObsMicSources] = useState<string[]>([])
  const [obsMicSource, setObsMicSource] = useState("")
  const [obsMicLoading, setObsMicLoading] = useState(false)
  const [obsMicSaving, setObsMicSaving] = useState(false)
  const [obsMicError, setObsMicError] = useState("")
  const [obsMicNotice, setObsMicNotice] = useState("")
  const [editedCatalogPrices, setEditedCatalogPrices] = useState<Record<string, string>>({})
  const [pricingLoading, setPricingLoading] = useState(false)
  const [pricingSaving, setPricingSaving] = useState(false)
  const [pricingError, setPricingError] = useState("")
  const [pricingNotice, setPricingNotice] = useState("")
  const [obsCameras, setObsCameras] = useState<ObsCameraItem[]>([])
  const [obsTargetKey, setObsTargetKey] = useState("")
  const [obsTargetLoading, setObsTargetLoading] = useState(false)
  const [obsTargetSaving, setObsTargetSaving] = useState(false)
  const [obsTargetError, setObsTargetError] = useState("")
  const [obsTargetNotice, setObsTargetNotice] = useState("")
  const [obsVideos, setObsVideos] = useState<ObsVideo[]>([])
  const [obsVideoName, setObsVideoName] = useState("")
  const [obsVideoLoading, setObsVideoLoading] = useState(false)
  const [obsVideoSaving, setObsVideoSaving] = useState(false)
  const [obsVideoError, setObsVideoError] = useState("")
  const [obsVideoNotice, setObsVideoNotice] = useState("")
  const [obsFilterPresets, setObsFilterPresets] = useState<ObsFilterPreset[]>([])
  const [obsFilterPresetName, setObsFilterPresetName] = useState("")
  const [obsFilterDraft, setObsFilterDraft] = useState<ObsFilterParameters>(DEFAULT_OBS_FILTER_PARAMETERS)
  const [obsFilterSaving, setObsFilterSaving] = useState(false)
  const [obsFilterError, setObsFilterError] = useState("")
  const [obsFilterNotice, setObsFilterNotice] = useState("")
  const [obsFilterLookup, setObsFilterLookup] = useState("")
  const [selectedObsFilterName, setSelectedObsFilterName] = useState<string | null>(null)
  const [obsFilterEditName, setObsFilterEditName] = useState("")
  const [obsFilterEditDraft, setObsFilterEditDraft] = useState<ObsFilterParameters>(DEFAULT_OBS_FILTER_PARAMETERS)
  const [obsFilterManageError, setObsFilterManageError] = useState("")
  const [obsFilterMode, setObsFilterMode] = useState<"preset" | "manual">("preset")
  const [selectedObsFilterPreset, setSelectedObsFilterPreset] = useState("Default")
  const [obsFilterManual, setObsFilterManual] = useState<ObsFilterParameters>(DEFAULT_OBS_FILTER_PARAMETERS)
  const [obsFilterPreviewError, setObsFilterPreviewError] = useState("")
  const [obsFilterPreviewCanvas, setObsFilterPreviewCanvas] = useState<HTMLCanvasElement | null>(null)
  const [newEmojiItem, setNewEmojiItem] = useState("")
  const [newEmojiItemPrice, setNewEmojiItemPrice] = useState("")
  const [newSoundItem, setNewSoundItem] = useState("")
  const [newSoundItemPrice, setNewSoundItemPrice] = useState("")
  const [newThemeItem, setNewThemeItem] = useState("")
  const [newThemeItemPrice, setNewThemeItemPrice] = useState("")
  const [newSoundPlayItem, setNewSoundPlayItem] = useState("")
  const [newSoundPlayItemPrice, setNewSoundPlayItemPrice] = useState("")
  const [runningMemePositions, setRunningMemePositions] = useState<RunningMemePosition[]>([])
  const [runningMemePositionDrafts, setRunningMemePositionDrafts] = useState<Record<string, RunningMemePositionDraft>>({})
  const [runningMemeFile, setRunningMemeFile] = useState<File | null>(null)
  const runningMemeFileInputRef = useRef<HTMLInputElement>(null)
  const [runningMemeUrl, setRunningMemeUrl] = useState("")
  const [runningMemeDisplayName, setRunningMemeDisplayName] = useState("")
  const [runningMemePurchasePrice, setRunningMemePurchasePrice] = useState("")
  const [runningMemeUsePrice, setRunningMemeUsePrice] = useState("")
  const [runningMemeLookup, setRunningMemeLookup] = useState("")
  const [selectedRunningMemeId, setSelectedRunningMemeId] = useState<string | null>(null)
  const [runningMemeLoading, setRunningMemeLoading] = useState(false)
  const [runningMemeSaving, setRunningMemeSaving] = useState(false)
  const [runningMemeError, setRunningMemeError] = useState("")
  const [runningMemeNotice, setRunningMemeNotice] = useState("")
  const [adminSounds, setAdminSounds] = useState<AdminAsset[]>([])
  const [adminEmojis, setAdminEmojis] = useState<AdminAsset[]>([])
  const [adminAssetDrafts, setAdminAssetDrafts] = useState<Record<string, AdminAssetDraft>>({})
  const [adminSoundFile, setAdminSoundFile] = useState<File | null>(null)
  const [adminSoundUrl, setAdminSoundUrl] = useState("")
  const [adminSoundName, setAdminSoundName] = useState("")
  const [adminSoundLoudness, setAdminSoundLoudness] = useState("")
  const [adminSoundPrice, setAdminSoundPrice] = useState("")
  const [adminSoundPlayPrice, setAdminSoundPlayPrice] = useState("")
  const [adminEmojiFile, setAdminEmojiFile] = useState<File | null>(null)
  const [adminEmojiUrl, setAdminEmojiUrl] = useState("")
  const [adminEmojiName, setAdminEmojiName] = useState("")
  const [adminEmojiPrice, setAdminEmojiPrice] = useState("")
  const [adminAssetsLoading, setAdminAssetsLoading] = useState(false)
  const [adminAssetSaving, setAdminAssetSaving] = useState(false)
  const [adminAssetDefaultPrices, setAdminAssetDefaultPrices] = useState<Record<"sound" | "emoji", number | null>>({
    sound: 100,
    emoji: 100,
  })
  const [adminAssetUploadErrors, setAdminAssetUploadErrors] = useState<Record<"sound" | "emoji", string>>({
    sound: "",
    emoji: "",
  })
  const [adminAssetManageErrors, setAdminAssetManageErrors] = useState<Record<"sound" | "emoji", string>>({
    sound: "",
    emoji: "",
  })
  const [adminAssetLookup, setAdminAssetLookup] = useState<Record<"sound" | "emoji", string>>({
    sound: "",
    emoji: "",
  })
  const [selectedAdminAsset, setSelectedAdminAsset] = useState<Record<"sound" | "emoji", string | null>>({
    sound: null,
    emoji: null,
  })
  const [shopCategory, setShopCategory] = useState<ShopCategory>("emoji")
  const [themeOptions, setThemeOptions] = useState<ThemeOption[]>([STANDARD_THEME])
  const [activeThemeId, setActiveThemeId] = useState(STANDARD_THEME_ID)
  const [savedThemeId, setSavedThemeId] = useState(STANDARD_THEME_ID)
  const [themePickerOpen, setThemePickerOpen] = useState(false)
  const [themeSaving, setThemeSaving] = useState(false)
  const [themeError, setThemeError] = useState("")
  const [adminThemes, setAdminThemes] = useState<ThemeOption[]>([])
  const [adminThemeName, setAdminThemeName] = useState("")
  const [adminThemePrimary, setAdminThemePrimary] = useState("#000000")
  const [adminThemePanel, setAdminThemePanel] = useState("#171717")
  const [adminThemeAccent, setAdminThemeAccent] = useState("#f9a8d4")
  const [adminThemePrice, setAdminThemePrice] = useState("")
  const [adminThemeBackgroundUrl, setAdminThemeBackgroundUrl] = useState("")
  const [adminThemeBackgroundFile, setAdminThemeBackgroundFile] = useState<File | null>(null)
  const adminThemeBackgroundInputRef = useRef<HTMLInputElement>(null)
  const [adminThemeBackgroundOpacity, setAdminThemeBackgroundOpacity] = useState("")
  const [adminThemeSaving, setAdminThemeSaving] = useState(false)
  const [adminThemeCreateError, setAdminThemeCreateError] = useState("")
  const [adminThemeManageError, setAdminThemeManageError] = useState("")
  const [adminThemeCreateNotice, setAdminThemeCreateNotice] = useState("")
  const [adminThemeManageNotice, setAdminThemeManageNotice] = useState("")
  const [adminThemeLookup, setAdminThemeLookup] = useState("")
  const [selectedAdminThemeId, setSelectedAdminThemeId] = useState<string | null>(null)
  const [adminThemeDrafts, setAdminThemeDrafts] = useState<Record<string, AdminThemeDraft>>({})
  const [adminThemePreview, setAdminThemePreview] = useState<ThemeOption | null>(null)
  const themePreviewGeneration = useRef(0)
  const [shopThemePreview, setShopThemePreview] = useState<ThemeOption | null>(null)
  const [proposalDrafts, setProposalDrafts] = useState<Record<"emoji" | "sound", ProposalDraft>>({
    emoji: { name: "", sourceUrl: "", loudness: "", exclusive: false },
    sound: { name: "", sourceUrl: "", loudness: "", exclusive: false },
  })
  const [proposalFiles, setProposalFiles] = useState<Record<"emoji" | "sound", File | null>>({
    emoji: null,
    sound: null,
  })
  const [proposalSaving, setProposalSaving] = useState<"emoji" | "sound" | null>(null)
  const [emojiShopSearch, setEmojiShopSearch] = useState("")
  const [soundShopSearch, setSoundShopSearch] = useState("")
  const [themeShopSearch, setThemeShopSearch] = useState("")
  const [runningMemeShopSearch, setRunningMemeShopSearch] = useState("")
  const [obsCameraAction, setObsCameraAction] = useState<"zoom" | "flip" | "rotate" | "power" | "filter">("zoom")
  const [obsDevice, setObsDevice] = useState<"camera" | "microphone">("camera")
  const [obsMicAction, setObsMicAction] = useState<"effect" | "power">("effect")
  const [obsMicFilterMode, setObsMicFilterMode] = useState<"preset" | "manual">("preset")
  const [obsMicPreset, setObsMicPreset] = useState("Default")
  const [obsMicSemitones, setObsMicSemitones] = useState(0)
  const [obsMicMuted, setObsMicMuted] = useState<boolean | null>(null)
  const [obsZoomAxis, setObsZoomAxis] = useState<"x" | "y">("x")
  const [obsZoomRatio, setObsZoomRatio] = useState("2.0")
  const [obsFlipDirection, setObsFlipDirection] = useState<"horizontal" | "vertical">("horizontal")
  const [obsCameraEnabled, setObsCameraEnabled] = useState<boolean | null>(null)
  const [obsRotationDegrees, setObsRotationDegrees] = useState("90")
  const [selectedObsVideoSlug, setSelectedObsVideoSlug] = useState("")
  const [obsRewardError, setObsRewardError] = useState("")
  const [jumpscarePhotoUrl, setJumpscarePhotoUrl] = useState("")
  const [jumpscarePhotoFile, setJumpscarePhotoFile] = useState<File | null>(null)
  const [jumpscarePhotoBlob, setJumpscarePhotoBlob] = useState<Blob | null>(null)
  const [jumpscarePhotoPreviewUrl, setJumpscarePhotoPreviewUrl] = useState<string | null>(null)
  const [jumpscarePhotoPreviewLoading, setJumpscarePhotoPreviewLoading] = useState(false)
  const [jumpscarePhotoPreviewError, setJumpscarePhotoPreviewError] = useState("")
  const jumpscarePhotoInputRef = useRef<HTMLInputElement>(null)
  const [jumpscareMode, setJumpscareMode] = useState<"select" | "custom">("select")
  const [selectedJumpscarePreset, setSelectedJumpscarePreset] = useState("")
  const pendingJumpscarePurchases = useRef(0)
  const [jumpscarePresets, setJumpscarePresets] = useState<JumpscarePreset[]>([])
  const [jumpscarePresetName, setJumpscarePresetName] = useState("")
  const [jumpscarePresetUrl, setJumpscarePresetUrl] = useState("")
  const [jumpscarePresetFile, setJumpscarePresetFile] = useState<File | null>(null)
  const jumpscarePresetFileRef = useRef<HTMLInputElement>(null)
  const [jumpscarePresetLoading, setJumpscarePresetLoading] = useState(false)
  const [jumpscarePresetSaving, setJumpscarePresetSaving] = useState(false)
  const [jumpscarePresetError, setJumpscarePresetError] = useState("")
  const [jumpscarePresetNotice, setJumpscarePresetNotice] = useState("")
  const [jumpscarePresetLookup, setJumpscarePresetLookup] = useState("")
  const [selectedJumpscarePresetName, setSelectedJumpscarePresetName] = useState<string | null>(null)
  const [jumpscarePresetEditName, setJumpscarePresetEditName] = useState("")
  const [jumpscarePresetEditUrl, setJumpscarePresetEditUrl] = useState("")
  const [jumpscarePresetEditFile, setJumpscarePresetEditFile] = useState<File | null>(null)
  const jumpscarePresetEditFileRef = useRef<HTMLInputElement>(null)
  const [jumpscarePresetManageError, setJumpscarePresetManageError] = useState("")
  const [jumpscarePresetHold, setJumpscarePresetHold] = useState("")
  const [jumpscarePresetFade, setJumpscarePresetFade] = useState("")
  const [jumpscarePresetUsePrice, setJumpscarePresetUsePrice] = useState("")
  const [jumpscarePresetEditHold, setJumpscarePresetEditHold] = useState("")
  const [jumpscarePresetEditFade, setJumpscarePresetEditFade] = useState("")
  const [jumpscarePresetEditUsePrice, setJumpscarePresetEditUsePrice] = useState("")
  const [newJumpscareUseItem, setNewJumpscareUseItem] = useState("")
  const [newJumpscareUseItemPrice, setNewJumpscareUseItemPrice] = useState("")
  const [runningMemeSearch, setRunningMemeSearch] = useState("")
  const [shopAssets, setShopAssets] = useState<ShopCatalog>({
    emoji: [],
    sound: [],
    theme: [],
    running_meme: [],
    obs_rewards: [],
    obs_videos: [],
    obs_filter_presets: [],
    jumpscare_presets: [],
    button_price: null,
  })
  const [shopProposalPrices, setShopProposalPrices] = useState<NonNullable<ShopCatalog["proposal_prices"]> | null>(null)
  const [shopLoading, setShopLoading] = useState(false)
  const [shopError, setShopError] = useState("")
  const [shopNotice, setShopNotice] = useState("")
  const [purchasingAssetId, setPurchasingAssetId] = useState<string | null>(null)
  const [buttonPressing, setButtonPressing] = useState(false)
  const [usableRunningMemes, setUsableRunningMemes] = useState<UsableRunningMeme[]>([])
  const [runningMemeRandom, setRunningMemeRandom] = useState<RunningMemeRandom>({
    id: "random",
    available: false,
    effective_use_price: -1,
  })
  const [runningMemeRandomFavorite, setRunningMemeRandomFavorite] = useState<RunningMemeRandom>({
    id: "random_favorite",
    available: false,
    effective_use_price: -1,
  })
  const [runningMemeLoadError, setRunningMemeLoadError] = useState("")

  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([])
  const [chatEvents, setChatEvents] = useState<ChatEvent[]>([])
  const [previousBetSettlement, setPreviousBetSettlement] = useState<ChatEvent | null>(null)
  const [selectedChatEventId, setSelectedChatEventId] = useState<string | null>(null)
  const [chatEventCollapsed, setChatEventCollapsed] = useState(false)
  const [chatEventError, setChatEventError] = useState("")
  const [chatEventInteractionError, setChatEventInteractionError] = useState("")
  const [chatEventNotice, setChatEventNotice] = useState("")
  const [chatEventStakeAmount, setChatEventStakeAmount] = useState("10")
  const [chatEventSelectedVoteChoices, setChatEventSelectedVoteChoices] = useState<Record<string, string[]>>({})
  const [chatEventKind, setChatEventKind] = useState<"poll" | "bet">("poll")
  const [chatEventMultipleChoice, setChatEventMultipleChoice] = useState(false)
  const [chatEventQuestion, setChatEventQuestion] = useState("")
  const [chatEventChoices, setChatEventChoices] = useState("Yes\nNo")
  const [chatEventDuration, setChatEventDuration] = useState("60")
  const [chatEventSaving, setChatEventSaving] = useState(false)
  const chatStakeRequestIdsRef = useRef<Record<string, string>>({})
  const [hoveredChatMessage, setHoveredChatMessage] = useState<number | null>(null)
  const [mobileSelectedChatMessageId, setMobileSelectedChatMessageId] = useState<string | null>(null)
  const [chatInput, setChatInput] = useState("")
  const [chatError, setChatError] = useState("")
  const [onlineUsers, setOnlineUsers] = useState<string[]>([])
  const [onlineUserRanks, setOnlineUserRanks] = useState<Record<string, { rank: string; rank_color: string | null }>>({})
  const [showEmojiPanel, setShowEmojiPanel] = useState(false)
  const [emojiUrls, setEmojiUrls] = useState<Record<string, string>>({})
  const [usableEmojis, setUsableEmojis] = useState<EmojiAsset[]>([])
  const [assetListsLoading, setAssetListsLoading] = useState(false)
  const [sounds, setSounds] = useState<SoundAsset[]>([])
  const [assetLoadError, setAssetLoadError] = useState("")
  const [soundSearch, setSoundSearch] = useState("");
  const [activeTab, setActiveTab] = useState("facememe")
  const cameraPowerPurchasePending = Boolean(
    purchasingAssetId?.startsWith("obs:camera_off:")
    || purchasingAssetId?.startsWith("obs:camera_on:"),
  )

  useEffect(() => {
    if (!username || activeTab !== "obs_rewards" || obsCameraAction !== "power") {
      setObsCameraEnabled(null)
      return
    }

    let cancelled = false
    const refreshCameraState = async () => {
      try {
        const response = await fetch("/api/shop/obs/camera-state", { cache: "no-store" })
        const result = await response.json()
        if (!response.ok || typeof result.enabled !== "boolean") {
          if (!cancelled && !cameraPowerPurchasePending) setObsCameraEnabled(null)
          return
        }
        if (!cancelled && !cameraPowerPurchasePending) setObsCameraEnabled(result.enabled)
      } catch {
        if (!cancelled && !cameraPowerPurchasePending) setObsCameraEnabled(null)
      }
    }

    void refreshCameraState()
    const interval = window.setInterval(() => void refreshCameraState(), 5000)
    return () => {
      cancelled = true
      window.clearInterval(interval)
    }
  }, [activeTab, cameraPowerPurchasePending, obsCameraAction, username])

  const micPowerPurchasePending = Boolean(
    purchasingAssetId?.startsWith("obs-mic:mic_off:")
    || purchasingAssetId?.startsWith("obs-mic:mic_on:"),
  )
  useEffect(() => {
    if (!username || activeTab !== "obs_rewards" || obsDevice !== "microphone" || obsMicAction !== "power") {
      setObsMicMuted(null)
      return
    }
    let cancelled = false
    const refreshMicState = async () => {
      try {
        const response = await fetch("/api/shop/obs/mic-state", { cache: "no-store" })
        const result = await response.json()
        if (cancelled || micPowerPurchasePending) return
        setObsMicMuted(response.ok && typeof result.muted === "boolean" ? result.muted : null)
      } catch {
        if (!cancelled && !micPowerPurchasePending) setObsMicMuted(null)
      }
    }
    void refreshMicState()
    const interval = window.setInterval(() => void refreshMicState(), 5000)
    return () => {
      cancelled = true
      window.clearInterval(interval)
    }
  }, [activeTab, micPowerPurchasePending, obsDevice, obsMicAction, username])

  useEffect(() => {
    const canvas = obsFilterPreviewCanvas
    if (!canvas) return
    const settings = obsFilterMode === "manual"
      ? obsFilterManual
      : shopAssets.obs_filter_presets.find((preset) => preset.name === selectedObsFilterPreset)?.settings
        ?? DEFAULT_OBS_FILTER_PARAMETERS
    const image = new Image()
    image.onload = () => {
      try {
        renderObsFilterPreview(canvas, image, settings)
        setObsFilterPreviewError("")
      } catch (error) {
        console.error("Camera filter preview could not be rendered:", error)
        setObsFilterPreviewError("Camera filter preview could not be rendered.")
      }
    }
    image.onerror = () => {
      setObsFilterPreviewError("The supplied camera filter preview image could not be loaded.")
    }
    image.src = "/img/obsfilter/obsfilter-preview-template-placeholder.png"
    return () => {
      image.onload = null
      image.onerror = null
    }
  }, [obsFilterPreviewCanvas, obsFilterMode, obsFilterManual, selectedObsFilterPreset, shopAssets.obs_filter_presets])
  const [showOnlineList, setShowOnlineList] = useState(false)
  const refreshChatEvents = useCallback(async () => {
    try {
      const response = await fetch("/api/chat-events")
      const result = await response.json()
      if (!response.ok || !Array.isArray(result.events)) {
        throw new Error(result.message || "Could not load chat polls and bets")
      }
      const events = result.events as ChatEvent[]
      setChatEvents(events)
      setPreviousBetSettlement(result.previous_settlement ?? null)
      setSelectedChatEventId((current) =>
        events.some((event) => event.id === current) ? current : events[0]?.id ?? null,
      )
      setChatEventError("")
    } catch (error) {
      setChatEventError(error instanceof Error ? error.message : "Could not load chat polls and bets")
      console.error("Could not load chat polls and bets:", error)
    }
  }, [])

  useEffect(() => {
    void refreshChatEvents()
    const timer = window.setInterval(() => void refreshChatEvents(), 3000)
    return () => window.clearInterval(timer)
  }, [refreshChatEvents])

  useLayoutEffect(() => {
    const scrollArea = onlineUsersScrollRef.current
    if (!scrollArea || !window.matchMedia("(orientation: landscape)").matches) return

    const timeout = window.matchMedia("(prefers-reduced-motion: reduce)").matches
      ? null
      : window.setTimeout(() => {
          scrollArea.style.overflowY = "auto"
        }, 220)

    scrollArea.style.overflowY = timeout === null ? "auto" : "hidden"
    return () => {
      if (timeout !== null) window.clearTimeout(timeout)
    }
  }, [showOnlineList])
  const [isStreaming, setIsStreaming] = useState(false)
  const [streamPointSettings, setStreamPointSettings] = useState<StreamPointSettings>({
    points_per_interval: "100",
    interval_seconds: "60",
  })
  const [initialAccountPoints, setInitialAccountPoints] = useState("1000")
  const [initialAccountPointsLoading, setInitialAccountPointsLoading] = useState(false)
  const [initialAccountPointsSaving, setInitialAccountPointsSaving] = useState(false)
  const [streamSettingsLoading, setStreamSettingsLoading] = useState(false)
  const [streamSettingsSaving, setStreamSettingsSaving] = useState(false)
  const [runningMemeSpeedModifier, setRunningMemeSpeedModifier] = useState("1.0")
  const [runningMemeSpeedLoading, setRunningMemeSpeedLoading] = useState(false)
  const [runningMemeSpeedSaving, setRunningMemeSpeedSaving] = useState(false)
  const isActiveTimeout = (timeoutUntil: string | null) => {
    if (!timeoutUntil) return false
    const expiresAt = Date.parse(timeoutUntil)
    return Number.isFinite(expiresAt) && expiresAt > timeoutClock
  }
  const isChatRestricted =
    currentModerationStatus === null ||
    isActiveTimeout(currentModerationStatus.chat_timeout_until)
  const timeoutDeadlines = [
    currentModerationStatus?.chat_timeout_until,
    managedUser?.chat_timeout_until,
  ]
    .map((timeoutUntil) => timeoutUntil ? Date.parse(timeoutUntil) : NaN)
    .filter((expiresAt) => Number.isFinite(expiresAt) && expiresAt > timeoutClock)
  const nextTimeoutDeadline = timeoutDeadlines.length ? Math.min(...timeoutDeadlines) : null

  const socketRef = useRef<Socket | null>(null)
  // admin-only troubleshooting toggle, kept in this browser only
  const [adminShowPointShop, setAdminShowPointShop] = useState(false)
  useEffect(() => {
    setAdminShowPointShop(window.localStorage.getItem("ats-admin-show-point-shop") === "1")
  }, [])
  const toggleAdminPointShop = () => {
    setAdminShowPointShop((current) => {
      window.localStorage.setItem("ats-admin-show-point-shop", current ? "0" : "1")
      return !current
    })
  }
  const localAudioContextRef = useRef<AudioContext | null>(null)
  const localAudioElementsRef = useRef(new Set<HTMLAudioElement>())
  const playedLocalJumpscareIdsRef = useRef(new Set<string>())
  const playedLocalTtsIdsRef = useRef(new Set<string>())
  const chatBoxRef = useRef<HTMLDivElement>(null)
  const chatInputRef = useRef<HTMLInputElement>(null)
  const previewAudioRef = useRef<HTMLAudioElement | null>(null)
  const pendingShopRequestIds = useRef<Record<string, string>>({})
  const pendingUseRequestIds = useRef<Record<string, string>>({})
  const pendingPointAdjustment = useRef<{
    username: string
    amount: number
    requestId: string
  } | null>(null)
  const pointBalanceBaselineRef = useRef<number | null>(null)
  const pointAnimationIdRef = useRef(0)

  const acceptPointBalance = useCallback((value: unknown) => {
    if (!isValidPointBalance(value)) {
      setPointsError(true)
      setPointsLoading(false)
      return
    }
    const previousBalance = pointBalanceBaselineRef.current
    if (previousBalance !== null && previousBalance !== value) {
      const animationId = pointAnimationIdRef.current + 1
      pointAnimationIdRef.current = animationId
      setPointAnimations((animations) => [
        ...animations,
        { id: animationId, amount: value - previousBalance },
      ])
    }
    pointBalanceBaselineRef.current = value
    setCurrentPoints(value)
    setPointsError(false)
    setPointsLoading(false)
  }, [])

  const permission = (name: string) => currentPermissions?.capabilities[name] === true
  const isAdmin = permission("admin_console")
  const canInspectUsers = permission("inspect_users")
  const canInspectChatUsers =
    canInspectUsers || ["user", "vip"].includes(currentRank.toLowerCase())
  const isPublicUserInspection = Boolean(
    !canInspectUsers &&
    userInfo &&
    userInfo.username.toLowerCase() !== username.toLowerCase(),
  )
  const canManageTimeouts = permission("manage_timeouts")
  useEffect(() => {
    if (!sessionRestored) return
    setAdminView(isAdmin ? "admin" : "users")
  }, [isAdmin, sessionRestored])
  const activeTheme = adminThemePreview ?? shopThemePreview ?? themeOptions.find((themeOption) => themeOption.asset_id === activeThemeId) ?? STANDARD_THEME
  const ownedThemeOptions = themeOptions.filter((themeOption) => themeOption.owned)
  const renderThemeSwatch = (themeOption: ThemeOption, sizeClass: string, extraClass = "") => (
    <span
      aria-hidden="true"
      className={`relative isolate inline-block flex-shrink-0 ${sizeClass} ${extraClass}`}
      style={{
        borderColor: "var(--popover-foreground)",
      }}
    >
      <span
        className="absolute inset-0 overflow-hidden rounded-[inherit]"
        style={{
          background: `linear-gradient(135deg, ${themeOption.panel_color} 50%, ${themeOption.accent_color} 50%)`,
        }}
      >
        {themeOption.background_image_exists && themeOption.url && (
          <img
            src={themeOption.url}
            alt=""
            className="pointer-events-none absolute inset-0 h-full w-full rounded-[inherit] object-cover"
            style={{ opacity: themeOption.background_opacity }}
          />
        )}
      </span>
      <span
        className="absolute -right-[4px] -top-[4px] z-10 h-3 w-3 rounded-full border border-card"
        style={{ backgroundColor: themeOption.primary_color }}
      />
    </span>
  )
  const isFreeAction = (action: string) => {
    const freeActions = currentPermissions?.capabilities.free_actions
    return Array.isArray(freeActions) && freeActions.includes(action)
  }

  const refreshCurrentPoints = useCallback(async () => {
    setPointsError(false)
    setPointsLoading(true)
    try {
      const response = await fetch("/api/auth/session")
      const result = await response.json()
      if (!response.ok || result.authenticated !== true) {
        throw new Error(result.message || "Could not load point balance")
      }
      acceptPointBalance(result.points)
    } catch {
      setPointsError(true)
      setPointsLoading(false)
    }
  }, [acceptPointBalance])

  const getUsageCost = (action: string) => {
    if (isFreeAction(action)) return 0
    const cost = usageCosts[action]
    return Number.isSafeInteger(cost) && cost >= -1 ? cost : -1
  }
  const displayedUsageCost = (action: string) => getUsageCost(action)
  const canAffordAction = (action: string) =>
    currentPoints !== null && getUsageCost(action) >= 0 && currentPoints >= getUsageCost(action)
  const actionButtonText = (action: string) => {
    const cost = displayedUsageCost(action)
    return cost < 0 ? "Unavailable" : `${formatPoints(cost)}❖`
  }
  const canAffordSound = (sound: SoundAsset) =>
    isFreeAction("soundmeme") ||
    (currentPoints !== null && sound.play_cost >= 0 && currentPoints >= sound.play_cost)

  const updateActionPrice = (action: string, value: number) => {
    setPointPricing((current) => current
      ? { ...current, send_your_chaos: { ...current.send_your_chaos, [action]: value } }
      : current)
  }

  const updateArchivePrice = (key: keyof PointPricing["archive"], value: number) => {
    setPointPricing((current) => current
      ? { ...current, archive: { ...current.archive, [key]: value } }
      : current)
  }

  const updateCatalogDefault = (assetType: "emoji" | "sound" | "theme", value: number) => {
    setPointPricing((current) => current
      ? {
          ...current,
          catalog: {
            ...current.catalog,
            [assetType]: { ...current.catalog[assetType], default: value },
          },
        }
      : current)
  }

  const updateButtonPressPrice = (value: number) => {
    setPointPricing((current) => current
      ? {
          ...current,
          catalog: {
            ...current.catalog,
            button: { press: value },
          },
        }
      : current)
  }

  const updateSoundPlayDefault = (value: number) => {
    setPointPricing((current) => current
      ? {
          ...current,
          catalog: {
            ...current.catalog,
            sound: { ...current.catalog.sound, play_default: value },
          },
        }
      : current)
  }

  const updateRunningMemeDefault = (
    field: "purchase_default" | "use_default",
    value: number,
  ) => {
    setPointPricing((current) => current
      ? {
          ...current,
          catalog: {
            ...current.catalog,
            running_meme: { ...current.catalog.running_meme, [field]: value },
          },
        }
      : current)
  }

  const updateRunningMemeRandomDiscount = (
    field: "discount_percent" | "favorite_discount_percent",
    value: number,
  ) => {
    setPointPricing((current) => current
      ? {
          ...current,
          catalog: {
            ...current.catalog,
            running_meme: {
              ...current.catalog.running_meme,
              random: { ...current.catalog.running_meme.random, [field]: value },
            },
          },
        }
      : current)
  }

  const updateSoundPlayItemPrice = (key: string, value: number) => {
    setPointPricing((current) => current
      ? {
          ...current,
          catalog: {
            ...current.catalog,
            sound: {
              ...current.catalog.sound,
              play_items: { ...current.catalog.sound.play_items, [key]: value },
            },
          },
        }
      : current)
  }

  const updateEditedSoundPlayItemPrice = (key: string, rawValue: string) => {
    const inputKey = `sound-play:${key}`
    setEditedCatalogPrices((current) => ({ ...current, [inputKey]: rawValue }))
    if (!/^\d+$/.test(rawValue)) return
    const price = Number(rawValue)
    if (!Number.isSafeInteger(price)) return
    setPricingError("")
    updateSoundPlayItemPrice(key, price)
  }

  const removeSoundPlayItemPrice = (key: string) => {
    setEditedCatalogPrices((current) => {
      const updated = { ...current }
      delete updated[`sound-play:${key}`]
      return updated
    })
    setPointPricing((current) => {
      if (!current) return current
      const playItems = { ...current.catalog.sound.play_items }
      delete playItems[key]
      return {
        ...current,
        catalog: {
          ...current.catalog,
          sound: { ...current.catalog.sound, play_items: playItems },
        },
      }
    })
  }

  const updateJumpscareUseItemPrice = (key: string, value: number) => {
    setPointPricing((current) => current
      ? {
          ...current,
          obs_rewards: {
            ...current.obs_rewards,
            jumpscare_use_items: { ...current.obs_rewards.jumpscare_use_items, [key]: value },
          },
        }
      : current)
  }

  const updateEditedJumpscareUseItemPrice = (key: string, rawValue: string) => {
    setEditedCatalogPrices((current) => ({ ...current, [`jumpscare-use:${key}`]: rawValue }))
    if (!/^\d+$/.test(rawValue)) return
    const price = Number(rawValue)
    if (!Number.isSafeInteger(price)) return
    setPricingError("")
    updateJumpscareUseItemPrice(key, price)
  }

  const removeJumpscareUseItemPrice = (key: string) => {
    setEditedCatalogPrices((current) => {
      const updated = { ...current }
      delete updated[`jumpscare-use:${key}`]
      return updated
    })
    setPointPricing((current) => {
      if (!current) return current
      const items = { ...current.obs_rewards.jumpscare_use_items }
      delete items[key]
      return { ...current, obs_rewards: { ...current.obs_rewards, jumpscare_use_items: items } }
    })
  }

  const updateCatalogItemPrice = (
    assetType: "emoji" | "sound" | "theme",
    key: string,
    value: number,
  ) => {
    setPointPricing((current) => current
      ? {
          ...current,
          catalog: {
            ...current.catalog,
            [assetType]: {
              ...current.catalog[assetType],
              items: { ...current.catalog[assetType].items, [key]: value },
            },
          },
        }
      : current)
  }

  const updateEditedCatalogItemPrice = (
    assetType: "emoji" | "sound" | "theme",
    key: string,
    rawValue: string,
  ) => {
    const inputKey = `${assetType}:${key}`
    setEditedCatalogPrices((current) => ({ ...current, [inputKey]: rawValue }))
    const price = parsePointPrice(rawValue)
    if (price === null) return
    setPricingError("")
    updateCatalogItemPrice(assetType, key, price)
  }

  const updateEditedThemePrice = (themeId: string, rawValue: string) => {
    setEditedCatalogPrices((current) => ({ ...current, [`theme:${themeId}`]: rawValue }))
    if (rawValue.trim() === "") {
      setPricingError("")
      setPointPricing((current) => {
        if (!current) return current
        const items = { ...current.catalog.theme.items }
        delete items[themeId]
        return {
          ...current,
          catalog: {
            ...current.catalog,
            theme: { ...current.catalog.theme, items },
          },
        }
      })
      return
    }
    const price = parsePointPrice(rawValue)
    if (price === null) return
    setPricingError("")
    updateCatalogItemPrice("theme", themeId, price)
  }

  const removeCatalogItemPrice = (assetType: "emoji" | "sound" | "theme", key: string) => {
    setEditedCatalogPrices((current) => {
      const updated = { ...current }
      delete updated[`${assetType}:${key}`]
      return updated
    })
    setPointPricing((current) => {
      if (!current) return current
      const items = { ...current.catalog[assetType].items }
      delete items[key]
      return {
        ...current,
        catalog: {
          ...current.catalog,
          [assetType]: { ...current.catalog[assetType], items },
        },
      }
    })
  }

  const loadAdminAssets = useCallback(async (assetType: "sound" | "emoji") => {
    setAdminAssetsLoading(true)
    setAdminAssetManageErrors((current) => ({ ...current, [assetType]: "" }))
    try {
      const response = await fetch(`/api/admin/assets/${assetType}`, { cache: "no-store" })
      const result = await response.json()
      if (!response.ok || !Array.isArray(result.assets)) {
        throw new Error(result.message || `Could not load ${assetType} assets`)
      }
      const assets = result.assets as AdminAsset[]
      if (typeof result.default_price === "number") {
        setAdminAssetDefaultPrices((current) => ({ ...current, [assetType]: result.default_price }))
      } else {
        const assetDefault = assets.find((asset) => typeof asset.default_price === "number")?.default_price
        if (typeof assetDefault === "number") {
          setAdminAssetDefaultPrices((current) => ({ ...current, [assetType]: assetDefault }))
        }
      }
      if (assetType === "sound") setAdminSounds(assets)
      else setAdminEmojis(assets)
      setAdminAssetDrafts((current) => ({
        ...current,
        ...Object.fromEntries(assets.map((asset) => [asset.asset_id, {
          name: asset.name,
          display_name: asset.display_name || asset.name,
          loudness: Number(asset.loudness ?? 1).toFixed(2),
          price: asset.price_exception === null ? "" : String(asset.price_exception),
          play_price: asset.play_price_exception == null ? "" : String(asset.play_price_exception),
        }])),
      }))
    } catch (error) {
      setAdminAssetManageErrors((current) => ({
        ...current,
        [assetType]: error instanceof Error ? error.message : `Could not load ${assetType} assets`,
      }))
    } finally {
      setAdminAssetsLoading(false)
    }
  }, [])

  const loadAdminBadges = useCallback(async () => {
    setAdminBadgeError("")
    try {
      const response = await fetch("/api/admin/badges", { cache: "no-store" })
      const result = await response.json()
      if (!response.ok || !Array.isArray(result.badges)) {
        throw new Error(result.message || "Could not load badges")
      }
      const badges = result.badges as BadgeAsset[]
      setAdminBadges(badges)
      setAdminBadgeDrafts((current) => ({
        ...current,
        ...Object.fromEntries(badges.map((badge) => [badge.asset_id, { name: badge.name }])),
      }))
    } catch (error) {
      setAdminBadgeError(error instanceof Error ? error.message : "Could not load badges")
    }
  }, [])

  useEffect(() => {
    if (isAdmin && adminView === "soundboard") void loadAdminAssets("sound")
    if (isAdmin && adminView === "emoji") void loadAdminAssets("emoji")
    if (isAdmin && adminView === "users") void loadAdminBadges()
    if (isAdmin && adminView === "badges") void loadAdminBadges()
  }, [adminView, isAdmin, loadAdminAssets, loadAdminBadges])

  const createAdminBadge = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (adminBadgeFile && adminBadgeUrl.trim()) {
      setAdminBadgeError("Choose an image file or enter an image URL, not both.")
      return
    }
    if (!adminBadgeFile && !adminBadgeUrl.trim()) {
      setAdminBadgeError("Choose an image file or enter an image URL.")
      return
    }
    const formData = new FormData()
    formData.set("name", adminBadgeName)
    if (adminBadgeFile) formData.set("file", adminBadgeFile)
    if (adminBadgeUrl.trim()) formData.set("source_url", adminBadgeUrl.trim())
    setAdminBadgeSaving(true)
    setAdminBadgeError("")
    setAdminBadgeNotice("")
    try {
      const response = await fetch("/api/admin/badges", { method: "POST", body: formData })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not create badge")
      setAdminBadgeName("")
      setAdminBadgeFile(null)
      setAdminBadgeUrl("")
      setAdminBadgeNotice("Badge added.")
      await loadAdminBadges()
    } catch (error) {
      setAdminBadgeError(error instanceof Error ? error.message : "Could not create badge")
    } finally {
      setAdminBadgeSaving(false)
    }
  }

  const saveAdminBadge = async (badge: BadgeAsset) => {
    const name = adminBadgeDrafts[badge.asset_id]?.name ?? badge.name
    const file = adminBadgeReplacementFiles[badge.asset_id]
    const sourceUrl = (adminBadgeReplacementUrls[badge.asset_id] ?? "").trim()
    if (file && sourceUrl) {
      setAdminBadgeError("Choose a replacement image file or enter an image URL, not both.")
      return
    }
    setAdminBadgeSaving(true)
    setAdminBadgeError("")
    setAdminBadgeNotice("")
    try {
      let response: Response
      if (file || sourceUrl) {
        const formData = new FormData()
        formData.set("name", name)
        if (file) formData.set("file", file)
        if (sourceUrl) formData.set("source_url", sourceUrl)
        response = await fetch(`/api/admin/badges/${badge.asset_id}`, { method: "PATCH", body: formData })
      } else {
        response = await fetch(`/api/admin/badges/${badge.asset_id}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name }),
        })
      }
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not update badge")
      setAdminBadgeReplacementFiles((current) => ({ ...current, [badge.asset_id]: null }))
      setAdminBadgeReplacementUrls((current) => ({ ...current, [badge.asset_id]: "" }))
      setAdminBadgeNotice("Badge updated.")
      await loadAdminBadges()
    } catch (error) {
      setAdminBadgeError(error instanceof Error ? error.message : "Could not update badge")
    } finally {
      setAdminBadgeSaving(false)
    }
  }

  const removeAdminBadge = async (badge: BadgeAsset) => {
    if (!window.confirm(`Remove badge "${badge.name}" and revoke it from all users?`)) return
    setAdminBadgeSaving(true)
    setAdminBadgeError("")
    setAdminBadgeNotice("")
    try {
      const response = await fetch(`/api/admin/badges/${badge.asset_id}`, { method: "DELETE" })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not remove badge")
      setSelectedAdminBadgeId(null)
      setAdminBadgeNotice("Badge removed.")
      await loadAdminBadges()
    } catch (error) {
      setAdminBadgeError(error instanceof Error ? error.message : "Could not remove badge")
    } finally {
      setAdminBadgeSaving(false)
    }
  }

  const grantBadgeOnline = async (badge: BadgeAsset) => {
    setAdminBadgeGranting(true)
    setAdminBadgeError("")
    setAdminBadgeNotice("")
    try {
      const response = await fetch(`/api/admin/badges/${badge.asset_id}/grant-online`, { method: "POST" })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not grant badge")
      setAdminBadgeNotice(`Granted badge to ${result.granted_count} online user${result.granted_count === 1 ? "" : "s"}.`)
    } catch (error) {
      setAdminBadgeError(error instanceof Error ? error.message : "Could not grant badge")
    } finally {
      setAdminBadgeGranting(false)
    }
  }

  const uploadAdminAsset = async (
    assetType: "sound" | "emoji",
    event: React.FormEvent<HTMLFormElement>,
  ) => {
    event.preventDefault()
    const file = assetType === "sound" ? adminSoundFile : adminEmojiFile
    const sourceUrl = assetType === "sound" ? adminSoundUrl.trim() : adminEmojiUrl.trim()
    const soundUsePrice = assetType === "sound" ? adminSoundPlayPrice.trim() : ""
    if (
      soundUsePrice
      && (!/^\d+$/.test(soundUsePrice) || !Number.isSafeInteger(Number(soundUsePrice)))
    ) {
      setAdminAssetUploadErrors((current) => ({
        ...current,
        [assetType]: "Use price must be a non-negative whole number.",
      }))
      return
    }
    if (file && sourceUrl) {
      setAdminAssetUploadErrors((current) => ({
        ...current,
        [assetType]: "Choose a file or enter a URL to upload, not both.",
      }))
      return
    }
    if (!file && !sourceUrl) {
      setAdminAssetUploadErrors((current) => ({ ...current, [assetType]: "Choose a file or enter a URL to upload." }))
      return
    }
    const formData = new FormData()
    if (file) formData.set("file", file)
    if (sourceUrl) formData.set("source_url", sourceUrl)
    if (assetType === "sound") {
      formData.set("display_name", adminSoundName)
      formData.set("loudness", adminSoundLoudness)
      if (adminSoundPrice !== "") formData.set("price", adminSoundPrice)
    } else {
      formData.set("name", adminEmojiName)
      if (adminEmojiPrice !== "") formData.set("price", adminEmojiPrice)
    }
    setAdminAssetSaving(true)
    setAdminAssetUploadErrors((current) => ({ ...current, [assetType]: "" }))
    setAdminAssetManageErrors((current) => ({ ...current, [assetType]: "" }))
    setAdminNotice("")
    try {
      const response = await fetch(`/api/admin/assets/${assetType}`, {
        method: "POST",
        body: formData,
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || `Could not upload ${assetType}`)
      if (assetType === "sound") {
        setAdminSoundFile(null)
        setAdminSoundUrl("")
        setAdminSoundName("")
        setAdminSoundLoudness("")
        setAdminSoundPrice("")
        setAdminSoundPlayPrice("")
        if (soundUsePrice) {
          try {
            const assetId = result.asset?.asset_id
            if (typeof assetId !== "string" || !assetId) {
              throw new Error("The upload response did not include the sound ID.")
            }
            const priceResponse = await fetch(`/api/admin/assets/sound/${assetId}`, {
              method: "PATCH",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ play_price: Number(soundUsePrice) }),
            })
            const priceResult = await priceResponse.json()
            if (!priceResponse.ok) {
              throw new Error(priceResult.message || "Could not save the use price.")
            }
          } catch (error) {
            await loadAdminAssets("sound")
            await fetchShopCatalog().then(setShopAssets)
            await refreshOwnedAssetLists()
            throw new Error(
              `Sound uploaded, but its use price could not be saved: ${
                error instanceof Error ? error.message : "Unknown error"
              }`,
            )
          }
        }
      } else {
        setAdminEmojiFile(null)
        setAdminEmojiUrl("")
        setAdminEmojiName("")
        setAdminEmojiPrice("")
      }
      setAdminNotice(`${assetType === "sound" ? "Sound" : "Emoji"} uploaded.`)
      await loadAdminAssets(assetType)
      await fetchShopCatalog().then(setShopAssets)
      await refreshOwnedAssetLists()
      if (assetType === "emoji") await refreshPublicEmojiUrls()
    } catch (error) {
      setAdminAssetUploadErrors((current) => ({
        ...current,
        [assetType]: error instanceof Error ? error.message : `Could not upload ${assetType}`,
      }))
    } finally {
      setAdminAssetSaving(false)
    }
  }

  const saveAdminAsset = async (assetType: "sound" | "emoji", asset: AdminAsset) => {
    const draft = adminAssetDrafts[asset.asset_id]
    if (!draft) return
    const price = draft.price === "" ? null : parsePointPrice(draft.price)
    const playPrice = draft.play_price === ""
      ? null
      : /^\d+$/.test(draft.play_price) && Number.isSafeInteger(Number(draft.play_price))
        ? Number(draft.play_price)
        : NaN
    const loudness = draft.loudness === "" ? 1 : Number(draft.loudness)
    if (
      (draft.price !== "" && price === null) ||
      (assetType === "sound" && (!Number.isFinite(loudness) || loudness < 0 || loudness > 2)) ||
      (assetType === "sound" && draft.play_price !== "" && !Number.isSafeInteger(playPrice))
    ) {
      setAdminAssetManageErrors((current) => ({
        ...current,
        [assetType]: "Enter a valid price and sound loudness from 0 to 2.",
      }))
      return
    }
    setAdminAssetSaving(true)
    setAdminAssetManageErrors((current) => ({ ...current, [assetType]: "" }))
    setAdminNotice("")
    try {
      const response = await fetch(`/api/admin/assets/${assetType}/${asset.asset_id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...(assetType === "sound"
            ? { display_name: draft.display_name, loudness }
            : { name: draft.name }),
          price,
          ...(assetType === "sound" ? { play_price: playPrice } : {}),
        }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || `Could not update ${assetType}`)
      setAdminNotice(`${assetType === "sound" ? "Sound" : "Emoji"} updated.`)
      await loadAdminAssets(assetType)
      await fetchShopCatalog().then(setShopAssets)
      await refreshOwnedAssetLists()
      if (assetType === "emoji") await refreshPublicEmojiUrls()
    } catch (error) {
      setAdminAssetManageErrors((current) => ({
        ...current,
        [assetType]: error instanceof Error ? error.message : `Could not update ${assetType}`,
      }))
    } finally {
      setAdminAssetSaving(false)
    }
  }

  const removeAdminAsset = async (assetType: "sound" | "emoji", asset: AdminAsset) => {
    if (!window.confirm(`Remove ${assetType} "${asset.display_name || asset.name}"?`)) return
    setAdminAssetSaving(true)
    setAdminAssetManageErrors((current) => ({ ...current, [assetType]: "" }))
    setAdminNotice("")
    try {
      const response = await fetch(`/api/admin/assets/${assetType}/${asset.asset_id}`, {
        method: "DELETE",
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || `Could not remove ${assetType}`)
      setAdminNotice(`${assetType === "sound" ? "Sound" : "Emoji"} removed.`)
      await loadAdminAssets(assetType)
      await fetchShopCatalog().then(setShopAssets)
      await refreshOwnedAssetLists()
      if (assetType === "emoji") await refreshPublicEmojiUrls()
    } catch (error) {
      setAdminAssetManageErrors((current) => ({
        ...current,
        [assetType]: error instanceof Error ? error.message : `Could not remove ${assetType}`,
      }))
    } finally {
      setAdminAssetSaving(false)
    }
  }

  const renderAdminAssetManagement = (assetType: "sound" | "emoji") => {
    const assets = assetType === "sound" ? adminSounds : adminEmojis
    const isSound = assetType === "sound"
    const lookup = adminAssetLookup[assetType].trim().toLocaleLowerCase()
    const selectedAsset = assets.find((asset) => asset.asset_id === selectedAdminAsset[assetType])
    const defaultPrice = adminAssetDefaultPrices[assetType] ?? pointPricing?.catalog[assetType].default
    const selectedDraft = selectedAsset ? adminAssetDrafts[selectedAsset.asset_id] : undefined
    const selectedPricePlaceholder = String(selectedAsset?.default_price ?? defaultPrice ?? "")
    return (
      <div className="space-y-4">
        <details className="rounded-md border">
          <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">
            Upload {isSound ? "sound" : "emoji"}
          </summary>
          <form
            className="space-y-2 px-3 pb-3"
            onSubmit={(event) => void uploadAdminAsset(assetType, event)}
          >
          <label className="block space-y-1 text-xs">
            <span>{isSound ? "Sound name" : "Emoji name"}</span>
            <Input
              value={isSound ? adminSoundName : adminEmojiName}
              onChange={(event) => isSound
                ? setAdminSoundName(event.target.value)
                : setAdminEmojiName(event.target.value)}
              placeholder={isSound ? "Sound Name" : "emojiname"}
              aria-label={isSound ? "Sound name" : "Emoji name"}
              required
            />
          </label>
          {isSound && (
            <label className="block space-y-1 text-xs">
              <span>Loudness</span>
              <Input
                type="text"
                inputMode="decimal"
                value={adminSoundLoudness}
                onChange={(event) => setAdminSoundLoudness(event.target.value)}
                onBlur={() => {
                  if (!adminSoundLoudness.trim()) return
                  const value = Number(adminSoundLoudness)
                  if (Number.isFinite(value)) setAdminSoundLoudness(value.toFixed(2))
                }}
                placeholder="1.00"
                aria-label="New sound loudness"
              />
            </label>
          )}
          {isSound ? (
            <div className="grid grid-cols-2 gap-2">
              <label className="block min-w-0 space-y-1 text-xs">
                <span>Purchase price</span>
                <Input
                  type="number"
                  min={0}
                  step={1}
                  value={adminSoundPrice}
                  onChange={(event) => setAdminSoundPrice(event.target.value)}
                  placeholder={String(defaultPrice ?? "")}
                  aria-label="Sound purchase price"
                />
              </label>
              <label className="block min-w-0 space-y-1 text-xs">
                <span>Use price</span>
                <Input
                  type="number"
                  min={0}
                  step={1}
                  value={adminSoundPlayPrice}
                  onChange={(event) => setAdminSoundPlayPrice(event.target.value)}
                  placeholder={String(pointPricing?.catalog.sound.play_default ?? "")}
                  aria-label="Sound use price"
                />
              </label>
            </div>
          ) : (
            <label className="block space-y-1 text-xs">
              <span>Price</span>
              <Input
                type="number"
                min={0}
                step={1}
                value={adminEmojiPrice}
                onChange={(event) => setAdminEmojiPrice(event.target.value)}
                placeholder={String(defaultPrice ?? "")}
                aria-label="Emoji price"
              />
            </label>
          )}
          <div className="space-y-1">
            <div className="flex items-end gap-2">
              <label className="min-w-0 flex-1 space-y-1 text-xs">
                <span>File URL</span>
                <Input
                  type="url"
                  value={isSound ? adminSoundUrl : adminEmojiUrl}
                  onChange={(event) => {
                    if (isSound) {
                      setAdminSoundUrl(event.target.value)
                      if (event.target.value) setAdminSoundFile(null)
                    } else {
                      setAdminEmojiUrl(event.target.value)
                      if (event.target.value) setAdminEmojiFile(null)
                    }
                  }}
                  placeholder="URL..."
                  className="h-7 w-full sm:h-8"
                  aria-label={`${isSound ? "Sound" : "Emoji"} file URL`}
                />
              </label>
              <div className="relative">
                <Input
                  type="file"
                  accept={isSound ? ".mp3,audio/mpeg" : ".jpg,.jpeg,.png,.gif,image/jpeg,image/png,image/gif"}
                  onChange={(event) => {
                    const file = event.target.files?.[0] ?? null
                    event.currentTarget.value = ""
                    if (isSound) {
                      setAdminSoundFile(file)
                      if (file) setAdminSoundUrl("")
                    } else {
                      setAdminEmojiFile(file)
                      if (file) setAdminEmojiUrl("")
                    }
                  }}
                  className="hidden"
                  id={`admin-${assetType}-file`}
                  aria-label={`${isSound ? "Sound" : "Emoji"} file to upload`}
                />
                <Button
                  type="button"
                  variant="outline"
                  size="icon"
                  className="h-7 w-7 bg-transparent sm:h-8 sm:w-8"
                  asChild
                >
                  <label htmlFor={`admin-${assetType}-file`} className="cursor-pointer flex items-center justify-center">
                    <Upload className="h-3 w-3" />
                  </label>
                </Button>
              </div>
            </div>
            {(isSound ? adminSoundFile : adminEmojiFile) && (
              <div className="flex min-w-0 items-center gap-2 text-xs">
                <p className="min-w-0 flex-1 truncate text-muted-foreground">
                  {(isSound ? adminSoundFile : adminEmojiFile)?.name}
                </p>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="h-7 shrink-0 px-2 sm:h-8"
                  onClick={() => isSound ? setAdminSoundFile(null) : setAdminEmojiFile(null)}
                >
                  Clear file
                </Button>
              </div>
            )}
          </div>
          <div className="pt-2">
            <Button type="submit" disabled={adminAssetSaving} className="w-full">
              {adminAssetSaving ? "Uploading..." : `Upload ${isSound ? "sound" : "emoji"}`}
            </Button>
          </div>
          {adminAssetUploadErrors[assetType] && (
            <p role="alert" className="text-sm text-destructive">{adminAssetUploadErrors[assetType]}</p>
          )}
          </form>
        </details>
        <section className="space-y-2 rounded-md border p-3">
          <h3 className="text-sm font-semibold">Manage existing {isSound ? "sounds" : "emojis"}</h3>
          {adminAssetsLoading && <p className="text-xs text-muted-foreground">Loading assets…</p>}
          {!adminAssetsLoading && assets.length === 0 && (
            <p className="text-xs text-muted-foreground">No uploaded assets.</p>
          )}
          <form
            className="flex items-end gap-2"
            onSubmit={(event) => {
              event.preventDefault()
              const match = assets.find((asset) =>
                [asset.name, asset.display_name ?? "", asset.file].some((name) =>
                  name.trim().toLocaleLowerCase() === lookup),
              )
              setSelectedAdminAsset((current) => ({
                ...current,
                [assetType]: match?.asset_id ?? null,
              }))
              setAdminAssetManageErrors((current) => ({
                ...current,
                [assetType]: match ? "" : `No ${isSound ? "sound" : "emoji"} found with that name.`,
              }))
            }}
          >
            <label className="min-w-0 flex-1 space-y-1 text-xs">
              <span>Find {isSound ? "sound" : "emoji"} by name</span>
              <Input
                value={adminAssetLookup[assetType]}
                onChange={(event) => {
                  const value = event.target.value
                  setAdminAssetLookup((current) => ({ ...current, [assetType]: value }))
                  setSelectedAdminAsset((current) => ({ ...current, [assetType]: null }))
                }}
                placeholder={isSound ? "Sound Name" : "emojiname"}
                aria-label={`Find ${isSound ? "sound" : "emoji"} by name`}
              />
            </label>
            <Button type="submit" disabled={adminAssetsLoading}>Load</Button>
          </form>
          {selectedAsset && selectedDraft && (() => {
            const asset = selectedAsset
            const draft = selectedDraft
            return (
              <div key={asset.asset_id} className="space-y-2">
                <div className="flex items-center gap-2">
                  {!isSound && <img src={asset.url} alt="" className="h-8 w-8 rounded object-contain" />}
                  <span className="min-w-0 flex-1 truncate text-xs">{asset.file}</span>
                </div>
                <label className="block space-y-1 text-xs">
                  <span>{isSound ? "Display name" : "Emoji name"}</span>
                  <Input
                    value={isSound ? draft.display_name : draft.name}
                    onChange={(event) => setAdminAssetDrafts((current) => ({
                      ...current,
                      [asset.asset_id]: {
                        ...draft,
                        [isSound ? "display_name" : "name"]: event.target.value,
                      },
                    }))}
                    placeholder={isSound ? "Sound Name" : "emojiname"}
                    aria-label={`${isSound ? "Sound name" : "Emoji name"} for ${asset.name}`}
                  />
                </label>
                {isSound && (
                  <label className="block space-y-1 text-xs">
                    <span>Loudness</span>
                    <Input
                      type="number"
                      min={0}
                      max={2}
                      step="0.01"
                      value={draft.loudness}
                      onChange={(event) => setAdminAssetDrafts((current) => ({
                        ...current,
                        [asset.asset_id]: { ...draft, loudness: event.target.value },
                      }))}
                      placeholder="1.00"
                      aria-label={`Loudness for ${asset.name}`}
                    />
                  </label>
                )}
                {isSound ? (
                  <div className="grid grid-cols-2 gap-2">
                    <label className="block min-w-0 space-y-1 text-xs">
                      <span>Purchase price</span>
                      <Input
                        type="number"
                        min={-1}
                        step={1}
                        value={draft.price}
                        onChange={(event) => setAdminAssetDrafts((current) => ({
                          ...current,
                          [asset.asset_id]: { ...draft, price: event.target.value },
                        }))}
                        placeholder={selectedPricePlaceholder}
                        aria-label={`Purchase price for ${asset.name}`}
                      />
                    </label>
                    <label className="block min-w-0 space-y-1 text-xs">
                      <span>Use price</span>
                      <Input
                        type="number"
                        min={0}
                        step={1}
                        value={draft.play_price}
                        onChange={(event) => setAdminAssetDrafts((current) => ({
                          ...current,
                          [asset.asset_id]: { ...draft, play_price: event.target.value },
                        }))}
                        placeholder={String(
                          asset.play_default_price ??
                          pointPricing?.catalog.sound.play_default ??
                          "",
                        )}
                        aria-label={`Use price for ${asset.name}`}
                      />
                    </label>
                  </div>
                ) : (
                  <label className="block space-y-1 text-xs">
                    <span>Price</span>
                    <Input
                      type="number"
                      min={-1}
                      step={1}
                      value={draft.price}
                      onChange={(event) => setAdminAssetDrafts((current) => ({
                        ...current,
                        [asset.asset_id]: { ...draft, price: event.target.value },
                      }))}
                      placeholder={selectedPricePlaceholder}
                      aria-label={`Price for ${asset.name}`}
                    />
                  </label>
                )}
                <div className="grid grid-cols-2 gap-2 pt-2">
                  <Button
                    type="button"
                    variant="outline"
                    className="w-full"
                    disabled={adminAssetSaving}
                    onClick={() => void saveAdminAsset(assetType, asset)}
                  >
                    Save changes
                  </Button>
                  <Button
                    type="button"
                    variant="destructive"
                    className="w-full"
                    disabled={adminAssetSaving}
                    onClick={() => void removeAdminAsset(assetType, asset)}
                  >
                    Remove
                  </Button>
                </div>
              </div>
            )
          })()}
          {adminAssetManageErrors[assetType] && (
            <p role="alert" className="text-sm text-destructive">{adminAssetManageErrors[assetType]}</p>
          )}
        </section>
        {adminNotice && <p role="status" className="text-sm text-muted-foreground">{adminNotice}</p>}
      </div>
    )
  }

  const updateProposalDefault = (proposalType: "sound" | "emoji", value: number) => {
    setPointPricing((current) => current
      ? {
          ...current,
          proposal_rewards: {
            ...current.proposal_rewards,
            [proposalType]: { ...current.proposal_rewards[proposalType], default: value },
          },
        }
      : current)
  }

  const updateProposalExclusive = (proposalType: "sound" | "emoji", value: number) => {
    setPointPricing((current) => current
      ? {
          ...current,
          proposal_rewards: {
            ...current.proposal_rewards,
            [proposalType]: { ...current.proposal_rewards[proposalType], exclusive: value },
          },
        }
      : current)
  }

  const updateAssetLimit = (
    assetType: "sound" | "emoji",
    field: "max_px" | "max_px_admin" | "max_length" | "max_length_admin",
    value: number,
  ) => {
    setPointPricing((current) => current
      ? {
          ...current,
          asset_limits: {
            ...current.asset_limits,
            [assetType]: { ...current.asset_limits[assetType], [field]: value },
          },
        }
      : current)
  }

  const loadPointPricing = useCallback(async () => {
    setPricingLoading(true)
    setPricingError("")
    try {
      const response = await fetch("/api/admin/pricing")
      const result = await response.json()
      if (!response.ok || !result.pricing) {
        throw new Error(result.message || "Could not load pricing")
      }
      setPointPricing(result.pricing)
      setObsDurationDrafts({})
    } catch (error) {
      setPricingError(error instanceof Error ? error.message : "Could not load pricing")
    } finally {
      setPricingLoading(false)
    }
  }, [])

  const loadObsTarget = useCallback(async () => {
    setObsTargetLoading(true)
    setObsTargetError("")
    setObsTargetNotice("")
    try {
      const [scenesResponse, targetResponse] = await Promise.all([
        fetch("/api/admin/obs/scenes"),
        fetch("/api/admin/obs/target"),
      ])
      const [scenesResult, targetResult] = await Promise.all([
        scenesResponse.json(),
        targetResponse.json(),
      ])
      if (!scenesResponse.ok || !Array.isArray(scenesResult.cameras)) {
        throw new Error(scenesResult.message || "Could not load OBS cameras")
      }
      if (!targetResponse.ok) {
        throw new Error(targetResult.message || "Could not load the OBS camera selection")
      }
      const cameras = scenesResult.cameras as ObsCameraItem[]
      setObsCameras(cameras)
      const target = targetResult.target as ObsCameraItem | null
      const targetKey = target
        ? JSON.stringify([target.scene_name, target.scene_item_id, target.source_name])
        : ""
      setObsTargetKey(cameras.some((camera) =>
        JSON.stringify([camera.scene_name, camera.scene_item_id, camera.source_name]) === targetKey,
      ) ? targetKey : "")
    } catch (error) {
      setObsTargetError(error instanceof Error ? error.message : "Could not load OBS cameras")
    } finally {
      setObsTargetLoading(false)
    }
  }, [])

  const loadOverlays = useCallback(async (selectId?: string) => {
    setOverlayError("")
    try {
      const response = await fetch("/api/admin/overlays", { cache: "no-store" })
      const result = await response.json()
      if (!response.ok || !Array.isArray(result.overlays)) throw new Error(result.message || "Could not load overlays")
      setOverlays(result.overlays)
      const frames = Array.isArray(result.frames) ? result.frames : []
      setOverlayFrames(frames)
      setSelectedFrameId((current) => (frames.some((frame: { id: string }) => frame.id === current) ? current : frames[0]?.id ?? ""))
      setActiveOverlayId(result.active_id ?? null)
      setSelectedOverlayId((current) => selectId ?? (current || result.active_id || result.overlays[0]?.id || ""))
    } catch (error) {
      setOverlayError(error instanceof Error ? error.message : "Could not load overlays")
    }
  }, [])

  const renderOverlayFileField = (
    id: string,
    label: string,
    url: string,
    setUrl: (value: string) => void,
    file: File | null,
    setFile: (value: File | null) => void,
    accept: string,
  ) => (
    <div className="space-y-1">
      <div className="flex items-end gap-2">
        <label className="min-w-0 flex-1 space-y-1 text-xs">
          <span>{label}</span>
          <Input
            type="url"
            value={url}
            onChange={(event) => {
              setUrl(event.target.value)
              if (event.target.value) setFile(null)
            }}
            placeholder="URL..."
            className="h-7 w-full sm:h-8"
            aria-label={`${label} URL`}
          />
        </label>
        <div className="relative">
          <Input
            type="file"
            accept={accept}
            onChange={(event) => {
              const picked = event.target.files?.[0] ?? null
              event.currentTarget.value = ""
              setFile(picked)
              if (picked) setUrl("")
            }}
            className="hidden"
            id={id}
            aria-label={`${label} file to upload`}
          />
          <Button type="button" variant="outline" size="icon" className="h-7 w-7 bg-transparent sm:h-8 sm:w-8" asChild>
            <label htmlFor={id} className="cursor-pointer flex items-center justify-center">
              <Upload className="h-3 w-3" />
            </label>
          </Button>
        </div>
      </div>
      {file && (
        <div className="flex min-w-0 items-center gap-2 text-xs">
          <p className="min-w-0 flex-1 truncate text-muted-foreground">{file.name}</p>
          <Button type="button" variant="outline" size="sm" className="h-7 shrink-0 px-2 sm:h-8" onClick={() => setFile(null)}>
            Clear file
          </Button>
        </div>
      )}
    </div>
  )

  const createOverlay = async () => {
    if (!overlayName.trim() || (!overlayBaseFile && !overlayBaseUrl.trim())) {
      setOverlayError("Enter a name and choose a background file or URL.")
      return
    }
    setOverlaySaving(true)
    setOverlayError("")
    setOverlayNotice("")
    try {
      const form = new FormData()
      form.append("name", overlayName.trim())
      if (overlayBaseFile) form.append("base", overlayBaseFile)
      else form.append("source_url", overlayBaseUrl.trim())
      if (overlayFrameId) form.append("frame_id", overlayFrameId)
      const response = await fetch("/api/admin/overlays", { method: "POST", body: form })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not create the overlay")
      setOverlayName("")
      setOverlayBaseFile(null)
      setOverlayBaseUrl("")
      setOverlayNotice(`Created ${result.overlay.name}.`)
      await loadOverlays(result.overlay.id)
    } catch (error) {
      setOverlayError(error instanceof Error ? error.message : "Could not create the overlay")
    } finally {
      setOverlaySaving(false)
    }
  }

  const createFrame = async () => {
    if (!frameName.trim() || (!frameFile && !frameUrl.trim())) {
      setOverlayError("Enter a name and choose a frame file or URL.")
      return
    }
    setOverlaySaving(true)
    setOverlayError("")
    setOverlayNotice("")
    try {
      const form = new FormData()
      form.append("name", frameName.trim())
      if (frameFile) form.append("file", frameFile)
      else form.append("source_url", frameUrl.trim())
      const response = await fetch("/api/admin/overlay-frames", { method: "POST", body: form })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not add the frame")
      setFrameName("")
      setFrameFile(null)
      setFrameUrl("")
      setSelectedFrameId(result.frame.id)
      setOverlayNotice(`Added ${result.frame.name}.`)
      await loadOverlays()
    } catch (error) {
      setOverlayError(error instanceof Error ? error.message : "Could not add the frame")
    } finally {
      setOverlaySaving(false)
    }
  }

  const renameOverlayItem = async (kind: "overlay" | "frame", id: string, current: string) => {
    const name = overlayEditName.trim()
    if (!name) {
      setOverlayError("Enter a name.")
      return
    }
    if (name === current) return
    setOverlaySaving(true)
    setOverlayError("")
    setOverlayNotice("")
    try {
      const url = kind === "overlay" ? `/api/admin/overlays/${id}/name` : `/api/admin/overlay-frames/${id}`
      const response = await fetch(url, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not rename")
      setOverlayNotice(`Renamed to ${result.name}.`)
      await loadOverlays()
    } catch (error) {
      setOverlayError(error instanceof Error ? error.message : "Could not rename")
    } finally {
      setOverlaySaving(false)
    }
  }

  const deleteFrame = async (id: string) => {
    const frame = overlayFrames.find((item) => item.id === id)
    if (!frame || !window.confirm(`Delete the frame "${frame.name}"?`)) return
    setOverlaySaving(true)
    setOverlayError("")
    setOverlayNotice("")
    try {
      const response = await fetch(`/api/admin/overlay-frames/${id}`, { method: "DELETE" })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not delete the frame")
      if (overlayFrameId === id) setOverlayFrameId("")
      setOverlayEditing(null)
      setOverlayNotice(`Deleted ${frame.name}.`)
      await loadOverlays()
    } catch (error) {
      setOverlayError(error instanceof Error ? error.message : "Could not delete the frame")
    } finally {
      setOverlaySaving(false)
    }
  }

  const setStreamOverlay = async (id: string | null) => {
    setOverlaySaving(true)
    setOverlayError("")
    setOverlayNotice("")
    try {
      const response = await fetch("/api/admin/overlays/active", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not change the stream overlay")
      setActiveOverlayId(result.active_id ?? null)
      setOverlayNotice(id ? "Overlay is now on stream." : "Stream overlay hidden.")
    } catch (error) {
      setOverlayError(error instanceof Error ? error.message : "Could not change the stream overlay")
    } finally {
      setOverlaySaving(false)
    }
  }

  const deleteOverlay = async (id: string) => {
    const overlay = overlays.find((item) => item.id === id)
    if (!overlay || !window.confirm(`Delete the overlay "${overlay.name}" and its files?`)) return
    setOverlaySaving(true)
    setOverlayError("")
    setOverlayNotice("")
    try {
      const response = await fetch(`/api/admin/overlays/${id}`, { method: "DELETE" })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not delete the overlay")
      setSelectedOverlayId("")
      setOverlayEditing(null)
      setOverlayNotice(`Deleted ${overlay.name}.`)
      await loadOverlays("")
    } catch (error) {
      setOverlayError(error instanceof Error ? error.message : "Could not delete the overlay")
    } finally {
      setOverlaySaving(false)
    }
  }

  const loadObsMicTarget = useCallback(async () => {
    setObsMicLoading(true)
    setObsMicError("")
    setObsMicNotice("")
    try {
      const response = await fetch("/api/admin/obs/mic-target")
      const result = await response.json()
      if (typeof result.source_name === "string") setObsMicSource(result.source_name)
      if (!response.ok || !Array.isArray(result.sources)) {
        throw new Error(result.message || "Could not load OBS microphones")
      }
      setObsMicSources((result.sources as { source_name: string }[]).map((item) => item.source_name))
    } catch (error) {
      setObsMicError(error instanceof Error ? error.message : "Could not load OBS microphones")
    } finally {
      setObsMicLoading(false)
    }
  }, [])

  const loadObsVideos = useCallback(async () => {
    setObsVideoLoading(true)
    setObsVideoError("")
    try {
      const response = await fetch("/api/admin/obs/videos")
      const result = await response.json()
      if (!response.ok || !Array.isArray(result.videos)) {
        throw new Error(result.message || "Could not load OBS videos")
      }
      setObsVideos(result.videos as ObsVideo[])
    } catch (error) {
      setObsVideoError(error instanceof Error ? error.message : "Could not load OBS videos")
    } finally {
      setObsVideoLoading(false)
    }
  }, [])

  const loadObsFilterPresets = useCallback(async () => {
    setObsFilterSaving(true)
    setObsFilterError("")
    try {
      const response = await fetch("/api/admin/obs/filter-presets")
      const result = await response.json()
      if (!response.ok || !Array.isArray(result.presets)) {
        throw new Error(result.message || "Could not load camera filter presets")
      }
      setObsFilterPresets(result.presets as ObsFilterPreset[])
    } catch (error) {
      setObsFilterError(error instanceof Error ? error.message : "Could not load camera filter presets")
    } finally {
      setObsFilterSaving(false)
    }
  }, [])

  const loadJumpscarePresets = useCallback(async () => {
    setJumpscarePresetLoading(true)
    setJumpscarePresetError("")
    try {
      const response = await fetch("/api/admin/obs/jumpscare-presets")
      const result = await response.json()
      if (!response.ok || !Array.isArray(result.presets)) {
        throw new Error(result.message || "Could not load jumpscares")
      }
      setJumpscarePresets(result.presets as JumpscarePreset[])
    } catch (error) {
      setJumpscarePresetError(error instanceof Error ? error.message : "Could not load jumpscares")
    } finally {
      setJumpscarePresetLoading(false)
    }
  }, [])

  const saveJumpscarePreset = async () => {
    const name = jumpscarePresetName.trim()
    if (!name || (!jumpscarePresetFile && !jumpscarePresetUrl.trim())) {
      setJumpscarePresetError("Enter a name and choose an image file or URL.")
      return
    }
    if (jumpscarePresetFile && jumpscarePresetUrl.trim()) {
      setJumpscarePresetError("Choose an image file or URL, not both.")
      return
    }
    setJumpscarePresetSaving(true)
    setJumpscarePresetError("")
    setJumpscarePresetNotice("")
    try {
      const formData = new FormData()
      formData.set("name", name)
      formData.set("hold_seconds", jumpscarePresetHold.trim())
      formData.set("fade_seconds", jumpscarePresetFade.trim())
      formData.set("use_price", jumpscarePresetUsePrice.trim())
      if (jumpscarePresetFile) formData.set("file", jumpscarePresetFile)
      else formData.set("source_url", jumpscarePresetUrl.trim())
      const response = await fetch("/api/admin/obs/jumpscare-presets", {
        method: "POST",
        body: formData,
      })
      const result = await response.json()
      if (!response.ok || !result.preset) {
        throw new Error(result.message || "Could not add jumpscare")
      }
      setJumpscarePresetName("")
      setJumpscarePresetUrl("")
      setJumpscarePresetFile(null)
      setJumpscarePresetHold("")
      setJumpscarePresetFade("")
      setJumpscarePresetUsePrice("")
      setJumpscarePresetNotice(`${result.preset.name} added.`)
      await loadJumpscarePresets()
      setShopAssets(await fetchShopCatalog())
    } catch (error) {
      setJumpscarePresetError(error instanceof Error ? error.message : "Could not add jumpscare")
    } finally {
      setJumpscarePresetSaving(false)
    }
  }

  const updateJumpscarePreset = async (preset: JumpscarePreset) => {
    const name = jumpscarePresetEditName.trim()
    if (!name || (jumpscarePresetEditFile && jumpscarePresetEditUrl.trim())) {
      setJumpscarePresetManageError(
        !name ? "Enter a jumpscare name." : "Choose an image file or URL, not both.",
      )
      return
    }
    setJumpscarePresetSaving(true)
    setJumpscarePresetManageError("")
    setJumpscarePresetNotice("")
    try {
      const formData = new FormData()
      formData.set("name", name)
      formData.set("hold_seconds", jumpscarePresetEditHold.trim())
      formData.set("fade_seconds", jumpscarePresetEditFade.trim())
      formData.set("use_price", jumpscarePresetEditUsePrice.trim())
      if (jumpscarePresetEditFile) formData.set("file", jumpscarePresetEditFile)
      else if (jumpscarePresetEditUrl.trim()) formData.set("source_url", jumpscarePresetEditUrl.trim())
      const response = await fetch(
        `/api/admin/obs/jumpscare-presets/${encodeURIComponent(preset.name)}`,
        { method: "PATCH", body: formData },
      )
      const result = await response.json()
      if (!response.ok || !result.preset) {
        throw new Error(result.message || "Could not update jumpscare")
      }
      setSelectedJumpscarePresetName(result.preset.name)
      setJumpscarePresetLookup(result.preset.name)
      setJumpscarePresetEditName(result.preset.name)
      setJumpscarePresetEditHold(String(result.preset.hold_seconds))
      setJumpscarePresetEditFade(String(result.preset.fade_seconds))
      setJumpscarePresetEditUsePrice(result.preset.use_price_exception ? String(result.preset.use_price) : "")
      setJumpscarePresetEditUrl("")
      setJumpscarePresetEditFile(null)
      setJumpscarePresetNotice(`${result.preset.name} updated.`)
      await loadJumpscarePresets()
      setShopAssets(await fetchShopCatalog())
    } catch (error) {
      setJumpscarePresetManageError(error instanceof Error ? error.message : "Could not update jumpscare")
    } finally {
      setJumpscarePresetSaving(false)
    }
  }

  const removeJumpscarePreset = async (preset: JumpscarePreset) => {
    setJumpscarePresetSaving(true)
    setJumpscarePresetManageError("")
    setJumpscarePresetNotice("")
    try {
      const response = await fetch(
        `/api/admin/obs/jumpscare-presets/${encodeURIComponent(preset.name)}`,
        { method: "DELETE" },
      )
      const result = await response.json()
      if (!response.ok || result.status !== "ok") {
        throw new Error(result.message || "Could not remove jumpscare")
      }
      setSelectedJumpscarePresetName(null)
      setJumpscarePresetLookup("")
      setJumpscarePresetNotice(`${preset.name} removed.`)
      await loadJumpscarePresets()
      setShopAssets(await fetchShopCatalog())
    } catch (error) {
      setJumpscarePresetManageError(error instanceof Error ? error.message : "Could not remove jumpscare")
    } finally {
      setJumpscarePresetSaving(false)
    }
  }

  const saveObsFilterPreset = async () => {
    setObsFilterSaving(true)
    setObsFilterError("")
    setObsFilterNotice("")
    try {
      const response = await fetch("/api/admin/obs/filter-presets", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: obsFilterPresetName, settings: obsFilterDraft }),
      })
      const result = await response.json()
      if (!response.ok || !result.preset) {
        throw new Error(result.message || "Could not save camera filter preset")
      }
      setObsFilterNotice("Filter saved.")
      setObsFilterPresetName("")
      setObsFilterDraft(DEFAULT_OBS_FILTER_PARAMETERS)
      await loadObsFilterPresets()
      setShopAssets(await fetchShopCatalog())
    } catch (error) {
      setObsFilterError(error instanceof Error ? error.message : "Could not save camera filter preset")
    } finally {
      setObsFilterSaving(false)
    }
  }

  const updateObsFilterPreset = async (preset: ObsFilterPreset) => {
    setObsFilterSaving(true)
    setObsFilterManageError("")
    setObsFilterNotice("")
    try {
      const response = await fetch(`/api/admin/obs/filter-presets/${encodeURIComponent(preset.name)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: obsFilterEditName, settings: obsFilterEditDraft }),
      })
      const result = await response.json()
      if (!response.ok || !result.preset) {
        throw new Error(result.message || "Could not update camera filter preset")
      }
      setSelectedObsFilterName(result.preset.name)
      setObsFilterLookup(result.preset.name)
      setObsFilterNotice("Filter updated.")
      await loadObsFilterPresets()
      setShopAssets(await fetchShopCatalog())
    } catch (error) {
      setObsFilterManageError(error instanceof Error ? error.message : "Could not update camera filter preset")
    } finally {
      setObsFilterSaving(false)
    }
  }

  const removeObsFilterPreset = async (preset: ObsFilterPreset) => {
    setObsFilterSaving(true)
    setObsFilterManageError("")
    setObsFilterNotice("")
    try {
      const response = await fetch(`/api/admin/obs/filter-presets/${encodeURIComponent(preset.name)}`, {
        method: "DELETE",
      })
      const result = await response.json()
      if (!response.ok || result.status !== "ok") {
        throw new Error(result.message || "Could not remove camera filter preset")
      }
      setSelectedObsFilterName(null)
      setObsFilterLookup("")
      setObsFilterNotice("Filter removed.")
      await loadObsFilterPresets()
      setShopAssets(await fetchShopCatalog())
    } catch (error) {
      setObsFilterManageError(error instanceof Error ? error.message : "Could not remove camera filter preset")
    } finally {
      setObsFilterSaving(false)
    }
  }

  const resetObsCameraFilter = async () => {
    setObsFilterSaving(true)
    setObsResetError("")
    setObsResetNotice("")
    try {
      const response = await fetch("/api/admin/obs/filter/reset", { method: "POST" })
      const result = await response.json()
      if (!response.ok || result.status !== "ok") {
        throw new Error(result.message || "Could not reset OBS camera effects")
      }
      setObsResetNotice("Camera effects reset.")
    } catch (error) {
      setObsResetError(error instanceof Error ? error.message : "Could not reset OBS camera effects")
    } finally {
      setObsFilterSaving(false)
    }
  }

  const saveObsMicTarget = async () => {
    setObsMicSaving(true)
    setObsMicError("")
    setObsMicNotice("")
    try {
      const response = await fetch("/api/admin/obs/mic-target", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ source_name: obsMicSource }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not save the OBS microphone")
      setObsMicNotice("Microphone saved.")
    } catch (error) {
      setObsMicError(error instanceof Error ? error.message : "Could not save the OBS microphone")
    } finally {
      setObsMicSaving(false)
    }
  }

  const resetObsMicEffects = async () => {
    setObsFilterSaving(true)
    setObsResetError("")
    setObsResetNotice("")
    try {
      const response = await fetch("/api/admin/obs/mic/reset", { method: "POST" })
      const result = await response.json()
      if (!response.ok || result.status !== "ok") {
        throw new Error(result.message || "Could not reset OBS microphone effects")
      }
      setObsResetNotice("Microphone effects reset.")
    } catch (error) {
      setObsResetError(error instanceof Error ? error.message : "Could not reset OBS microphone effects")
    } finally {
      setObsFilterSaving(false)
    }
  }

  const addObsVideo = async () => {
    const name = obsVideoName.trim()
    if (!name) {
      setObsVideoError("Enter a video name.")
      return
    }
    setObsVideoSaving(true)
    setObsVideoError("")
    setObsVideoNotice("")
    try {
      const response = await fetch("/api/admin/obs/videos", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      })
      const result = await response.json()
      if (!response.ok || !result.video) {
        throw new Error(result.message || "Could not add OBS video")
      }
      setObsVideoName("")
      setObsVideoNotice(`${result.video.display_name} added.`)
      await loadObsVideos()
      setShopAssets(await fetchShopCatalog())
    } catch (error) {
      setObsVideoError(error instanceof Error ? error.message : "Could not add OBS video")
    } finally {
      setObsVideoSaving(false)
    }
  }

  const removeObsVideo = async (video: ObsVideo) => {
    if (!window.confirm(
      `Remove "${video.display_name}" from the website? The OBS source, video file, and visibility will be unchanged.`,
    )) return
    setObsVideoSaving(true)
    setObsVideoError("")
    setObsVideoNotice("")
    try {
      const response = await fetch(`/api/admin/obs/videos/${encodeURIComponent(video.slug)}`, {
        method: "DELETE",
      })
      const result = await response.json()
      if (!response.ok || result.status !== "ok") {
        throw new Error(result.message || "Could not remove OBS video")
      }
      setObsVideoNotice(`${video.display_name} removed from the website. OBS source, file, and visibility were unchanged.`)
      await loadObsVideos()
      setShopAssets(await fetchShopCatalog())
    } catch (error) {
      setObsVideoError(error instanceof Error ? error.message : "Could not remove OBS video")
    } finally {
      setObsVideoSaving(false)
    }
  }

  const saveObsTarget = async () => {
    const target = obsCameras.find((camera) =>
      JSON.stringify([camera.scene_name, camera.scene_item_id, camera.source_name]) === obsTargetKey,
    )
    if (!target) {
      setObsTargetError("Select an OBS camera.")
      return
    }
    setObsTargetSaving(true)
    setObsTargetError("")
    setObsTargetNotice("")
    try {
      const response = await fetch("/api/admin/obs/target", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(target),
      })
      const result = await response.json()
      if (!response.ok || !result.target) {
        throw new Error(result.message || "Could not save the OBS camera selection")
      }
      setObsTargetNotice("OBS camera selection saved.")
      try {
        setShopAssets(await fetchShopCatalog())
      } catch (error) {
        console.error("OBS reward availability could not be refreshed:", error)
      }
    } catch (error) {
      setObsTargetError(error instanceof Error ? error.message : "Could not save the OBS camera selection")
    } finally {
      setObsTargetSaving(false)
    }
  }

  const loadRunningMemeAdmin = useCallback(async () => {
    setRunningMemeLoading(true)
    setRunningMemeError("")
    try {
      const itemsResponse = await fetch("/api/admin/running-memes", { cache: "no-store" })
      const itemsResult = await itemsResponse.json()
      if (!itemsResponse.ok || !Array.isArray(itemsResult.items)) {
        throw new Error(itemsResult.message || "Could not load running memes")
      }
      setRunningMemePositions(itemsResult.items)
      setRunningMemePositionDrafts(Object.fromEntries(
        itemsResult.items.map((item: RunningMemePosition) => [item.id, {
          display_name: item.display_name,
          purchase_price: "",
          use_price: "",
        }]),
      ))
    } catch (error) {
      setRunningMemeError(error instanceof Error ? error.message : "Could not load running memes")
    } finally {
      setRunningMemeLoading(false)
    }
  }, [])

  const saveRunningMemePrices = async (
    runningMemeId: string,
    purchasePriceValue: string,
    usePriceValue: string,
    clearBlankPrices = true,
  ) => {
    if (!pointPricing) throw new Error("Pricing is not loaded.")
    const purchasePrice = purchasePriceValue.trim() === "" ? null : parsePointPrice(purchasePriceValue)
    const usePrice = usePriceValue.trim() === ""
      ? null
      : /^\d+$/.test(usePriceValue) && Number.isSafeInteger(Number(usePriceValue))
        ? Number(usePriceValue)
        : NaN
    if ((purchasePriceValue.trim() !== "" && purchasePrice === null) || (usePriceValue.trim() !== "" && !Number.isSafeInteger(usePrice))) {
      throw new Error("Enter a purchase price of -1 or more, and a non-negative whole-number use price.")
    }

    const currentResponse = await fetch("/api/admin/pricing")
    const currentResult = await currentResponse.json()
    if (!currentResponse.ok || !currentResult.pricing) {
      throw new Error(currentResult.message || "Could not load running-meme prices")
    }
    const currentPricing = currentResult.pricing as PointPricing
    const purchaseItems = { ...currentPricing.catalog.running_meme.purchase_items }
    const useItems = { ...currentPricing.catalog.running_meme.use_items }
    if (purchasePrice === null && clearBlankPrices) delete purchaseItems[runningMemeId]
    else if (purchasePrice !== null) purchaseItems[runningMemeId] = purchasePrice
    if (usePrice === null && clearBlankPrices) delete useItems[runningMemeId]
    else if (usePrice !== null) useItems[runningMemeId] = usePrice
    const pricing = {
      ...currentPricing,
      catalog: {
        ...currentPricing.catalog,
        running_meme: {
          ...currentPricing.catalog.running_meme,
          purchase_items: purchaseItems,
          use_items: useItems,
        },
      },
    }
    const response = await fetch("/api/admin/pricing", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pricing, announce_activity: false }),
    })
    const result = await response.json()
    if (!response.ok || !result.pricing) {
      throw new Error(result.message || "Could not save running-meme prices")
    }
    setPointPricing((current) => current
      ? {
          ...current,
          catalog: {
            ...current.catalog,
            running_meme: {
              ...current.catalog.running_meme,
              purchase_items: result.pricing.catalog.running_meme.purchase_items,
              use_items: result.pricing.catalog.running_meme.use_items,
            },
          },
        }
      : result.pricing)
  }

  const createRunningMeme = async () => {
    if ((!runningMemeFile && !runningMemeUrl.trim()) || !runningMemeDisplayName.trim()) {
      setRunningMemeError("Choose an image or enter a URL, and enter a name.")
      return
    }
    if (runningMemeFile && runningMemeUrl.trim()) {
      setRunningMemeError("Choose a file or enter a URL, not both.")
      return
    }
    const purchasePrice = runningMemePurchasePrice.trim() === "" ? null : parsePointPrice(runningMemePurchasePrice)
    const usePrice = runningMemeUsePrice.trim() === ""
      ? null
      : /^\d+$/.test(runningMemeUsePrice) && Number.isSafeInteger(Number(runningMemeUsePrice))
        ? Number(runningMemeUsePrice)
        : NaN
    if ((runningMemePurchasePrice.trim() !== "" && purchasePrice === null) || (runningMemeUsePrice.trim() !== "" && !Number.isSafeInteger(usePrice))) {
      setRunningMemeError("Enter a purchase price of -1 or more, and a non-negative whole-number use price.")
      return
    }
    setRunningMemeSaving(true)
    setRunningMemeError("")
    setRunningMemeNotice("")
    try {
      const uploadData = new FormData()
      if (runningMemeFile) uploadData.set("file", runningMemeFile)
      if (runningMemeUrl.trim()) uploadData.set("source_url", runningMemeUrl.trim())
      uploadData.set("display_name", runningMemeDisplayName)
      const uploadResponse = await fetch("/api/admin/running-memes/assets", {
        method: "POST",
        body: uploadData,
      })
      const uploadResult = await uploadResponse.json()
      if (!uploadResponse.ok || !uploadResult.asset?.asset_id) {
        throw new Error(uploadResult.message || "Could not upload running meme")
      }

      const response = await fetch("/api/admin/running-memes", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          asset_id: uploadResult.asset.asset_id,
          display_name: runningMemeDisplayName,
        }),
      })
      const result = await response.json()
      if (!response.ok || !result.item?.id) {
        throw new Error(result.message || "Could not save running meme")
      }
      await saveRunningMemePrices(result.item.id, runningMemePurchasePrice, runningMemeUsePrice, false)
      setRunningMemeFile(null)
      if (runningMemeFileInputRef.current) runningMemeFileInputRef.current.value = ""
      setRunningMemeUrl("")
      setRunningMemeDisplayName("")
      setRunningMemePurchasePrice("")
      setRunningMemeUsePrice("")
      setRunningMemeNotice(uploadResult.duplicate ? "Existing image added as a running meme." : "Running meme uploaded.")
      await loadRunningMemeAdmin()
      const catalog = await fetchShopCatalog()
      setShopAssets(catalog)
    } catch (error) {
      setRunningMemeError(error instanceof Error ? error.message : "Could not save running meme")
    } finally {
      setRunningMemeSaving(false)
    }
  }

  const updateRunningMemePositionDraft = (
    positionId: string,
    field: keyof RunningMemePositionDraft,
    value: string,
  ) => {
    setRunningMemePositionDrafts((current) => ({
      ...current,
      [positionId]: {
        ...current[positionId],
        [field]: value,
      },
    }))
  }

  const saveRunningMemePosition = async (position: RunningMemePosition) => {
    const draft = runningMemePositionDrafts[position.id]
    if (!draft || !draft.display_name.trim()) {
      setRunningMemeError("Enter a display name.")
      return
    }
    const purchasePrice = draft.purchase_price.trim() === "" ? null : parsePointPrice(draft.purchase_price)
    const usePrice = draft.use_price.trim() === ""
      ? null
      : /^\d+$/.test(draft.use_price) && Number.isSafeInteger(Number(draft.use_price))
        ? Number(draft.use_price)
        : NaN
    if ((draft.purchase_price.trim() !== "" && purchasePrice === null) || (draft.use_price.trim() !== "" && !Number.isSafeInteger(usePrice))) {
      setRunningMemeError("Enter a purchase price of -1 or more, and a non-negative whole-number use price.")
      return
    }
    setRunningMemeSaving(true)
    setRunningMemeError("")
    setRunningMemeNotice("")
    try {
      const response = await fetch("/api/admin/running-memes", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          position_id: position.id,
          display_name: draft.display_name,
        }),
      })
      const result = await response.json()
      if (!response.ok || !result.item?.id) {
        throw new Error(result.message || "Could not update running meme")
      }
      const updatedPosition = result.item as RunningMemePosition
      setRunningMemePositions((current) => current.map((item) =>
        item.id === updatedPosition.id ? updatedPosition : item,
      ))
      setRunningMemePositionDrafts((current) => ({
        ...current,
        [updatedPosition.id]: {
          display_name: updatedPosition.display_name,
          purchase_price: draft.purchase_price,
          use_price: draft.use_price,
        },
      }))
      try {
        await saveRunningMemePrices(position.id, draft.purchase_price, draft.use_price)
      } catch (error) {
        throw new Error(`Running meme details were saved, but prices were not: ${error instanceof Error ? error.message : "Could not save prices"}`)
      }
      const catalog = await fetchShopCatalog()
      setShopAssets(catalog)
      setRunningMemeNotice("Running meme updated.")
    } catch (error) {
      setRunningMemeError(error instanceof Error ? error.message : "Could not update running meme")
    } finally {
      setRunningMemeSaving(false)
    }
  }

  const removeRunningMemePosition = async (position: RunningMemePosition) => {
    if (!window.confirm(`Remove running meme "${position.display_name}"?`)) return
    setRunningMemeSaving(true)
    setRunningMemeError("")
    setRunningMemeNotice("")
    try {
      const response = await fetch(`/api/admin/running-memes/${position.id}`, {
        method: "DELETE",
      })
      const result = await response.json()
      if (!response.ok || !result.pricing) {
        throw new Error(result.message || "Could not remove running meme")
      }
      setPointPricing(result.pricing as PointPricing)
      setRunningMemePositions((current) => current.filter((item) => item.id !== position.id))
      setRunningMemePositionDrafts((current) => {
        const remaining = { ...current }
        delete remaining[position.id]
        return remaining
      })
      setSelectedRunningMemeId(null)
      setRunningMemeNotice("Running meme removed.")
      try {
        setShopAssets(await fetchShopCatalog())
      } catch (error) {
        console.error("Running meme was removed, but the Shop catalog could not be refreshed:", error)
      }
    } catch (error) {
      setRunningMemeError(error instanceof Error ? error.message : "Could not remove running meme")
    } finally {
      setRunningMemeSaving(false)
    }
  }

  const clickerPricingSaveRef = useRef<(() => Promise<void>) | null>(null)
  const savePointPricing = async (announceActivity = false, successNotice = "Pricing saved.") => {
    if (!pointPricing) return
    if (Object.values(pointPricing.obs_rewards.camera_effect_durations).some((value) =>
      !Number.isInteger(value) || (value !== -1 && (value < 1 || value > 86400)),
    )) {
      setPricingError("Camera effect durations must be -1 or 1 to 86,400 seconds.")
      return
    }
    if (Object.values(pointPricing.obs_rewards.mic_effect_durations ?? {}).some((value) =>
      !Number.isInteger(value) || (value !== -1 && (value < 1 || value > 86400)),
    )) {
      setPricingError("Microphone effect durations must be -1 or 1 to 86,400 seconds.")
      return
    }
    if (Object.entries(editedCatalogPrices).some(([key, value]) =>
      key.startsWith("sound-play:")
        ? !/^\d+$/.test(value) || !Number.isSafeInteger(Number(value))
        : key.startsWith("theme:") && value.trim() === ""
          ? false
        : parsePointPrice(value) === null,
    )) {
      setPricingError("Enter a valid price of -1 or a non-negative whole number.")
      return
    }
    setPricingSaving(true)
    setPricingError("")
    setPricingNotice("")
    try {
      await clickerPricingSaveRef.current?.()
      const response = await fetch("/api/admin/pricing", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pricing: pointPricing, announce_activity: announceActivity }),
      })
      const result = await response.json()
      if (!response.ok || !result.pricing) {
        throw new Error(result.message || "Could not save pricing")
      }
      setPointPricing(result.pricing)
      setObsDurationDrafts({})
      setEditedCatalogPrices({})
      setPricingNotice(successNotice)
      try {
        setShopAssets(await fetchShopCatalog())
        setShopError("")
      } catch (error) {
        console.error("Could not refresh the Point Shop after saving settings:", error)
        setShopError("Settings were saved, but the Point Shop could not be refreshed.")
        setPricingError("Settings were saved, but the Point Shop could not be refreshed.")
      }
    } catch (error) {
      setPricingError(error instanceof Error ? error.message : "Could not save pricing")
    } finally {
      setPricingSaving(false)
    }
  }

  const fetchShopCatalog = useCallback(async (): Promise<ShopCatalog> => {
    const response = await fetch("/api/shop/catalog", { cache: "no-store" })
    const result = await response.json()
    if (
      !response.ok
      || !result.emoji
      || !result.sound
      || !result.theme
      || !result.running_meme
      || !Array.isArray(result.obs_rewards)
      || !Array.isArray(result.obs_videos)
      || !Array.isArray(result.obs_filter_presets)
      || !Array.isArray(result.jumpscare_presets)
      || typeof result.button_price !== "number"
      || !result.proposal_prices
    ) {
      throw new Error(result.message || "Could not load the Point Shop")
    }
    setShopProposalPrices(result.proposal_prices)
    return result as ShopCatalog
  }, [])

  const refreshUsableRunningMemes = useCallback(async () => {
    const response = await fetch("/api/running-memes/list", { cache: "no-store" })
    const result = await response.json()
    if (
      !response.ok
      || !Array.isArray(result.items)
      || !result.random
      || typeof result.random.available !== "boolean"
      || typeof result.random.effective_use_price !== "number"
      || !result.random_favorite
      || typeof result.random_favorite.available !== "boolean"
      || typeof result.random_favorite.effective_use_price !== "number"
    ) {
      throw new Error(result.message || "Could not load usable running memes")
    }
    setUsableRunningMemes(result.items as UsableRunningMeme[])
    setRunningMemeRandom(result.random as RunningMemeRandom)
    setRunningMemeRandomFavorite(result.random_favorite as RunningMemeRandom)
    setRunningMemeLoadError("")
  }, [])

  const loadAccountTheme = useCallback(async (): Promise<{
    themes: ThemeOption[]
    selected_theme_id: string
  }> => {
    const response = await fetch("/api/account/theme", { cache: "no-store" })
    const result = await response.json()
    if (!response.ok || !Array.isArray(result.themes) || typeof result.selected_theme_id !== "string") {
      throw new Error(result.message || "Could not load the selected theme")
    }
    return { themes: result.themes as ThemeOption[], selected_theme_id: result.selected_theme_id }
  }, [])

  const refreshAccountThemes = useCallback(async () => {
    const accountTheme = await loadAccountTheme()
    const { themes, selected_theme_id } = accountTheme
    setThemeOptions(themes)
    setSavedThemeId(selected_theme_id)
    return accountTheme
  }, [loadAccountTheme])

  const loadAdminThemes = useCallback(async () => {
    const response = await fetch("/api/admin/themes")
    const result = await response.json()
    if (!response.ok || !Array.isArray(result.themes)) {
      throw new Error(result.message || "Could not load themes")
    }
    setAdminThemes(result.themes)
  }, [])

  const refreshPublicEmojiUrls = useCallback(async () => {
    const response = await fetch("/api/public-emojis", { cache: "no-store" })
    if (!response.ok) throw new Error(`Emoji image list request failed (${response.status})`)
    const result: { name: string; url: string }[] = await response.json()
    setEmojiUrls(Object.fromEntries(result.map((emoji) => [emoji.name, emoji.url])))
  }, [])

  const refreshOwnedAssetLists = useCallback(async () => {
    const [soundResponse, emojiResponse] = await Promise.all([
      fetch("/api/soundboardlist", { cache: "no-store" }),
      fetch("/api/usable-emojis", { cache: "no-store" }),
    ])
    const soundResult = await soundResponse.json()
    const emojiResult = await emojiResponse.json()
    if (!soundResponse.ok) {
      throw new Error(soundResult.message || `Sound list request failed (${soundResponse.status})`)
    }
    if (!emojiResponse.ok) {
      throw new Error(emojiResult.message || `Emoji list request failed (${emojiResponse.status})`)
    }
    if (!Array.isArray(soundResult) || !Array.isArray(emojiResult)) {
      throw new Error("Usable asset lists returned an invalid response")
    }
    setSounds(soundResult)
    setUsableEmojis(emojiResult)
    setAssetLoadError("")
  }, [])

  // Utility: cookies
  const getCookie = (name: string) => {
    const value = `; ${document.cookie}`
    const parts = value.split(`; ${name}=`)
    if (parts.length === 2) return parts.pop()?.split(";").shift()
    return ""
  }

  const setCookie = (name: string, value: string, days: number) => {
    const d = new Date()
    d.setTime(d.getTime() + days * 24 * 60 * 60 * 1000)
    document.cookie = `${name}=${value};expires=${d.toUTCString()};path=/`
  }

  // THEME HANDLER
  useEffect(() => {
    applySiteTheme(activeTheme)
  }, [activeTheme])

  useEffect(() => {
    if (!shopThemePreview) return
    const timeout = window.setTimeout(() => setShopThemePreview(null), 3000)
    return () => window.clearTimeout(timeout)
  }, [shopThemePreview])

  useEffect(() => {
    return () => {
      if (adminThemePreview?.url.startsWith("blob:")) URL.revokeObjectURL(adminThemePreview.url)
    }
  }, [adminThemePreview])

  // USERNAME COOKIE HANDLER
  useEffect(() => {
    setIsChatOnly(window.location.pathname === "/chat")
  }, [])

  useEffect(() => {
    const savedUsername = getCookie("ats_username")
    if (savedUsername) setUsernameInput(savedUsername)
    fetch("/api/auth/session")
      .then((response) => {
        if (!response.ok) throw new Error(`Session request failed (${response.status})`)
        return response.json()
      })
      .then((result) => {
        if (!result.authenticated) {
          pointBalanceBaselineRef.current = null
          setPointAnimations([])
          setCurrentPoints(null)
          setPointsLoading(false)
          return
        }
        returnToArchive()
        acceptPointBalance(result.points)
        setUsername(result.username)
        setCookie("ats_username", result.username, 7)
        setCurrentRank(result.rank)
        setCurrentPermissions(result.permissions ?? null)
        setUsageCosts(result.usage_costs || {})
      })
      .catch(() => {
        setCurrentPoints(null)
        setPointsError(true)
        setPointsLoading(false)
      })
      .finally(() => setSessionRestored(true))
  }, [acceptPointBalance])

  useEffect(() => {
    fetch("/api/admin/ranks")
      .then((response) => response.json())
      .then((result) => setRankOptions(result.ranks || []))
      .catch((error) => console.error("Could not load ranks:", error))
  }, [])

  useEffect(() => {
    if (isAdmin && ["emoji", "soundboard", "themes"].includes(adminView)) {
      void loadPointPricing()
    }
    if (adminView === "pricing" && isAdmin) {
      void loadPointPricing()
      void loadRunningMemeAdmin()
    }
    if (adminView === "obs" && isAdmin) {
      void loadObsTarget()
      void loadObsMicTarget()
      void loadPointPricing()
    }
    if (adminView === "video" && isAdmin) void loadObsVideos()
    if (adminView === "overlay" && isAdmin) void loadOverlays()
    if (adminView === "filters" && isAdmin) {
      void loadObsFilterPresets()
    }
    if (adminView === "jumpscares" && isAdmin) {
      void loadJumpscarePresets()
      void loadPointPricing()
    }
    if (adminView === "running-memes" && isAdmin) {
      void loadRunningMemeAdmin()
      void loadPointPricing()
    }
  }, [adminView, isAdmin, loadPointPricing, loadRunningMemeAdmin, loadObsTarget, loadObsVideos, loadObsFilterPresets, loadJumpscarePresets])

  useEffect(() => {
    let cancelled = false
    let requestInFlight = false
    const refreshStreamingStatus = async () => {
      if (cancelled || requestInFlight || document.visibilityState === "hidden") return
      requestInFlight = true
      try {
        const response = await fetch("/api/admin/streaming", { cache: "no-store" })
        const result = await response.json()
        if (!response.ok || typeof result.streaming !== "boolean") {
          throw new Error(result.message || "Could not load streaming status")
        }
        if (!cancelled) setIsStreaming(result.streaming)
      } catch (error) {
        if (!cancelled) console.error("Could not load streaming status:", error)
      } finally {
        requestInFlight = false
      }
    }

    void refreshStreamingStatus()
    const interval = window.setInterval(() => void refreshStreamingStatus(), 1000)
    const handleVisibilityChange = () => {
      if (document.visibilityState === "visible") void refreshStreamingStatus()
    }
    document.addEventListener("visibilitychange", handleVisibilityChange)
    return () => {
      cancelled = true
      window.clearInterval(interval)
      document.removeEventListener("visibilitychange", handleVisibilityChange)
    }
  }, [])

  useEffect(() => {
    if (!isAdmin) return
    let cancelled = false
    setStreamSettingsLoading(true)
    fetch("/api/admin/streaming/settings")
      .then(async (response) => {
        const result = await response.json()
        if (!response.ok) throw new Error(result.message || "Could not load stream settings")
        if (!cancelled) {
          setStreamPointSettings({
            points_per_interval: String(result.points_per_interval),
            interval_seconds: String(result.interval_seconds),
          })
        }
      })
      .catch((error) => {
        if (!cancelled) {
          setAdminError(error instanceof Error ? error.message : "Could not load stream settings")
        }
      })
      .finally(() => {
        if (!cancelled) setStreamSettingsLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [isAdmin])

  useEffect(() => {
    if (!isAdmin) return
    let cancelled = false
    setInitialAccountPointsLoading(true)
    fetch("/api/admin/initial-account-points")
      .then(async (response) => {
        const result = await response.json()
        if (!response.ok) throw new Error(result.message || "Could not load initial account points")
        if (!isValidPointBalance(result.initial_points)) {
          throw new Error("Initial account points response was invalid")
        }
        if (!cancelled) setInitialAccountPoints(String(result.initial_points))
      })
      .catch((error) => {
        if (!cancelled) {
          setAdminError(error instanceof Error ? error.message : "Could not load initial account points")
        }
      })
      .finally(() => {
        if (!cancelled) setInitialAccountPointsLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [isAdmin])

  useEffect(() => {
    if (adminView !== "running-memes" || !isAdmin) return
    let cancelled = false
    setRunningMemeSpeedLoading(true)
    fetch("/api/admin/running-memes/settings")
      .then(async (response) => {
        const result = await response.json()
        if (!response.ok || typeof result.speed_modifier !== "number") {
          throw new Error(result.message || "Could not load running meme speed")
        }
        if (!cancelled) setRunningMemeSpeedModifier(result.speed_modifier.toFixed(1))
      })
      .catch((error) => {
        if (!cancelled) {
          setAdminError(error instanceof Error ? error.message : "Could not load running meme speed")
        }
      })
      .finally(() => {
        if (!cancelled) setRunningMemeSpeedLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [adminView, isAdmin])

  useEffect(() => {
    if (!username) {
      setCurrentModerationStatus(null)
      return
    }

    let cancelled = false
    const refreshModerationStatus = async () => {
      try {
        const response = await fetch(`/api/admin/users/${encodeURIComponent(username)}`)
        const result = await response.json()
        if (!response.ok || !result.user) {
          throw new Error(result.message || "Could not load moderation status")
        }
        if (!cancelled) {
          setCurrentModerationStatus({
            chat_timeout_until: typeof result.user.chat_timeout_until === "string"
              ? result.user.chat_timeout_until
              : null,
          })
        }
      } catch (error) {
        if (!cancelled) console.error("Could not load moderation status:", error)
      }
    }

    void refreshModerationStatus()
    const intervalId = window.setInterval(() => void refreshModerationStatus(), 5000)
    return () => {
      cancelled = true
      window.clearInterval(intervalId)
    }
  }, [username])

  useEffect(() => {
    if (nextTimeoutDeadline === null) return
    const timeoutId = window.setTimeout(
      () => setTimeoutClock(Date.now()),
      Math.max(0, nextTimeoutDeadline - Date.now()) + 10,
    )
    return () => window.clearTimeout(timeoutId)
  }, [nextTimeoutDeadline])

  useEffect(() => {
    if (isChatRestricted) setShowEmojiPanel(false)
  }, [isChatRestricted])

  useEffect(() => {
    userInfoPanelRef.current = { ...userInfoPanelRef.current, open: showUserInfoPanel }
  }, [showUserInfoPanel])

  useEffect(() => {
    managedUserRef.current = managedUser
  }, [managedUser])

useEffect(() => {
  if (!isAdmin) return
  const audioContext = new AudioContext()
  const localAudioElements = localAudioElementsRef.current
  localAudioContextRef.current = audioContext
  const resumeAudio = () => {
    if (audioContext.state === "suspended") {
      void audioContext.resume().catch((error: unknown) => {
        console.error("Local audio context could not be resumed:", error)
      })
    }
  }
  document.addEventListener("pointerdown", resumeAudio)
  document.addEventListener("keydown", resumeAudio)
  return () => {
    document.removeEventListener("pointerdown", resumeAudio)
    document.removeEventListener("keydown", resumeAudio)
    localAudioElements.forEach((audio) => {
      audio.pause()
      audio.removeAttribute("src")
      audio.load()
    })
    localAudioElements.clear()
    localAudioContextRef.current = null
    void audioContext.close()
  }
}, [isAdmin])

// SOCKET CONNECTION
useEffect(() => {
  if (!username) return;

  // Cleanup
  socketRef.current?.disconnect();

  socketRef.current = io(window.location.origin, {
    query: { username },
    transports: ['polling', 'websocket'],
    autoConnect: false,
  });

  const socket = socketRef.current;

  const refreshVisibleUserInfo = async (changedUsername?: string) => {
    if (!userInfoPanelRef.current.open || !username ||
      userInfoPanelRef.current.username.toLowerCase() !== username.toLowerCase() ||
      (changedUsername && changedUsername.toLowerCase() !== username.toLowerCase())) return
    try {
      const response = await fetch("/api/account/profile")
      const result = await response.json()
      if (!response.ok || !result.user) throw new Error(result.message || "Could not refresh profile")
      setUserInfo(result.user)
      setUserInfoError("")
    } catch (error) {
      const message = error instanceof Error ? error.message : "Could not refresh profile"
      setUserInfoError(message)
      console.error("Could not refresh account information:", error)
    }
  }


	socket.on('connect', () => {
	  socket.emit('getusers');
	});

	const localAudioContext = isAdmin ? localAudioContextRef.current : null
	const localAudioElements = localAudioElementsRef.current
	const playLocalAudio = (src: string, loudness = 1) => {
	  if (!localAudioContext) return
	  const audio = new Audio(src)
	  const source = localAudioContext.createMediaElementSource(audio)
	  const gain = localAudioContext.createGain()
	  gain.gain.value = Math.max(0, Math.min(2, loudness))
	  source.connect(gain)
	  gain.connect(localAudioContext.destination)
	  localAudioElements.add(audio)
	  audio.addEventListener("ended", () => localAudioElements.delete(audio), { once: true })
	  audio.addEventListener("error", () => {
	    localAudioElements.delete(audio)
	    console.error("Local audio playback failed:", audio.error)
	  }, { once: true })
	  if (localAudioContext.state === "suspended") {
	    void localAudioContext.resume().catch((error: unknown) => {
	      console.error("Local audio context could not be resumed:", error)
	    })
	  }
	  void audio.play().catch((error: unknown) => {
	    localAudioElements.delete(audio)
	    if (error instanceof Error && error.name === "NotAllowedError") {
	      console.error("Local audio playback was blocked; allow audio playback for this site.")
	    } else {
	      console.error("Local audio playback failed:", error)
	    }
	  })
	}

	if (isAdmin) {
	  socket.on('button_press_audio', (event: { action_id?: unknown }) => {
	    if (typeof event?.action_id !== "string" || !/^[a-f\d]{24}$/i.test(event.action_id)) return
	    playLocalAudio("/sounds/button/button-placeholder.mp3")
	  })

	  socket.on('button_reward_audio', (event: { action_id?: unknown }) => {
	    if (typeof event?.action_id !== "string" || !/^[a-f\d]{24}$/i.test(event.action_id)) return
	    playLocalAudio("/sounds/button/yay-placeholder.mp3")
	  })

	  socket.on('playsound', (event: { file?: unknown; loudness?: unknown }) => {
	    if (
	      typeof event?.file !== "string"
	      || !event.file
	      || event.file === "."
	      || event.file === ".."
	      || /[\\/]/.test(event.file)
	    ) return
	    const loudness = typeof event.loudness === "number" && Number.isFinite(event.loudness)
	      ? event.loudness
	      : 1
	    playLocalAudio(`/sounds/soundboard/${encodeURIComponent(event.file)}.mp3`, loudness)
	  })

	  socket.on('jumpscare_local_audio', (event: { job_id?: unknown }) => {
	    if (
	      typeof event?.job_id !== "string"
	      || !/^[a-f\d]{24}$/i.test(event.job_id)
	      || playedLocalJumpscareIdsRef.current.has(event.job_id)
	    ) return
	    playedLocalJumpscareIdsRef.current.add(event.job_id)
	    playLocalAudio('/sounds/jumpscare/jumpscare-placeholder.mp3')
	  })

	  socket.on('tts_generated', (event: { _id?: unknown; filepath?: unknown }) => {
	    if (typeof event?._id !== "string" || !/^[a-f\d]{24}$/i.test(event._id)) return
	    if (playedLocalTtsIdsRef.current.has(event._id)) return
	    const mp3Filepath = `sounds/tts/${event._id}_tts.mp3`
	    const wavFilepath = `sounds/tts/${event._id}_tts.wav`
	    const filepath = event.filepath === undefined ? mp3Filepath : event.filepath
	    if (filepath !== mp3Filepath && filepath !== wavFilepath) return
	    playedLocalTtsIdsRef.current.add(event._id)
	    if (playedLocalTtsIdsRef.current.size > 100) {
	      const oldestId = playedLocalTtsIdsRef.current.values().next().value
	      if (oldestId) playedLocalTtsIdsRef.current.delete(oldestId)
	    }
	    playLocalAudio(`/${filepath}`)
	  })
	}

	socket.on('achievements_pending', () => {
		window.dispatchEvent(new Event(ACHIEVEMENT_CHECK_EVENT))
	})
	socket.on('points_changed', () => {
	  void refreshCurrentPoints()
	  void refreshVisibleUserInfo(username)
	});

  socket.on('usage_costs_changed', () => {
    void refreshOwnedAssetLists().catch((error) => {
      console.error("Could not refresh soundboard prices:", error)
    })
    void fetch("/api/auth/session")
      .then((response) => {
        if (!response.ok) throw new Error(`Session request failed (${response.status})`)
        return response.json()
      })
      .then((result) => {
        if (result.authenticated === true) setUsageCosts(result.usage_costs || {})
      })
      .catch((error) => console.error("Could not refresh action prices:", error))

    setShopLoading(true)
    setShopError("")
    void fetchShopCatalog()
      .then((catalog) => setShopAssets(catalog))
      .catch((error) => {
        setShopError(error instanceof Error ? error.message : "Could not refresh Point Shop prices")
        console.error("Could not refresh Point Shop prices:", error)
      })
      .finally(() => setShopLoading(false))
  });

  socket.on('chat_message', (msg: ChatMessage) => {
    setChatMessages((prev) =>
      msg.id && prev.some((existing) => existing.id === msg.id) ? prev : [...prev, msg],
    );
    if (msg.system || (msg.user && msg.user.toLowerCase() === username.toLowerCase())) {
      void refreshVisibleUserInfo()
    }
  });

  socket.on('chat_message_deleted', (event: { messageId: string; system?: boolean }) => {
    if (!event?.messageId) return
    setChatMessages((messages) => event.system
      ? messages.filter((message) => message.id !== event.messageId)
      : messages.map((message) =>
          message.id === event.messageId
            ? {
                id: message.id,
                system: true,
                message: "message deleted",
                deleted: true,
              }
            : message,
        ),
    )
  })

  socket.on('chat_message_rejected', (result: { message: string; text?: string }) => {
    if (result.text) setChatInput((current) => current || result.text || "")
    setChatError(result.message || "Your message could not be sent")
  });

  socket.on('chat_history', (msgs: ChatMessage[]) => {
    setChatMessages(msgs);
  });

  socket.on('chat_events_changed', () => {
    void refreshChatEvents()
  })

  socket.on('asset_catalog_changed', (event: { asset_type: "sound" | "emoji" | "theme" | "running_meme" }) => {
    void refreshOwnedAssetLists().catch((error) => {
      console.error("Could not refresh usable assets:", error)
    })
    if (event?.asset_type === "emoji") {
      void refreshPublicEmojiUrls().catch((error) => {
        console.error("Could not refresh public emoji images:", error)
      })
    }
    if (event?.asset_type === "theme") {
      void refreshAccountThemes()
        .catch((error) => {
          console.error("Could not refresh themes:", error)
        })
    }
    if (event?.asset_type === "running_meme") {
      void refreshUsableRunningMemes().catch((error) => {
        setRunningMemeLoadError(
          error instanceof Error ? error.message : "Could not refresh usable running memes",
        )
        console.error("Could not refresh usable running memes:", error)
      })
    }
  })

  socket.on('badge_catalog_changed', () => {
    if (isAdmin) void loadAdminBadges()
  })

  socket.on('badge_data_changed', (event: { usernames?: string[] }) => {
    const usernames = event?.usernames ?? []
    if (usernames.some((changed) => changed.toLowerCase() === username.toLowerCase())) {
      void fetch("/api/account/profile")
        .then(async (response) => {
          const result = await response.json()
          if (!response.ok || !result.user) throw new Error(result.message || "Could not refresh profile")
          setUserInfo((current) => current?.username === username ? result.user : current)
          setUserBadgeSelection(result.user.visible_badge_id ?? "")
        })
        .catch((error) => console.error("Could not refresh badge ownership:", error))
    }
    const managedUsername = managedUserRef.current?.username
    if (managedUsername && usernames.some((changed) => changed.toLowerCase() === managedUsername.toLowerCase())) {
      void fetch(`/api/admin/users/${encodeURIComponent(managedUsername)}`)
        .then(async (response) => {
          const result = await response.json()
          if (!response.ok || !result.user) throw new Error(result.message || "Could not refresh managed user badges")
          setManagedUser((current) =>
            current?.username.toLowerCase() === managedUsername.toLowerCase() ? result.user : current,
          )
        })
        .catch((error) => console.error("Could not refresh managed user badges:", error))
    }
  })

  socket.on('rank_changed', (change: {
    username: string
    rank: string
    rank_color: string | null
    permissions?: RolePermissions | null
    usage_costs?: Record<string, number>
  }) => {
    void refreshVisibleUserInfo(change.username)
    setChatMessages((messages) =>
      messages.map((message) =>
        !message.system && message.user === change.username
          ? { ...message, rank: change.rank, rank_color: change.rank_color }
          : message
      )
    );
    setOnlineUserRanks((ranks) => ({
      ...ranks,
      [change.username]: { rank: change.rank, rank_color: change.rank_color },
    }));
    if (change.username.toLowerCase() === username.toLowerCase()) {
      setCurrentRank(change.rank);
      setCurrentPermissions(change.permissions ?? null)
      if (change.usage_costs) setUsageCosts(change.usage_costs)
    }
    const managedUsername = managedUserRef.current?.username
    if (managedUsername?.toLowerCase() === change.username.toLowerCase()) {
      void fetch(`/api/admin/users/${encodeURIComponent(managedUsername)}`)
        .then(async (response) => {
          const result = await response.json()
          if (!response.ok || !result.user) throw new Error(result.message || "Could not refresh managed user rank")
          setManagedUser((current) =>
            current?.username.toLowerCase() === change.username.toLowerCase() ? result.user : current,
          )
        })
        .catch((error) => console.error("Could not refresh managed user rank:", error))
    }
  });

  socket.on('online_user_ranks', (ranks: Record<string, { rank: string; rank_color: string | null }>) => {
    setOnlineUserRanks(ranks);
  });

  socket.on('update_users', (users: string[]) => {
    console.log('ðŸ‘¥ Online update:', users);  // DEBUG
    setOnlineUsers(users);
  });

  socket.on('streaming_status', (status: { streaming: boolean }) => {
    setIsStreaming(status.streaming === true);
  });

  socket.connect();

  return () => {
    socket.disconnect();
  };
}, [username, isAdmin, fetchShopCatalog, refreshAccountThemes, refreshCurrentPoints, refreshPublicEmojiUrls, refreshOwnedAssetLists, refreshUsableRunningMemes, loadAdminBadges, refreshChatEvents]);

// CHAT
useEffect(() => {
  if (!username) return;

  const fetchHistory = async () => {
    try {
      const res = await fetch(`/api/chathistory`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const msgs: ChatMessage[] = await res.json();
      setChatMessages(msgs);
    } catch (err) {
      console.error('Failed chat history fetch:', err);
    }
  };

  fetchHistory();
}, [username]);

//LIST OF USERS
useEffect(() => {
  const handleUnload = () => {
    socketRef.current?.emit('user-leave', username);
  };

  window.addEventListener('beforeunload', handleUnload);
  window.addEventListener('pagehide', handleUnload);

  return () => {
    window.removeEventListener('beforeunload', handleUnload);
    window.removeEventListener('pagehide', handleUnload);
  };
}, [username]);

  // AUTO SCROLL CHAT
  useEffect(() => {
    if (chatBoxRef.current) chatBoxRef.current.scrollTop = chatBoxRef.current.scrollHeight
  }, [chatMessages])

// Load public emoji URLs for chat rendering separately from owned composer assets.
useEffect(() => {
  const loadEmojis = async () => {
    try {
      const res = await fetch("/api/public-emojis", { cache: "no-store" });
      if (!res.ok) throw new Error(res.statusText);
      const data: { name: string; url: string }[] = await res.json();
      setEmojiUrls(Object.fromEntries(data.map((emoji) => [emoji.name, emoji.url])))
    } catch (err) {
      console.error("Failed to load public emojis:", err);
    }
  };

  loadEmojis();
}, [])

// The backend returns only assets usable by the signed-in account.
useEffect(() => {
  setSounds([])
  setUsableEmojis([])
  setAssetLoadError("")
  if (!username) {
    setAssetListsLoading(false)
    return
  }

  let cancelled = false
  setAssetListsLoading(true)
  const loadUsableAssets = async () => {
    try {
      const [soundResponse, emojiResponse] = await Promise.all([
        fetch("/api/soundboardlist", { cache: "no-store" }),
        fetch("/api/usable-emojis", { cache: "no-store" }),
      ])
      const soundResult = await soundResponse.json()
      const emojiResult = await emojiResponse.json()
      if (!soundResponse.ok) {
        throw new Error(soundResult.message || `Sound list request failed (${soundResponse.status})`)
      }
      if (!emojiResponse.ok) {
        throw new Error(emojiResult.message || `Emoji list request failed (${emojiResponse.status})`)
      }
      if (!Array.isArray(soundResult) || !Array.isArray(emojiResult)) {
        throw new Error("Usable asset lists returned an invalid response")
      }
      if (cancelled) return
      setSounds(soundResult)
      setUsableEmojis(emojiResult)
    } catch (err) {
      if (cancelled) return
      setAssetLoadError(err instanceof Error ? err.message : "Usable assets could not be loaded")
      console.error("Failed to load usable assets:", err)
    } finally {
      if (!cancelled) setAssetListsLoading(false)
    }
  };

  void loadUsableAssets()
  return () => {
    cancelled = true
  }
}, [username, currentPermissions])

useEffect(() => {
  setUsableRunningMemes([])
  setRunningMemeRandom({
    id: "random",
    available: false,
    effective_use_price: -1,
  })
  setRunningMemeRandomFavorite({
    id: "random_favorite",
    available: false,
    effective_use_price: -1,
  })
  setRunningMemeLoadError("")
  if (!username) return

  let cancelled = false
  void refreshUsableRunningMemes().catch((error) => {
    if (cancelled) return
    setRunningMemeLoadError(
      error instanceof Error ? error.message : "Could not load usable running memes",
    )
    console.error("Could not load usable running memes:", error)
  })
  return () => {
    cancelled = true
  }
}, [refreshUsableRunningMemes, username, currentPermissions])

useEffect(() => {
  setShopAssets({ emoji: [], sound: [], theme: [], running_meme: [], obs_rewards: [], obs_videos: [], obs_filter_presets: [], jumpscare_presets: [], button_price: null })
  setShopError("")
  if (!username) {
    setShopLoading(false)
    return
  }

  let cancelled = false
  setShopLoading(true)
  void fetchShopCatalog()
    .then((catalog) => {
      if (!cancelled) setShopAssets(catalog)
    })
    .catch((error) => {
      if (!cancelled) {
        setShopError(error instanceof Error ? error.message : "Could not load the Point Shop")
        console.error("Could not load Point Shop:", error)
      }
    })
    .finally(() => {
      if (!cancelled) setShopLoading(false)
    })
  return () => {
    cancelled = true
  }
}, [fetchShopCatalog, username, currentPermissions])

useEffect(() => {
  if (!username) {
    setThemeOptions([STANDARD_THEME])
    setActiveThemeId(STANDARD_THEME_ID)
    setSavedThemeId(STANDARD_THEME_ID)
    setThemePickerOpen(false)
    return
  }

  let cancelled = false
  void loadAccountTheme()
    .then(({ themes, selected_theme_id }) => {
      if (cancelled) return
      setThemeOptions(themes)
      setSavedThemeId(selected_theme_id)
      setActiveThemeId(selected_theme_id)
      setThemeError("")
    })
    .catch((error) => {
      if (!cancelled) {
        setThemeError(error instanceof Error ? error.message : "Could not load the selected theme")
        console.error("Could not load the selected theme:", error)
      }
    })
  return () => {
    cancelled = true
  }
}, [loadAccountTheme, username])

useEffect(() => {
  if (!isAdmin || (adminView !== "pricing" && adminView !== "themes")) return
  void loadAdminThemes().catch((error) => {
    setAdminThemeManageError(error instanceof Error ? error.message : "Could not load themes")
    console.error("Could not load themes:", error)
  })
}, [adminView, isAdmin, loadAdminThemes])

useEffect(() => {
  if (themePickerOpen) {
    setThemePickerOpen(false)
    setActiveThemeId(savedThemeId)
  }
  setAdminThemePreview(null)
}, [activeTab, adminView, shopCategory])



  // STATE: Meme + TTS inputs
  const [faceMemeTop, setFaceMemeTop] = useState("")
  const [faceMemeBottom, setFaceMemeBottom] = useState("")
  const [imageMemeImage, setImageMemeImage] = useState("")
  const [imageMemeFile, setImageMemeFile] = useState<File | null>(null)
  const [imageMemeFileData, setImageMemeFileData] = useState<string | null>(null)
  const [imageMemeUrlPreview, setImageMemeUrlPreview] = useState<string | null>(null)
  const [imageMemePreviewLoading, setImageMemePreviewLoading] = useState(false)
  const [imageMemePreviewError, setImageMemePreviewError] = useState("")
  const [imageMemeTop, setImageMemeTop] = useState("")
  const [imageMemeBottom, setImageMemeBottom] = useState("")
  const [ttsText, setTtsText] = useState("")
  const [ttsLanguage, setTtsLanguage] = useState("en")

  useEffect(() => {
    const sourceUrl = imageMemeImage.trim()
    setImageMemeUrlPreview(null)
    setImageMemePreviewLoading(false)
    setImageMemePreviewError("")
    if (!sourceUrl || imageMemeFile) return

    const controller = new AbortController()
    const timeout = window.setTimeout(async () => {
      setImageMemePreviewLoading(true)
      try {
        const response = await fetch("/api/imagememe/preview", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ url: sourceUrl }),
          signal: controller.signal,
        })
        if (!response.ok) {
          const result = await response.json().catch(() => null)
          throw new Error(result?.message || `Image URL could not be loaded (HTTP ${response.status})`)
        }
        const imageBlob = await response.blob()
        if (imageBlob.type !== "image/jpeg") {
          throw new Error("The image URL did not return a supported image")
        }
        const imageData = await new Promise<string>((resolve, reject) => {
          const reader = new FileReader()
          reader.onload = () => typeof reader.result === "string"
            ? resolve(reader.result)
            : reject(new Error("The image preview could not be prepared"))
          reader.onerror = () => reject(new Error("The image preview could not be prepared"))
          reader.readAsDataURL(imageBlob)
        })
        if (!controller.signal.aborted) setImageMemeUrlPreview(imageData)
      } catch (error) {
        if (!controller.signal.aborted) {
          setImageMemePreviewError(
            error instanceof Error ? error.message : "The image preview could not be loaded",
          )
        }
      } finally {
        if (!controller.signal.aborted) setImageMemePreviewLoading(false)
      }
    }, 350)

    return () => {
      window.clearTimeout(timeout)
      controller.abort()
    }
  }, [imageMemeImage, imageMemeFile])

  useEffect(() => {
    setJumpscarePhotoBlob(null)
    setJumpscarePhotoPreviewUrl(null)
    setJumpscarePhotoPreviewError("")
    setJumpscarePhotoPreviewLoading(false)

    let previewObjectUrl: string | null = null
    if (jumpscarePhotoFile) {
      previewObjectUrl = URL.createObjectURL(jumpscarePhotoFile)
      setJumpscarePhotoPreviewUrl(previewObjectUrl)
      return () => {
        if (previewObjectUrl) URL.revokeObjectURL(previewObjectUrl)
      }
    }

    const sourceUrl = jumpscarePhotoUrl.trim()
    if (!sourceUrl) return

    const controller = new AbortController()
    const timeout = window.setTimeout(async () => {
      setJumpscarePhotoPreviewLoading(true)
      try {
        let parsedUrl: URL
        try {
          parsedUrl = new URL(sourceUrl)
        } catch {
          throw new Error("Enter a valid image URL")
        }
        const isLocalArchive = parsedUrl.origin === window.location.origin && (
          /^\/(?:static\/)?img\/meme\/(?:facememe|imagememe|normalmeme)\/archive\/[^/]+$/.test(parsedUrl.pathname)
          || /^\/api\/archive\/(?:facememe|imagememe)\/thumbnail\/[^/]+$/.test(parsedUrl.pathname)
        )
        let body: BodyInit
        let headers: HeadersInit | undefined
        if (isLocalArchive) {
          const archiveResponse = await fetch(parsedUrl.href, {
            credentials: "same-origin",
            redirect: "error",
            signal: controller.signal,
          })
          if (!archiveResponse.ok) {
            throw new Error(
              archiveResponse.status === 403
                ? "Archive access is required for this image."
                : `Image URL could not be loaded (HTTP ${archiveResponse.status})`,
            )
          }
          const archiveImage = await archiveResponse.blob()
          const form = new FormData()
          form.set("file", archiveImage, "archive-image")
          body = form
        } else {
          headers = { "Content-Type": "application/json" }
          body = JSON.stringify({ url: sourceUrl })
        }
        const response = await fetch("/api/jumpscare/preview", {
          method: "POST",
          headers,
          body,
          signal: controller.signal,
        })
        if (!response.ok) {
          const result = await response.json().catch(() => null)
          throw new Error(result?.message || `Image URL could not be loaded (HTTP ${response.status})`)
        }
        const imageBlob = await response.blob()
        if (!imageBlob.type.startsWith("image/")) {
          throw new Error("The image URL did not return a supported image")
        }
        if (!controller.signal.aborted) {
          previewObjectUrl = URL.createObjectURL(imageBlob)
          setJumpscarePhotoBlob(imageBlob)
          setJumpscarePhotoPreviewUrl(previewObjectUrl)
        }
      } catch (error) {
        if (!controller.signal.aborted) {
          setJumpscarePhotoPreviewError(
            error instanceof Error ? error.message : "The image preview could not be loaded",
          )
        }
      } finally {
        if (!controller.signal.aborted) setJumpscarePhotoPreviewLoading(false)
      }
    }, 350)

    return () => {
      window.clearTimeout(timeout)
      controller.abort()
      if (previewObjectUrl) URL.revokeObjectURL(previewObjectUrl)
    }
  }, [jumpscarePhotoFile, jumpscarePhotoUrl])

  const filteredSounds = sounds.filter((s) => s.title.toLowerCase().includes(soundSearch.toLowerCase()))
  const filteredRunningMemes = usableRunningMemes.filter((meme) =>
    meme.display_name.toLowerCase().includes(runningMemeSearch.trim().toLowerCase()),
  )
  const filteredShopAssets = (category: "emoji" | "sound" | "theme" | "running_meme") => {
    const query = (
      category === "emoji"
        ? emojiShopSearch
        : category === "sound"
          ? soundShopSearch
          : category === "theme"
            ? themeShopSearch
            : runningMemeShopSearch
    ).trim().toLowerCase()
    const statusOrder = { available: 0, owned: 1, unavailable: 2 }
    const filtered = shopAssets[category]
      .filter((asset) => `${asset.title ?? ""} ${asset.name}`.toLowerCase().includes(query))
    if (category === "running_meme") {
      return filtered.sort((left, right) => statusOrder[left.status] - statusOrder[right.status])
    }
    return filtered.sort((left, right) =>
        statusOrder[left.status] - statusOrder[right.status]
        || compareNaturalNames(left.name, right.name),
    )
  }
  const editableStaffRoleIds = currentPermissions?.capabilities.edit_staff_role_ids
  const isAdminRankManager = permission("admin_console")
  const moderatorRankNames = ["vip", "user"]
  const rankPowerOrder = [
    "streamerling moderator",
    "vip moderator",
    "moderator",
    "streamerling",
    "vip",
    "user",
  ]
  const assignableRankOptions = rankOptions
    .filter((option) =>
      !option.rank_immutable
      && (isAdminRankManager
        ? option.staff === false && permission("assign_non_staff_rank")
          || option.staff === true
            && Array.isArray(editableStaffRoleIds)
            && editableStaffRoleIds.includes(option.id)
        : option.staff === false
          && moderatorRankNames.includes(option.rank.toLowerCase())
          && permission("assign_non_staff_rank")),
    )
    .sort((left, right) => {
      const leftOrder = rankPowerOrder.indexOf(left.rank.toLowerCase())
      const rightOrder = rankPowerOrder.indexOf(right.rank.toLowerCase())
      if (leftOrder < 0) return rightOrder < 0 ? 0 : 1
      if (rightOrder < 0) return -1
      return leftOrder - rightOrder
    })
  const canChangeManagedUserRank = Boolean(
    managedUser
    && permission("manage_ranks")
    && assignableRankOptions.length > 0
    && !managedUser.rank_immutable
    && (isAdminRankManager
      ? managedUser.staff
        ? Array.isArray(editableStaffRoleIds) && editableStaffRoleIds.includes(managedUser.rank_id)
        : managedUser.staff === false && permission("edit_non_staff_rank")
      : managedUser.staff === false
        && moderatorRankNames.includes(managedUser.rank.toLowerCase())
        && permission("edit_non_staff_rank"))
    && (
      managedUser.username.toLowerCase() !== username.toLowerCase()
      || permission("edit_self")
    ),
  )
  const timeoutStaffRoleIds = currentPermissions?.capabilities.timeout_staff_role_ids
  const canTimeoutManagedUser = Boolean(
    managedUser
    && permission("manage_timeouts")
    && (managedUser.staff
      ? Array.isArray(timeoutStaffRoleIds) && timeoutStaffRoleIds.includes(managedUser.rank_id)
      : managedUser.staff === false && permission("timeout_non_staff")),
  )

  useEffect(() => {
    if ((adminView === "polls" && !permission("panel_access")) || (!isAdmin && adminView !== "polls")) {
      setAdminView("users")
    }
  }, [adminView, currentPermissions, isAdmin])

  // --- Authentication + Admin logic ---
  const joinAsUsername = (name: string, rank: string, permissions: RolePermissions | null) => {
    setSounds([])
    setUsableEmojis([])
    setAssetLoadError("")
    setAssetListsLoading(true)
    setShowEmojiPanel(false)
    setUsername(name)
    setCurrentModerationStatus(null)
    setCookie("ats_username", name, 7)
    setCurrentRank(rank)
    setCurrentPermissions(permissions)
  }

  const handleLoginSubmit = async () => {
    const name = usernameInput.trim()
    setAuthError("")
    if (!name) {
      setAuthError("Enter your username.")
      return
    }
    if (!passwordInput) {
      setAuthError("Enter your password.")
      return
    }
    try {
      const response = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: name, password: passwordInput }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Login failed")
      returnToArchive()
      if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
      joinAsUsername(result.username, result.rank, result.permissions ?? null)
      acceptPointBalance(result.points)
      setUsageCosts(result.usage_costs || {})
      setPasswordInput("")
      setAuthError("")
    } catch (error) {
      setAuthError(error instanceof Error ? error.message : "Login failed")
    }
  }

  const handleRegistrationSubmit = async (event: React.FormEvent) => {
    event.preventDefault()
    const name = registrationUsername.trim()
    setAuthError("")
    if (!name) {
      setAuthError("Enter a username.")
      return
    }
    if (!isValidEmail(emailInput)) {
      setAuthError("Enter a valid email address.")
      return
    }
    if (registrationPassword.length < 8 || registrationPassword.length > 256) {
      setAuthError("Password must be between 8 and 256 characters.")
      return
    }
    if (registrationPassword !== passwordConfirmation) {
      setAuthError("Passwords do not match.")
      return
    }
    try {
      const response = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          intent: "register",
          username: name,
          email: emailInput.trim(),
          password: registrationPassword,
          confirmation: passwordConfirmation,
        }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Account creation failed")
      returnToArchive()
      if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
      joinAsUsername(result.username, result.rank, result.permissions ?? null)
      acceptPointBalance(result.points)
      setUsageCosts(result.usage_costs || {})
      setEmailInput("")
      setUsernameInput("")
      setPasswordInput("")
      setRegistrationUsername("")
      setRegistrationPassword("")
      setPasswordConfirmation("")
      setPasswordResetUsername("")
      setPasswordResetToken("")
      setPasswordResetAccount(null)
      setResetPasswordInput("")
      setResetPasswordConfirmation("")
      setResetEmailInput("")
      setShowRegistrationForm(false)
      setPasswordResetMode(false)
    } catch (error) {
      setAuthError(error instanceof Error ? error.message : "Account creation failed")
    }
  }

  const handlePasswordResetSubmit = async (event: React.FormEvent) => {
    event.preventDefault()
    setAuthError("")
    if (!passwordResetAccount) {
      if (!passwordResetToken.trim()) {
        setAuthError("Enter the one-time account recovery code.")
        return
      }
      try {
        const response = await fetch("/api/auth/password-reset", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            action: "verify",
            reset_token: passwordResetToken,
          }),
        })
        const result = await response.json()
        if (!response.ok) throw new Error(result.message || "Could not verify reset code")
        if (result.recovery_type !== "password" && result.recovery_type !== "email") {
          throw new Error("The recovery code has an invalid purpose.")
        }
        setPasswordResetUsername(result.username)
        setPasswordResetAccount({
          username: result.username,
          recoveryType: result.recovery_type,
        })
        setResetPasswordInput("")
        setResetPasswordConfirmation("")
        setResetEmailInput("")
      } catch (error) {
        setAuthError(error instanceof Error ? error.message : "Could not verify reset code")
      }
      return
    }
    if (passwordResetAccount.recoveryType === "password") {
      if (resetPasswordInput.length < 8 || resetPasswordInput.length > 256) {
        setAuthError("Password must be between 8 and 256 characters.")
        return
      }
      if (resetPasswordInput !== resetPasswordConfirmation) {
        setAuthError("Passwords do not match.")
        return
      }
    } else if (!resetEmailInput.trim()) {
      setAuthError("Enter a valid email address.")
      return
    }
    try {
      const response = await fetch("/api/auth/password-reset", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          reset_token: passwordResetToken,
          ...(passwordResetAccount.recoveryType === "password"
            ? {
                password: resetPasswordInput,
                confirmation: resetPasswordConfirmation,
              }
            : { email: resetEmailInput }),
        }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Account recovery failed")
      if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
      window.location.replace("/")
    } catch (error) {
      setAuthError(error instanceof Error ? error.message : "Account recovery failed")
    }
  }

  const handleLogout = async () => {
    setLogoutError("")
    setIsLoggingOut(true)
    try {
      const response = await fetch("/api/auth/logout", { method: "POST" })
      const contentType = response.headers.get("content-type") || ""
      if (!contentType.toLowerCase().includes("application/json")) {
        if (!response.ok) throw new Error(`Logout failed (HTTP ${response.status})`)
        throw new Error("Logout returned an unexpected non-JSON response")
      }

      let result: { message?: string } | null
      try {
        result = await response.json()
      } catch {
        throw new Error(`Logout returned invalid JSON (HTTP ${response.status})`)
      }
      if (!response.ok) throw new Error(result?.message || `Logout failed (HTTP ${response.status})`)
      if (!result) throw new Error("Logout returned an unexpected response")

      socketRef.current?.disconnect()
      socketRef.current = null
      document.cookie = "ats_username=; Max-Age=0; path=/"
      setUsername("")
      setUserInfo(null)
      setShowUserInfoPanel(false)
      setUserInfoError("")
      setUserRecoveryToken("")
      setUserRecoveryError("")
      setUserRecoveryNotice("")
      setUserRecoveryCopyNotice("")
      setUsernameInput("")
      setEmailInput("")
      setRegistrationUsername("")
      setRegistrationPassword("")
      setPasswordInput("")
      setPasswordConfirmation("")
      setCurrentRank("User")
      setCurrentPermissions(null)
      pointBalanceBaselineRef.current = null
      setPointAnimations([])
      setCurrentPoints(null)
      setPointsLoading(false)
      setPointsError(false)
      setUsageCosts({})
      setActionError("")
      setAdminIssuedRecoveryToken("")
      setShowRegistrationForm(false)
      setPasswordResetMode(false)
      setPasswordResetUsername("")
      setPasswordResetToken("")
      setPasswordResetAccount(null)
      setResetPasswordInput("")
      setResetPasswordConfirmation("")
      setSounds([])
      setUsableEmojis([])
      setAssetLoadError("")
      setAssetListsLoading(false)
      window.location.replace("/")
    } catch (error) {
      setLogoutError(error instanceof Error ? error.message : "Logout failed")
      setIsLoggingOut(false)
    }
  }

  const trackActivity = (kind: "chat_popout" | "link_visit" | "sound_preview" | "theme_preview", subject = "") => {
    if (!username) return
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

  const openChatWindow = () => {
    const chatUrl = `${window.location.origin}/chat`
    trackActivity("chat_popout")
    if (window.matchMedia("(orientation: portrait)").matches) {
      window.location.assign(chatUrl)
      return
    }

    const width = Math.min(460, window.screen.availWidth)
    const height = Math.min(820, window.screen.availHeight)
    const left = window.screenX + Math.max(0, (window.outerWidth - width) / 2)
    const top = window.screenY + Math.max(0, (window.outerHeight - height) / 2)
    const popup = window.open(
      chatUrl,
      "ats-chat",
      `popup=yes,resizable=yes,width=${width},height=${height},left=${left},top=${top}`,
    )
    setChatPopoutBlocked(!popup)
    popup?.focus()
  }

  const loadManagedUserByUsername = async (targetUsername: string) => {
    const target = targetUsername.trim()
    setAdminError("")
    setAdminNotice("")
    setAdminIssuedRecoveryToken("")
    setAdminRecoveryCopyNotice("")
    try {
      const response = await fetch(`/api/admin/users/${encodeURIComponent(target)}`)
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not load user")
      setManagedUser((current) =>
        current?.username === result.user.username
          ? { ...current, ...result.user }
          : result.user,
      )
      if (result.user.username === username) acceptPointBalance(result.user.points)
      setRankSelection(result.user.rank_immutable ? "" : result.user.rank)
      setConfirmingPasswordReset(false)
      setConfirmingEmailReset(false)
    } catch (error) {
      setManagedUser(null)
      setAdminError(error instanceof Error ? error.message : "Could not load user")
    }
  }

  const loadManagedUser = async (event: React.FormEvent) => {
    event.preventDefault()
    await loadManagedUserByUsername(lookupUsername)
  }

  const inspectChatUser = (targetUsername: string) => {
    if (canInspectUsers) {
      setLookupUsername(targetUsername)
      setAdminView("users")
      void loadManagedUserByUsername(targetUsername)
      if (permission("admin_console")) void loadAdminBadges()
      return
    }
    if (
      !["user", "vip"].includes(currentRank.toLowerCase()) ||
      targetUsername.toLowerCase() === username.toLowerCase()
    ) return
    setShowUserInfoPanel(true)
    void loadUserInfo(targetUsername)
  }

  const loadUserInfo = async (targetUsername: string) => {
    if (!username || !targetUsername.trim()) return
    const isSelf = targetUsername.toLowerCase() === username.toLowerCase()
    userInfoPanelRef.current.username = targetUsername.trim()
    setUserInfoLoading(true)
    setUserInfoError("")
    if (isSelf) {
      setUserRecoveryToken("")
      setUserRecoveryError("")
      setUserRecoveryNotice("")
      setUserRecoveryCopyNotice("")
    }
    try {
      const endpoint = isSelf
        ? "/api/account/profile"
        : `/api/admin/users/${encodeURIComponent(targetUsername.trim())}`
      const response = await fetch(endpoint)
      const result = await response.json()
      if (!response.ok || !result.user) throw new Error(result.message || "Could not load profile")
      setUserInfo(result.user)
      if (isSelf) setUserBadgeSelection(result.user.visible_badge_id ?? "")
    } catch (error) {
      setUserInfo(null)
      setUserInfoError(error instanceof Error ? error.message : "Could not load profile")
    } finally {
      setUserInfoLoading(false)
    }
  }

  const toggleUserInfoPanel = () => {
    const opening = !showUserInfoPanel
    setShowUserInfoPanel(opening)
    if (opening && !userInfo) void loadUserInfo(username)
  }

  const saveUserBadgeSelection = async () => {
    setUserBadgeSaving(true)
    setUserInfoError("")
    try {
      const response = await fetch("/api/account/profile/badge", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ badge_id: userBadgeSelection || null }),
      })
      const result = await response.json()
      if (!response.ok || !result.user) throw new Error(result.message || "Could not update badge")
      setUserInfo(result.user)
      setUserBadgeSelection(result.user.visible_badge_id ?? "")
      if (managedUser?.username === result.user.username) setManagedUser(result.user)
    } catch (error) {
      setUserInfoError(error instanceof Error ? error.message : "Could not update badge")
    } finally {
      setUserBadgeSaving(false)
    }
  }

  const issueUserRecoveryCode = async (recoveryType: "password" | "email") => {
    setUserRecoveryError("")
    setUserRecoveryNotice("")
    setUserRecoveryCopyNotice("")
    setUserRecoveryToken("")
    try {
      const response = await fetch("/api/account/recovery", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ recovery_type: recoveryType }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not create recovery code")
      setUserRecoveryToken(result.reset_token)
      setUserRecoveryNotice(`${recoveryType === "password" ? "Password" : "Email"} recovery code created. It expires in 30 minutes; log out before using it.`)
    } catch (error) {
      setUserRecoveryError(error instanceof Error ? error.message : "Could not create recovery code")
    }
  }

  const copyRecoveryCode = async (
    token: string,
    setNotice: React.Dispatch<React.SetStateAction<string>>,
    setError: React.Dispatch<React.SetStateAction<string>>,
  ) => {
    setNotice("")
    setError("")
    try {
      await navigator.clipboard.writeText(token)
      setNotice("Recovery code copied.")
    } catch (error) {
      setError("Could not copy the recovery code. Select and copy it manually.")
      console.error("Could not copy recovery code:", error)
    }
  }

  const changeBadgeForInspectedUser = async (action: "grant" | "remove") => {
    const matches = adminBadges.filter(
      (badge) => badge.name.trim().toLocaleLowerCase() === adminBadgeGrantName.trim().toLocaleLowerCase(),
    )
    if (!managedUser || matches.length !== 1) {
      setAdminError(matches.length > 1 ? "More than one badge matches that name." : "Enter an existing badge name.")
      return
    }
    const badgeId = matches[0].asset_id
    setAdminError("")
    setAdminNotice("")
    setAdminBadgeGranting(true)
    try {
      const response = await fetch(`/api/admin/users/${encodeURIComponent(managedUser.username)}/badges`, {
        method: action === "grant" ? "POST" : "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ badge_id: badgeId }),
      })
      let result: { message?: string; granted?: boolean; removed?: boolean; user?: ManagedUser }
      try {
        result = await response.json()
      } catch {
        if (response.status === 405) {
          throw new Error("The running Flask service does not support badge removal yet. Restart Flask and try again.")
        }
        throw new Error(`Could not ${action} badge (HTTP ${response.status})`)
      }
      if (!response.ok) throw new Error(result.message || `Could not ${action} badge`)
      if (action === "remove" && result.removed !== true) {
        setAdminNotice(`${managedUser.username} does not have that badge.`)
        return
      }
      if (action === "grant" && result.granted !== true) {
        setAdminNotice(`${managedUser.username} already has that badge.`)
        return
      }
      const updatedUser = action === "remove" && result.user
        ? result.user
        : {
            ...managedUser,
            badges: [...managedUser.badges, matches[0]],
          }
      setManagedUser(updatedUser)
      setAdminBadgeGrantName("")
      setAdminNotice(`${action === "grant" ? "Granted" : "Removed"} badge ${action === "grant" ? "to" : "from"} ${managedUser.username}.`)
    } catch (error) {
      setAdminError(error instanceof Error ? error.message : `Could not ${action} badge`)
    } finally {
      setAdminBadgeGranting(false)
    }
  }

  const updateManagedUser = async (operation: string, body: Record<string, string | number | boolean>) => {
    if (!managedUser) return
    setAdminError("")
    setAdminNotice("")
    if (operation === "reset-password" || operation === "reset-email") {
      setAdminIssuedRecoveryToken("")
      setAdminRecoveryCopyNotice("")
    }
    try {
      const response = await fetch(`/api/admin/users/${encodeURIComponent(managedUser.username)}/${operation}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      })
      const result = await response.json()
      if (
        !response.ok
        || !result.user
        || typeof result.user !== "object"
        || Array.isArray(result.user)
      ) {
        throw new Error(result.message || "User update failed")
      }
      const updatedUser: ManagedUser = { ...managedUser, ...result.user }
      if (operation === "points") {
        const pending = pendingPointAdjustment.current
        const amount = body.amount
        if (typeof amount === "number") {
          try {
            sessionStorage.removeItem(`ats-point-adjustment:${managedUser.username}:${amount}`)
          } catch {
            // Storage is optional; request de-duplication remains server-side.
          }
        }
        if (pending?.requestId === body.request_id) pendingPointAdjustment.current = null
      }
      setManagedUser(updatedUser)
      setUserInfo((current) =>
        current?.username === updatedUser.username
          ? { ...current, ...result.user }
          : current,
      )
      if (updatedUser.username === username) acceptPointBalance(updatedUser.points)
      if (updatedUser.username === username) {
        setCurrentModerationStatus({
          chat_timeout_until: updatedUser.chat_timeout_until,
        })
      }
      if (operation === "rank") setRankSelection(updatedUser.rank)
      if (updatedUser.username === username) {
        setCurrentRank(updatedUser.rank)
        if (result.permissions) setCurrentPermissions(result.permissions)
        if (result.usage_costs) setUsageCosts(result.usage_costs)
      }
      setConfirmingPasswordReset(false)
      setConfirmingEmailReset(false)
      if (operation === "reset-password" || operation === "reset-email") {
        setAdminIssuedRecoveryToken(
          typeof result.reset_token === "string" ? result.reset_token : "",
        )
        setAdminNotice(
          operation === "reset-email"
            ? "Email recovery code generated. Share it with the user; it expires in 30 minutes."
            : "Password recovery code generated. Share it with the user; it expires in 30 minutes.",
        )
      } else {
        setAdminNotice("User updated.")
      }
    } catch (error) {
      setAdminError(error instanceof Error ? error.message : "User update failed")
    }
  }

  const toggleStreaming = async () => {
    try {
      const response = await fetch("/api/stream-control", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: isStreaming ? "stop" : "start" }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not update streaming status")
      setIsStreaming(result.streaming === true)
    } catch (error) {
      setAdminError(error instanceof Error ? error.message : "Could not update streaming status")
    }
  }

  const saveStreamPointSettings = async () => {
    const points = Number(streamPointSettings.points_per_interval)
    const interval = Number(streamPointSettings.interval_seconds)
    if (
      !Number.isInteger(points) || points < 1 || points > 1_000_000
      || !Number.isInteger(interval) || interval < 1 || interval > 86_400
    ) {
      setAdminError("Points must be 1–1,000,000 and interval must be 1–86,400 seconds.")
      return
    }
    setStreamSettingsSaving(true)
    setAdminError("")
    setAdminNotice("")
    try {
      const response = await fetch("/api/admin/streaming/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          points_per_interval: points,
          interval_seconds: interval,
        }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not save stream settings")
      setStreamPointSettings({
        points_per_interval: String(result.points_per_interval),
        interval_seconds: String(result.interval_seconds),
      })
      setAdminNotice("Stream point settings saved. Changes apply when the next stream starts.")
    } catch (error) {
      setAdminError(error instanceof Error ? error.message : "Could not save stream settings")
    } finally {
      setStreamSettingsSaving(false)
    }
  }

  const saveInitialAccountPointSettings = async () => {
    const points = Number(initialAccountPoints)
    if (!initialAccountPoints.trim() || !isValidPointBalance(points)) {
      setAdminError("Initial account points must be a non-negative whole number within the safe integer range.")
      return
    }
    setInitialAccountPointsSaving(true)
    setAdminError("")
    setAdminNotice("")
    try {
      const response = await fetch("/api/admin/initial-account-points", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ initial_points: points }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not save initial account points")
      if (!isValidPointBalance(result.initial_points)) {
        throw new Error("Initial account points response was invalid")
      }
      setInitialAccountPoints(String(result.initial_points))
      setAdminNotice("Initial account points saved for new accounts.")
    } catch (error) {
      setAdminError(error instanceof Error ? error.message : "Could not save initial account points")
    } finally {
      setInitialAccountPointsSaving(false)
    }
  }

  const saveRunningMemeSpeedSettings = async () => {
    const speedModifier = Number(runningMemeSpeedModifier)
    if (!runningMemeSpeedModifier.trim() || !Number.isFinite(speedModifier) || speedModifier < 0 || speedModifier > 10) {
      setAdminError("Running meme speed modifier must be from 0 to 10.")
      return
    }
    setRunningMemeSpeedSaving(true)
    setAdminError("")
    setRunningMemeSpeedNotice("")
    try {
      const response = await fetch("/api/admin/running-memes/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ speed_modifier: speedModifier }),
      })
      const result = await response.json()
      if (!response.ok || typeof result.speed_modifier !== "number") {
        throw new Error(result.message || "Could not save running meme speed")
      }
      setRunningMemeSpeedModifier(result.speed_modifier.toFixed(1))
      setRunningMemeSpeedNotice("Running meme speed modifier saved.")
    } catch (error) {
      setAdminError(error instanceof Error ? error.message : "Could not save running meme speed")
    } finally {
      setRunningMemeSpeedSaving(false)
    }
  }

  const backfillHistoricalMemeArchives = async () => {
    type BackfillNextResult = {
      item: {
        id: string
        image?: string
        toptext?: string
        bottomtext?: string
        skipped?: boolean
        rendered?: boolean
        error?: string
      } | null
      cursor: string
      skipped: number
      done?: boolean
    }
    const isBackfillNextResult = (value: unknown): value is BackfillNextResult => {
      if (!value || typeof value !== "object" || Array.isArray(value)) return false
      const result = value as Record<string, unknown>
      if (
        typeof result.cursor !== "string"
        || typeof result.skipped !== "number"
        || (result.done !== undefined && typeof result.done !== "boolean")
      ) {
        return false
      }
      if (result.item === null) return true
      if (!result.item || typeof result.item !== "object" || Array.isArray(result.item)) return false
      const item = result.item as Record<string, unknown>
      return typeof item.id === "string"
        && ["image", "toptext", "bottomtext", "error"].every(
          (key) => item[key] === undefined || typeof item[key] === "string",
        )
        && (item.skipped === undefined || typeof item.skipped === "boolean")
        && (item.rendered === undefined || typeof item.rendered === "boolean")
    }
    const requestBackfillNext = async (url: string): Promise<BackfillNextResult> => {
      let lastError: Error | null = null
      for (let attempt = 0; attempt < 3; attempt += 1) {
        let response: Response
        try {
          response = await fetch(url)
        } catch (error) {
          lastError = new Error(
            error instanceof Error ? error.message : "The archive scan request failed",
          )
          if (attempt < 2) {
            await new Promise((resolve) => setTimeout(resolve, 500 * (attempt + 1)))
            continue
          }
          break
        }

        const result: unknown = await response.json().catch(() => null)
        if (response.ok && isBackfillNextResult(result)) return result

        const message = result
          && typeof result === "object"
          && "message" in result
          && typeof result.message === "string"
          ? result.message
          : response.ok
            ? `Historical meme archive scan returned an invalid response (HTTP ${response.status})`
            : `Historical meme archive scan failed (HTTP ${response.status})`
        lastError = new Error(message)
        const retryable = response.ok || response.status === 408 || response.status >= 500
        if (!retryable || attempt === 2) break
        await new Promise((resolve) => setTimeout(resolve, 500 * (attempt + 1)))
      }
      throw lastError || new Error("Historical meme archives could not be scanned")
    }

    setAdminError("")
    setMemeArchiveBackfillNotice("")
    setMemeArchiveBackfillRunning(true)
    const counts = {
      normalmeme: 0,
      facemememe: 0,
      skipped: 0,
      failed: 0,
    }
    const failureDetails: string[] = []
    let omittedFailureDetails = 0
    const updateBackfillStatus = (completed = false) => {
      setMemeArchiveBackfillNotice(
        `${completed ? "Archived memes" : "Archiving memes"}:\n${counts.normalmeme} Image Memes\n${counts.facemememe} Face Memes\n${counts.skipped} Memes skipped\n${counts.failed} Memes failed`
        + (failureDetails.length
          ? `\nFailure details:\n${failureDetails.map((detail) => `- ${detail}`).join("\n")}`
            + (omittedFailureDetails ? `\n- ${omittedFailureDetails} more failures not shown` : "")
          : ""),
      )
    }
    const recordFailure = (kind: "normalmeme" | "facemememe", error: unknown) => {
      counts.failed += 1
      if (failureDetails.length < 12) {
        const label = kind === "normalmeme" ? "Image Memes" : "Face Memes"
        const message = error instanceof Error
          ? error.message
          : typeof error === "string" ? error : "Unexpected error"
        failureDetails.push(`${label}: ${message.slice(0, 200)}`)
      } else {
        omittedFailureDetails += 1
      }
      updateBackfillStatus()
    }

    updateBackfillStatus()

    for (const kind of ["normalmeme", "facemememe"] as const) {
      let cursor = ""
      let scanning = true
      while (scanning) {
        let nextResult: BackfillNextResult | null = null
        while (true) {
          const query = new URLSearchParams({ kind, after: cursor })
          try {
            nextResult = await requestBackfillNext(
              `/api/admin/meme-archives/backfill/next?${query}`,
            )
            break
          } catch (error) {
            console.error(`Historical ${kind} archive scan failed`, error)
            recordFailure(kind, error)
            scanning = false
            break
          }
        }
        if (!scanning) break
        if (!nextResult) {
          recordFailure(kind, "The archive scan returned no result")
          scanning = false
          break
        }
        counts.skipped += Number(nextResult.skipped) || 0
        const item = nextResult.item
        if (typeof nextResult.cursor !== "string") {
          recordFailure(kind, "The archive scan returned an invalid cursor")
          break
        }
        if (!item) {
          if (nextResult.done) {
            scanning = false
            updateBackfillStatus()
            continue
          }
          if (nextResult.cursor === cursor) {
            recordFailure(kind, "The archive scan did not advance")
            break
          }
          cursor = nextResult.cursor
          updateBackfillStatus()
          continue
        }
        if (!item.id || nextResult.cursor === cursor) {
          recordFailure(kind, "The archive scan returned an invalid item")
          break
        }
        cursor = nextResult.cursor
        if (item.skipped) {
          counts.skipped += 1
          updateBackfillStatus()
          continue
        }
        if (item.error) {
          recordFailure(kind, item.error)
          continue
        }
        if (item.rendered) {
          // Image Memes are rendered and stored by the server while scanning.
          counts[kind] += 1
          updateBackfillStatus()
          continue
        }

        try {
          if (kind === "normalmeme") throw new Error("Image Meme archives are rendered by the server")
          const form = new FormData()
          form.set("kind", kind)
          form.set("action_id", item.id)
          const saveResponse = await fetch("/api/admin/meme-archives/backfill/save", {
            method: "POST",
            body: form,
          })
          const saveResult = await saveResponse.json()
          if (!saveResponse.ok) {
            throw new Error(saveResult.message || "Rendered meme archive could not be saved")
          }
          if (saveResult.duplicate) {
            counts.skipped += 1
          } else {
            counts[kind] += 1
          }
        } catch (error) {
          console.error(`Historical ${kind} archive failed`, error)
          recordFailure(kind, error)
        }
        updateBackfillStatus()
      }
    }
    updateBackfillStatus(true)
    setMemeArchiveBackfillRunning(false)
  }

  const createChatEvent = async () => {
    const choices = chatEventChoices.split(/\r?\n/).map((choice) => choice.trim()).filter(Boolean)
    setChatEventError("")
    setChatEventNotice("")
    if (chatEventKind === "poll" && chatEventMultipleChoice && choices.length < 3) {
      setChatEventError("Multi choice polls require at least three choices.")
      return
    }
    setChatEventSaving(true)
    try {
      const response = await fetch("/api/chat-events", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          kind: chatEventKind,
          question: chatEventQuestion,
          choices,
          multiple_choice: chatEventKind === "poll" && chatEventMultipleChoice,
          duration_seconds: Number(chatEventDuration),
        }),
      })
      const result = await response.json()
      if (!response.ok || !result.event) throw new Error(result.message || "Could not create poll or bet")
      setChatEvents((events) => [result.event, ...events.filter((event) => event.id !== result.event.id)])
      setSelectedChatEventId(result.event.id)
      setChatEventCollapsed(false)
      setChatEventQuestion("")
      setChatEventNotice(`${chatEventKind === "poll" ? "Poll" : "Bet"} created.`)
      await refreshChatEvents()
    } catch (error) {
      setChatEventError(error instanceof Error ? error.message : "Could not create poll or bet")
    } finally {
      setChatEventSaving(false)
    }
  }

  const voteInChatEvent = async (event: ChatEvent, choiceIds: string[]) => {
    if (choiceIds.length === 0) {
      setChatEventInteractionError("Select at least one option before confirming.")
      return
    }
    setChatEventInteractionError("")
    try {
      const response = await fetch(`/api/chat-events/${encodeURIComponent(event.id)}/vote`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(event.multiple_choice
          ? { choice_ids: choiceIds }
          : { choice_id: choiceIds[0] }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not submit vote")
      setChatEventSelectedVoteChoices((current) => ({ ...current, [event.id]: [] }))
      await refreshChatEvents()
    } catch (error) {
      setChatEventInteractionError(error instanceof Error ? error.message : "Could not submit vote")
    }
  }

  const stakeOnChatEvent = async (event: ChatEvent, choiceId?: string) => {
    if (!choiceId) {
      setChatEventInteractionError("Select an option before confirming your stake.")
      return
    }
    const amount = Number(chatEventStakeAmount)
    if (!Number.isSafeInteger(amount) || amount < 1) {
      setChatEventInteractionError("Enter a stake of at least 1 point.")
      return
    }
    const requestKey = `${event.id}:${username.toLowerCase()}`
    const requestId = chatStakeRequestIdsRef.current[requestKey] || crypto.randomUUID()
    chatStakeRequestIdsRef.current[requestKey] = requestId
    setChatEventInteractionError("")
    try {
      const response = await fetch(`/api/chat-events/${encodeURIComponent(event.id)}/stake`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ choice_id: choiceId, amount, request_id: requestId }),
      })
      const result = await response.json()
      if (!response.ok) {
        if (typeof result.points === "number") acceptPointBalance(result.points)
        throw new Error(result.message || "Could not place stake")
      }
      delete chatStakeRequestIdsRef.current[requestKey]
      if (typeof result.points === "number") acceptPointBalance(result.points)
      await Promise.all([refreshChatEvents(), refreshCurrentPoints()])
    } catch (error) {
      setChatEventInteractionError(error instanceof Error ? error.message : "Could not place stake")
      await refreshChatEvents()
      await refreshCurrentPoints()
    }
  }

  const resolveChatBet = async (event: ChatEvent, outcome: string) => {
    setChatEventError("")
    try {
      const response = await fetch(`/api/admin/chat-events/${encodeURIComponent(event.id)}/resolve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ outcome }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not resolve bet")
      setChatEventNotice("Bet resolved.")
      await refreshChatEvents()
      await refreshCurrentPoints()
    } catch (error) {
      setChatEventError(error instanceof Error ? error.message : "Could not resolve bet")
      await refreshChatEvents()
    }
  }

  const rollbackPreviousBet = async () => {
    if (!previousBetSettlement) return
    setChatEventError("")
    try {
      const response = await fetch(
        `/api/admin/chat-events/${encodeURIComponent(previousBetSettlement.id)}/rollback`,
        { method: "POST" },
      )
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not roll back bet")
      setChatEventNotice("Bet settlement rolled back.")
      await refreshChatEvents()
      await refreshCurrentPoints()
    } catch (error) {
      setChatEventError(error instanceof Error ? error.message : "Could not roll back bet")
      await refreshChatEvents()
    }
  }

  const handleThemePickerOpenChange = (open: boolean) => {
    setThemeError("")
    if (!open) setActiveThemeId(savedThemeId)
    else setActiveThemeId(savedThemeId)
    setThemePickerOpen(open)
  }

  const saveSelectedTheme = async () => {
    const themeToSave = activeThemeId
    setThemeSaving(true)
    setThemeError("")
    try {
      const response = await fetch("/api/account/theme", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ theme_id: themeToSave }),
      })
      const result = await response.json()
      if (!response.ok || result.selected_theme_id !== themeToSave) {
        throw new Error(result.message || "Could not save the selected theme")
      }
      setSavedThemeId(themeToSave)
      setActiveThemeId(themeToSave)
      setThemePickerOpen(false)
    } catch (error) {
      setThemeError(error instanceof Error ? error.message : "Could not save the selected theme")
    } finally {
      setThemeSaving(false)
    }
  }

  const createAdminTheme = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (adminThemeBackgroundFile && adminThemeBackgroundUrl.trim()) {
      setAdminThemeCreateError("Choose a background file or enter a URL, not both.")
      return
    }
    const form = event.currentTarget
    setAdminThemeSaving(true)
    setAdminThemeCreateError("")
    setAdminThemeCreateNotice("")
    setAdminThemePreview(null)
    const formData = new FormData()
    formData.set("name", adminThemeName)
    formData.set("primary_color", adminThemePrimary)
    formData.set("panel_color", adminThemePanel)
    formData.set("accent_color", adminThemeAccent)
    formData.set("price", adminThemePrice)
    if (adminThemeBackgroundFile) {
      formData.set("background", adminThemeBackgroundFile)
      formData.set("background_opacity", adminThemeBackgroundOpacity || "0.2")
    } else if (adminThemeBackgroundUrl.trim()) {
      formData.set("background_url", adminThemeBackgroundUrl.trim())
      formData.set("background_opacity", adminThemeBackgroundOpacity || "0.2")
    }

    try {
      const response = await fetch("/api/admin/themes", { method: "POST", body: formData })
      const responseText = await response.text()
      let result: { message?: string; theme?: ThemeOption; price_overridden?: boolean }
      try {
        result = JSON.parse(responseText)
      } catch {
        const responseMessage = responseText
          .replace(/<[^>]*>/g, " ")
          .replace(/\s+/g, " ")
          .trim()
          .slice(0, 240)
        throw new Error(
          responseMessage
            ? `Theme creation failed (${response.status}): ${responseMessage}`
            : `Theme creation failed (${response.status})`,
        )
      }
      if (!response.ok || !result.theme) {
        throw new Error(result.message || "Could not create theme")
      }
      const createdTheme: ThemeOption = {
        ...result.theme,
        price_overridden: result.price_overridden === true,
      }
      setAdminThemes((current) => [...current, createdTheme].sort((left, right) => left.name.localeCompare(right.name)))
      setAdminThemeName("")
      setAdminThemePrice("")
      setAdminThemeBackgroundUrl("")
      setAdminThemeBackgroundFile(null)
      form.reset()
      setAdminThemePrimary("#000000")
      setAdminThemePanel("#171717")
      setAdminThemeAccent("#f9a8d4")
      setAdminThemeBackgroundOpacity("0.2")
      setAdminThemeCreateNotice("Theme created.")
      try {
        await refreshAccountThemes()
      } catch (error) {
        console.error("Theme was created, but the picker could not be refreshed:", error)
        setAdminThemeCreateNotice("Theme created, but the theme picker could not be refreshed.")
      }
      await loadPointPricing()
    } catch (error) {
      setAdminThemeCreateError(error instanceof Error ? error.message : "Could not create theme")
    } finally {
      setAdminThemeSaving(false)
    }
  }

  const createThemePreviewUrl = async (file: File) => {
    const bitmap = await createImageBitmap(file)
    try {
      const maxDimension = 1600
      const scale = Math.min(1, maxDimension / Math.max(bitmap.width, bitmap.height))
      if (scale === 1) return URL.createObjectURL(file)

      const canvas = document.createElement("canvas")
      canvas.width = Math.max(1, Math.round(bitmap.width * scale))
      canvas.height = Math.max(1, Math.round(bitmap.height * scale))
      const context = canvas.getContext("2d")
      if (!context) throw new Error("Could not prepare the theme background preview")
      context.drawImage(bitmap, 0, 0, canvas.width, canvas.height)

      const previewBlob = await new Promise<Blob>((resolve, reject) => {
        canvas.toBlob(
          (blob) => blob
            ? resolve(blob)
            : reject(new Error("Could not prepare the theme background preview")),
          "image/webp",
          0.82,
        )
      })
      return URL.createObjectURL(previewBlob)
    } finally {
      bitmap.close()
    }
  }

  const previewAdminTheme = async () => {
    const generation = ++themePreviewGeneration.current
    setAdminThemeCreateError("")
    try {
      const backgroundUrl = adminThemeBackgroundFile
        ? await createThemePreviewUrl(adminThemeBackgroundFile)
        : adminThemeBackgroundUrl.trim()
      if (generation !== themePreviewGeneration.current) {
        if (backgroundUrl.startsWith("blob:")) URL.revokeObjectURL(backgroundUrl)
        return
      }
      setAdminThemePreview({
        asset_id: "admin-theme-preview",
        name: adminThemeName.trim() || "Theme preview",
        title: adminThemeName.trim() || "Theme preview",
        price: 0,
        owned: true,
        status: "owned",
        primary_color: adminThemePrimary,
        panel_color: adminThemePanel,
        accent_color: adminThemeAccent,
        background_image_exists: Boolean(backgroundUrl),
        background_opacity: backgroundUrl ? Number(adminThemeBackgroundOpacity || "0.2") : 0,
        background_image_name: null,
        is_standard: false,
        url: backgroundUrl,
      })
    } catch (error) {
      if (generation === themePreviewGeneration.current) {
        setAdminThemeCreateError(error instanceof Error ? error.message : "Could not prepare the theme background preview")
      }
    }
  }

  const previewManagedAdminTheme = async (themeOption: ThemeOption, draft: AdminThemeDraft) => {
    const generation = ++themePreviewGeneration.current
    setAdminThemeManageError("")
    try {
      const backgroundUrl = draft.background_file
        ? await createThemePreviewUrl(draft.background_file)
        : draft.background_url.trim()
          ? draft.background_url.trim()
          : !draft.remove_background && themeOption.background_image_exists
            ? themeOption.url
            : ""
      if (generation !== themePreviewGeneration.current) {
        if (backgroundUrl.startsWith("blob:")) URL.revokeObjectURL(backgroundUrl)
        return
      }
      setAdminThemePreview({
        ...themeOption,
        name: draft.name.trim() || themeOption.name,
        title: draft.name.trim() || themeOption.name,
        primary_color: draft.primary_color,
        panel_color: draft.panel_color,
        accent_color: draft.accent_color,
        background_image_exists: Boolean(backgroundUrl),
        background_opacity: backgroundUrl ? Number(draft.background_opacity) : 0,
        url: backgroundUrl,
      })
    } catch (error) {
      if (generation === themePreviewGeneration.current) {
        setAdminThemeManageError(error instanceof Error ? error.message : "Could not prepare the theme background preview")
      }
    }
  }

  const clearAdminThemePreview = () => {
    themePreviewGeneration.current += 1
    setAdminThemePreview(null)
  }

  const saveAdminTheme = async (theme: ThemeOption) => {
    const draft = adminThemeDrafts[theme.asset_id]
    if (!draft) return
    if (draft.background_file && draft.background_url.trim()) {
      setAdminThemeManageError("Choose a background file or enter a URL, not both.")
      return
    }
    setAdminThemeSaving(true)
    setAdminThemeManageError("")
    setAdminThemeManageNotice("")
    const formData = new FormData()
    formData.set("name", draft.name)
    formData.set("primary_color", draft.primary_color)
    formData.set("panel_color", draft.panel_color)
    formData.set("accent_color", draft.accent_color)
    formData.set("price", draft.price)
    formData.set("background_opacity", draft.background_opacity)
    formData.set("remove_background", String(draft.remove_background))
    if (draft.background_file) formData.set("background", draft.background_file)
    if (draft.background_url.trim()) formData.set("background_url", draft.background_url.trim())

    try {
      const response = await fetch(`/api/admin/themes/${theme.asset_id}`, {
        method: "PATCH",
        body: formData,
      })
      const result = await response.json()
      if (!response.ok || !result.theme) {
        throw new Error(result.message || "Could not update theme")
      }

      const updatedTheme: ThemeOption = {
        ...result.theme,
        price_overridden: result.price_overridden === true,
      }
      setAdminThemeManageNotice("Theme updated.")
      setAdminThemeLookup(result.theme.name)
      setSelectedAdminThemeId(result.theme.asset_id)
      setAdminThemes((current) => current.map((themeOption) =>
        themeOption.asset_id === updatedTheme.asset_id ? updatedTheme : themeOption,
      ))
      setShopAssets((current) => ({
        ...current,
        theme: current.theme.map((themeOption) =>
          themeOption.asset_id === updatedTheme.asset_id ? updatedTheme : themeOption,
        ),
      }))
      setAdminThemeDrafts((current) => ({
        ...current,
        [result.theme.asset_id]: {
          name: result.theme.name,
          primary_color: result.theme.primary_color,
          panel_color: result.theme.panel_color,
          accent_color: result.theme.accent_color,
          price: result.price_overridden ? String(result.theme.price) : "",
          background_url: "",
          background_opacity: String(result.theme.background_opacity),
          background_file: null,
          remove_background: false,
        },
      }))
      await Promise.all([loadAdminThemes(), loadPointPricing(), fetchShopCatalog().then(setShopAssets)])
      const accountTheme = await refreshAccountThemes()
      setThemeOptions(accountTheme.themes.map((themeOption) =>
        themeOption.asset_id === updatedTheme.asset_id
          ? {
              ...themeOption,
              ...updatedTheme,
              owned: themeOption.owned,
              status: themeOption.status,
            }
          : themeOption,
      ))
      setSavedThemeId(accountTheme.selected_theme_id)
      setActiveThemeId(accountTheme.selected_theme_id)
      setShopThemePreview(null)
    } catch (error) {
      setAdminThemeManageError(error instanceof Error ? error.message : "Could not update theme")
    } finally {
      setAdminThemeSaving(false)
    }
  }

  const removeAdminTheme = async (theme: ThemeOption) => {
    if (!window.confirm(`Remove theme "${theme.name}"?`)) return
    setAdminThemeSaving(true)
    setAdminThemeManageError("")
    setAdminThemeManageNotice("")
    try {
      const response = await fetch(`/api/admin/themes/${theme.asset_id}`, { method: "DELETE" })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not remove theme")
      setAdminThemeManageNotice("Theme removed.")
      setAdminThemes((current) => current.filter((item) => item.asset_id !== theme.asset_id))
      setAdminThemeDrafts((current) => {
        const updated = { ...current }
        delete updated[theme.asset_id]
        return updated
      })
      setSelectedAdminThemeId(null)
      setAdminThemeLookup("")
      await Promise.all([loadAdminThemes(), loadPointPricing(), fetchShopCatalog().then(setShopAssets)])
      const accountTheme = await refreshAccountThemes()
      setActiveThemeId(accountTheme.selected_theme_id)
      setShopThemePreview(null)
    } catch (error) {
      setAdminThemeManageError(error instanceof Error ? error.message : "Could not remove theme")
    } finally {
      setAdminThemeSaving(false)
    }
  }

	// --- Chat handling ---
	const sendChatMessage = async () => {
    if (isChatRestricted) return
    const message = chatInput.trim()
    if (!message) return

    const socket = socketRef.current
    if (!socket) {
      setChatError("Chat is unavailable. Refresh and log in again.")
      return
    }

    if (!socket.connected) {
      try {
        const response = await fetch("/api/chat-message", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ message }),
        })
        const result = await response.json()
        if (!response.ok || result.status !== "ok") {
          setChatError(result.message || "Your message could not be sent.")
          return
        }
        const sentMessage = result.chat_message as ChatMessage | undefined
        if (sentMessage) {
          setChatMessages((current) =>
            sentMessage.id && current.some((existing) => existing.id === sentMessage.id)
              ? current
              : [...current, sentMessage],
          )
        }
        setChatInput((current) => current === message ? "" : current)
        setShowEmojiPanel(false)
        setTimeout(() => chatInputRef.current?.focus(), 0)
      } catch (error) {
        const detail = error instanceof Error ? `: ${error.message}` : ""
        setChatError(`Chat could not reach the server${detail}. Your message was not sent.`)
        return
      }
      return
    }

    setChatError("")
    socket.timeout(5000).emit(
      "chat_message",
      { user: username, message },
      (error: Error | null, result: { status?: string; message?: string } | undefined) => {
        if (error) {
          setChatError("The server did not confirm whether your message was saved. Check the chat before retrying.")
          return
        }
        if (result?.status !== "ok") {
          setChatError(result?.message || "Your message could not be sent.")
          return
        }
        setChatInput((current) => current === message ? "" : current)
        setShowEmojiPanel(false)
        setTimeout(() => chatInputRef.current?.focus(), 0)
      },
    )
	}

	const deleteMessage = (id: string) => {
	  if (!socketRef.current?.connected) {
      void fetch("/api/chat-message/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ messageId: id }),
      })
        .then(async (response) => {
          const result = await response.json().catch(() => ({}))
          if (!response.ok || result?.status !== "ok") {
            setChatError(result?.message || "The message could not be deleted.")
            return
          }
          setChatMessages((current) => current.map((message) => message.id === id
            ? { id: message.id, system: true, message: "message deleted", deleted: true }
            : message))
        })
        .catch(() => setChatError("Chat could not reach the server. The message was not deleted."))
      return
    }
		socketRef.current.emit(
      "delete_message",
      { messageId: id },
      (result: { status?: string; message?: string }) => {
        if (result?.status !== "ok") {
          setChatError(result?.message || "The message could not be deleted.")
        }
      },
    )
	}

	const insertEmoji = (emoji: string) => {
    setChatInput((prev) => prev + `:${emoji}:`)
    setChatError("")
  }

	const renderMessageWithEmojis = (
    message: string,
    literalEmojis: string[] = [],
    messageUser?: string,
    mentionRanks?: ChatMessage["mention_ranks"],
  ) => {
	  const parts = message.split(/(https?:\/\/[^\s<>"']+|www\.[^\s<>"']+|:\w+:|@[\w]+)/gi)
    const ownedEmojiNames = new Set(usableEmojis.map((emoji) => emoji.name))
	  return parts.map((part, idx) => {
		const emojiName = part.replace(/:/g, "")
		const senderNowOwnsEmoji = messageUser === username && ownedEmojiNames.has(emojiName)
    if (/^(https?:\/\/|www\.)/i.test(part)) {
      const trailingPunctuation = part.match(/[.,!?;:)\]}]+$/)?.[0] ?? ""
      const linkText = trailingPunctuation
        ? part.slice(0, -trailingPunctuation.length)
        : part
      const href = linkText.toLowerCase().startsWith("www.")
        ? `https://${linkText}`
        : linkText
      try {
        const parsedUrl = new URL(href)
        if (parsedUrl.protocol === "http:" || parsedUrl.protocol === "https:") {
          return (
            <span key={idx}>
              <a
                href={parsedUrl.href}
                target="_blank"
                rel="noopener noreferrer"
                className="text-primary underline underline-offset-2"
              >
                {linkText}
              </a>
              {trailingPunctuation}
            </span>
          )
        }
      } catch {
        return <span key={idx}>{part}</span>
      }
    }
		if (
      emojiUrls[emojiName]
      && (!literalEmojis.includes(emojiName) || senderNowOwnsEmoji)
    ) {
		  return (
			<img
			  key={idx}
			  src={emojiUrls[emojiName]}
			  alt={emojiName}
			  className="inline h-5 w-5 align-text-bottom"
			/>
		  )
		} else if (part.startsWith("@")) {
      const mentionedUsername = part.slice(1).toLowerCase()
      const mentionRank = mentionRanks?.[mentionedUsername]
      const onlineMention = Object.entries(onlineUserRanks).find(
        ([onlineUsername]) => onlineUsername.toLowerCase() === mentionedUsername,
      )?.[1]
      const rankColor = mentionRank?.rank_color ?? onlineMention?.rank_color
		  return (
        <span
          key={idx}
          className="mention-tag"
          style={{
            backgroundColor: rankColor
              ? `color-mix(in srgb, ${rankColor} 28%, transparent)`
              : undefined,
          }}
        >
          {part}
        </span>
      )
		} else {
		  return <span key={idx}>{part}</span>
		}
	  })
	}

  const paidUseStorageKey = (action: string) => `ats-paid-use:${username}:${action}`

  const getPaidUseRequestId = (action: string) => {
    if (!pendingUseRequestIds.current[action]) {
      try {
        pendingUseRequestIds.current[action] = sessionStorage.getItem(paidUseStorageKey(action)) || ""
      } catch {
        pendingUseRequestIds.current[action] = ""
      }
    }
    if (!pendingUseRequestIds.current[action]) {
      pendingUseRequestIds.current[action] = crypto.randomUUID()
      try {
        sessionStorage.setItem(paidUseStorageKey(action), pendingUseRequestIds.current[action])
      } catch {
        // The in-memory request ID still protects retries during this page session.
      }
    }
    return pendingUseRequestIds.current[action]
  }

  const clearPaidUseRequestId = (action: string) => {
    delete pendingUseRequestIds.current[action]
    try {
      sessionStorage.removeItem(paidUseStorageKey(action))
    } catch {
      // Storage is optional; the backend remains authoritative.
    }
  }

  const submitPaidUse = async (action: string, formData: FormData): Promise<PaidUseResult | null> => {
    const requestId = getPaidUseRequestId(action)
    formData.append("request_id", requestId)
    setActionError("")
    try {
      const response = await fetch("/api/handle_post", { method: "POST", body: formData })
      const result = await response.json().catch(() => null)
      if (!result) throw new Error(`Action could not be sent (server error ${response.status})`)
      if (!response.ok || result.status !== "ok") {
        if (
          response.status === 400
          || response.status === 402
          || result.code === "action_failed"
          || result.code === "request_id_conflict"
        ) {
          clearPaidUseRequestId(action)
        }
        throw new Error(result.message || "Action could not be sent")
      }
      acceptPointBalance(result.points)
      clearPaidUseRequestId(action)
      return result
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Action could not be sent")
      return null
    }
  }

  const saveFaceMemeArchive = async (archive: PendingFaceMemeArchive) => {
    // The server renders the transparent text image itself, with the same fonts as the live page.
    const archiveForm = new FormData()
    archiveForm.set("request_id", archive.request_id)
    const response = await fetch("/api/facememe/archive", {
      method: "POST",
      body: archiveForm,
    })
    const result = await response.json().catch(() => null)
    if (!response.ok || result?.status !== "ok") {
      throw new Error(result?.message || `Facememe archive request failed (HTTP ${response.status})`)
    }
  }

	// FaceMeme
	const handleFaceMemeSubmit = async (e: React.FormEvent) => {
	  e.preventDefault()
    if (isChatRestricted) return
    setActionError("")
	  const formData = new FormData()
	  formData.append("user", username)
    formData.append("meme_action_type", "facemememe")
	  formData.append("top_text_facememe", faceMemeTop)
	  formData.append("bottom_text_facememe", faceMemeBottom)
    const result = await submitPaidUse("facemememe", formData)
    if (!result) return
    if (result.facememe_archive) {
      try {
        await saveFaceMemeArchive(result.facememe_archive)
      } catch (error) {
        console.error("Facememe was sent, but its archive could not be saved:", error)
        const detail = error instanceof Error ? error.message : "Unknown archive error"
        setActionError(`Facememe was sent, but its archive could not be saved: ${detail}`)
      }
    }
	  setFaceMemeTop("")
	  setFaceMemeBottom("")
	}

	// Image Meme
	const handleImageMemeSubmit = async (e: React.FormEvent) => {
	  e.preventDefault()
    if (isChatRestricted) return
    setActionError("")
    if (imageMemeFile && !imageMemeFileData) {
      setActionError("Wait for the selected image to finish loading")
      return
    }
    if (imageMemeImage.trim() && !imageMemeUrlPreview) {
      setActionError(imageMemePreviewError || "Wait for the image URL preview to finish loading")
      return
    }
	  const formData = new FormData()
	  formData.append("user", username)
    formData.append("meme_action_type", "normalmeme")
    formData.append("image_normalmeme", imageMemeFileData || imageMemeUrlPreview || imageMemeImage)
	  formData.append("top_text_normalmeme", imageMemeTop)
	  formData.append("bottom_text_normalmeme", imageMemeBottom)
    const result = await submitPaidUse("normalmeme", formData)
    if (!result) return
    if (result.normalmeme_archive) {
      try {
        const archive = result.normalmeme_archive
        // The server renders the archive image itself (same fonts as the live page, GIFs stay animated).
        const archiveForm = new FormData()
        archiveForm.set("request_id", archive.request_id)
        const archiveResponse = await fetch("/api/imagememe/archive", {
          method: "POST",
          body: archiveForm,
        })
        const archiveResult = await archiveResponse.json().catch(() => null)
        if (!archiveResponse.ok || archiveResult?.status !== "ok") {
          throw new Error(
            archiveResult?.message || `Image Meme archive request failed (HTTP ${archiveResponse.status})`,
          )
        }
      } catch (error) {
        console.error("Image Meme was sent, but its archive could not be saved:", error)
        const detail = error instanceof Error ? error.message : "Unknown archive error"
        setActionError(`Image Meme was sent, but its archive could not be saved: ${detail}`)
      }
    }
	  setImageMemeImage("")
	  setImageMemeFile(null)
    setImageMemeFileData(null)
	  setImageMemeTop("")
	  setImageMemeBottom("")
	}

	// TTSMeme
	const handleTTSSubmit = async (e: React.FormEvent) => {
	  e.preventDefault()
    if (isChatRestricted) return
    setActionError("")
	  const trimmedTts = ttsText.trim()
	  if (!trimmedTts) {
		return
	  }
	  const formData = new FormData()
	  formData.append('user', username)
	  formData.append('text_ttsmeme', trimmedTts)
	  formData.append('language', ttsLanguage)
    if (await submitPaidUse("tts", formData)) setTtsText('')
	}

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (isChatRestricted) return
    const file = e.target.files?.[0]
    e.currentTarget.value = ""
    if (!file) return
    setImageMemeFile(file)
    setImageMemeFileData(null)
    setImageMemeImage("")
    const reader = new FileReader()
    reader.onload = (event) => {
      if (typeof event.target?.result === "string") {
        setImageMemeFileData(event.target.result)
      }
    }
    reader.onerror = () => {
      setImageMemeFileData(null)
      setActionError("The selected image could not be read")
    }
    reader.readAsDataURL(file)
  }

	const playSound = (assetId: string) => {
    if (isChatRestricted) return
    const socket = socketRef.current
    if (!socket?.connected) {
      setActionError("Sound request could not be sent. Check the chat connection and retry.")
      return
    }
    const action = "soundmeme"
    const requestKey = `${action}:${assetId}`
    const requestId = getPaidUseRequestId(requestKey)
    setActionError("")
    socket.emit(
      "playsound",
      { asset_id: assetId, request_id: requestId },
      (result?: { status?: string; code?: string; message?: string; points?: number }) => {
        if (result?.status !== "ok") {
          if (typeof result?.points === "number") acceptPointBalance(result.points)
          if (result?.code === "insufficient_points") {
            clearPaidUseRequestId(requestKey)
          } else if (result?.code === "request_id_conflict" || result?.code === "action_failed") {
            clearPaidUseRequestId(requestKey)
          }
          setActionError(result?.message || "Sound request could not be confirmed. Retry it.")
          return
        }
        acceptPointBalance(result.points)
        clearPaidUseRequestId(requestKey)
      },
    )
	};

  const playRunningMeme = (assetId: string) => {
    if (isChatRestricted) return
    const socket = socketRef.current
    if (!socket?.connected) {
      setActionError("Running-meme request could not be sent. Check the chat connection and retry.")
      return
    }
    setActionError("")
    const requestKey = `running_meme:${assetId}`
    const requestId = getPaidUseRequestId(requestKey)
    socket.emit(
      "run_running_meme",
      { asset_id: assetId, request_id: requestId },
      (result?: { status?: string; code?: string; message?: string; points?: number }) => {
        if (result?.status !== "ok") {
          if (typeof result?.points === "number") acceptPointBalance(result.points)
          if (result?.code === "insufficient_points" || result?.code === "request_id_conflict" || result?.code === "action_failed") {
            clearPaidUseRequestId(requestKey)
          }
          setActionError(result?.message || "Running-meme request could not be confirmed. Retry it.")
          return
        }
        acceptPointBalance(result.points)
        clearPaidUseRequestId(requestKey)
      },
    )
  }

  const toggleSoundFavorite = async (sound: SoundAsset) => {
    setActionError("")
    try {
      const response = await fetch("/api/soundboard/favorites", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ asset_id: sound.asset_id, favorite: !sound.favorite }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not update sound favorite")
      await refreshOwnedAssetLists()
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Could not update sound favorite")
    }
  }

  const toggleRunningMemeFavorite = async (
    asset: Pick<ShopAsset, "asset_id" | "name" | "favorite">,
  ) => {
    setShopError("")
    try {
      const response = await fetch("/api/running-memes/favorites", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ asset_id: asset.asset_id, favorite: !asset.favorite }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.message || "Could not update running-meme favorite")
      setShopAssets(await fetchShopCatalog())
      await refreshUsableRunningMemes()
    } catch (error) {
      setShopError(error instanceof Error ? error.message : "Could not update running-meme favorite")
    }
  }

  const previewShopSound = (sound: ShopAsset) => {
    trackActivity("sound_preview", sound.asset_id)
    previewAudioRef.current?.pause()
    const audio = new Audio(sound.url)
    audio.volume = Math.max(0, Math.min(1, sound.loudness ?? 1))
    previewAudioRef.current = audio
    audio.play().catch((error) => {
      console.error("Sound preview could not be played:", error)
      setShopError("Sound preview could not be played.")
    })
  }

  const purchaseShopAsset = async (
    assetType: "sound" | "emoji" | "theme" | "running_meme",
    asset: ShopAsset,
  ) => {
    const requestKey = `${assetType}:${asset.asset_id}`
    let requestId = pendingShopRequestIds.current[requestKey]
    if (!requestId) {
      try {
        requestId = sessionStorage.getItem(`ats-shop-purchase:${username}:${requestKey}`) || ""
      } catch {
        requestId = ""
      }
    }
    if (!requestId) requestId = crypto.randomUUID()
    pendingShopRequestIds.current[requestKey] = requestId
    try {
      sessionStorage.setItem(`ats-shop-purchase:${username}:${requestKey}`, requestId)
    } catch {
      // The in-memory request ID still protects retries during this page session.
    }

    setPurchasingAssetId(asset.asset_id)
    setShopError("")
    setShopNotice("")
    try {
      const response = await fetch("/api/shop/purchase", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          asset_type: assetType,
          asset_id: asset.asset_id,
          request_id: requestId,
          expected_price: asset.price,
        }),
      })
      const result = await response.json()
      if (!response.ok || result.status !== "ok") {
        if (
          response.status === 402
          || result.code === "asset_unavailable"
          || result.code === "price_changed"
          || result.code === "request_id_conflict"
        ) {
          delete pendingShopRequestIds.current[requestKey]
          try {
            sessionStorage.removeItem(`ats-shop-purchase:${username}:${requestKey}`)
          } catch {
            // Storage is optional; the backend remains authoritative.
          }
        }
        if (result.code === "price_changed") {
          try {
            setShopAssets(await fetchShopCatalog())
          } catch (error) {
            console.error("Updated Point Shop prices could not be loaded:", error)
          }
        }
        throw new Error(result.message || "Purchase could not be completed")
      }

      acceptPointBalance(result.points)
      delete pendingShopRequestIds.current[requestKey]
      try {
        sessionStorage.removeItem(`ats-shop-purchase:${username}:${requestKey}`)
      } catch {
        // Storage is optional; the backend remains authoritative.
      }
      setShopNotice(
        assetType === "theme"
          ? `${asset.title || asset.name} theme purchased.`
          : assetType === "running_meme"
            ? `${asset.title || asset.name} running meme purchased.`
            : `${asset.title || asset.name} added to your ${assetType === "sound" ? "soundboard" : "emojis"}.`,
      )

      try {
        const catalog = await fetchShopCatalog()
        setShopAssets(catalog)
        if (assetType === "theme") {
          const accountTheme = await loadAccountTheme()
          setThemeOptions(accountTheme.themes)
          setSavedThemeId(accountTheme.selected_theme_id)
          setActiveThemeId(accountTheme.selected_theme_id)
        } else {
          await refreshOwnedAssetLists()
          if (assetType === "running_meme") await refreshUsableRunningMemes()
        }
      } catch (error) {
        setShopError(error instanceof Error ? error.message : "Purchased asset lists could not be refreshed")
        console.error("Purchased asset lists could not be refreshed:", error)
      }
    } catch (error) {
      setShopError(error instanceof Error ? error.message : "Purchase could not be completed")
    } finally {
      setPurchasingAssetId(null)
    }
  }

  const pressShopButton = async () => {
    if (buttonPressing) return

    const requestKey = "button_press"
    const storageKey = `ats-shop-purchase:${username}:${requestKey}`
    let requestId = pendingShopRequestIds.current[requestKey]
    if (!requestId) {
      try {
        requestId = sessionStorage.getItem(storageKey) || ""
      } catch {
        requestId = ""
      }
    }
    if (!requestId) requestId = crypto.randomUUID()
    pendingShopRequestIds.current[requestKey] = requestId
    try {
      sessionStorage.setItem(storageKey, requestId)
    } catch {
      // The in-memory request ID still protects retries during this page session.
    }

    setButtonPressing(true)
    setShopError("")
    setShopNotice("")
    try {
      const response = await fetch("/api/shop/button/press", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ request_id: requestId }),
      })
      const result = await response.json()
      if (!response.ok || result.status !== "ok") {
        if (!["button_press_pending", "point_action_pending"].includes(result.code)) {
          delete pendingShopRequestIds.current[requestKey]
          try {
            sessionStorage.removeItem(storageKey)
          } catch {
            // Storage is optional; the backend remains authoritative.
          }
        }
        throw new Error(result.message || "Button press could not be completed")
      }

      acceptPointBalance(result.points)
      if (typeof result.rank === "string") setCurrentRank(result.rank)
      if (result.usage_costs && typeof result.usage_costs === "object") {
        setUsageCosts(result.usage_costs)
      }
      delete pendingShopRequestIds.current[requestKey]
      try {
        sessionStorage.removeItem(storageKey)
      } catch {
        // Storage is optional; the backend remains authoritative.
      }
    } catch (error) {
      setShopError(error instanceof Error ? error.message : "Button press could not be completed")
    } finally {
      setButtonPressing(false)
    }
  }

  const buttonAlreadyPressed = ["streamerling", "streamerling moderator"].includes(currentRank.toLowerCase())

  const purchaseObsReward = async (
    reward: ObsReward,
    options: {
      x_ratio?: number
      y_ratio?: number
      degrees?: number
      video_slug?: string
      preset_name?: string
      filter_settings?: ObsFilterParameters
    } = {},
    expectedPrice = reward.price,
  ) => {
    const cameraStateAfterPurchase = reward.id === "camera_off"
      ? false
      : reward.id === "camera_on"
        ? true
        : null
    const previousCameraState = obsCameraEnabled
    if (cameraStateAfterPurchase !== null) setObsCameraEnabled(cameraStateAfterPurchase)

    const filterKey = options.preset_name
      ? `preset:${options.preset_name}`
      : options.filter_settings
        ? `manual:${JSON.stringify(options.filter_settings)}`
        : ""
    const requestKey = `obs:${reward.id}:${options.x_ratio ?? ""}:${options.y_ratio ?? ""}:${options.degrees ?? ""}:${options.video_slug ?? ""}${filterKey ? `:${filterKey}` : ""}`
    let requestId = pendingShopRequestIds.current[requestKey]
    if (!requestId) {
      try {
        requestId = sessionStorage.getItem(`ats-shop-purchase:${username}:${requestKey}`) || ""
      } catch {
        requestId = ""
      }
    }
    if (!requestId) requestId = createRequestId()
    pendingShopRequestIds.current[requestKey] = requestId
    try {
      sessionStorage.setItem(`ats-shop-purchase:${username}:${requestKey}`, requestId)
    } catch {
      // The in-memory request ID still protects retries during this page session.
    }

    setPurchasingAssetId(requestKey)
    setObsRewardError("")
    try {
      const response = await fetch("/api/shop/obs/reward", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          type: reward.id,
          expected_price: expectedPrice,
          request_id: requestId,
          ...options,
        }),
      })
      const result = await response.json()
      if (!response.ok || result.status !== "ok") {
        if (cameraStateAfterPurchase !== null) setObsCameraEnabled(previousCameraState)
        if (
          response.status === 402
          || result.code === "price_changed"
          || result.code === "request_id_conflict"
          || result.code === "action_unavailable"
          || result.code === "obs_unavailable"
          || result.code === "camera_filter_active"
          || result.code === "camera_filter_busy"
        ) {
          delete pendingShopRequestIds.current[requestKey]
          try {
            sessionStorage.removeItem(`ats-shop-purchase:${username}:${requestKey}`)
          } catch {
            // Storage is optional; the backend remains authoritative.
          }
        }
        if (result.code === "price_changed" || result.code === "action_unavailable" || result.code === "camera_filter_active") {
          try {
            setShopAssets(await fetchShopCatalog())
          } catch (error) {
            console.error("Updated OBS reward availability could not be loaded:", error)
          }
        }
        throw new Error(result.message || "OBS reward could not be purchased")
      }

      acceptPointBalance(result.points)
      if (["applied", "expired", "uncertain"].includes(result.execution_state)) {
        delete pendingShopRequestIds.current[requestKey]
        try {
          sessionStorage.removeItem(`ats-shop-purchase:${username}:${requestKey}`)
        } catch {
          // Storage is optional; the backend remains authoritative.
        }
      }
      try {
        setShopAssets(await fetchShopCatalog())
      } catch (error) {
        console.error("OBS reward status could not be refreshed:", error)
      }
    } catch (error) {
      if (cameraStateAfterPurchase !== null) setObsCameraEnabled(previousCameraState)
      setObsRewardError(error instanceof Error ? error.message : "OBS reward could not be purchased")
    } finally {
      setPurchasingAssetId(null)
    }
  }

  const purchaseMicReward = async (
    rewardId: "mic_filter" | "mic_filter_custom" | "mic_off" | "mic_on",
    expectedPrice: number,
    options: { preset_name?: string; semitones?: number } = {},
  ) => {
    const requestKey = `obs-mic:${rewardId}:${options.preset_name ?? ""}:${options.semitones ?? ""}`
    const storageKey = `ats-shop-purchase:${username}:${requestKey}`
    let requestId = pendingShopRequestIds.current[requestKey]
    if (!requestId) {
      try {
        requestId = sessionStorage.getItem(storageKey) || ""
      } catch {
        requestId = ""
      }
    }
    if (!requestId) requestId = createRequestId()
    pendingShopRequestIds.current[requestKey] = requestId
    try {
      sessionStorage.setItem(storageKey, requestId)
    } catch {
      // The in-memory request ID still protects retries during this page session.
    }
    const forgetRequest = () => {
      delete pendingShopRequestIds.current[requestKey]
      try {
        sessionStorage.removeItem(storageKey)
      } catch {
        // Storage is optional; the backend remains authoritative.
      }
    }
    setPurchasingAssetId(requestKey)
    setObsRewardError("")
    try {
      const response = await fetch("/api/shop/obs/mic", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          type: rewardId,
          expected_price: expectedPrice,
          request_id: requestId,
          ...options,
        }),
      })
      const result = await response.json()
      if (!response.ok || result.status !== "ok") {
        if (response.status !== 503 || result.code) forgetRequest()
        if (typeof result.muted === "boolean") setObsMicMuted(result.muted)
        if (result.code === "price_changed" || result.code === "action_unavailable") {
          try {
            setShopAssets(await fetchShopCatalog())
          } catch (error) {
            console.error("Updated microphone reward availability could not be loaded:", error)
          }
        }
        throw new Error(result.message || "Microphone reward could not be purchased")
      }
      acceptPointBalance(result.points)
      if (["applied", "expired", "uncertain"].includes(result.execution_state)) forgetRequest()
      if (result.execution_state === "applied" && (rewardId === "mic_off" || rewardId === "mic_on")) {
        setObsMicMuted(rewardId === "mic_off")
      }
      if (result.execution_state === "uncertain" && result.message) setObsRewardError(result.message)
    } catch (error) {
      setObsRewardError(error instanceof Error ? error.message : "Microphone reward could not be purchased")
    } finally {
      setPurchasingAssetId(null)
    }
  }

  const purchaseJumpscareReward = async (reward: ObsReward, presetName?: string) => {
    const customPhotoFile = jumpscarePhotoFile || (jumpscarePhotoBlob
      ? new File([jumpscarePhotoBlob], "jumpscare", { type: jumpscarePhotoBlob.type })
      : null)
    const expectedPrice = presetName
      ? shopAssets.jumpscare_presets.find((preset) => preset.name === presetName)?.price
        ?? reward.preset_price ?? reward.price
      : reward.custom_price ?? reward.price
    if (presetName) {
      if (!shopAssets.jumpscare_presets.some((preset) => preset.name === presetName)) {
        setObsRewardError("Choose an available saved jumpscare.")
        return
      }
    } else if (
      Boolean(jumpscarePhotoFile) === Boolean(jumpscarePhotoUrl.trim())
      || (Boolean(jumpscarePhotoUrl.trim()) && !jumpscarePhotoBlob)
    ) {
      setObsRewardError(
        jumpscarePhotoUrl.trim() ? "Wait for the image preview to finish loading." : "Choose a photo file or enter an image URL.",
      )
      return
    }
    const requestKey = presetName
      ? `jumpscare:preset:${presetName}`
      : jumpscarePhotoFile
        ? `jumpscare:file:${jumpscarePhotoFile.name}:${jumpscarePhotoFile.size}:${jumpscarePhotoFile.lastModified}`
        : `jumpscare:url:${jumpscarePhotoUrl.trim()}`
    const requestId = getPaidUseRequestId(requestKey)
    pendingJumpscarePurchases.current += 1
    setObsRewardError("")
    try {
      const formData = new FormData()
      formData.set("request_id", requestId)
      formData.set("expected_price", String(expectedPrice))
      if (presetName) formData.set("preset_name", presetName)
      else if (customPhotoFile) formData.set("file", customPhotoFile)
      const response = await fetch("/api/shop/obs/jumpscare", {
        method: "POST",
        body: formData,
      })
      const result = await response.json()
      if (!response.ok || result.status !== "ok") {
        if (["insufficient_points", "request_id_conflict", "action_failed", "action_unavailable"].includes(result.code)) {
          clearPaidUseRequestId(requestKey)
        }
        throw new Error(result.message || "Jumpscare reward could not be purchased")
      }
      acceptPointBalance(result.points)
      clearPaidUseRequestId(requestKey)
    } catch (error) {
      setObsRewardError(error instanceof Error ? error.message : "Jumpscare reward could not be purchased")
    } finally {
      pendingJumpscarePurchases.current -= 1
      if (pendingJumpscarePurchases.current === 0) {
        await refreshCurrentPoints()
      }
    }
  }

  const renderMicRewardControls = () => {
    const micRewards = shopAssets.obs_mic?.rewards ?? []
    const [minSemitones, maxSemitones] = shopAssets.obs_mic?.semitone_range ?? [-12, 12]
    const rewardId = obsMicAction === "power"
      ? obsMicMuted === null ? null : obsMicMuted ? "mic_on" : "mic_off"
      : obsMicFilterMode === "manual" ? "mic_filter_custom" : "mic_filter"
    const reward = micRewards.find((item) => item.id === rewardId)
    const options = rewardId === "mic_filter"
      ? { preset_name: obsMicPreset }
      : rewardId === "mic_filter_custom"
        ? { semitones: obsMicSemitones }
        : {}
    const requestKey = `obs-mic:${rewardId}:${options.preset_name ?? ""}:${options.semitones ?? ""}`
    const isPurchasing = purchasingAssetId === requestKey
    const actionLabel = rewardId === "mic_on"
      ? "Turn on"
      : rewardId === "mic_off"
        ? "Turn off"
        : rewardId === "mic_filter_custom"
          ? "Manual"
          : obsMicPreset
    return (
      <ScrollArea className="h-full min-h-0 flex-1 [&>[data-radix-scroll-area-viewport]>div]:h-full">
        <div className="flex h-full min-h-0 flex-col gap-2" data-testid="chaos-obs-mic">
          {obsRewardError && <p role="alert" className="text-xs text-destructive">{obsRewardError}</p>}
          <label className="block space-y-1 text-xs">
            <span>Device</span>
            <select
              aria-label="OBS device"
              value={obsDevice}
              onChange={(event) => setObsDevice(event.target.value as typeof obsDevice)}
              className="h-7 w-full rounded-md border border-input bg-background px-2 text-xs sm:h-8"
            >
              <option value="camera">Camera</option>
              <option value="microphone">Microphone</option>
            </select>
          </label>
          <label className="block space-y-1 text-xs">
            <span>Microphone action</span>
            <select
              aria-label="Microphone action"
              value={obsMicAction}
              onChange={(event) => setObsMicAction(event.target.value as typeof obsMicAction)}
              className="h-7 w-full rounded-md border border-input bg-background px-2 text-xs sm:h-8"
            >
              <option value="effect">Effect</option>
              <option value="power">Turn on/off</option>
            </select>
          </label>
          {obsMicAction === "effect" && (
            <label className="block space-y-1 text-xs">
              <span>Filter</span>
              <select
                aria-label="Microphone filter mode"
                value={obsMicFilterMode}
                onChange={(event) => setObsMicFilterMode(event.target.value as typeof obsMicFilterMode)}
                className="h-7 w-full rounded-md border border-input bg-background px-2 text-xs sm:h-8"
              >
                <option value="preset">Preset</option>
                <option value="manual">Manual</option>
              </select>
            </label>
          )}
          {obsMicAction === "effect" && obsMicFilterMode === "preset" && (
            <label className="block space-y-1 text-xs">
              <span>Preset</span>
              <select
                aria-label="Microphone filter preset"
                value={obsMicPreset}
                onChange={(event) => setObsMicPreset(event.target.value)}
                className="h-7 w-full rounded-md border border-input bg-background px-2 text-xs sm:h-8"
              >
                {(shopAssets.obs_mic?.presets ?? ["Default"]).map((name) => (
                  <option key={name} value={name}>{name}</option>
                ))}
              </select>
            </label>
          )}
          {obsMicAction === "effect" && obsMicFilterMode === "manual" && (
            <div className="space-y-1 text-xs">
              <div className="flex items-center justify-between">
                <span>Pitch</span>
                <span className="font-medium">
                  {obsMicSemitones > 0 ? `+${obsMicSemitones}` : obsMicSemitones} semitones
                </span>
              </div>
              <input
                type="range"
                aria-label="Microphone pitch in semitones"
                min={minSemitones}
                max={maxSemitones}
                step={1}
                value={obsMicSemitones}
                onChange={(event) => setObsMicSemitones(Number(event.target.value))}
                className="w-full accent-primary"
              />
              <div className="flex justify-between text-muted-foreground">
                <span>{minSemitones} · Low</span>
                <span>0</span>
                <span>High · +{maxSemitones}</span>
              </div>
            </div>
          )}
          {reward ? (
            <>
              <div className="flex min-h-5 items-center justify-between text-xs font-medium text-foreground" aria-live="polite">
                <span>{isPurchasing && obsMicAction === "power" ? (rewardId === "mic_off" ? "Turning off" : "Turning on") : actionLabel}</span>
                <span>
                  {reward.status !== "available"
                    ? "Unavailable"
                    : reward.duration_seconds === null
                      ? ""
                      : reward.duration_seconds === -1
                        ? "No time limit"
                        : `${reward.duration_seconds}s`}
                </span>
              </div>
              <Button
                type="button"
                size="sm"
                className="mt-auto h-7 w-full text-xs sm:h-8 sm:text-sm"
                aria-label={`Purchase microphone ${actionLabel.toLowerCase()} for ${formatPoints(reward.price)} points`}
                disabled={
                  reward.status !== "available"
                  || currentPoints === null
                  || currentPoints < reward.price
                  || isPurchasing
                  || (obsMicAction === "power" && micPowerPurchasePending)
                }
                onClick={() => void purchaseMicReward(reward.id, reward.price, options)}
              >
                {isPurchasing
                  ? "Submitting..."
                  : reward.status !== "available"
                    ? "Unavailable"
                    : `${formatPoints(reward.price)}❖`}
              </Button>
            </>
          ) : (
            <p className="py-4 text-center text-xs text-muted-foreground">
              {obsMicAction === "power" && obsMicMuted === null
                ? "Microphone status unavailable."
                : "Microphone rewards are not available."}
            </p>
          )}
        </div>
      </ScrollArea>
    )
  }

  const renderObsRewardControls = (category: "camera" | "jumpscare" | "video") => {
    if (category === "camera" && obsDevice === "microphone") return renderMicRewardControls()
    const pendingCameraPowerAction = purchasingAssetId?.startsWith("obs:camera_off:")
      ? "Turning off"
      : purchasingAssetId?.startsWith("obs:camera_on:")
        ? "Turning on"
        : null
    const rewardInfoClass = "flex min-h-5 items-center justify-between text-xs font-medium text-foreground"
    const selectedCameraRewardId = obsCameraAction === "zoom"
      ? "resize"
      : obsCameraAction === "flip"
        ? obsFlipDirection === "horizontal" ? "flip_horizontal" : "flip_vertical"
        : obsCameraAction === "rotate"
          ? "rotate"
          : obsCameraAction === "power"
            ? obsCameraEnabled === null ? null : obsCameraEnabled ? "camera_off" : "camera_on"
            : "camera_filter"
    return (
    <ScrollArea className="h-full min-h-0 flex-1 [&>[data-radix-scroll-area-viewport]>div]:h-full">
      <div
        className="flex h-full min-h-0 flex-col gap-2"
        data-testid={
          category === "camera"
            ? "chaos-obs-rewards"
            : category === "jumpscare"
              ? "chaos-jumpscare-rewards"
              : "chaos-obs-videos"
        }
      >
        {obsRewardError && <p role="alert" className="text-xs text-destructive">{obsRewardError}</p>}
        {category === "camera" && (
          <label className="block space-y-1 text-xs">
            <span>Device</span>
            <select
              aria-label="OBS device"
              value={obsDevice}
              onChange={(event) => setObsDevice(event.target.value as typeof obsDevice)}
              className="h-7 w-full rounded-md border border-input bg-background px-2 text-xs sm:h-8"
            >
              <option value="camera">Camera</option>
              <option value="microphone">Microphone</option>
            </select>
          </label>
        )}
        {category === "camera" && (
          <label className="block space-y-1 text-xs">
            <span>Camera action</span>
            <select
              aria-label="OBS camera action"
              value={obsCameraAction}
              onChange={(event) => setObsCameraAction(event.target.value as typeof obsCameraAction)}
              className="h-7 w-full rounded-md border border-input bg-background px-2 text-xs sm:h-8"
            >
              <option value="zoom">Zoom</option>
              <option value="flip">Flip</option>
              <option value="rotate">Rotate</option>
              <option value="power">Turn on/off</option>
              <option value="filter">Filter</option>
            </select>
          </label>
        )}
        {shopAssets.obs_rewards.filter((reward) =>
          category === "camera"
          && reward.id === selectedCameraRewardId
          && !["camera_filter", "jumpscare", "video_show", "video_hide", "video_show_all", "video_hide_all"].includes(reward.id),
        ).map((reward) => {
          const ratio = Number(obsZoomRatio)
          const minimumRatio = obsZoomAxis === "x" ? reward.minimum_x_ratio : reward.minimum_y_ratio
          const maximumRatio = obsZoomAxis === "x" ? reward.maximum_x_ratio : reward.maximum_y_ratio
          const widthRatio = obsZoomAxis === "x" ? ratio : 1
          const heightRatio = obsZoomAxis === "y" ? ratio : 1
          const degrees = Number(obsRotationDegrees)
          const requestKey = `obs:${reward.id}:${reward.id === "resize" ? widthRatio : ""}:${reward.id === "resize" ? heightRatio : ""}:${reward.id === "rotate" ? obsRotationDegrees : ""}:`
          const options = reward.id === "resize"
            ? { x_ratio: widthRatio, y_ratio: heightRatio }
            : reward.id === "rotate"
              ? { degrees }
              : {}
          const optionsValid = reward.id === "resize"
            ? Number.isFinite(widthRatio)
              && ratio >= minimumRatio
              && ratio <= maximumRatio
            : reward.id !== "rotate" || [90, 180, 270].includes(degrees)
          const isCameraPowerReward = reward.id === "camera_off" || reward.id === "camera_on"
          const isPurchasing = purchasingAssetId === requestKey
            || (isCameraPowerReward && cameraPowerPurchasePending)
          return (
            <div key={reward.id} className="flex min-h-0 flex-1 flex-col gap-2">
              {reward.id === "resize" && (
                <>
                  <label className="block space-y-1 text-xs">
                    <span>Zoom by</span>
                    <select
                      aria-label="OBS camera zoom dimension"
                      value={obsZoomAxis}
                      onChange={(event) => setObsZoomAxis(event.target.value as "x" | "y")}
                      className="h-7 w-full rounded-md border border-input bg-background px-2 text-xs sm:h-8"
                    >
                      <option value="x">Width</option>
                      <option value="y">Height</option>
                    </select>
                  </label>
                  <label className="block space-y-1 text-xs">
                    <span>Ratio (0.5–5×)</span>
                    <Input
                      aria-label={`OBS camera ${obsZoomAxis === "x" ? "width" : "height"} ratio`}
                      type="number"
                      min={minimumRatio}
                      max={maximumRatio}
                      step={0.1}
                      value={obsZoomRatio}
                      onChange={(event) => setObsZoomRatio(event.target.value)}
                      onBlur={(event) => {
                        const value = Number(event.currentTarget.value)
                        if (Number.isFinite(value) && value >= minimumRatio && value <= maximumRatio) {
                          setObsZoomRatio(value.toFixed(1))
                        }
                      }}
                    />
                  </label>
                </>
              )}
              {["flip_horizontal", "flip_vertical"].includes(reward.id) && (
                <label className="block space-y-1 text-xs">
                  <span>Direction</span>
                  <select
                    aria-label="OBS camera flip direction"
                    value={obsFlipDirection}
                    onChange={(event) => setObsFlipDirection(event.target.value as "horizontal" | "vertical")}
                    className="h-7 w-full rounded-md border border-input bg-background px-2 text-xs sm:h-8"
                  >
                    <option value="horizontal">Horizontal</option>
                    <option value="vertical">Vertical</option>
                  </select>
                </label>
              )}
              {reward.id === "rotate" && (
                <label className="block space-y-1 text-xs">
                  <span>Rotation</span>
                  <select
                    aria-label="OBS camera rotation"
                    value={obsRotationDegrees}
                    onChange={(event) => setObsRotationDegrees(event.target.value)}
                    className="h-8 w-full rounded-md border border-input bg-background px-2 text-xs"
                  >
                    <option value="90">90°</option>
                    <option value="180">180°</option>
                    <option value="270">270°</option>
                  </select>
                </label>
              )}
              <div className={rewardInfoClass} aria-live={isCameraPowerReward ? "polite" : undefined}>
                <span>
                  {isCameraPowerReward
                    ? pendingCameraPowerAction ?? (reward.id === "camera_off" ? "Turn off" : "Turn on")
                    : ""}
                </span>
                <span>
                  {reward.status !== "available"
                    ? "Unavailable"
                    : reward.duration_seconds === null
                      ? ""
                      : reward.duration_seconds === -1
                        ? "No time limit"
                        : `${reward.duration_seconds}s`}
                </span>
              </div>
              <Button
                type="button"
                size="sm"
                className="mt-auto h-7 w-full text-xs sm:h-8 sm:text-sm"
                aria-label={
                  isCameraPowerReward && pendingCameraPowerAction
                    ? `${pendingCameraPowerAction} camera`
                    : `Purchase ${reward.id.replace(/_/g, " ")} for ${formatPoints(reward.price)} points`
                }
                disabled={
                  reward.status !== "available"
                  || !optionsValid
                  || currentPoints === null
                  || currentPoints < reward.price
                  || purchasingAssetId === requestKey
                  || (isCameraPowerReward && cameraPowerPurchasePending)
                }
                onClick={() => void purchaseObsReward(reward, options)}
              >
                {isPurchasing
                  ? "Submitting..."
                  : reward.status === "unavailable"
                    ? "Unavailable"
                    : `${formatPoints(reward.price)}❖`}
              </Button>
            </div>
          )
        })}
        {category === "camera"
          && !shopAssets.obs_rewards.some((reward) => reward.id === selectedCameraRewardId)
          && (
          <p className="py-4 text-center text-xs text-muted-foreground">
            {obsCameraAction === "power" && obsCameraEnabled === null
              ? "Camera status unavailable."
              : "OBS rewards are not available."}
          </p>
          )}
        {category === "camera" && obsCameraAction === "filter" && shopAssets.obs_rewards.find((reward) => reward.id === "camera_filter") && (() => {
          const reward = shopAssets.obs_rewards.find((item) => item.id === "camera_filter")!
          const selectedPrice = obsFilterMode === "preset"
            ? reward.preset_price ?? reward.price
            : reward.custom_price ?? reward.price
          const selectedPreset = shopAssets.obs_filter_presets.find(
            (preset) => preset.name === selectedObsFilterPreset,
          )
          const filterSettings = obsFilterMode === "manual"
            ? obsFilterManual
            : selectedPreset?.settings ?? DEFAULT_OBS_FILTER_PARAMETERS
          const validSettings = Object.entries(filterSettings).every(([key, value]) => {
            if (key === "color" || key === "color_add") {
              return typeof value === "string" && /^#[0-9A-Fa-f]{6}$/.test(value)
            }
            const ranges: Record<string, [number, number]> = {
              gamma: [-3, 3],
              contrast: [-4, 4],
              brightness: [-1, 1],
              saturation: [-1, 5],
              hue_shift: [-180, 180],
              opacity: [0, 1],
            }
            const range = ranges[key]
            return typeof value === "number"
              && Boolean(range)
              && Number.isFinite(value)
              && value >= range[0]
              && value <= range[1]
          })
          const requestKey = `obs:camera_filter:::::${obsFilterMode === "preset" ? `preset:${selectedObsFilterPreset}` : `manual:${JSON.stringify(obsFilterManual)}`}`
          return (
            <div className="flex min-h-0 flex-1 flex-col gap-2" data-testid="obs-camera-filter">
              <label className="block space-y-1 text-xs">
                <span>Filter</span>
                <select
                  aria-label="Camera filter mode"
                  value={obsFilterMode}
                  onChange={(event) => setObsFilterMode(event.target.value as "preset" | "manual")}
                  className="h-7 w-full rounded-md border border-input bg-background px-2 text-xs sm:h-8"
                >
                  <option value="preset">Preset</option>
                  <option value="manual">Manual</option>
                </select>
              </label>
              {obsFilterMode === "preset" ? (
                <label className="block space-y-1 text-xs">
                  <span>Preset</span>
                  <select
                    aria-label="Camera filter preset"
                    value={selectedObsFilterPreset}
                    onChange={(event) => setSelectedObsFilterPreset(event.target.value)}
                    className="h-7 w-full rounded-md border border-input bg-background px-2 text-xs sm:h-8"
                  >
                    {shopAssets.obs_filter_presets.map((preset) => (
                      <option key={preset.name} value={preset.name}>{preset.name}</option>
                    ))}
                  </select>
                </label>
              ) : (
                <ObsFilterFields
                  value={obsFilterManual}
                  onChange={setObsFilterManual}
                  ariaPrefix="Camera filter"
                />
              )}
              <div className="space-y-1">
                <span className="text-xs font-medium">Preview</span>
                <canvas
                  ref={setObsFilterPreviewCanvas}
                  aria-label="Camera filter preview using the supplied image"
                  className="w-full rounded border"
                />
                {obsFilterPreviewError && (
                  <p role="alert" className="text-xs text-destructive">{obsFilterPreviewError}</p>
                )}
              </div>
              <div className={rewardInfoClass}>
                <span />
                <span>
                  {reward.status !== "available" || selectedPrice < 0
                    ? "Unavailable"
                    : reward.duration_seconds === -1
                      ? "No time limit"
                      : `${reward.duration_seconds}s`}
                </span>
              </div>
              <Button
                type="button"
                size="sm"
                className="mt-auto h-7 w-full text-xs sm:h-8 sm:text-sm"
                aria-label={`Purchase camera filter for ${formatPoints(selectedPrice)} points`}
                disabled={
                  reward.status !== "available"
                  || (obsFilterMode === "preset" && !selectedPreset)
                  || !validSettings
                  || currentPoints === null
                  || currentPoints < selectedPrice
                  || purchasingAssetId === requestKey
                  || selectedPrice < 0
                }
                onClick={() => void purchaseObsReward(
                  reward,
                  obsFilterMode === "preset"
                    ? { preset_name: selectedObsFilterPreset }
                    : { filter_settings: obsFilterManual },
                  selectedPrice,
                )}
              >
                {purchasingAssetId === requestKey
                  ? "Submitting..."
                  : reward.status === "unavailable" || selectedPrice < 0
                    ? "Unavailable"
                    : `${formatPoints(selectedPrice)}❖`}
              </Button>
            </div>
          )
        })()}
        {category === "jumpscare" && shopAssets.obs_rewards.find((reward) => reward.id === "jumpscare") && (() => {
          const reward = shopAssets.obs_rewards.find((item) => item.id === "jumpscare")!
          const selectedPreset = shopAssets.jumpscare_presets.find((preset) => preset.name === selectedJumpscarePreset)
          const selectedPrice = jumpscareMode === "select"
            ? selectedPreset?.price ?? reward.preset_price ?? reward.price
            : reward.custom_price ?? reward.price
          const previewImage = jumpscareMode === "select" ? selectedPreset?.url : jumpscarePhotoPreviewUrl
          const hasPhoto = jumpscareMode === "select"
            ? Boolean(selectedPreset)
            : Boolean(jumpscarePhotoFile || jumpscarePhotoBlob)
          return (
            <div className="flex min-h-0 flex-1 flex-col gap-2">
              <label className="block space-y-1 text-xs">
                <span>Jumpscare</span>
                <select
                  aria-label="Jumpscare"
                  value={jumpscareMode}
                  onChange={(event) => setJumpscareMode(event.target.value as "select" | "custom")}
                  className="h-7 w-full rounded-md border border-input bg-background px-2 text-xs sm:h-8"
                >
                  <option value="select">Select</option>
                  <option value="custom">Custom</option>
                </select>
              </label>
              {jumpscareMode === "select" ? (
                <label className="block space-y-1 text-xs">
                  <span>Select</span>
                  <select
                    aria-label="Select jumpscare"
                    value={selectedJumpscarePreset}
                    onChange={(event) => setSelectedJumpscarePreset(event.target.value)}
                    className="h-7 w-full rounded-md border border-input bg-background px-2 text-xs sm:h-8"
                  >
                    <option value="">Select</option>
                    {shopAssets.jumpscare_presets.map((preset) => (
                      <option key={preset.name} value={preset.name}>{preset.name}</option>
                    ))}
                  </select>
                </label>
              ) : (
                <div className="w-full min-w-0 overflow-hidden">
                  <label className="mb-1 block text-xs font-medium">Image</label>
                  <div className="flex w-full min-w-0 gap-2">
                    <Input
                      type="url"
                      aria-label="Jumpscare photo URL"
                      placeholder="URL..."
                      value={jumpscarePhotoUrl}
                      className="h-7 flex-1 text-xs sm:h-8 sm:text-sm"
                      onChange={(event) => {
                        setJumpscarePhotoUrl(event.target.value)
                        setJumpscarePhotoBlob(null)
                        setJumpscarePhotoPreviewUrl(null)
                        setJumpscarePhotoPreviewError("")
                        if (event.target.value) {
                          setJumpscarePhotoFile(null)
                          if (jumpscarePhotoInputRef.current) jumpscarePhotoInputRef.current.value = ""
                        }
                      }}
                    />
                    <div className="relative">
                      <Input
                        ref={jumpscarePhotoInputRef}
                        type="file"
                        accept="image/jpeg,image/png,image/gif,image/webp,image/bmp"
                        aria-label="Jumpscare photo file"
                        className="hidden"
                        onChange={(event) => {
                          const file = event.currentTarget.files?.[0] ?? null
                          event.currentTarget.value = ""
                          setJumpscarePhotoFile(file)
                          setJumpscarePhotoBlob(null)
                          setJumpscarePhotoPreviewUrl(null)
                          setJumpscarePhotoPreviewError("")
                          if (file) setJumpscarePhotoUrl("")
                        }}
                      />
                      <Button
                        type="button"
                        variant="outline"
                        size="icon"
                        aria-label="Choose jumpscare photo file"
                        className="h-7 w-7 bg-transparent sm:h-8 sm:w-8"
                        onClick={() => jumpscarePhotoInputRef.current?.click()}
                      >
                        <Upload className="h-3 w-3" />
                      </Button>
                    </div>
                  </div>
                  {jumpscarePhotoFile && (
                    <div className="mt-1 flex w-full min-w-0 items-center gap-2 overflow-hidden text-xs">
                      <p className="min-w-0 flex-1 truncate text-muted-foreground">
                        {jumpscarePhotoFile.name.length > 32
                          ? `${jumpscarePhotoFile.name.slice(0, 29)}...`
                          : jumpscarePhotoFile.name}
                      </p>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        className="h-7 shrink-0 px-2 sm:h-8"
                        onClick={() => setJumpscarePhotoFile(null)}
                      >
                        Clear file
                      </Button>
                    </div>
                  )}
                </div>
              )}
              {jumpscareMode === "custom" && jumpscarePhotoPreviewLoading && (
                <p role="status" className="text-xs text-muted-foreground">Loading image preview...</p>
              )}
              {jumpscareMode === "custom" && jumpscarePhotoPreviewError && (
                <p role="alert" className="text-xs text-destructive">{jumpscarePhotoPreviewError}</p>
              )}
              {previewImage && (
                <div className="space-y-1">
                  <label className="block text-xs font-medium">Preview</label>
                  <div className="w-full aspect-video overflow-hidden border rounded">
                    <img src={previewImage} alt="Jumpscare preview" className="h-full w-full object-fill" />
                  </div>
                </div>
              )}
              {(reward.status !== "available" || selectedPrice < 0) && (
                <div className={rewardInfoClass}>
                  <span />
                  <span>Unavailable</span>
                </div>
              )}
              <Button
                type="button"
                size="sm"
                className="mt-auto h-7 w-full text-xs sm:h-8 sm:text-sm"
                aria-label={`Purchase jumpscare for ${formatPoints(selectedPrice)} points`}
                disabled={
                  reward.status !== "available"
                  || !hasPhoto
                  || currentPoints === null
                  || currentPoints < selectedPrice
                  || selectedPrice < 0
                }
                onClick={() => void purchaseJumpscareReward(
                  reward,
                  jumpscareMode === "select" ? selectedJumpscarePreset : undefined,
                )}
              >
                {reward.status === "unavailable" || selectedPrice < 0
                  ? "Unavailable"
                  : `${formatPoints(selectedPrice)}❖`}
              </Button>
            </div>
          )
        })()}
        {category === "video" && (
          <section className="flex min-h-0 flex-1 flex-col gap-2">
            {(() => {
              const videos = shopAssets.obs_videos
              if (videos.length === 0) {
                return (
                  <p className="py-2 text-center text-xs text-muted-foreground">
                    No OBS videos are available.
                  </p>
                )
              }
              const isAll = selectedObsVideoSlug === "__all__"
              const video = shopAssets.obs_videos.find((item) => item.slug === selectedObsVideoSlug)
                ?? videos[0]
              const visibilityKnown = isAll
                ? videos.every((item) => typeof item.visible === "boolean")
                : typeof video?.visible === "boolean"
              const allVisible = videos.every((item) => item.visible === true)
              const noneVisible = videos.every((item) => item.visible === false)
              const showAllReward = shopAssets.obs_rewards.find((item) => item.id === "video_show_all")
              const hideAllReward = shopAssets.obs_rewards.find((item) => item.id === "video_hide_all")
              const showAllRequestKey = showAllReward ? `obs:${showAllReward.id}::::all` : ""
              const hideAllRequestKey = hideAllReward ? `obs:${hideAllReward.id}::::all` : ""
              if (!isAll && !video) return null
              const action = video?.visible === true ? "Hide" : "Show"
              const reward = isAll
                ? null
                : shopAssets.obs_rewards.find((item) => item.id === (video?.visible ? "video_hide" : "video_show"))
              if (!isAll && !reward) return null
              const requestKey = reward ? `obs:${reward.id}::::${video?.slug}` : ""
              return (
                <div className="flex min-h-0 flex-1 flex-col gap-2">
                  <label className="block space-y-1 text-xs">
                    <span>Video</span>
                    <select
                      aria-label="OBS video"
                      value={isAll ? "__all__" : video?.slug ?? ""}
                      onChange={(event) => setSelectedObsVideoSlug(event.target.value)}
                      className="h-7 w-full rounded-md border border-input bg-background px-2 text-xs sm:h-8"
                    >
                      <option value="__all__">All</option>
                      {videos.map((option) => (
                        <option key={option.slug} value={option.slug}>{option.display_name}</option>
                      ))}
                    </select>
                  </label>
                  {isAll ? (
                    <div className="mt-auto flex gap-2">
                      {!allVisible && showAllReward && (
                        <Button
                          type="button"
                          size="sm"
                          className="h-7 flex-1 text-xs sm:h-8"
                          aria-label={`Show all videos for ${formatPoints(showAllReward.price)} points`}
                          disabled={
                            !visibilityKnown
                            || showAllReward.status !== "available"
                            || currentPoints === null
                            || currentPoints < showAllReward.price
                            || purchasingAssetId === showAllRequestKey
                          }
                          onClick={() => void purchaseObsReward(showAllReward, {})}
                        >
                          {purchasingAssetId === showAllRequestKey
                            ? "Submitting..."
                            : showAllReward.status === "unavailable"
                              ? "Unavailable"
                              : `Show all · ${formatPoints(showAllReward.price)}❖`}
                        </Button>
                      )}
                      {!noneVisible && hideAllReward && (
                        <Button
                          type="button"
                          size="sm"
                          className="h-7 flex-1 text-xs sm:h-8"
                          aria-label={`Hide all videos for ${formatPoints(hideAllReward.price)} points`}
                          disabled={
                            !visibilityKnown
                            || hideAllReward.status !== "available"
                            || currentPoints === null
                            || currentPoints < hideAllReward.price
                            || purchasingAssetId === hideAllRequestKey
                          }
                          onClick={() => void purchaseObsReward(hideAllReward, {})}
                        >
                          {purchasingAssetId === hideAllRequestKey
                            ? "Submitting..."
                            : hideAllReward.status === "unavailable"
                              ? "Unavailable"
                              : `Hide all · ${formatPoints(hideAllReward.price)}❖`}
                        </Button>
                      )}
                    </div>
                  ) : (
                    reward && video && (
                      <Button
                        type="button"
                        size="sm"
                        className="mt-auto h-7 w-full text-xs sm:h-8"
                        aria-label={
                          visibilityKnown
                            ? `${action} ${video.display_name} for ${formatPoints(reward.price)} points`
                            : `${video.display_name} visibility unavailable`
                        }
                        disabled={
                          !visibilityKnown
                          || reward.status !== "available"
                          || currentPoints === null
                          || currentPoints < reward.price
                          || purchasingAssetId === requestKey
                        }
                        onClick={() => void purchaseObsReward(reward, { video_slug: video.slug })}
                      >
                        {!visibilityKnown
                          ? "Unavailable"
                          : purchasingAssetId === requestKey
                            ? "Submitting..."
                            : reward.status === "unavailable"
                              ? "Unavailable"
                              : `${action} · ${formatPoints(reward.price)}❖`}
                      </Button>
                    )
                  )}
                </div>
              )
            })()}
          </section>
        )}
      </div>
    </ScrollArea>
    )
  }

  const submitAssetProposal = async (event: React.FormEvent<HTMLFormElement>, assetType: "emoji" | "sound") => {
    event.preventDefault()
    const form = event.currentTarget
    const draft = proposalDrafts[assetType]
    const file = proposalFiles[assetType]
    if (file && draft.sourceUrl.trim()) {
      setShopError("Choose a file or enter a URL, not both.")
      return
    }
    if (!file && !draft.sourceUrl.trim()) {
      setShopError("Choose a file or enter a URL.")
      return
    }
    setProposalSaving(assetType)
    setShopError("")
    setShopNotice("")
    try {
      const formData = new FormData()
      formData.set("asset_type", assetType)
      formData.set("request_id", crypto.randomUUID())
      formData.set("exclusive", String(draft.exclusive))
      formData.set(assetType === "sound" ? "display_name" : "name", draft.name)
      formData.set("source_url", draft.sourceUrl)
      if (assetType === "sound") formData.set("loudness", draft.loudness.trim() || "1")
      if (file) formData.set("file", file)

      const response = await fetch("/api/shop/propose", { method: "POST", body: formData })
      const result = await response.json()
      if (!response.ok || result.status !== "ok") {
        if (typeof result.points === "number") acceptPointBalance(result.points)
        throw new Error(result.message || "Proposal could not be submitted.")
      }
      acceptPointBalance(result.points)
      setProposalDrafts((current) => ({
        ...current,
        [assetType]: { name: "", sourceUrl: "", loudness: "", exclusive: false },
      }))
      setProposalFiles((current) => ({ ...current, [assetType]: null }))
      form.reset()
      setShopNotice(`${assetType === "emoji" ? "Emoji" : "Sound"} added.`)
      setShopAssets(await fetchShopCatalog())
      await refreshOwnedAssetLists()
    } catch (error) {
      setShopError(error instanceof Error ? error.message : "Proposal could not be submitted.")
    } finally {
      setProposalSaving(null)
    }
  }

  const handleUsernameClick = (clickedUsername: string) => {
    const safeUsername = clickedUsername.trim()
    if (!safeUsername) return
    setChatInput((prev) => (prev.trim() ? `${prev} @${safeUsername} ` : `@${safeUsername} `))
    chatInputRef.current?.focus()
  }

  const getUserColor = (user: string, messageRank?: string) => {
    const rank = messageRank || (user === username ? currentRank : "User")
    return rankOptions.find((option) => option.rank.toLowerCase() === rank.toLowerCase())?.color
  }

  const isValidEmail = (value: string) => {
    const email = value.trim()
    if (email.length > 254 || email.split("@").length !== 2) return false

    const [local, domain] = email.split("@")
    const localAtom = "[A-Z0-9!#$%&'*+/=?^_`{|}~-]+"
    const domainLabel = "[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?"
    return (
      local.length <= 64 &&
      new RegExp(`^${localAtom}(?:\\.${localAtom})*$`, "i").test(local) &&
      domain.includes(".") &&
      domain.split(".").every((label) => new RegExp(`^${domainLabel}$`, "i").test(label))
    )
  }

  const selectedChatEvent =
    chatEvents.find((event) => event.id === selectedChatEventId) ?? chatEvents[0] ?? null

if (!sessionRestored) {
  return (
    <div className="min-h-screen gradient-bg flex items-center justify-center p-4">
      <p role="status" className="text-sm text-muted-foreground">Checking your session...</p>
    </div>
  )
}

if (!username) {
    return (
      <div className="min-h-screen gradient-bg flex items-center justify-center p-4">
        <Card className="w-full max-w-md glow-primary">
          <CardHeader className="text-center">
            <CardTitle className="text-3xl font-bold text-card-foreground">
              Annoy the Streamer
            </CardTitle>
            <CardDescription>Log in or create an account to join the chaos.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {!showRegistrationForm && !passwordResetMode && <form
              id="login-form"
              data-bwignore="true"
              autoComplete="on"
              className="space-y-3"
              onSubmit={(event) => {
                event.preventDefault()
                void handleLoginSubmit()
              }}
            >
              <label className="sr-only" htmlFor="login-username">Username</label>
              <Input
                id="login-username"
                data-bwignore="true"
                placeholder="Username"
                name="username"
                autoComplete="username"
                value={usernameInput}
                onChange={(event) => setUsernameInput(event.target.value)}
                  className="h-8 text-lg"
                required
              />
              <label className="sr-only" htmlFor="login-password">Password</label>
              <Input
                id="login-password"
                data-bwignore="true"
                type="password"
                name="password"
                placeholder="Password"
                autoComplete="current-password"
                value={passwordInput}
                onChange={(event) => setPasswordInput(event.target.value)}
                className="h-8 text-lg"
              />
              <Button type="submit" className="w-full h-8" size="lg">
                Login
              </Button>
            </form>}

            {!showRegistrationForm && !passwordResetMode && (
              <div className="flex gap-2">
                <Button
                  type="button"
                  variant="outline"
                  className="flex-1 h-8"
                  onClick={() => {
                    setRegistrationUsername((current) => current || usernameInput)
                    setShowRegistrationForm(true)
                    setAuthError("")
                  }}
                >
                  Create account
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  className="flex-1 h-8"
                  onClick={() => {
                    setPasswordResetUsername(usernameInput || registrationUsername)
                    setShowRegistrationForm(false)
                    setPasswordResetMode(true)
                    setAuthError("")
                  }}
                >
                  Account recovery
                </Button>
              </div>
            )}

            {showRegistrationForm && (
              <section aria-label="Create account" className="space-y-3 border-t pt-3">
                <h2 className="text-sm font-semibold">Create account</h2>
                <form
                  id="registration-form"
                  data-bwignore="true"
                  autoComplete="on"
                  className="space-y-3"
                  onSubmit={(event) => void handleRegistrationSubmit(event)}
                >
                <Input
                  placeholder="Username"
                  name="username"
                  autoComplete="username"
                  value={registrationUsername}
                  onChange={(event) => setRegistrationUsername(event.target.value)}
                  className="h-8 text-lg"
                  required
                />
                <Input
                  type="email"
                  name="email"
                  placeholder="Email address"
                  value={emailInput}
                  onChange={(event) => setEmailInput(event.target.value)}
                  className="h-8 text-lg"
                  autoComplete="email"
                  required
                />
                <Input
                  type="password"
                  data-bwignore="true"
                  name="new-password"
                  placeholder="Create password"
                  value={registrationPassword}
                  onChange={(event) => setRegistrationPassword(event.target.value)}
                  className="h-8 text-lg"
                  autoComplete="new-password"
                  required
                />
                <Input
                  type="password"
                  name="password-confirmation"
                  placeholder="Confirm password"
                  value={passwordConfirmation}
                  onChange={(event) => setPasswordConfirmation(event.target.value)}
                  className="h-8 text-lg"
                  autoComplete="new-password"
                  required
                />
                <Button type="submit" className="w-full h-8" size="lg">
                  Register
                </Button>
                </form>
                <Button
                  type="button"
                  variant="outline"
                  className="w-full h-8"
                  onClick={() => {
                    setShowRegistrationForm(false)
                    setAuthError("")
                  }}
                >
                  Back to login
                </Button>
              </section>
            )}

            {passwordResetMode && (
              <section aria-label="Account recovery" className="space-y-3 border-t pt-3">
                <h2 className="text-sm font-semibold">
                  {passwordResetAccount
                    ? passwordResetAccount.recoveryType === "email"
                      ? "Change account email"
                      : "Set a new password"
                    : "Verify account recovery"}
                </h2>
                <p className="text-xs text-muted-foreground">
                  Enter the one-time account recovery code.
                </p>
                <p className="text-sm">
                  Account: <span className="font-medium">
                    {passwordResetAccount?.username || passwordResetUsername}
                  </span>
                </p>
                <form
                  id="password-reset-form"
                  data-bwignore="true"
                  autoComplete="off"
                  className="space-y-3"
                  onSubmit={(event) => void handlePasswordResetSubmit(event)}
                >
                  <Input
                    name="reset-token"
                    placeholder="One-time recovery code"
                    data-bwignore="true"
                    autoComplete="off"
                    value={passwordResetToken}
                    onChange={(event) => {
                      setPasswordResetToken(event.target.value)
                      setPasswordResetAccount(null)
                      setResetPasswordInput("")
                      setResetPasswordConfirmation("")
                      setResetEmailInput("")
                    }}
                    className="h-8 text-lg"
                    required
                  />
                  {passwordResetAccount && (
                    passwordResetAccount.recoveryType === "email" ? (
                      <Input
                        type="email"
                        name="new-email"
                        placeholder="New email address"
                        data-bwignore="true"
                        autoComplete="email"
                        value={resetEmailInput}
                        onChange={(event) => setResetEmailInput(event.target.value)}
                        className="h-8 text-lg"
                        required
                      />
                    ) : (
                      <>
                        <Input
                          type="password"
                          name="new-password"
                          data-bwignore="true"
                          placeholder="New password"
                          autoComplete="new-password"
                          value={resetPasswordInput}
                          onChange={(event) => setResetPasswordInput(event.target.value)}
                          className="h-8 text-lg"
                          required
                        />
                        <Input
                          type="password"
                          data-bwignore="true"
                          name="new-password-confirmation"
                          placeholder="Confirm new password"
                          autoComplete="new-password"
                          value={resetPasswordConfirmation}
                          onChange={(event) => setResetPasswordConfirmation(event.target.value)}
                          className="h-8 text-lg"
                          required
                        />
                      </>
                    )
                  )}
                  <Button type="submit" className="w-full h-8" size="lg">
                    {passwordResetAccount
                      ? passwordResetAccount.recoveryType === "email"
                        ? "Change email"
                        : "Set new password"
                      : "Verify recovery code"}
                  </Button>
                </form>
                <Button
                  type="button"
                  variant="outline"
                  className="w-full h-8"
                  onClick={() => {
                    setPasswordResetMode(false)
                    setAuthError("")
                  }}
                >
                  Back to login
                </Button>
              </section>
            )}

            {authError && <p role="alert" className="text-sm text-destructive">{authError}</p>}
          </CardContent>
        </Card>
      </div>
    )
  }



  // ----------------------------
  // Main Page Render (chat + memes + stream)
  // ----------------------------
  return (
    <div
      data-standard-control-sizing
      data-chat-only={isChatOnly}
      className="relative isolate min-h-screen gradient-bg p-2 sm:p-4"
      style={{ background: activeTheme.primary_color }}
    >
      {!isChatOnly && <ClickerDrawer username={username} isStreaming={isStreaming} />}
      {!isChatOnly && username && <AchievementToaster username={username} />}
      {isChatOnly && (
        <style>{`
          [data-chat-only="true"] { height: 100dvh; min-height: 100dvh; overflow: hidden; padding: 0.5rem; }
          [data-chat-only="true"] > [data-chat-shell] { max-width: none; height: 100%; margin: 0; }
          [data-chat-only="true"] [data-site-header] { display: none; }
          [data-chat-only="true"] [data-chat-layout] { display: block; height: 100%; }
          [data-chat-only="true"] [data-chat-layout] > :not([data-chat-panel]) { display: none !important; }
          [data-chat-only="true"] [data-chat-panel] { height: 100%; width: 100%; }
          [data-chat-only="true"] [data-online-users] { display: none; }
          [data-chat-only="true"] [data-chat-panel] > [data-chat-card] { height: 100%; max-height: none; flex: 1; min-height: 0; }
        `}</style>
      )}
      {activeTheme.background_image_exists && activeTheme.url && (
        <img
          aria-hidden="true"
          data-theme-background
          src={activeTheme.url}
          alt=""
          className="pointer-events-none absolute inset-0 z-0 h-full w-full object-cover object-center"
          style={{ opacity: activeTheme.background_opacity }}
        />
      )}
      <div data-chat-shell className="relative z-10 mx-auto max-w-[2000px]">
        <div data-site-header className="mb-4 sm:mb-6 relative pt-10 text-center sm:pt-0">
          <div
            role="group"
            aria-label="Quick links and theme settings"
            className="absolute right-0 top-0 z-20 flex items-center gap-1"
          >
            <a
              href="https://discord.gg/npQhVDSE6G"
              onClick={() => trackActivity("link_visit", "discord")}
              target="_blank"
              rel="noreferrer"
              aria-label="Discord"
              title="Discord"
              className="flex h-8 w-8 items-center justify-center rounded-md text-foreground/80 transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <svg aria-hidden="true" viewBox="0 0 24 24" className="h-5 w-5 fill-current">
                <path d="M20.317 4.3698a19.7913 19.7913 0 0 0-4.8851-1.5152.0741.0741 0 0 0-.0785.0371c-.211.3753-.4447.8648-.6083 1.2495-1.8447-.2762-3.68-.2762-5.4868 0-.1636-.3933-.4058-.8742-.6177-1.2495a.077.077 0 0 0-.0785-.037 19.7363 19.7363 0 0 0-4.8852 1.515.0699.069 0 0 0-.0321.0277C.5334 9.0458-.319 13.5799.0992 18.0578a.0824.0824 0 0 0 .0312.0561c2.0528 1.5076 4.0413 2.4228 5.9929 3.0294a.0777.0777 0 0 0 .0842-.0276c.4616-.6304.8731-1.2952 1.226-1.9942a.076.076 0 0 0-.0416-.1057c-.6528-.2476-1.2743-.5495-1.8722-.8923a.077.077 0 0 1-.0076-.1277c.1258-.0943.2517-.1923.3718-.2914a.0743.0743 0 0 1 .0776-.0105c3.9278 1.7933 8.18 1.7933 12.0614 0a.0739.0739 0 0 1 .0785.0095c.1202.099.246.1981.3728.2924a.077.077 0 0 1-.0066.1276 12.2986 12.2986 0 0 1-1.873.8914.0766.0766 0 0 0-.0407.1067c.3604.698.7719 1.3628 1.225 1.9932a.076.076 0 0 0 .0842.0286c1.961-.6067 3.9495-1.5219 6.0023-3.0294a.077.077 0 0 0 .0313-.0552c.5004-5.177-.8382-9.6739-3.5485-13.6604a.061.061 0 0 0-.0312-.0286zM8.02 15.3312c-1.1825 0-2.1569-1.0857-2.1569-2.419 0-1.3332.9555-2.4189 2.157-2.4189 1.2108 0 2.1757 1.0952 2.1568 2.419 0 1.3332-.9555 2.4189-2.1569 2.4189zm7.9748 0c-1.1825 0-2.1569-1.0857-2.1569-2.419 0-1.3332.9554-2.4189 2.1569-2.4189 1.2108 0 2.1757 1.0952 2.1568 2.419 0 1.3332-.946 2.4189-2.1568 2.4189z" />
              </svg>
            </a>
            <a
              href="https://app.plex.tv/desktop"
              onClick={() => trackActivity("link_visit", "plex")}
              target="_blank"
              rel="noreferrer"
              aria-label="Plex"
              title="Plex"
              className="flex h-8 w-8 items-center justify-center rounded-md text-foreground/80 transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <svg aria-hidden="true" viewBox="0 0 32 32" className="h-5 w-5 fill-current">
                <path d="M15.527 0H6.24l10.239 16L6.24 32h9.287L25.76 16 15.527 0z" />
              </svg>
            </a>
            <a
              href="https://github.com/Greawer"
              onClick={() => trackActivity("link_visit", "github")}
              target="_blank"
              rel="noreferrer"
              aria-label="GitHub"
              title="GitHub"
              className="flex h-8 w-8 items-center justify-center rounded-md text-foreground/80 transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <svg aria-hidden="true" viewBox="0 0 24 24" className="h-5 w-5 fill-current">
                <path d="M12 .5C5.65 .5.5 5.65.5 12c0 5.1 3.29 9.42 7.86 10.96.58.1.79-.25.79-.56 0-.28-.01-1.02-.02-2.01-3.2.7-3.88-1.54-3.88-1.54-.53-1.34-1.28-1.7-1.28-1.7-1.05-.72.08-.71.08-.71 1.16.08 1.77 1.2 1.77 1.2 1.03 1.77 2.7 1.26 3.36.96.1-.75.4-1.26.73-1.55-2.55-.29-5.23-1.27-5.23-5.65 0-1.25.45-2.27 1.19-3.07-.12-.29-.52-1.45.11-3.02 0 0 .97-.31 3.17 1.17.92-.26 1.9-.39 2.87-.39.97 0 1.95.13 2.87.39 2.2-1.48 3.17-1.17 3.17-1.17.63 1.57.23 2.73.11 3.02.74.8 1.19 1.82 1.19 3.07 0 4.39-2.69 5.36-5.26 5.64.41.36.78 1.06.78 2.14 0 1.55-.01 2.8-.01 3.18 0 .31.21.57.8.47 4.56-1.53 7.85-5.85 7.85-10.95C23.5 5.65 18.35.5 12 .5Z" />
              </svg>
            </a>
            {username && (
              <a href="/archive" aria-label="Archive" title="Archive" className="flex h-8 w-8 items-center justify-center rounded-md text-foreground/80 transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                <Archive aria-hidden="true" className="h-5 w-5" />
              </a>
            )}
            {username && (
              <Popover open={themePickerOpen} onOpenChange={handleThemePickerOpenChange}>
              <PopoverTrigger asChild>
                <Button
                  type="button"
                  variant="outline"
                  size="icon"
                  data-control-size-exempt
                  className="bg-transparent"
                  aria-label="Choose theme"
                  title="Choose theme"
                >
                  {renderThemeSwatch(activeTheme, "h-5 w-5", "rounded-sm border")}
                </Button>
              </PopoverTrigger>
              <PopoverContent align="end" className="w-64 space-y-3">
                <div>
                  <h2 className="text-sm font-semibold">Choose a theme</h2>
                </div>
                <div className="theme-picker-scrollbar max-h-56 overflow-x-hidden overflow-y-auto">
                  <div className="grid grid-cols-5 gap-1">
                    {ownedThemeOptions.map((themeOption) => (
                      <button
                        key={themeOption.asset_id}
                        type="button"
                        disabled={themeSaving}
                        title={themeOption.name}
                        aria-label={themeOption.name}
                        aria-pressed={activeThemeId === themeOption.asset_id}
                        onClick={() => setActiveThemeId(themeOption.asset_id)}
                        className={`relative flex aspect-square w-full min-w-0 items-center justify-center rounded-xl border-2 p-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${
                          activeThemeId === themeOption.asset_id ? "border-popover-foreground" : "border-transparent"
                        }`}
                      >
                        {renderThemeSwatch(themeOption, "h-7 w-7", "rounded-sm border")}
                      </button>
                    ))}
                  </div>
                </div>
                {themeError && <p role="alert" className="text-xs text-destructive">{themeError}</p>}
                <Button
                  type="button"
                  className="w-full"
                  disabled={themeSaving || activeThemeId === savedThemeId}
                  onClick={() => void saveSelectedTheme()}
                >
                  {themeSaving ? "Saving..." : "Save Changes"}
                </Button>
              </PopoverContent>
              </Popover>
            )}
          </div>
          <h1 className="text-2xl sm:text-4xl font-bold text-foreground mb-2">
            Annoy the Streamer
          </h1>
          <div className="flex flex-col items-center">
            <div className="text-sm sm:text-base text-muted-foreground flex items-center justify-center gap-1">
              <span>
                Welcome,{" "}
                <span style={{ color: getUserColor(username) }} className="font-semibold">
                  {username}
                </span>
              </span>
              <Badge
                className="ml-2"
                style={{
                  backgroundColor: getUserColor(username, currentRank),
                  color: contrastingTextColor(getUserColor(username, currentRank) || activeTheme.panel_color),
                }}
              >
                {isAdmin ? "Admin" : currentRank}
              </Badge>
              <Button
                variant="outline"
                size="sm"
                onClick={handleLogout}
                disabled={isLoggingOut}
                className="ml-2 h-7 px-2"
              >
                {isLoggingOut ? "Logging out..." : "Log out"}
              </Button>
            </div>
            <div className="text-xs text-muted-foreground" aria-live="polite">
              <span className="relative inline-block">
                {currentPoints !== null
                  ? `${formatPoints(currentPoints)}❖`
                  : pointsLoading
                    ? "Loading ❖..."
                    : pointsError
                      ? "❖ unavailable"
                      : ""}
                {pointAnimations.map((animation) => (
                  <span
                    key={animation.id}
                    aria-hidden="true"
                    className={`pointer-events-none absolute left-full top-0 z-10 ml-2 whitespace-nowrap font-semibold ${
                      animation.amount > 0
                        ? "point-gain-animation text-emerald-500"
                        : "point-loss-animation text-red-500"
                    }`}
                    onAnimationEnd={() => {
                      setPointAnimations((current) =>
                        current.filter((item) => item.id !== animation.id),
                      )
                    }}
                  >
                    {animation.amount > 0
                      ? `+${formatPoints(animation.amount)}`
                      : `-${formatPoints(Math.abs(animation.amount))}`}
                  </span>
                ))}
              </span>
            </div>
          </div>
          {logoutError && <p role="alert" className="mt-2 text-sm text-destructive">{logoutError}</p>}
        </div>

        <div data-chat-layout className="relative flex flex-col md:grid md:grid-cols-1 landscape:grid landscape:grid-cols-[repeat(auto-fit,320px)] gap-3 sm:gap-4 landscape:items-start landscape:justify-center">
          {/* --- Left Column: Send Chaos --- */}
          <div className="relative z-10 order-1 md:order-1 landscape:order-3">
            <Card className={`card-hover relative flex flex-col h-[780px] max-h-[120dvh] overflow-hidden md:h-[975px] landscape:h-[calc(100dvh_-_12rem)] landscape:min-h-[500px] landscape:max-h-none landscape:overflow-visible landscape:!transition-[transform,box-shadow] ${isChatRestricted ? "opacity-60 grayscale" : ""}`}>
              <CardHeader className="pb-2 sm:pb-3 flex-shrink-0">
                <CardTitle className="text-base sm:text-lg">Annoy the Streamer</CardTitle>
                <CardDescription className="text-xs">Make it unwatchable</CardDescription>
              </CardHeader>
              <fieldset
                disabled={isChatRestricted}
                className="min-h-0 min-w-0 flex-1 overflow-y-auto scrollbar-outset border-0 p-3 sm:p-6 landscape:overflow-hidden disabled:pointer-events-none"
              >
                <Tabs
                  value={activeTab}
                  onValueChange={(value) => {
                    setActiveTab(value)
                    if (value === "obs_videos" || value === "jumpscare") {
                      setShopError("")
                      setObsRewardError("")
                      void fetchShopCatalog()
                        .then(setShopAssets)
                        .catch((error) => {
                          setShopError(
                            error instanceof Error ? error.message : "Could not load the Point Shop",
                          )
                          setObsRewardError(
                            error instanceof Error ? error.message : "Could not refresh the list",
                          )
                          console.error("Could not refresh OBS catalog:", error)
                        })
                    }
                  }}
                  className="flex h-full min-h-0 flex-col"
                >
                  <TabsList data-columns="3" className="joined-tabs flex w-full flex-wrap justify-center mb-3 sm:mb-4 h-auto flex-shrink-0">
                    <TabsTrigger value="facememe" className="basis-1/3 gap-1 text-[10px] sm:text-xs px-1">
                      <MessageSquare className="h-3 w-3" /> <span>Face</span>
                    </TabsTrigger>
                    <TabsTrigger value="imagememe" className="basis-1/3 gap-1 text-[10px] sm:text-xs px-1">
                      <ImageIcon className="h-3 w-3" /> <span>Image</span>
                    </TabsTrigger>
                    {username && (
                      <TabsTrigger value="jumpscare" className="basis-1/3 gap-1 text-[10px] sm:text-xs px-1">
                        <ImageIcon className="h-3 w-3" />
                        <span>Jumpscare</span>
                      </TabsTrigger>
                    )}
                    <TabsTrigger value="soundboard" className="basis-1/3 gap-1 text-[10px] sm:text-xs px-1">
                      <Volume2 className="h-3 w-3" /> <span>Sounds</span>
                    </TabsTrigger>
                    <TabsTrigger value="running_meme" className="basis-1/3 gap-1 text-[10px] sm:text-xs px-1">
                      <Footprints className="h-3 w-3" />
                      Run
                    </TabsTrigger>
                    {username && (
                      <TabsTrigger value="obs_rewards" className="basis-1/3 gap-1 text-[10px] sm:text-xs px-1">
                        <Aperture className="h-3 w-3" />
                        <span>OBS</span>
                      </TabsTrigger>
                    )}
                    {username && (
                      <TabsTrigger value="obs_videos" className="basis-1/3 gap-1 text-[10px] sm:text-xs px-1">
                        <Film className="h-3 w-3" />
                        <span>Video</span>
                      </TabsTrigger>
                    )}
                    <TabsTrigger value="tts" className="basis-1/3 gap-1 text-[10px] sm:text-xs px-1">
                      <Mic className="h-3 w-3" /> <span>TTS</span>
                    </TabsTrigger>
                  </TabsList>

                  {/* --- Face Meme Tab --- */}
                  <TabsContent value="facememe" className="mt-0 flex min-h-0 flex-1 flex-col">
                    <form autoComplete="off" onSubmit={handleFaceMemeSubmit} className="flex min-h-0 flex-1 flex-col">
                      <div className="min-h-0 flex-1 space-y-2 overflow-y-auto scrollbar-outset sm:space-y-3">
                        <div>
                          <label className="text-xs font-medium mb-1 block">Top Text</label>
                          <Input
                            value={faceMemeTop}
                            onChange={(e) => setFaceMemeTop(e.target.value)}
                            placeholder="Top text..."
                            className="h-7 sm:h-8 text-xs sm:text-sm"
                          />
                        </div>
                        <div>
                          <label className="text-xs font-medium mb-1 block">Bottom Text</label>
                          <Input
                            value={faceMemeBottom}
                            onChange={(e) => setFaceMemeBottom(e.target.value)}
                            placeholder="Bottom text..."
                            className="h-7 sm:h-8 text-xs sm:text-sm"
                          />
                        </div>
                        {(faceMemeTop || faceMemeBottom) && (
                          <div className="space-y-1">
                            <div className="flex items-center justify-between">
                              <label className="text-xs font-medium">Preview</label>
                              <Button
                                type="button"
                                variant="outline"
                                size="sm"
                                className="h-7 px-2"
                                onClick={() => {
                                  setFaceMemeTop("")
                                  setFaceMemeBottom("")
                                }}
                              >
                                Clear meme
                              </Button>
                            </div>
                            <div className="w-full max-w-[800px] mx-auto aspect-[4/3] overflow-hidden border rounded">
                              <FaceMemeArtwork
                                preview
                                toptext={faceMemeTop}
                                bottomtext={faceMemeBottom}
                              />
                            </div>
                          </div>
                        )}
                      </div>
                              <Button type="submit" aria-label="Send Face Meme" disabled={!canAffordAction("facemememe")} className="w-full h-7 sm:h-8 text-xs sm:text-sm mt-3 shrink-0 disabled:grayscale">
                                {actionButtonText("facemememe")}
                      </Button>
                    </form>
                  </TabsContent>

                  {/* --- Image Meme Tab --- */}
                  <TabsContent value="imagememe" className="mt-0 flex min-h-0 flex-1 flex-col">
                    <form autoComplete="off" onSubmit={handleImageMemeSubmit} className="flex min-h-0 flex-1 flex-col">
                      <div className="min-h-0 flex-1 space-y-2 overflow-y-auto scrollbar-outset sm:space-y-3">
                        <div>
                          <label className="text-xs font-medium mb-1 block">Image</label>
                          <div className="flex gap-2">
                            <Input
                              type="url"
                              value={imageMemeImage}
                              onChange={(e) => {
                                setImageMemeImage(e.target.value)
                                setImageMemeUrlPreview(null)
                                setImageMemePreviewError("")
                                setImageMemePreviewLoading(false)
                                if (e.target.value) {
                                  setImageMemeFile(null)
                                  setImageMemeFileData(null)
                                }
                              }}
                              placeholder="URL..."
                              className="h-7 sm:h-8 text-xs sm:text-sm flex-1"
                              aria-label="Image Meme image URL"
                            />
                            <div className="relative">
                              <Input
                                ref={runningMemeFileInputRef}
                                type="file"
                                accept="image/*"
                                onChange={handleFileUpload}
                                className="hidden"
                                id="file-upload"
                              />
                              <Button
                                type="button"
                                variant="outline"
                                size="icon"
                                className="h-7 w-7 sm:h-8 sm:w-8 bg-transparent"
                                asChild
                              >
                                <label
                                  htmlFor="file-upload"
                                  className="cursor-pointer flex items-center justify-center"
                                >
                                  <Upload className="h-3 w-3" />
                                </label>
                              </Button>
                            </div>
                          </div>
                          {imageMemePreviewLoading && (
                            <p role="status" className="mt-1 text-xs text-muted-foreground">
                              Loading image preview...
                            </p>
                          )}
                          {imageMemePreviewError && (
                            <p role="alert" className="mt-1 text-xs text-destructive">
                              {imageMemePreviewError}
                            </p>
                          )}
                          {imageMemeFile && (
                            <div className="mt-1 flex min-w-0 items-center gap-2 text-xs">
                              <p className="min-w-0 flex-1 truncate text-muted-foreground">
                                {imageMemeFile.name}
                              </p>
                              <Button
                                type="button"
                                variant="outline"
                                size="sm"
                                className="h-7 shrink-0 px-2 sm:h-8"
                                onClick={() => {
                                  setImageMemeFile(null)
                                  setImageMemeFileData(null)
                                }}
                              >
                                Clear file
                              </Button>
                            </div>
                          )}
                        </div>
                        <div>
                          <label className="text-xs font-medium mb-1 block">Top Text</label>
                          <Input
                            value={imageMemeTop}
                            onChange={(e) => setImageMemeTop(e.target.value)}
                            placeholder="Top text..."
                            className="h-7 sm:h-8 text-xs sm:text-sm"
                          />
                        </div>
                        <div>
                          <label className="text-xs font-medium mb-1 block">Bottom Text</label>
                          <Input
                            value={imageMemeBottom}
                            onChange={(e) => setImageMemeBottom(e.target.value)}
                            placeholder="Bottom text..."
                            className="h-7 sm:h-8 text-xs sm:text-sm"
                          />
                        </div>
                        {(imageMemeImage || imageMemeFileData || imageMemeTop || imageMemeBottom) && (
                          <div className="space-y-1">
                            <div className="flex items-center justify-between">
                              <label className="text-xs font-medium">Preview</label>
                              <Button
                                type="button"
                                variant="outline"
                                size="sm"
                                className="h-7 px-2"
                                onClick={() => {
                                  setImageMemeImage("")
                                  setImageMemeFile(null)
                                  setImageMemeFileData(null)
                                  setImageMemeTop("")
                                  setImageMemeBottom("")
                                }}
                              >
                                Clear meme
                              </Button>
                            </div>
                            <div className="w-full max-w-[800px] mx-auto aspect-[4/3] overflow-hidden border rounded">
                              <ImageMemeArtwork
                                image={imageMemeFileData || imageMemeUrlPreview || undefined}
                                toptext={imageMemeTop}
                                bottomtext={imageMemeBottom}
                              />
                            </div>
                          </div>
                        )}
                      </div>
                      <Button type="submit" aria-label="Send Image Meme" disabled={!canAffordAction("normalmeme") || imageMemePreviewLoading || Boolean(imageMemeImage.trim() && !imageMemeUrlPreview)} className="w-full h-7 sm:h-8 text-xs sm:text-sm mt-3 shrink-0 disabled:grayscale">
                        {actionButtonText("normalmeme")}
                      </Button>
                    </form>
                  </TabsContent>

                  {/* --- TTS Tab --- */}
                  <TabsContent value="tts" className="space-y-2 sm:space-y-3 mt-0 flex flex-col landscape:flex-1 landscape:min-h-0">
                    <form autoComplete="off" onSubmit={handleTTSSubmit} className="flex flex-col landscape:h-full">
                      <div className="flex-1 space-y-2 sm:space-y-3">
                        <div>
                          <label className="text-xs font-medium mb-1 block">TTS Message</label>
                          <Textarea
                            value={ttsText}
                            onChange={(e) => setTtsText(e.target.value)}
                            placeholder="Type your TTS message..."
                            rows={3}
                            className="text-xs sm:text-sm resize-none"
                          />
                        </div>
                        <div>
                          <label className="text-xs font-medium mb-1 block">Language</label>
                          <select
                            value={ttsLanguage}
                            onChange={(e) => setTtsLanguage(e.target.value)}
                            className="w-full h-7 sm:h-8 rounded-md border border-input bg-background px-2 py-1 text-xs sm:text-sm"
                          >
                            <option value="en">English</option>
                            <option value="pl">Polish</option>
                            <option value="de">German</option>
                            <option value="fr">French</option>
                            <option value="es">Spanish</option>
                            <option value="it">Italian</option>
                            <option value="ja">Japanese</option>
                            <option value="zh">Chinese</option>
                            <option value="ko">Korean</option>
                            <option value="hi">Hindi</option>
                            <option value="ru">Russian</option>
                            <option value="cs">Czech</option>
                          </select>
                        </div>
                      </div>
                      <Button type="submit" aria-label="Send TTS" disabled={!canAffordAction("tts")} className="w-full h-7 sm:h-8 text-xs sm:text-sm mt-3 md:mt-3 landscape:mt-auto disabled:grayscale">
                        {actionButtonText("tts")}
                      </Button>
                    </form>
                  </TabsContent>
                  {/* --- Sound Tab --- */}
<TabsContent value="soundboard" className="mt-0 flex flex-col landscape:flex-1 landscape:min-h-0">
  <ScrollArea className="min-w-0 [&>[data-radix-scroll-area-viewport]>div]:!block landscape:flex-1 landscape:max-h-full landscape:overflow-y-auto">
    <div className="mb-2">
      <Input
        value={soundSearch}
        onChange={(e) => setSoundSearch(e.target.value)}
        placeholder="Search sounds..."
        className="h-7 w-full text-xs sm:h-8 sm:text-sm"
      />
    </div>
    {assetLoadError && <p role="alert" className="text-xs text-destructive">{assetLoadError}</p>}
    <div className="space-y-2 pr-1">
      {filteredSounds.map((sound) => (
        <div key={sound.asset_id} className="grid w-full min-w-0 grid-cols-[2rem_minmax(0,1fr)_2rem] items-center gap-2 overflow-hidden rounded-md border p-2">
          <Button
            type="button"
            variant="outline"
            size="icon"
            aria-label={`Play ${sound.title}`}
            disabled={!canAffordSound(sound) || isChatRestricted}
            onClick={() => playSound(sound.asset_id)}
            className="h-8 w-8 flex-shrink-0 disabled:grayscale"
          >
            <Volume2 className="h-3 w-3" />
          </Button>
          <div className="min-w-0 flex-1">
            <p className="truncate text-xs font-medium">{sound.title}</p>
            <p className="text-[10px] text-muted-foreground">{formatPoints(sound.play_cost)}❖</p>
          </div>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={`${sound.favorite ? "Remove" : "Add"} ${sound.title} ${sound.favorite ? "from" : "to"} favorites`}
            onClick={() => void toggleSoundFavorite(sound)}
            className="h-8 w-8 shrink-0 text-primary hover:text-primary/80"
          >
            <Star className={`h-3 w-3 ${sound.favorite ? "fill-primary text-primary" : ""}`} />
          </Button>
        </div>
      ))}
      {filteredSounds.length === 0 && (
        <p className="text-center text-[11px] text-muted-foreground mt-2">
          No sounds found.
        </p>
      )}
    </div>
  </ScrollArea>
</TabsContent>

                  <TabsContent value="running_meme" className="mt-0 flex min-h-0 flex-col landscape:flex-1">
                    <Input
                      value={runningMemeSearch}
                      onChange={(event) => setRunningMemeSearch(event.target.value)}
                      placeholder="Search running memes..."
                      aria-label="Search running memes"
                      className="mb-2 h-7 flex-shrink-0 text-xs sm:h-8 sm:text-sm"
                    />
                    <ScrollArea className="min-h-0 min-w-0 flex-1 [&>[data-radix-scroll-area-viewport]>div]:!block">
                      {runningMemeLoadError && (
                        <p role="alert" className="py-2 text-xs text-destructive">
                          {runningMemeLoadError}
                        </p>
                      )}
                      {runningMemeRandom.available && (
                        <div className="mb-2 grid w-full min-w-0 grid-cols-[2rem_minmax(0,1fr)_auto] items-center gap-2 overflow-hidden rounded-md border p-2">
                          <RunningMemeRandomPreview items={usableRunningMemes} />
                          <div className="min-w-0 flex-1">
                            <p className="truncate text-xs font-medium">Random</p>
                            <p className="text-[10px] text-muted-foreground">
                              {runningMemeRandom.effective_use_price < 0
                                ? "Unavailable"
                                : `${formatPoints(runningMemeRandom.effective_use_price)}❖`}
                            </p>
                          </div>
                          <Button
                            type="button"
                            size="sm"
                            disabled={
                              runningMemeRandom.effective_use_price < 0
                              || currentPoints === null
                              || currentPoints < runningMemeRandom.effective_use_price
                            }
                            onClick={() => playRunningMeme("random")}
                            aria-label="Run random running meme"
                            className="h-7 gap-1 px-2 text-[10px] sm:text-xs"
                          >
                            <Footprints className="h-3 w-3" />
                          </Button>
                        </div>
                      )}
                      {runningMemeRandomFavorite.available && (
                        <div className="mb-2 grid w-full min-w-0 grid-cols-[2rem_minmax(0,1fr)_auto] items-center gap-2 overflow-hidden rounded-md border p-2">
                          <RunningMemeRandomPreview items={usableRunningMemes.filter((meme) => meme.favorite)} />
                          <div className="min-w-0">
                            <p className="truncate text-xs font-medium">Random Favorite</p>
                            <p className="text-[10px] text-muted-foreground">
                              {runningMemeRandomFavorite.effective_use_price < 0
                                ? "Unavailable"
                                : `${formatPoints(runningMemeRandomFavorite.effective_use_price)}❖`}
                            </p>
                          </div>
                          <Button
                            type="button"
                            size="sm"
                            disabled={
                              runningMemeRandomFavorite.effective_use_price < 0
                              || currentPoints === null
                              || currentPoints < runningMemeRandomFavorite.effective_use_price
                            }
                            onClick={() => playRunningMeme("random_favorite")}
                            aria-label="Run random favorite running meme"
                            className="h-7 gap-1 px-2 text-[10px] sm:text-xs"
                          >
                            <Footprints className="h-3 w-3" />
                          </Button>
                        </div>
                      )}
                      {filteredRunningMemes.map((meme) => (
                        <div key={meme.id} className="mb-2 grid w-full min-w-0 grid-cols-[2rem_minmax(0,1fr)_auto_auto] items-center gap-2 overflow-hidden rounded-md border p-2">
                          <img
                            src={meme.url}
                            alt={meme.display_name}
                            className="h-8 w-8 flex-shrink-0 object-fill"
                          />
                          <div className="min-w-0 flex-1">
                            <p className="truncate text-xs font-medium">{meme.display_name}</p>
                            <p className="text-[10px] text-muted-foreground">
                              {meme.effective_use_price < 0
                                ? "Unavailable"
                                : `${formatPoints(meme.effective_use_price)}❖`}
                            </p>
                          </div>
                          <Button
                            type="button"
                            size="icon"
                            variant="ghost"
                            aria-label={`${meme.favorite ? "Remove" : "Add"} ${meme.display_name} ${meme.favorite ? "from" : "to"} favorites`}
                            aria-pressed={meme.favorite}
                            onClick={() => void toggleRunningMemeFavorite(meme)}
                            className="h-7 w-7 flex-shrink-0"
                          >
                            <Star className={`h-3.5 w-3.5 ${meme.favorite ? "fill-primary text-primary" : ""}`} />
                          </Button>
                          <Button
                            type="button"
                            size="sm"
                            disabled={
                              meme.effective_use_price < 0
                              || currentPoints === null
                              || currentPoints < meme.effective_use_price
                            }
                            onClick={() => playRunningMeme(meme.id)}
                            aria-label={`Run ${meme.display_name}`}
                            className="h-7 gap-1 px-2 text-[10px] sm:text-xs"
                          >
                            <Footprints className="h-3 w-3" />
                          </Button>
                        </div>
                      ))}
                      {!runningMemeLoadError && !runningMemeRandom.available && filteredRunningMemes.length === 0 && (
                        <p className="py-4 text-center text-xs text-muted-foreground">
                          {usableRunningMemes.length === 0
                            ? "No running memes available."
                            : "No running memes match your search."}
                        </p>
                      )}
                    </ScrollArea>
                  </TabsContent>

                  {username && (
                    <TabsContent value="obs_rewards" className="mt-0 flex min-h-0 flex-1 flex-col overflow-hidden">
                     {renderObsRewardControls("camera")}
                    </TabsContent>
                  )}
                  {username && (
                   <TabsContent value="jumpscare" className="mt-0 flex min-h-0 flex-1 flex-col overflow-hidden">
                     {renderObsRewardControls("jumpscare")}
                   </TabsContent>
                  )}
                  {username && (
                    <TabsContent value="obs_videos" className="mt-0 flex min-h-0 flex-1 flex-col overflow-hidden">
                      {renderObsRewardControls("video")}
                    </TabsContent>
                  )}

              </Tabs>
              </fieldset>
              {actionError && (
                <p
                  role="alert"
                  title={actionError}
                  className="pointer-events-auto absolute inset-x-3 bottom-0.5 whitespace-normal break-words text-[10px] leading-3 text-destructive sm:inset-x-6 sm:bottom-1.5"
                >
                  {actionError}
                </p>
              )}
            </Card>
          </div>

          {username && permission("panel_access") && (
          <div className="relative z-10 order-3 md:order-3 landscape:order-1">
            <Card className="card-hover flex flex-col h-auto max-h-[120dvh] overflow-hidden landscape:h-[calc(100dvh_-_12rem)] landscape:max-h-none landscape:overflow-visible landscape:!transition-[transform,box-shadow]">
              <CardHeader className="pb-2 sm:pb-3 flex-shrink-0">
                <CardTitle className="text-base sm:text-lg">{isAdmin ? "Admin" : "Moderation"}</CardTitle>
                <CardDescription className="text-xs">{isAdmin ? "Manage users and account settings" : "Inspect users and manage chat moderation"}</CardDescription>
              </CardHeader>
              <CardContent data-chaos-control-sizing className="min-h-0 flex-1 overflow-y-auto scrollbar-outset p-3 sm:p-6 landscape:overflow-hidden">
                <Tabs value={adminView} onValueChange={(value) => {
                  if (value !== "running-memes") setRunningMemeSpeedNotice("")
                  if (value !== adminView) {
                    setAdminNotice("")
                    setAdminError("")
                  }
                  setAdminView(value as "users" | "admin" | "polls" | "pricing" | "obs" | "video" | "running-memes" | "soundboard" | "emoji" | "themes" | "badges" | "filters" | "jumpscares" | "clicker" | "achievements" | "overlay")
                }} className="flex flex-col landscape:h-full">
                  <TabsList
                    data-columns={isAdmin ? "3" : "2"}
                    className={`joined-tabs grid w-full justify-items-center ${isAdmin ? "grid-cols-3" : "grid-cols-2"} mb-3 sm:mb-4 h-auto flex-shrink-0`}
                  >
                    {permission("admin_console") && (
                      <TabsTrigger value="admin" className="gap-1 text-[10px] sm:text-xs px-1">
                        <Shield className="h-3 w-3" /> Admin
                      </TabsTrigger>
                    )}
                    <TabsTrigger value="users" className="gap-1 text-[10px] sm:text-xs px-1">
                      <Users className="h-3 w-3" /> Users
                    </TabsTrigger>
                    {permission("panel_access") && (
                      <TabsTrigger value="polls" className="gap-1 text-[10px] sm:text-xs px-1">
                        <BarChart3 className="h-3 w-3" /> Polls
                      </TabsTrigger>
                    )}
                    {permission("admin_console") && (
                      <TabsTrigger value="pricing" className="gap-1 text-[10px] sm:text-xs px-1">
                        ❖ Pricing
                      </TabsTrigger>
                    )}
                    {permission("admin_console") && (
                      <TabsTrigger value="clicker" className="gap-1 text-[10px] sm:text-xs px-1">
                        ! Clicker
                      </TabsTrigger>
                    )}
                    {permission("admin_console") && (
                      <TabsTrigger value="obs" className="gap-1 text-[10px] sm:text-xs px-1">
                        <Aperture className="h-3 w-3" /> OBS
                      </TabsTrigger>
                    )}
                    {permission("admin_console") && (
                      <TabsTrigger value="overlay" className="gap-1 text-[10px] sm:text-xs px-1">
                        <ImageIcon className="h-3 w-3" /> Overlay
                      </TabsTrigger>
                    )}
                    {permission("admin_console") && (
                      <TabsTrigger value="badges" className="gap-1 text-[10px] sm:text-xs px-1">
                        <Award className="h-3 w-3" /> Badges
                      </TabsTrigger>
                    )}
                    {permission("admin_console") && (
                      <TabsTrigger value="emoji" className="gap-1 text-[10px] sm:text-xs px-1">
                        <Smile className="h-3 w-3" /> Emoji
                      </TabsTrigger>
                    )}
                    {permission("admin_console") && (
                      <TabsTrigger value="soundboard" className="gap-1 text-[10px] sm:text-xs px-1">
                        <Music className="h-3 w-3 shrink-0" /> Sound
                      </TabsTrigger>
                    )}
                    {permission("admin_console") && (
                      <TabsTrigger value="running-memes" className="gap-1 text-[10px] sm:text-xs px-1">
                        <Footprints className="h-3 w-3" /> Run
                      </TabsTrigger>
                    )}
                    {permission("admin_console") && (
                      <TabsTrigger value="filters" className="gap-1 text-[10px] sm:text-xs px-1">
                        <SlidersHorizontal className="h-3 w-3" /> Filters
                      </TabsTrigger>
                    )}
                    {permission("admin_console") && (
                      <TabsTrigger value="jumpscares" className="gap-1 text-[10px] sm:text-xs px-1">
                        <ImageIcon className="h-3 w-3" /> Jumpscare
                      </TabsTrigger>
                    )}
                    {permission("admin_console") && (
                      <TabsTrigger value="video" className="gap-1 text-[10px] sm:text-xs px-1">
                        <Film className="h-3 w-3" /> Video
                      </TabsTrigger>
                    )}
                    {permission("admin_console") && (
                      <TabsTrigger value="themes" className="gap-1 text-[10px] sm:text-xs px-1">
                        <Palette className="h-3 w-3" /> Themes
                      </TabsTrigger>
                    )}
                    {permission("admin_console") && (
                      <TabsTrigger value="achievements" className="col-start-2 gap-1 text-[10px] sm:text-xs px-1">
                        <Trophy className="h-3 w-3" /> Achievements
                      </TabsTrigger>
                    )}
                  </TabsList>
                  <TabsContent value="users" className="mt-0 space-y-3 landscape:flex-1 landscape:min-h-0 landscape:overflow-y-auto landscape:scrollbar-outset">
                    <div className="space-y-3">
                  {adminView === "users" ? (
                    <>
                      <form data-bwignore="true" autoComplete="off" onSubmit={loadManagedUser} className="flex gap-2">
                        <Input
                          data-bwignore="true"
                          type="search"
                          name="admin-user-lookup"
                          autoComplete="off"
                          value={lookupUsername}
                          onChange={(event) => setLookupUsername(event.target.value)}
                          placeholder="Find account"
                          aria-label="Account to look up"
                        />
                        <Button type="submit" variant="outline" disabled={!lookupUsername.trim()}>
                          Confirm
                        </Button>
                      </form>
                      {managedUser && (
                        <div className="space-y-3 border-t pt-3">
                          <div className="space-y-1 text-sm">
                            <p className="font-semibold">{managedUser.username} · {managedUser.rank}</p>
                            <p>Messages: {managedUser.message_count}</p>
                            <p>❖: {formatPoints(managedUser.points)}</p>
                            <p>
                              Chat timeout: {managedUser.chat_timeout_until
                                && isActiveTimeout(managedUser.chat_timeout_until)
                                ? new Date(managedUser.chat_timeout_until).toLocaleString()
                                : "No"}
                            </p>
                            <div className="flex flex-wrap items-center gap-1">
                              <span>Badges:</span>
                              {managedUser.badges.length
                                ? managedUser.badges.map((badge) => (
                                  <img key={badge.asset_id} src={badge.url} alt={badge.name} title={badge.name} className="h-4 w-4 object-contain" />
                                ))
                                : <span className="text-muted-foreground">None</span>}
                            </div>
                          </div>
                          <AchievementsDetails username={managedUser.username} className="text-sm" />
                          {permission("admin_console") && (
                            <form
                              className="space-y-2"
                              onSubmit={(event) => {
                                event.preventDefault()
                                void changeBadgeForInspectedUser("grant")
                              }}
                            >
                              <label className="block w-full space-y-1 text-xs">
                                <span>Badge</span>
                                <Input
                                  value={adminBadgeGrantName}
                                  onChange={(event) => setAdminBadgeGrantName(event.target.value)}
                                  placeholder="Badge name"
                                  className="h-8 w-full"
                                  aria-label="Badge name to grant to inspected user"
                                />
                              </label>
                              <div className="grid grid-cols-2 gap-2">
                                <Button type="submit" variant="outline" size="sm" className="h-8 w-full" disabled={!adminBadgeGrantName.trim() || adminBadgeGranting}>
                                  {adminBadgeGranting ? "Granting…" : "Grant"}
                                </Button>
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="sm"
                                  className="h-8 w-full"
                                  disabled={!adminBadgeGrantName.trim() || adminBadgeGranting}
                                  onClick={() => void changeBadgeForInspectedUser("remove")}
                                >
                                  {adminBadgeGranting ? "Removing…" : "Remove"}
                                </Button>
                              </div>
                            </form>
                          )}
                          {permission("adjust_points") && <form
                            autoComplete="off"
                            className="grid min-w-0 grid-cols-2 items-end gap-2"
                            onSubmit={(event) => {
                              event.preventDefault()
                              const amount = Number(pointsAdjustment)
                              if (Number.isInteger(amount)) {
                                const storageKey = `ats-point-adjustment:${managedUser.username}:${amount}`
                                if (
                                  !pendingPointAdjustment.current
                                  || pendingPointAdjustment.current.username !== managedUser.username
                                  || pendingPointAdjustment.current.amount !== amount
                                ) {
                                  let requestId = ""
                                  try {
                                    requestId = sessionStorage.getItem(storageKey) || ""
                                  } catch {
                                    requestId = ""
                                  }
                                  if (!requestId) {
                                    requestId = crypto.randomUUID()
                                    try {
                                      sessionStorage.setItem(storageKey, requestId)
                                    } catch {
                                      // The in-memory ID still protects same-page retries.
                                    }
                                  }
                                  pendingPointAdjustment.current = {
                                    username: managedUser.username,
                                    amount,
                                    requestId,
                                  }
                                }
                                void updateManagedUser("points", {
                                  amount,
                                  request_id: pendingPointAdjustment.current.requestId,
                                })
                              }
                            }}
                          >
                            <label className="min-w-0 space-y-1 text-xs">
                              <span>Adjust points</span>
                              <Input type="number" step="1" value={pointsAdjustment} onChange={(event) => setPointsAdjustment(event.target.value)} placeholder="0" className="w-full" aria-label="Point adjustment" />
                            </label>
                            <Button type="submit" variant="outline" className="h-9 w-full">Adjust</Button>
                          </form>}
                          {canChangeManagedUserRank && <div className="space-y-1">
                            <label htmlFor="user-rank" className="text-xs">Rank</label>
                            <div className="flex gap-2">
                              <select
                                id="user-rank"
                                value={rankSelection}
                                onChange={(event) => setRankSelection(event.target.value)}
                                className="h-9 min-w-0 flex-1 rounded-md border border-input bg-background px-2 text-sm"
                              >
                                <option value="">Select rank</option>
                                {assignableRankOptions.map((option) => (
                                  <option key={option.id} value={option.rank}>
                                    {option.rank}
                                  </option>
                                ))}
                              </select>
                              <Button
                                type="button"
                                variant="outline"
                                disabled={!rankSelection || rankSelection === managedUser.rank}
                                onClick={() => void updateManagedUser("rank", { rank: rankSelection })}
                              >
                                Save
                              </Button>
                            </div>
                            {rankOptions.find((option) => option.rank === rankSelection) && (
                              <span
                                className="inline-block h-3 w-3 rounded-full border"
                                style={{ backgroundColor: rankOptions.find((option) => option.rank === rankSelection)?.color }}
                                aria-label={`${rankSelection} color`}
                              />
                            )}
                          </div>}
                          {canManageTimeouts && canTimeoutManagedUser && (
                            <>
                              <form
                                autoComplete="off"
                                className="flex flex-nowrap items-end gap-2"
                                onSubmit={(event) => {
                                  event.preventDefault()
                                  const durationSeconds = Number(timeoutDurationSeconds || "60")
                                  if (!Number.isSafeInteger(durationSeconds) || durationSeconds <= 0) {
                                    setAdminError("Enter a whole number of seconds greater than zero.")
                                    return
                                  }
                                  void updateManagedUser("timeout", { duration_seconds: durationSeconds })
                                }}
                              >
                                <label className="min-w-0 flex-1 space-y-1 text-xs">
                                  <span>Chat timeout</span>
                                  <Input
                                    type="number"
                                    min="1"
                                    step="1"
                                    value={timeoutDurationSeconds}
                                    onChange={(event) => setTimeoutDurationSeconds(event.target.value)}
                                    placeholder="60"
                                    aria-label="Chat timeout duration in seconds"
                                  />
                                </label>
                                <Button type="submit" variant="outline">Ban</Button>
                                <Button
                                  type="button"
                                  variant="outline"
                                  disabled={!isActiveTimeout(managedUser.chat_timeout_until)}
                                  onClick={() => void updateManagedUser("timeout", { clear: true })}
                                >
                                  Unban
                                </Button>
                              </form>
                            </>
                          )}
                          {permission("reset_password") && (
                            <div className="space-y-2">
                              <div className="flex items-center justify-between gap-2">
                                <span className="text-sm">Reset password</span>
                                {!confirmingPasswordReset ? (
                                  <Button variant="outline" className="w-32" onClick={() => setConfirmingPasswordReset(true)}>
                                    Reset password
                                  </Button>
                                ) : (
                                  <div className="flex gap-2">
                                    <Button variant="outline" onClick={() => setConfirmingPasswordReset(false)}>Cancel</Button>
                                    <Button variant="destructive" onClick={() => void updateManagedUser("reset-password", {})}>Confirm</Button>
                                  </div>
                                )}
                              </div>
                              <div className="flex items-center justify-between gap-2">
                                <span className="text-sm">Reset email</span>
                                {!confirmingEmailReset ? (
                                  <Button variant="outline" className="w-32" onClick={() => setConfirmingEmailReset(true)}>
                                    Reset email
                                  </Button>
                                ) : (
                                  <div className="flex gap-2">
                                    <Button variant="outline" onClick={() => setConfirmingEmailReset(false)}>Cancel</Button>
                                    <Button variant="destructive" onClick={() => void updateManagedUser("reset-email", {})}>Confirm</Button>
                                  </div>
                                )}
                              </div>
                            </div>
                          )}
                        </div>
                      )}
                    </>
                  ) : <p className="text-sm text-muted-foreground">Admin tools are open for testing.</p>}
                    </div>
                    {adminError && <p role="alert" className="text-sm text-destructive">{adminError}</p>}
                    {adminNotice && (
                      <div role="status" className="space-y-1 text-sm text-muted-foreground">
                        <p>{adminNotice}</p>
                        {adminIssuedRecoveryToken && (
                          <>
                            <p className="break-all text-sm text-muted-foreground">
                              Recovery code:{" "}
                              <code
                                className="select-all cursor-pointer"
                                role="button"
                                tabIndex={0}
                                aria-label="Copy one-time account recovery code"
                                onClick={() => void copyRecoveryCode(adminIssuedRecoveryToken, setAdminRecoveryCopyNotice, setAdminError)}
                                onKeyDown={(event) => {
                                  if (event.key === "Enter" || event.key === " ") {
                                    event.preventDefault()
                                    void copyRecoveryCode(adminIssuedRecoveryToken, setAdminRecoveryCopyNotice, setAdminError)
                                  }
                                }}
                              >
                                {adminIssuedRecoveryToken}
                              </code>
                            </p>
                            <p className="text-sm text-muted-foreground">After copying the recovery code, log out and press &quot;Account recovery&quot; button.</p>
                            {adminRecoveryCopyNotice && <p role="status" className="text-sm text-muted-foreground">{adminRecoveryCopyNotice}</p>}
                          </>
                        )}
                      </div>
                    )}
                  </TabsContent>
                  {permission("admin_console") && <TabsContent value="admin" className="mt-0 landscape:flex-1 landscape:min-h-0 landscape:overflow-y-auto landscape:scrollbar-outset">
                    <div className="space-y-4">
                      <div className="space-y-2">
                        <Button className="w-full" variant={isStreaming ? "destructive" : "default"} onClick={() => void toggleStreaming()}>
                          {isStreaming ? "Stop streaming" : "Start streaming"}
                        </Button>
                      </div>
                      <div className="space-y-2">
                        <div className="grid max-w-md grid-cols-2 gap-3">
                          <label className="space-y-1 text-xs">
                            <span>Points per interval</span>
                            <Input
                              aria-label="Points per stream interval"
                              type="number"
                              min={1}
                              max={1_000_000}
                              step={1}
                              disabled={streamSettingsLoading || streamSettingsSaving}
                              value={streamPointSettings.points_per_interval}
                              onChange={(event) => setStreamPointSettings((current) => ({
                                ...current,
                                points_per_interval: event.target.value,
                              }))}
                            />
                          </label>
                          <label className="block space-y-1 text-xs">
                            <span>Interval</span>
                            <Input
                              aria-label="Stream point interval in seconds"
                              type="number"
                              min={1}
                              max={86_400}
                              step={1}
                              disabled={streamSettingsLoading || streamSettingsSaving}
                              value={streamPointSettings.interval_seconds}
                              onChange={(event) => setStreamPointSettings((current) => ({
                                ...current,
                                interval_seconds: event.target.value,
                              }))}
                            />
                          </label>
                        </div>
                        <Button
                          variant="outline"
                          className="w-full"
                          disabled={streamSettingsLoading || streamSettingsSaving}
                          onClick={() => void saveStreamPointSettings()}
                        >
                          {streamSettingsSaving ? "Saving..." : "Save interval settings"}
                        </Button>
                      </div>
                      <div className="space-y-2 border-t pt-4">
                        <label className="block max-w-md space-y-1 text-xs">
                          <span>Initial points for new accounts</span>
                          <Input
                            aria-label="Initial points for new accounts"
                            type="number"
                            min={0}
                            max={Number.MAX_SAFE_INTEGER}
                            step={1}
                            disabled={initialAccountPointsLoading || initialAccountPointsSaving}
                            value={initialAccountPoints}
                            onChange={(event) => setInitialAccountPoints(event.target.value)}
                          />
                        </label>
                        <Button
                          variant="outline"
                          className="w-full"
                          disabled={initialAccountPointsLoading || initialAccountPointsSaving}
                          onClick={() => void saveInitialAccountPointSettings()}
                        >
                          {initialAccountPointsSaving ? "Saving..." : "Save initial settings"}
                        </Button>
                      </div>
                      {isAdmin && (
                        <div className="space-y-2 border-t pt-4">
                          <Button type="button" variant="outline" className="w-full" onClick={toggleAdminPointShop}>
                            {adminShowPointShop ? "Hide Point Shop" : "Show Point Shop"}
                          </Button>
                        </div>
                      )}
                      <div className="space-y-2 border-t pt-4">
                        <Button
                          type="button"
                          variant="outline"
                          className="w-full"
                          disabled={memeArchiveBackfillRunning}
                          onClick={() => void backfillHistoricalMemeArchives()}
                        >
                          {memeArchiveBackfillRunning ? "Archiving memes..." : "Archive memes"}
                        </Button>
                        {memeArchiveBackfillNotice && (
                          <p role="status" className="whitespace-pre-line text-sm text-muted-foreground">
                            {memeArchiveBackfillNotice}
                          </p>
                        )}
                      </div>
                    </div>
                  </TabsContent>}
                  {permission("panel_access") && (
                    <TabsContent value="polls" className="mt-0 space-y-3 landscape:flex-1 landscape:min-h-0 landscape:overflow-y-auto landscape:scrollbar-outset">
                      <div className="space-y-4">
                        <h3 className="text-sm font-semibold">Polls and point bets</h3>
                        <label className="block space-y-1 text-xs">
                          <span>Type</span>
                          <select
                            aria-label="Poll or bet type"
                            value={chatEventKind}
                            onChange={(event) => {
                              const kind = event.target.value as "poll" | "bet"
                              setChatEventKind(kind)
                              if (kind === "bet") {
                                setChatEventMultipleChoice(false)
                                setChatEventChoices("Yes\nNo")
                              }
                            }}
                            className="h-8 w-full rounded-md border border-input bg-background px-2 text-sm"
                          >
                            <option value="poll">Poll</option>
                            <option value="bet">Bet</option>
                          </select>
                        </label>
                        <label className="block space-y-1 text-xs">
                          <span>Question</span>
                          <Input
                            value={chatEventQuestion}
                            maxLength={240}
                            onChange={(event) => setChatEventQuestion(event.target.value)}
                            aria-label="Poll or bet question"
                          />
                        </label>
                        <label className="block space-y-1 text-xs">
                          <span>Choices</span>
                          <Textarea
                            value={chatEventChoices}
                            onChange={(event) => {
                              const value = event.target.value
                              setChatEventChoices(value)
                            }}
                            rows={3}
                            maxLength={800}
                            style={{ minHeight: "100px" }}
                            aria-label="Poll or bet choices"
                          />
                        </label>
                        <div className="grid grid-cols-2 gap-2">
                          {chatEventKind === "poll" && (
                            <label className="block space-y-1 text-xs">
                              <span>Multi choice</span>
                              <select
                                aria-label="Multi choice"
                                value={chatEventMultipleChoice ? "yes" : "no"}
                                onChange={(event) => setChatEventMultipleChoice(event.target.value === "yes")}
                                className="h-8 w-full rounded-md border border-input bg-background px-2 text-sm"
                              >
                                <option value="no">No</option>
                                <option value="yes">Yes</option>
                              </select>
                            </label>
                          )}
                          <label className={`block space-y-1 text-xs ${chatEventKind === "bet" ? "col-span-2" : ""}`}>
                            <span>Duration</span>
                            <Input
                              type="number"
                              min={1}
                              max={86_400}
                              step={1}
                              value={chatEventDuration}
                              onChange={(event) => setChatEventDuration(event.target.value)}
                              aria-label="Poll or bet duration"
                            />
                          </label>
                        </div>
                        <Button
                          type="button"
                          size="sm"
                          className="w-full"
                          disabled={chatEventSaving}
                          onClick={() => void createChatEvent()}
                        >
                          {chatEventSaving ? "Creating..." : `Create ${chatEventKind}`}
                        </Button>
                        {chatEventKind === "bet" && isAdmin
                          && !chatEvents.some((event) => event.kind === "bet" && event.status === "active")
                          && (
                            previousBetSettlement?.settlement?.state === "applied"
                            || previousBetSettlement?.settlement?.state === "rolling_back"
                          ) && (
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            className="w-full"
                            onClick={() => void rollbackPreviousBet()}
                          >
                            {previousBetSettlement?.settlement?.state === "rolling_back" ? "Continue rollback" : "Rollback Bet"}
                          </Button>
                        )}
                        {chatEventNotice && <p role="status" className="text-xs text-muted-foreground">{chatEventNotice}</p>}
                        {chatEventError && <p role="alert" className="text-xs text-destructive">{chatEventError}</p>}
                      </div>
                    </TabsContent>
                  )}
                  {permission("admin_console") && <TabsContent value="achievements" className="mt-0 landscape:flex-1 landscape:min-h-0 landscape:overflow-y-auto landscape:scrollbar-outset">
                    {adminView === "achievements" && <AchievementsAdminPanel />}
                  </TabsContent>}
                  {permission("admin_console") && <TabsContent value="clicker" className="mt-0 landscape:flex-1 landscape:min-h-0 landscape:overflow-y-auto landscape:scrollbar-outset">
                    {adminView === "clicker" && <ClickerAdminPanel />}
                  </TabsContent>}
                  {permission("admin_console") && <TabsContent value="pricing" className="mt-0 landscape:flex-1 landscape:min-h-0 landscape:overflow-y-auto landscape:scrollbar-outset">
                    {pricingLoading && <p className="text-sm text-muted-foreground">Loading...</p>}
                    {pointPricing && (
                      <div className="flex flex-col gap-3">
                        <details className="order-1 pt-3">
                          <summary className="cursor-pointer text-sm font-semibold">Meme</summary>
                          <section className="space-y-2 pt-3">
                          <div className="grid grid-cols-2 gap-2">
                            {MEME_PRICING_ACTIONS.map(({ key, label }) => (
                              <label key={key} className="space-y-1 text-xs">
                                <span>{label}</span>
                                <Input
                                  aria-label={`${label} price`}
                                  type="number"
                                  min={-1}
                                  step={1}
                                  value={pointPricing.send_your_chaos[key]}
                                  onChange={(event) => updateActionPrice(key, event.target.valueAsNumber)}
                                  className="[appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                                />
                              </label>
                            ))}
                          </div>
                          </section>
                        </details>

                        <details className="order-9 border-t pt-3">
                          <summary className="cursor-pointer text-sm font-semibold">Button</summary>
                          <section className="space-y-2 pt-3">
                          <label className="block space-y-1 text-xs">
                            <span>Press price</span>
                            <Input
                              aria-label="Button press price"
                              type="number"
                              min={-1}
                              step={1}
                              value={pointPricing.catalog.button.press}
                              onChange={(event) => updateButtonPressPrice(event.target.valueAsNumber)}
                              className="[appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                            />
                          </label>
                          </section>
                        </details>

                        <details className="order-2 border-t pt-3">
                          <summary className="cursor-pointer text-sm font-semibold">Emoji</summary>
                          <section className="space-y-2 pt-3">
                          <label className="block space-y-1 text-xs">
                            <span>Default price</span>
                            <Input
                              aria-label="Default emoji price"
                              type="number"
                              min={-1}
                              step={1}
                              value={pointPricing.catalog.emoji.default}
                              onChange={(event) => updateCatalogDefault("emoji", event.target.valueAsNumber)}
                              className="[appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                            />
                          </label>

                          <details className="rounded-md border px-3 py-2">
                            <summary className="cursor-pointer text-xs font-medium">
                              Exceptions ({Object.keys(pointPricing.catalog.emoji.items).length})
                            </summary>
                            <div className="space-y-2">
                              <form
                                autoComplete="off"
                                className="flex flex-col gap-2"
                                onSubmit={(event) => {
                                  event.preventDefault()
                                  const item = newEmojiItem.trim()
                                  const price = parsePointPrice(
                                    newEmojiItemPrice.trim() || String(pointPricing.catalog.emoji.default),
                                  )
                                  if (!item || Object.prototype.hasOwnProperty.call(pointPricing.catalog.emoji.items, item) || price === null) {
                                    setPricingError("Enter a new item name and a valid price of -1 or a non-negative whole number.")
                                    return
                                  }
                                  updateCatalogItemPrice("emoji", item, price)
                                  setNewEmojiItem("")
                                  setNewEmojiItemPrice("")
                                }}
                              >
                                <Input value={newEmojiItem} onChange={(event) => setNewEmojiItem(event.target.value)} placeholder="Emoji name" aria-label="New emoji name" className="w-full" />
                                <div className="flex items-center gap-2">
                                  <Input type="number" min={-1} step={1} value={newEmojiItemPrice} onChange={(event) => setNewEmojiItemPrice(event.target.value)} placeholder={String(pointPricing.catalog.emoji.default)} aria-label="New emoji price" className="w-full [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none" />
                                  <Button type="submit" variant="outline">Add</Button>
                                </div>
                              </form>
                              {Object.entries(pointPricing.catalog.emoji.items).map(([item, price]) => (
                                <div key={item} className="flex items-center gap-2">
                                  <span className="min-w-0 flex-1 truncate text-xs">{item}</span>
                                  <Input
                                    aria-label={`${item} emoji price`}
                                    type="number"
                                    min={-1}
                                    step={1}
                                    inputMode="decimal"
                                    value={editedCatalogPrices[`emoji:${item}`] ?? String(price)}
                                    onChange={(event) => updateEditedCatalogItemPrice("emoji", item, event.target.value)}
                                    className="w-24 [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                                  />
                                  <Button type="button" variant="ghost" size="icon" aria-label={`Remove ${item} emoji price`} onClick={() => removeCatalogItemPrice("emoji", item)}>
                                    <Trash2 className="h-3 w-3" />
                                  </Button>
                                </div>
                              ))}
                            </div>
                          </details>

                          <label className="block space-y-1 text-xs">
                            <span>add your own</span>
                            <Input
                              aria-label="Add your own emoji price"
                              type="number"
                              min={-1}
                              step={1}
                              value={pointPricing.proposal_rewards.emoji.default}
                              onChange={(event) => updateProposalDefault("emoji", event.target.valueAsNumber)}
                              className="[appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                            />
                          </label>
                          <label className="block space-y-1 text-xs">
                            <span>Exclusive add-your-own price</span>
                            <Input
                              aria-label="Exclusive emoji proposal price"
                              type="number"
                              min={-1}
                              step={1}
                              value={pointPricing.proposal_rewards.emoji.exclusive}
                              onChange={(event) => updateProposalExclusive("emoji", event.target.valueAsNumber)}
                            />
                          </label>
                          <div className="grid grid-cols-2 gap-2">
                            <label className="space-y-1 text-xs">
                              <span>Max px</span>
                              <Input
                                aria-label="Emoji max px"
                                type="number"
                                min={1}
                                max={8192}
                                step={1}
                                value={pointPricing.asset_limits.emoji.max_px}
                                onChange={(event) => updateAssetLimit("emoji", "max_px", event.target.valueAsNumber)}
                              />
                            </label>
                            <label className="space-y-1 text-xs">
                              <span>Admin max px</span>
                              <Input
                                aria-label="Admin emoji max px"
                                type="number"
                                min={1}
                                max={8192}
                                step={1}
                                value={pointPricing.asset_limits.emoji.max_px_admin}
                                onChange={(event) => updateAssetLimit("emoji", "max_px_admin", event.target.valueAsNumber)}
                              />
                            </label>
                          </div>
                          </section>
                        </details>

                        <details className="order-3 border-t pt-3">
                          <summary className="cursor-pointer text-sm font-semibold">Sound</summary>
                          <section className="space-y-2 pt-3">
                          <label className="block space-y-1 text-xs">
                            <span>Default price</span>
                            <Input
                              aria-label="Default sound price"
                              type="number"
                              min={-1}
                              step={1}
                              value={pointPricing.catalog.sound.default}
                              onChange={(event) => updateCatalogDefault("sound", event.target.valueAsNumber)}
                              className="[appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                            />
                          </label>

                          <details className="rounded-md border px-3 py-2">
                            <summary className="cursor-pointer text-xs font-medium">
                              Exceptions ({Object.keys(pointPricing.catalog.sound.items).length})
                            </summary>
                            <div className="space-y-2 pt-2">
                              <form
                                autoComplete="off"
                                className="flex flex-col gap-2"
                                onSubmit={(event) => {
                                  event.preventDefault()
                                  const item = newSoundItem.trim()
                                  const price = parsePointPrice(
                                    newSoundItemPrice.trim() || String(pointPricing.catalog.sound.default),
                                  )
                                  if (!item || Object.prototype.hasOwnProperty.call(pointPricing.catalog.sound.items, item) || price === null) {
                                    setPricingError("Enter a sound filename and a valid price of -1 or a non-negative whole number.")
                                    return
                                  }
                                  updateCatalogItemPrice("sound", item, price)
                                  setNewSoundItem("")
                                  setNewSoundItemPrice("")
                                }}
                              >
                                <Input value={newSoundItem} onChange={(event) => setNewSoundItem(event.target.value)} placeholder="Sound filename" aria-label="New sound filename" className="w-full" />
                                <div className="flex items-center gap-2">
                                  <Input type="number" min={-1} step={1} value={newSoundItemPrice} onChange={(event) => setNewSoundItemPrice(event.target.value)} placeholder={String(pointPricing.catalog.sound.default)} aria-label="New sound price" className="w-full [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none" />
                                  <Button type="submit" variant="outline">Add</Button>
                                </div>
                              </form>
                              {Object.entries(pointPricing.catalog.sound.items).map(([item, price]) => (
                                <div key={item} className="flex items-center gap-2">
                                  <span className="min-w-0 flex-1 truncate text-xs">{item}</span>
                                  <Input
                                    aria-label={`${item} sound price`}
                                    type="number"
                                    min={-1}
                                    step={1}
                                    inputMode="decimal"
                                    value={editedCatalogPrices[`sound:${item}`] ?? String(price)}
                                    onChange={(event) => updateEditedCatalogItemPrice("sound", item, event.target.value)}
                                    className="w-24 [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                                  />
                                  <Button type="button" variant="ghost" size="icon" aria-label={`Remove ${item} sound price`} onClick={() => removeCatalogItemPrice("sound", item)}>
                                    <Trash2 className="h-3 w-3" />
                                  </Button>
                                </div>
                              ))}
                            </div>
                          </details>

                          <label className="block space-y-1 text-xs">
                            <span>Default play price</span>
                            <Input
                              aria-label="Default sound play price"
                              type="number"
                              min={0}
                              step={1}
                              value={pointPricing.catalog.sound.play_default}
                              onChange={(event) => updateSoundPlayDefault(event.target.valueAsNumber)}
                              className="[appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                            />
                          </label>

                          <details className="rounded-md border px-3 py-2">
                            <summary className="cursor-pointer text-xs font-medium">
                              Use exceptions ({Object.keys(pointPricing.catalog.sound.play_items).length})
                            </summary>
                            <div className="space-y-2 pt-2">
                              <form
                                autoComplete="off"
                                className="flex flex-col gap-2"
                                onSubmit={(event) => {
                                  event.preventDefault()
                                  const item = newSoundPlayItem.trim()
                                  const rawPrice = newSoundPlayItemPrice || String(pointPricing.catalog.sound.play_default)
                                  const price = /^\d+$/.test(rawPrice) ? Number(rawPrice) : NaN
                                  if (
                                    !item ||
                                    Object.prototype.hasOwnProperty.call(pointPricing.catalog.sound.play_items, item) ||
                                    !Number.isSafeInteger(price)
                                  ) {
                                    setPricingError("Enter a sound filename and a non-negative whole-number play price.")
                                    return
                                  }
                                  updateSoundPlayItemPrice(item, price)
                                  setNewSoundPlayItem("")
                                  setNewSoundPlayItemPrice("")
                                }}
                              >
                                <Input
                                  value={newSoundPlayItem}
                                  onChange={(event) => setNewSoundPlayItem(event.target.value)}
                                  placeholder="Sound filename"
                                  aria-label="New sound play filename"
                                  className="w-full"
                                />
                                <div className="flex items-center gap-2">
                                  <Input
                                    type="number"
                                    min={0}
                                    step={1}
                                    value={newSoundPlayItemPrice}
                                    placeholder={String(pointPricing.catalog.sound.play_default)}
                                    onChange={(event) => setNewSoundPlayItemPrice(event.target.value)}
                                    aria-label="New sound play price"
                                    className="w-full [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                                  />
                                  <Button type="submit" variant="outline">Add</Button>
                                </div>
                              </form>
                              {Object.entries(pointPricing.catalog.sound.play_items).map(([item, price]) => (
                                <div key={item} className="flex items-center gap-2">
                                  <span className="min-w-0 flex-1 truncate text-xs">{item}</span>
                                  <Input
                                    aria-label={`${item} sound play price`}
                                    type="number"
                                    min={0}
                                    step={1}
                                    value={editedCatalogPrices[`sound-play:${item}`] ?? String(price)}
                                    onChange={(event) => updateEditedSoundPlayItemPrice(item, event.target.value)}
                                    className="w-24 [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                                  />
                                  <Button
                                    type="button"
                                    variant="ghost"
                                    size="icon"
                                    aria-label={`Remove ${item} sound play price`}
                                    onClick={() => removeSoundPlayItemPrice(item)}
                                  >
                                    <Trash2 className="h-3 w-3" />
                                  </Button>
                                </div>
                              ))}
                            </div>
                          </details>

                          <label className="block space-y-1 text-xs">
                            <span>add your own</span>
                            <Input
                              aria-label="Add your own sound price"
                              type="number"
                              min={-1}
                              step={1}
                              value={pointPricing.proposal_rewards.sound.default}
                              onChange={(event) => updateProposalDefault("sound", event.target.valueAsNumber)}
                              className="[appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                            />
                          </label>
                          <label className="block space-y-1 text-xs">
                            <span>Exclusive add-your-own price</span>
                            <Input
                              aria-label="Exclusive sound proposal price"
                              type="number"
                              min={-1}
                              step={1}
                              value={pointPricing.proposal_rewards.sound.exclusive}
                              onChange={(event) => updateProposalExclusive("sound", event.target.valueAsNumber)}
                            />
                          </label>
                          <div className="grid grid-cols-2 gap-2">
                            <label className="space-y-1 text-xs">
                              <span>Max length</span>
                              <Input
                                aria-label="Sound max length"
                                type="number"
                                min={1}
                                max={180}
                                step={1}
                                value={pointPricing.asset_limits.sound.max_length}
                                onChange={(event) => updateAssetLimit("sound", "max_length", event.target.valueAsNumber)}
                              />
                            </label>
                            <label className="space-y-1 text-xs">
                              <span>Admin max length</span>
                              <Input
                                aria-label="Admin sound max length"
                                type="number"
                                min={1}
                                max={180}
                                step={1}
                                value={pointPricing.asset_limits.sound.max_length_admin}
                                onChange={(event) => updateAssetLimit("sound", "max_length_admin", event.target.valueAsNumber)}
                              />
                            </label>
                          </div>
                          </section>
                        </details>

                        <details className="order-10 border-t pt-3">
                          <summary className="cursor-pointer text-sm font-semibold">Themes</summary>
                          <section className="space-y-2 pt-3">
                            <label className="block space-y-1 text-xs">
                              <span>Default price</span>
                              <Input
                                aria-label="Default theme price"
                                type="number"
                                min={-1}
                                step={1}
                                value={pointPricing.catalog.theme.default}
                                onChange={(event) => updateCatalogDefault("theme", event.target.valueAsNumber)}
                                className="[appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                              />
                            </label>
                            <details className="rounded-md border px-3 py-2">
                              <summary className="cursor-pointer text-xs font-medium">
                                Exceptions ({Object.keys(pointPricing.catalog.theme.items).length})
                              </summary>
                              <div className="space-y-2 pt-2">
                                <form
                                  autoComplete="off"
                                  className="flex flex-col gap-2"
                                  onSubmit={(event) => {
                                    event.preventDefault()
                                    const theme = adminThemes.find((themeOption) =>
                                      !themeOption.is_standard &&
                                      themeOption.name.trim().toLocaleLowerCase() === newThemeItem.trim().toLocaleLowerCase(),
                                    )
                                    const price = parsePointPrice(
                                      newThemeItemPrice.trim() || String(pointPricing.catalog.theme.default),
                                    )
                                    if (!theme || price === null) {
                                      setPricingError("Enter an existing theme name and a valid price of -1 or a non-negative whole number.")
                                      return
                                    }
                                    if (Object.prototype.hasOwnProperty.call(pointPricing.catalog.theme.items, theme.asset_id)) {
                                      setPricingError("That theme already has a price.")
                                      return
                                    }
                                    updateEditedThemePrice(theme.asset_id, newThemeItemPrice)
                                    setNewThemeItem("")
                                    setNewThemeItemPrice("")
                                  }}
                                >
                                  <Input
                                    value={newThemeItem}
                                    onChange={(event) => setNewThemeItem(event.target.value)}
                                    placeholder="Theme Name"
                                    aria-label="Theme name"
                                    className="w-full"
                                  />
                                  <div className="flex items-center gap-2">
                                    <Input
                                      type="number"
                                      min={-1}
                                      step={1}
                                      value={newThemeItemPrice}
                                      onChange={(event) => setNewThemeItemPrice(event.target.value)}
                                      placeholder={String(pointPricing.catalog.theme.default)}
                                      aria-label="New theme price"
                                      className="w-full [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                                    />
                                    <Button type="submit" variant="outline">Add</Button>
                                  </div>
                                </form>
                                {Object.entries(pointPricing.catalog.theme.items).map(([themeId, price]) => {
                                  const themeOption = adminThemes.find((theme) => theme.asset_id === themeId)
                                  const themeName = themeOption?.name ?? themeId
                                  return (
                                    <div key={themeId} className="flex items-center gap-2">
                                      <span className="min-w-0 flex-1 truncate text-xs">{themeName}</span>
                                      <Input
                                        aria-label={`${themeName} theme price`}
                                        type="number"
                                        min={-1}
                                        step={1}
                                        value={editedCatalogPrices[`theme:${themeId}`] ?? String(price)}
                                        onChange={(event) => updateEditedThemePrice(themeId, event.target.value)}
                                        className="w-24 [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                                      />
                                      <Button
                                        type="button"
                                        variant="ghost"
                                        size="icon"
                                        aria-label={`Remove ${themeName} theme price`}
                                        onClick={() => removeCatalogItemPrice("theme", themeId)}
                                      >
                                        <Trash2 className="h-3 w-3" />
                                      </Button>
                                    </div>
                                  )
                                })}
                              </div>
                            </details>
                          </section>
                        </details>

                        <details className="order-4 border-t pt-3">
                          <summary className="cursor-pointer text-sm font-semibold">TTS</summary>
                          <section className="space-y-2 pt-3">
                            <label className="block space-y-1 text-xs">
                              <span>TTS</span>
                              <Input
                                aria-label="TTS price"
                                type="number"
                                min={-1}
                                step={1}
                                value={pointPricing.send_your_chaos.tts}
                                onChange={(event) => updateActionPrice("tts", event.target.valueAsNumber)}
                                className="w-full [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                              />
                            </label>
                          </section>
                        </details>

                        <details className="order-5 border-t pt-3">
                          <summary className="cursor-pointer text-sm font-semibold">Run</summary>
                          <section className="space-y-3 pt-3">
                            <div className="space-y-2">
                              <label className="block space-y-1 text-xs">
                                <span>Default purchase price</span>
                                <Input
                                  className="w-full"
                                  aria-label="Default running-meme purchase price"
                                  type="number"
                                  min={-1}
                                  step={1}
                                  value={pointPricing.catalog.running_meme.purchase_default}
                                  onChange={(event) => updateRunningMemeDefault("purchase_default", event.target.valueAsNumber)}
                                />
                              </label>
                              <label className="block space-y-1 text-xs">
                                <span>Default use price</span>
                                <Input
                                  className="w-full"
                                  aria-label="Default running-meme use price"
                                  type="number"
                                  min={0}
                                  step={1}
                                  value={pointPricing.catalog.running_meme.use_default}
                                  onChange={(event) => updateRunningMemeDefault("use_default", event.target.valueAsNumber)}
                                />
                              </label>
                            </div>
                              <label className="block space-y-1 text-xs">
                                <span>Random discount (%)</span>
                                <Input
                                  className="w-full"
                                  aria-label="Random running-meme discount percentage"
                                  type="number"
                                  min={0}
                                  max={100}
                                  step={1}
                                  value={pointPricing.catalog.running_meme.random.discount_percent}
                                  onChange={(event) => updateRunningMemeRandomDiscount("discount_percent", event.target.valueAsNumber)}
                                />
                              </label>
                              <label className="block space-y-1 text-xs">
                                <span>Random Favorite discount (%)</span>
                                <Input
                                  className="w-full"
                                  aria-label="Random Favorite running-meme discount percentage"
                                  type="number"
                                  min={0}
                                  max={100}
                                  step={1}
                                  value={pointPricing.catalog.running_meme.random.favorite_discount_percent}
                                  onChange={(event) => updateRunningMemeRandomDiscount("favorite_discount_percent", event.target.valueAsNumber)}
                                />
                              </label>
                          </section>
                        </details>

                        <details className="order-6 border-t pt-3">
                        <summary className="cursor-pointer text-sm font-semibold">OBS</summary>
                        <section className="space-y-3 pt-3">
                          {([
                            ["Camera", [
                              ["resize", "Zoom"],
                              ["flip_horizontal", "Flip"],
                              ["rotate", "Rotation"],
                              ["camera_off", "Turn on/off"],
                              ["camera_filter_preset", "Filter preset"],
                              ["camera_filter_custom", "Filter manual"],
                            ]],
                            ["Microphone", [
                              ["mic_filter_preset", "Filter preset"],
                              ["mic_filter_custom", "Filter manual"],
                              ["mic_power", "Turn on/off"],
                            ]],
                          ] as const).map(([device, rewards]) => (
                          <div key={device} className="space-y-2">
                          <h4 className="text-xs font-semibold text-muted-foreground">{device}</h4>
                          <div className="grid grid-cols-2 gap-2">
                            {rewards.map(([reward, label]) => (
                              <label key={reward} className="space-y-1 text-xs">
                                <span>{label}</span>
                                <Input
                                  aria-label={`${device} ${label} OBS reward price`}
                                  type="number"
                                  min={-1}
                                  step={1}
                                  value={pointPricing.obs_rewards.prices[reward]}
                                  onChange={(event) => setPointPricing((current) => current
                                    ? {
                                        ...current,
                                        obs_rewards: {
                                          ...current.obs_rewards,
                                          prices: {
                                            ...current.obs_rewards.prices,
                                            [reward]: event.target.valueAsNumber,
                                            ...(reward === "flip_horizontal" ? { flip_vertical: event.target.valueAsNumber } : {}),
                                            ...(reward === "camera_filter_preset" ? { camera_filter: event.target.valueAsNumber } : {}),
                                          },
                                        },
                                      }
                                    : current)}
                                />
                              </label>
                            ))}
                          </div>
                          </div>
                          ))}
                        </section>
                        </details>

                        <details className="order-7 border-t pt-3">
                          <summary className="cursor-pointer text-sm font-semibold">Jumpscare</summary>
                          <section className="space-y-2 pt-3">
                            <div className="grid grid-cols-2 gap-2">
                              {([
                                ["jumpscare_preset", "Preset"],
                                ["jumpscare_custom", "Custom"],
                              ] as const).map(([reward, label]) => (
                                <label key={reward} className="space-y-1 text-xs">
                                  <span>{label} price</span>
                                  <Input
                                    aria-label={`${label} jumpscare price`}
                                    type="number"
                                    min={-1}
                                    step={1}
                                    value={pointPricing.obs_rewards.prices[reward]}
                                    onChange={(event) => {
                                      const price = event.target.valueAsNumber
                                      setPointPricing((current) => current
                                        ? {
                                            ...current,
                                            obs_rewards: {
                                              ...current.obs_rewards,
                                              prices: {
                                                ...current.obs_rewards.prices,
                                                [reward]: price,
                                                ...(reward === "jumpscare_preset" ? { jumpscare: price } : {}),
                                              },
                                            },
                                          }
                                        : current)
                                    }}
                                  />
                                </label>
                              ))}
                            </div>
                            <details className="rounded-md border px-3 py-2">
                              <summary className="cursor-pointer text-xs font-medium">
                                Use exceptions ({Object.keys(pointPricing.obs_rewards.jumpscare_use_items ?? {}).length})
                              </summary>
                              <div className="space-y-2 pt-2">
                                <form
                                  autoComplete="off"
                                  className="flex flex-col gap-2"
                                  onSubmit={(event) => {
                                    event.preventDefault()
                                    const item = newJumpscareUseItem.trim()
                                    const rawPrice = newJumpscareUseItemPrice || String(pointPricing.obs_rewards.prices.jumpscare_preset)
                                    const price = /^\d+$/.test(rawPrice) ? Number(rawPrice) : NaN
                                    if (
                                      !item ||
                                      Object.prototype.hasOwnProperty.call(pointPricing.obs_rewards.jumpscare_use_items ?? {}, item) ||
                                      !Number.isSafeInteger(price)
                                    ) {
                                      setPricingError("Enter a jumpscare filename and a non-negative whole-number use price.")
                                      return
                                    }
                                    updateJumpscareUseItemPrice(item, price)
                                    setNewJumpscareUseItem("")
                                    setNewJumpscareUseItemPrice("")
                                  }}
                                >
                                  <Input
                                    value={newJumpscareUseItem}
                                    onChange={(event) => setNewJumpscareUseItem(event.target.value)}
                                    placeholder="Jumpscare filename"
                                    aria-label="New jumpscare use filename"
                                    className="w-full"
                                  />
                                  <div className="flex items-center gap-2">
                                    <Input
                                      type="number"
                                      min={0}
                                      step={1}
                                      value={newJumpscareUseItemPrice}
                                      placeholder={String(pointPricing.obs_rewards.prices.jumpscare_preset)}
                                      onChange={(event) => setNewJumpscareUseItemPrice(event.target.value)}
                                      aria-label="New jumpscare use price"
                                      className="w-full [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                                    />
                                    <Button type="submit" variant="outline">Add</Button>
                                  </div>
                                </form>
                                {Object.entries(pointPricing.obs_rewards.jumpscare_use_items ?? {}).map(([item, price]) => (
                                  <div key={item} className="flex items-center gap-2">
                                    <span className="min-w-0 flex-1 truncate text-xs">{item}</span>
                                    <Input
                                      aria-label={`${item} jumpscare use price`}
                                      type="number"
                                      min={0}
                                      step={1}
                                      value={editedCatalogPrices[`jumpscare-use:${item}`] ?? String(price)}
                                      onChange={(event) => updateEditedJumpscareUseItemPrice(item, event.target.value)}
                                      className="w-24 [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                                    />
                                    <Button
                                      type="button"
                                      variant="ghost"
                                      size="icon"
                                      aria-label={`Remove ${item} jumpscare use price`}
                                      onClick={() => removeJumpscareUseItemPrice(item)}
                                    >
                                      <Trash2 className="h-3 w-3" />
                                    </Button>
                                  </div>
                                ))}
                              </div>
                            </details>
                          </section>
                        </details>

                        <details className="order-8 border-t pt-3">
                          <summary className="cursor-pointer text-sm font-semibold">Video</summary>
                          <section className="space-y-2 pt-3">
                            <div className="grid grid-cols-2 gap-2">
                              {([
                                ["video_show", "Show video"],
                                ["video_hide", "Hide video"],
                              ] as const).map(([reward, label]) => (
                                <label key={reward} className="space-y-1 text-xs">
                                  <span>{label} price</span>
                                  <Input
                                    aria-label={`${label} price`}
                                    type="number"
                                    min={-1}
                                    step={1}
                                    value={pointPricing.obs_rewards.prices[reward]}
                                    onChange={(event) => setPointPricing((current) => current
                                      ? {
                                          ...current,
                                          obs_rewards: {
                                            ...current.obs_rewards,
                                            prices: {
                                              ...current.obs_rewards.prices,
                                              [reward]: event.target.valueAsNumber,
                                            },
                                          },
                                        }
                                      : current)}
                                  />
                                </label>
                              ))}
                            </div>
                            <div className="grid grid-cols-2 gap-2">
                              {([
                                ["video_show_all", "Show all"],
                                ["video_hide_all", "Hide all"],
                              ] as const).map(([reward, label]) => (
                                <label key={reward} className="space-y-1 text-xs">
                                  <span>{label} price</span>
                                  <Input
                                    aria-label={`${label} price`}
                                    type="number"
                                    min={-1}
                                    step={1}
                                    value={pointPricing.obs_rewards.prices[reward]}
                                    onChange={(event) => setPointPricing((current) => current
                                      ? {
                                          ...current,
                                          obs_rewards: {
                                            ...current.obs_rewards,
                                            prices: {
                                              ...current.obs_rewards.prices,
                                              [reward]: event.target.valueAsNumber,
                                            },
                                          },
                                        }
                                      : current)}
                                  />
                                </label>
                              ))}
                            </div>
                          </section>
                        </details>

                        <details className="order-12 border-t pt-3">
                          <summary className="cursor-pointer text-sm font-semibold">Clicker</summary>
                          <section className="space-y-2 pt-3">
                            <ClickerPricingPanel saveRef={clickerPricingSaveRef} />
                          </section>
                        </details>

                        <details className="order-11 border-t pt-3">
                          <summary className="cursor-pointer text-sm font-semibold">Archive</summary>
                          <section className="grid grid-cols-2 gap-2 pt-3">
                            {ARCHIVE_PRICING_FIELDS.map(({ key, label }) => (
                              <label key={key} className="space-y-1 text-xs">
                                <span>{label}</span>
                                <Input
                                  aria-label={`${label} price`}
                                  type="number"
                                  min={-1}
                                  step={1}
                                  value={pointPricing.archive[key]}
                                  onChange={(event) => updateArchivePrice(key, event.target.valueAsNumber)}
                                  className="[appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                                />
                              </label>
                            ))}
                          </section>
                        </details>

                        <div className="order-12 space-y-2 pt-3">
                          <Button type="button" className="w-full" onClick={() => void savePointPricing(true)} disabled={pricingSaving || pricingLoading}>
                            {pricingSaving ? "Saving..." : "Save"}
                          </Button>
                          {pricingError && <p role="alert" className="text-sm text-destructive">{pricingError}</p>}
                          {pricingNotice && <p role="status" className="text-sm text-muted-foreground">{pricingNotice}</p>}
                        </div>
                      </div>
                    )}
                    {!pricingLoading && !pointPricing && (
                      <div className="space-y-2">
                        {pricingError && <p role="alert" className="text-sm text-destructive">{pricingError}</p>}
                        <Button type="button" variant="outline" className="w-full" onClick={() => void loadPointPricing()}>Retry</Button>
                      </div>
                    )}
                  </TabsContent>}
                  {permission("admin_console") && (
                    <TabsContent value="obs" className="mt-0 space-y-4 landscape:flex-1 landscape:min-h-0 landscape:overflow-y-auto landscape:scrollbar-outset">
                      <section className="space-y-2 rounded-md border p-3">
                        <h3 className="text-sm font-semibold">Camera source</h3>
                        <div className="flex items-end gap-2">
                          <label className="block min-w-0 flex-1 space-y-1 text-xs">
                            <span>Camera</span>
                            <select
                              aria-label="OBS camera source"
                              value={obsTargetKey}
                              onChange={(event) => setObsTargetKey(event.target.value)}
                              disabled={obsTargetLoading || obsTargetSaving}
                              className="h-8 w-full min-w-0 rounded-md border border-input bg-background px-2 text-xs"
                            >
                              <option value="">
                                {obsTargetLoading ? "Loading OBS cameras..." : "Select camera"}
                              </option>
                              {obsCameras.map((camera) => {
                                const key = JSON.stringify([
                                  camera.scene_name,
                                  camera.scene_item_id,
                                  camera.source_name,
                                ])
                                return (
                                  <option key={key} value={key}>
                                    {camera.scene_name} — {camera.source_name}
                                  </option>
                                )
                              })}
                            </select>
                          </label>
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            disabled={obsTargetLoading || obsTargetSaving}
                            onClick={() => void loadObsTarget()}
                          >
                            Refresh
                          </Button>
                        </div>
                        <Button
                          type="button"
                          size="sm"
                          className="w-full"
                          disabled={obsTargetLoading || obsTargetSaving || !obsTargetKey}
                          onClick={() => void saveObsTarget()}
                        >
                          {obsTargetSaving ? "Saving..." : "Save camera"}
                        </Button>
                        {obsTargetError && <p role="alert" className="text-xs text-destructive">{obsTargetError}</p>}
                        {obsTargetNotice && <p role="status" className="text-xs text-muted-foreground">{obsTargetNotice}</p>}
                      </section>
                      <section className="space-y-2 rounded-md border p-3">
                        <h3 className="text-sm font-semibold">Microphone source</h3>
                        <div className="flex items-end gap-2">
                          <label className="block min-w-0 flex-1 space-y-1 text-xs">
                            <span>Microphone</span>
                            <select
                              aria-label="OBS microphone source"
                              value={obsMicSource}
                              onChange={(event) => setObsMicSource(event.target.value)}
                              disabled={obsMicLoading || obsMicSaving}
                              className="h-8 w-full min-w-0 rounded-md border border-input bg-background px-2 text-xs"
                            >
                              <option value="">
                                {obsMicLoading ? "Loading OBS microphones..." : "Select microphone"}
                              </option>
                              {obsMicSource && !obsMicSources.includes(obsMicSource) && (
                                <option value={obsMicSource}>{obsMicSource}</option>
                              )}
                              {obsMicSources.map((name) => (
                                <option key={name} value={name}>{name}</option>
                              ))}
                            </select>
                          </label>
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            disabled={obsMicLoading || obsMicSaving}
                            onClick={() => void loadObsMicTarget()}
                          >
                            Refresh
                          </Button>
                        </div>
                        <Button
                          type="button"
                          size="sm"
                          className="w-full"
                          disabled={obsMicLoading || obsMicSaving || !obsMicSource}
                          onClick={() => void saveObsMicTarget()}
                        >
                          {obsMicSaving ? "Saving..." : "Save microphone"}
                        </Button>
                        {obsMicError && <p role="alert" className="text-xs text-destructive">{obsMicError}</p>}
                        {obsMicNotice && <p role="status" className="text-xs text-muted-foreground">{obsMicNotice}</p>}
                      </section>

                      <details className="rounded-md border">
                        <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">OBS reward settings</summary>
                        <section className="space-y-3 px-3 pb-3">
                        {pointPricing && (
                          <div className="grid grid-cols-2 gap-2">
                            {([
                              ["minimum_x_ratio", "Minimum X ratio"],
                              ["maximum_x_ratio", "Maximum X ratio"],
                              ["minimum_y_ratio", "Minimum Y ratio"],
                              ["maximum_y_ratio", "Maximum Y ratio"],
                            ] as const).map(([field, label]) => (
                              <label key={field} className="space-y-1 text-xs">
                                <span>{label}</span>
                                <Input
                                  aria-label={`OBS ${label.toLowerCase()}`}
                                  type="number"
                                  min={0.5}
                                  max={5}
                                  step={0.1}
                                  value={pointPricing.obs_rewards[field]}
                                  onChange={(event) => setPointPricing((current) => current
                                    ? {
                                        ...current,
                                        obs_rewards: {
                                          ...current.obs_rewards,
                                          [field]: event.target.valueAsNumber,
                                        },
                                      }
                                    : current)}
                                />
                              </label>
                            ))}
                          </div>
                        )}
                        <Button
                          type="button"
                          className="w-full"
                          disabled={pricingSaving || pricingLoading || !pointPricing}
                          onClick={() => void savePointPricing(false, "OBS settings saved.")}
                        >
                          {pricingSaving ? "Saving..." : "Save OBS settings"}
                        </Button>
                        {pricingError && <p role="alert" className="text-xs text-destructive">{pricingError}</p>}
                        {pricingNotice && <p role="status" className="text-xs text-muted-foreground">{pricingNotice}</p>}
                        </section>
                      </details>
                      <details className="rounded-md border">
                        <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">Camera effect duration</summary>
                        <section className="space-y-3 px-3 pb-3">
                          <p className="text-xs text-muted-foreground">Seconds; use -1 for no time limit.</p>
                          {pointPricing && (
                            <div className="grid grid-cols-2 gap-2">
                              {([
                                ["zoom", "Zoom"],
                                ["flip", "Flip"],
                                ["rotate", "Rotate"],
                                ["power", "Turn on/off"],
                                ["filter", "Filter"],
                              ] as const).map(([field, label]) => (
                                <label key={field} className="space-y-1 text-xs">
                                  <span>{label}</span>
                                  <Input
                                    aria-label={`${label} camera effect duration`}
                                    type="text"
                                    inputMode="numeric"
                                    value={obsDurationDrafts[field] ?? String(pointPricing.obs_rewards.camera_effect_durations[field])}
                                    onChange={(event) => {
                                      const draft = event.target.value
                                      setObsDurationDrafts((current) => ({ ...current, [field]: draft }))
                                      const seconds = /^-?\d+$/.test(draft) ? Number(draft) : NaN
                                      setPointPricing((current) => current ? {
                                        ...current,
                                        obs_rewards: {
                                          ...current.obs_rewards,
                                          camera_effect_durations: {
                                            ...current.obs_rewards.camera_effect_durations,
                                            [field]: seconds,
                                          },
                                        },
                                      } : current)
                                    }}
                                  />
                                </label>
                              ))}
                            </div>
                          )}
                          <Button type="button" className="w-full" disabled={pricingSaving || pricingLoading || !pointPricing} onClick={() => void savePointPricing(false, "Camera effect durations saved.")}>
                            {pricingSaving ? "Saving..." : "Save camera effect durations"}
                          </Button>
                          {pricingError && <p role="alert" className="text-xs text-destructive">{pricingError}</p>}
                          {pricingNotice && <p role="status" className="text-xs text-muted-foreground">{pricingNotice}</p>}
                        </section>
                      </details>
                      <details className="rounded-md border">
                        <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">Microphone effect duration</summary>
                        <section className="space-y-3 px-3 pb-3">
                          <p className="text-xs text-muted-foreground">Seconds; use -1 for no time limit.</p>
                          {pointPricing && (
                            <div className="grid grid-cols-2 gap-2">
                              {([
                                ["filter", "Filter"],
                                ["off", "Microphone off"],
                              ] as const).map(([field, label]) => (
                                <label key={field} className="space-y-1 text-xs">
                                  <span>{label}</span>
                                  <Input
                                    aria-label={`${label} microphone effect duration`}
                                    type="text"
                                    inputMode="numeric"
                                    value={obsDurationDrafts[`mic:${field}`] ?? String(pointPricing.obs_rewards.mic_effect_durations?.[field] ?? 60)}
                                    onChange={(event) => {
                                      const draft = event.target.value
                                      setObsDurationDrafts((current) => ({ ...current, [`mic:${field}`]: draft }))
                                      const seconds = /^-?\d+$/.test(draft) ? Number(draft) : NaN
                                      setPointPricing((current) => current ? {
                                        ...current,
                                        obs_rewards: {
                                          ...current.obs_rewards,
                                          mic_effect_durations: {
                                            ...current.obs_rewards.mic_effect_durations,
                                            [field]: seconds,
                                          },
                                        },
                                      } : current)
                                    }}
                                  />
                                </label>
                              ))}
                            </div>
                          )}
                          <Button type="button" className="w-full" disabled={pricingSaving || pricingLoading || !pointPricing} onClick={() => void savePointPricing(false, "Microphone effect durations saved.")}>
                            {pricingSaving ? "Saving..." : "Save microphone effect durations"}
                          </Button>
                          {pricingError && <p role="alert" className="text-xs text-destructive">{pricingError}</p>}
                          {pricingNotice && <p role="status" className="text-xs text-muted-foreground">{pricingNotice}</p>}
                        </section>
                      </details>
                      <section className="space-y-2 rounded-md border p-3">
                        <h3 className="text-sm font-semibold">Effects</h3>
                        <Button type="button" variant="outline" className="w-full" disabled={obsFilterSaving} onClick={() => void resetObsCameraFilter()}>
                          Reset camera effects
                        </Button>
                        <Button type="button" variant="outline" className="w-full" disabled={obsFilterSaving} onClick={() => void resetObsMicEffects()}>
                          Reset microphone effects
                        </Button>
                        {obsResetError && <p role="alert" className="text-xs text-destructive">{obsResetError}</p>}
                        {obsResetNotice && <p role="status" className="text-xs text-muted-foreground">{obsResetNotice}</p>}
                      </section>
                    </TabsContent>
                  )}
                  {permission("admin_console") && (
                    <TabsContent value="overlay" className="mt-0 space-y-4 landscape:flex-1 landscape:min-h-0 landscape:overflow-y-auto landscape:scrollbar-outset">
                      <section className="space-y-2 rounded-md border p-3">
                        <h3 className="text-sm font-semibold">Overlays</h3>
                        <label className="block space-y-1 text-xs">
                          <span>Overlay</span>
                          <select aria-label="Overlay" value={selectedOverlayId} onChange={(event) => setSelectedOverlayId(event.target.value)} className="h-8 w-full rounded-md border border-input bg-background px-2 text-xs">
                            {overlays.length === 0 && <option value="">No overlays</option>}
                            {overlays.map((overlay) => (
                              <option key={overlay.id} value={overlay.id}>
                                {overlay.name}{overlay.id === activeOverlayId ? " • on stream" : ""}
                              </option>
                            ))}
                          </select>
                        </label>
                        {(() => {
                          const overlay = overlays.find((item) => item.id === selectedOverlayId)
                          if (!overlay) return null
                          return (
                            <>
                              {/* eslint-disable-next-line @next/next/no-img-element */}
                              <img src={overlay.rendered_url} alt={`${overlay.name} overlay`} className="w-full rounded border bg-[repeating-conic-gradient(#8884_0_25%,transparent_0_50%)] bg-[length:16px_16px]" />
                              <p className="text-xs text-muted-foreground">Frame: {overlay.frame_name ?? "None"}</p>
                              <Button
                                type="button"
                                size="sm"
                                className="w-full"
                                disabled={overlaySaving}
                                onClick={() => void setStreamOverlay(overlay.id === activeOverlayId ? null : overlay.id)}
                              >
                                {overlay.id === activeOverlayId ? "Hide on stream" : "Use on stream"}
                              </Button>
                            </>
                          )
                        })()}
                      </section>
                      <details className="rounded-md border">
                        <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">New overlay</summary>
                        <form className="space-y-2 px-3 pb-3" onSubmit={(event) => { event.preventDefault(); void createOverlay() }}>
                          <label className="block space-y-1 text-xs">
                            <span>Name</span>
                            <Input aria-label="Overlay name" maxLength={80} value={overlayName} onChange={(event) => setOverlayName(event.target.value)} />
                          </label>
                          {renderOverlayFileField("admin-overlay-base-file", "Background", overlayBaseUrl, setOverlayBaseUrl, overlayBaseFile, setOverlayBaseFile, ".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp")}
                          <label className="block space-y-1 text-xs">
                            <span>Frame</span>
                            <select aria-label="Overlay frame" value={overlayFrameId} onChange={(event) => setOverlayFrameId(event.target.value)} className="h-8 w-full rounded-md border border-input bg-background px-2 text-xs">
                              <option value="">None</option>
                              {overlayFrames.map((frame) => (
                                <option key={frame.id} value={frame.id}>{frame.name}</option>
                              ))}
                            </select>
                          </label>
                          <Button type="submit" size="sm" className="w-full" disabled={overlaySaving}>
                            {overlaySaving ? "Saving..." : "Create overlay"}
                          </Button>
                        </form>
                      </details>
                      <details className="rounded-md border">
                        <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">Frames</summary>
                        <section className="space-y-2 px-3 pb-3">
                        <label className="block space-y-1 text-xs">
                          <span>Frame</span>
                          <select aria-label="Frame" value={selectedFrameId} onChange={(event) => setSelectedFrameId(event.target.value)} className="h-8 w-full rounded-md border border-input bg-background px-2 text-xs">
                            {overlayFrames.length === 0 && <option value="">No frames</option>}
                            {overlayFrames.map((frame) => (
                              <option key={frame.id} value={frame.id}>{frame.name}</option>
                            ))}
                          </select>
                        </label>
                        {(() => {
                          const frame = overlayFrames.find((item) => item.id === selectedFrameId)
                          if (!frame) return null
                          return (
                            <>
                              {/* eslint-disable-next-line @next/next/no-img-element */}
                              <img src={frame.url} alt={`${frame.name} frame`} className="w-full rounded border bg-[repeating-conic-gradient(#8884_0_25%,transparent_0_50%)] bg-[length:16px_16px]" />
                              <p className="text-xs text-muted-foreground">Used by {frame.used_by} {frame.used_by === 1 ? "overlay" : "overlays"}</p>
                            </>
                          )
                        })()}
                        </section>
                      </details>
                      <details className="rounded-md border">
                        <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">New frame</summary>
                        <form className="space-y-2 px-3 pb-3" onSubmit={(event) => { event.preventDefault(); void createFrame() }}>
                          <label className="block space-y-1 text-xs">
                            <span>Name</span>
                            <Input aria-label="Frame name" maxLength={80} value={frameName} onChange={(event) => setFrameName(event.target.value)} />
                          </label>
                          {renderOverlayFileField("admin-overlay-frame-file", "Picture", frameUrl, setFrameUrl, frameFile, setFrameFile, ".png,image/png")}
                          <Button type="submit" size="sm" className="w-full" disabled={overlaySaving}>
                            {overlaySaving ? "Saving..." : "Add frame"}
                          </Button>
                        </form>
                      </details>
                      <section className="space-y-2 rounded-md border p-3">
                        <h3 className="text-sm font-semibold">Manage existing overlay elements</h3>
                        <label className="block space-y-1 text-xs">
                          <span>Type</span>
                          <select
                            aria-label="Overlay element type"
                            value={overlayManageKind}
                            onChange={(event) => {
                              setOverlayManageKind(event.target.value as "overlay" | "frame")
                              setOverlayEditing(null)
                              setOverlayManageError("")
                            }}
                            className="h-8 w-full rounded-md border border-input bg-background px-2 text-xs"
                          >
                            <option value="overlay">Overlay</option>
                            <option value="frame">Frame</option>
                          </select>
                        </label>
                        <form
                          className="flex items-end gap-2"
                          onSubmit={(event) => {
                            event.preventDefault()
                            const lookup = overlayManageLookup.trim().toLocaleLowerCase()
                            const items: { id: string; name: string }[] = overlayManageKind === "overlay" ? overlays : overlayFrames
                            const match = items.find((item) => item.name.trim().toLocaleLowerCase() === lookup)
                            setOverlayEditing(match ? { kind: overlayManageKind, id: match.id } : null)
                            setOverlayEditName(match?.name ?? "")
                            setOverlayManageError(match ? "" : `No ${overlayManageKind} found with that name.`)
                          }}
                        >
                          <label className="min-w-0 flex-1 space-y-1 text-xs">
                            <span>Find {overlayManageKind} by name</span>
                            <Input
                              aria-label={`Find ${overlayManageKind} by name`}
                              value={overlayManageLookup}
                              onChange={(event) => {
                                setOverlayManageLookup(event.target.value)
                                setOverlayEditing(null)
                              }}
                            />
                          </label>
                          <Button type="submit">Load</Button>
                        </form>
                        {(() => {
                          if (!overlayEditing) return null
                          const kind = overlayEditing.kind
                          const item = kind === "overlay"
                            ? overlays.find((entry) => entry.id === overlayEditing.id)
                            : overlayFrames.find((entry) => entry.id === overlayEditing.id)
                          if (!item) return null
                          const preview = "rendered_url" in item ? item.rendered_url : item.url
                          const inUse = "used_by" in item && item.used_by > 0
                          return (
                            <div className="space-y-2">
                              {/* eslint-disable-next-line @next/next/no-img-element */}
                              <img src={preview} alt="" className="w-full rounded border bg-[repeating-conic-gradient(#8884_0_25%,transparent_0_50%)] bg-[length:16px_16px]" />
                              <label className="block space-y-1 text-xs">
                                <span>Name</span>
                                <Input aria-label="Name" maxLength={80} value={overlayEditName} onChange={(event) => setOverlayEditName(event.target.value)} />
                              </label>
                              <div className="grid grid-cols-2 gap-2 pt-2">
                                <Button type="button" variant="outline" className="w-full" disabled={overlaySaving} onClick={() => void renameOverlayItem(kind, item.id, item.name)}>
                                  Save changes
                                </Button>
                                <Button
                                  type="button"
                                  variant="destructive"
                                  className="w-full"
                                  disabled={overlaySaving || inUse}
                                  onClick={() => void (kind === "overlay" ? deleteOverlay(item.id) : deleteFrame(item.id))}
                                >
                                  Remove
                                </Button>
                              </div>
                            </div>
                          )
                        })()}
                        {overlayManageError && <p role="alert" className="text-sm text-destructive">{overlayManageError}</p>}
                      </section>
                      {overlayError && <p role="alert" className="text-xs text-destructive">{overlayError}</p>}
                      {overlayNotice && <p role="status" className="text-xs text-muted-foreground">{overlayNotice}</p>}
                    </TabsContent>
                  )}
                  {permission("admin_console") && (
                    <TabsContent value="video" className="mt-0 space-y-4 landscape:flex-1 landscape:min-h-0 landscape:overflow-y-auto landscape:scrollbar-outset">
                      <details className="rounded-md border">
                        <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">Upload video</summary>
                        <form
                          className="space-y-2 px-3 pb-3"
                          onSubmit={(event) => {
                            event.preventDefault()
                            void addObsVideo()
                          }}
                        >
                          <label className="block space-y-1 text-xs">
                            <span>Video name</span>
                            <Input
                              aria-label="OBS video name"
                              value={obsVideoName}
                              onChange={(event) => setObsVideoName(event.target.value)}
                              maxLength={80}
                              placeholder="Video name"
                              required
                            />
                          </label>
                          <Button type="submit" className="w-full" disabled={obsVideoSaving || !obsVideoName.trim()}>
                            {obsVideoSaving ? "Saving..." : "Add"}
                          </Button>
                          {obsVideoError && <p role="alert" className="text-xs text-destructive">{obsVideoError}</p>}
                        </form>
                      </details>
                      <section className="space-y-2 rounded-md border p-3">
                        <h3 className="text-sm font-semibold">Manage existing videos</h3>
                        <details className="pt-2">
                          <summary className="cursor-pointer text-sm font-semibold">Videos</summary>
                          <div className="space-y-2 pt-2">
                            {obsVideoLoading && <p className="text-xs text-muted-foreground">Loading videos...</p>}
                            {obsVideos.map((video) => (
                              <div key={video.slug} className="flex items-center gap-2 rounded-md border p-2">
                                <div className="min-w-0 flex-1">
                                  <p className="truncate text-xs font-medium">{video.display_name}</p>
                                  <p className="truncate text-[10px] text-muted-foreground">
                                    {video.available
                                      ? `${video.target.scene_name} — ${video.target.source_name}`
                                      : "OBS source unavailable"}
                                  </p>
                                </div>
                                <Button
                                  type="button"
                                  size="sm"
                                  variant="outline"
                                  aria-label={`Remove ${video.display_name} from the website`}
                                  disabled={obsVideoSaving}
                                  onClick={() => void removeObsVideo(video)}
                                >
                                  Remove
                                </Button>
                              </div>
                            ))}
                            {!obsVideoLoading && obsVideos.length === 0 && (
                              <p className="text-xs text-muted-foreground">No OBS videos added.</p>
                            )}
                          </div>
                        </details>
                      </section>
                      {obsVideoError && <p role="alert" className="text-xs text-destructive">{obsVideoError}</p>}
                      {obsVideoNotice && <p role="status" className="text-xs text-muted-foreground">{obsVideoNotice}</p>}
                    </TabsContent>
                  )}
                  {permission("admin_console") && (
                    <TabsContent value="filters" className="mt-0 flex flex-col gap-4 landscape:flex-1 landscape:min-h-0 landscape:overflow-y-auto landscape:scrollbar-outset">
                      <details className="rounded-md border">
                        <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">Add filter</summary>
                        <form
                          className="space-y-2 px-3 pb-3"
                          onSubmit={(event) => {
                            event.preventDefault()
                            void saveObsFilterPreset()
                          }}
                        >
                          <label className="block space-y-1 text-xs">
                            <span>Filter name</span>
                            <Input
                              aria-label="Filter name"
                              value={obsFilterPresetName}
                              onChange={(event) => setObsFilterPresetName(event.target.value)}
                              maxLength={80}
                              placeholder="Filter Name"
                              required
                            />
                          </label>
                          <ObsFilterFields
                            value={obsFilterDraft}
                            onChange={setObsFilterDraft}
                            ariaPrefix="New filter"
                            showRanges={false}
                          />
                          <div className="pt-2">
                            <Button
                              type="submit"
                              className="w-full"
                              disabled={obsFilterSaving || !obsFilterPresetName.trim()}
                            >
                              {obsFilterSaving ? "Saving..." : "Add filter"}
                            </Button>
                          </div>
                          {obsFilterError && <p role="alert" className="text-sm text-destructive">{obsFilterError}</p>}
                        </form>
                      </details>
                      <section className="space-y-2 rounded-md border p-3">
                        <h3 className="text-sm font-semibold">Manage existing filters</h3>
                        <form
                          className="flex items-end gap-2"
                          onSubmit={(event) => {
                            event.preventDefault()
                            const lookup = obsFilterLookup.trim().toLocaleLowerCase()
                            const match = obsFilterPresets.find((preset) =>
                              preset.name.trim().toLocaleLowerCase() === lookup)
                            setSelectedObsFilterName(match?.name ?? null)
                            setObsFilterEditName(match?.name ?? "")
                            setObsFilterEditDraft(match ? { ...match.settings } : DEFAULT_OBS_FILTER_PARAMETERS)
                            setObsFilterManageError(match ? "" : "No filter found with that name.")
                          }}
                        >
                          <label className="min-w-0 flex-1 space-y-1 text-xs">
                            <span>Find filter by name</span>
                            <Input
                              value={obsFilterLookup}
                              onChange={(event) => {
                                setObsFilterLookup(event.target.value)
                                setSelectedObsFilterName(null)
                              }}
                              placeholder="Filter Name"
                              aria-label="Find filter by name"
                            />
                          </label>
                          <Button type="submit" disabled={obsFilterSaving}>Load</Button>
                        </form>
                        {(() => {
                          const selectedFilter = obsFilterPresets.find((preset) => preset.name === selectedObsFilterName)
                          if (!selectedFilter) return null
                          return (
                            <div key={selectedFilter.name} className="space-y-2">
                              <label className="block space-y-1 text-xs">
                                <span>Filter name</span>
                                <Input
                                  value={obsFilterEditName}
                                  onChange={(event) => setObsFilterEditName(event.target.value)}
                                  disabled={selectedFilter.name === "Default"}
                                  maxLength={80}
                                  placeholder="Filter Name"
                                  aria-label={`Filter name for ${selectedFilter.name}`}
                                />
                              </label>
                              <ObsFilterFields
                                value={obsFilterEditDraft}
                                onChange={setObsFilterEditDraft}
                                ariaPrefix={selectedFilter.name}
                                showRanges={false}
                              />
                              <div className={`grid ${selectedFilter.name === "Default" ? "grid-cols-1" : "grid-cols-2"} gap-2 pt-2`}>
                                <Button
                                  type="button"
                                  variant="outline"
                                  className="w-full"
                                  disabled={obsFilterSaving || !obsFilterEditName.trim()}
                                  onClick={() => void updateObsFilterPreset(selectedFilter)}
                                >
                                  Save changes
                                </Button>
                                {selectedFilter.name !== "Default" && (
                                  <Button
                                    type="button"
                                    variant="destructive"
                                    className="w-full"
                                    disabled={obsFilterSaving}
                                    onClick={() => void removeObsFilterPreset(selectedFilter)}
                                  >
                                    Remove
                                  </Button>
                                )}
                              </div>
                            </div>
                          )
                        })()}
                        {obsFilterManageError && (
                          <p role="alert" className="text-sm text-destructive">{obsFilterManageError}</p>
                        )}
                      </section>
                      {obsFilterNotice && <p role="status" className="text-sm text-muted-foreground">{obsFilterNotice}</p>}
                    </TabsContent>
                  )}
                  {permission("admin_console") && (
                    <TabsContent value="jumpscares" className="mt-0 flex min-w-0 flex-col gap-4 landscape:flex-1 landscape:min-h-0 landscape:overflow-y-auto landscape:scrollbar-outset">
                      <section className="order-last min-w-0 space-y-3 rounded-md border p-3">
                        <h3 className="text-sm font-semibold">Default jumpscare timing</h3>
                        {pointPricing && (
                          <div className="grid grid-cols-2 gap-2">
                            <label className="space-y-1 text-xs">
                              <span>Hold</span>
                              <Input
                                aria-label="Jumpscare hold duration"
                                type="number"
                                min={0}
                                max={60}
                                step={0.1}
                                value={pointPricing.obs_rewards.jumpscare_hold_seconds}
                                onChange={(event) => setPointPricing((current) => current
                                  ? {
                                      ...current,
                                      obs_rewards: {
                                        ...current.obs_rewards,
                                        jumpscare_hold_seconds: event.target.valueAsNumber,
                                      },
                                    }
                                  : current)}
                              />
                            </label>
                            <label className="space-y-1 text-xs">
                              <span>Fade</span>
                              <Input
                                aria-label="Jumpscare fade duration"
                                type="number"
                                min={0}
                                max={30}
                                step={0.1}
                                value={pointPricing.obs_rewards.jumpscare_fade_seconds}
                                onChange={(event) => setPointPricing((current) => current
                                  ? {
                                      ...current,
                                      obs_rewards: {
                                        ...current.obs_rewards,
                                        jumpscare_fade_seconds: event.target.valueAsNumber,
                                      },
                                    }
                                  : current)}
                              />
                            </label>
                          </div>
                        )}
                        <Button
                          type="button"
                          variant="outline"
                          className="w-full"
                          disabled={pricingSaving || pricingLoading || !pointPricing}
                          onClick={() => void savePointPricing(false, "Jumpscare timing saved.")}
                        >
                          {pricingSaving ? "Saving..." : "Save jumpscare timing"}
                        </Button>
                        {pricingError && <p role="alert" className="text-xs text-destructive">{pricingError}</p>}
                        {pricingNotice && <p role="status" className="text-xs text-muted-foreground">{pricingNotice}</p>}
                      </section>
                      <details className="min-w-0 rounded-md border">
                        <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">Add jumpscare</summary>
                        <form
                          className="min-w-0 max-w-full space-y-2 px-3 pb-3"
                          onSubmit={(event) => {
                            event.preventDefault()
                            void saveJumpscarePreset()
                          }}
                        >
                          <label className="block space-y-1 text-xs">
                            <span>Jumpscare name</span>
                            <Input
                              aria-label="Jumpscare name"
                              value={jumpscarePresetName}
                              onChange={(event) => setJumpscarePresetName(event.target.value)}
                              maxLength={80}
                              placeholder="Jumpscare Name"
                              required
                            />
                          </label>
                          <div className="flex min-w-0 items-end gap-2">
                            <label className="min-w-0 flex-1 space-y-1 text-xs">
                              <span>File URL</span>
                              <Input
                                type="url"
                                aria-label="Jumpscare file URL"
                                value={jumpscarePresetUrl}
                                onChange={(event) => {
                                  setJumpscarePresetUrl(event.target.value)
                                  if (event.target.value) {
                                    setJumpscarePresetFile(null)
                                    if (jumpscarePresetFileRef.current) jumpscarePresetFileRef.current.value = ""
                                  }
                                }}
                                placeholder="URL..."
                                className="h-7 w-full min-w-0 sm:h-8"
                              />
                            </label>
                            <Input
                              ref={jumpscarePresetFileRef}
                              type="file"
                              accept="image/jpeg,image/png,image/gif,image/webp,image/bmp"
                              aria-label="Jumpscare image file"
                              className="hidden"
                              onChange={(event) => {
                                const file = event.currentTarget.files?.[0] ?? null
                                event.currentTarget.value = ""
                                setJumpscarePresetFile(file)
                                if (file) setJumpscarePresetUrl("")
                              }}
                            />
                            <Button
                              type="button"
                              variant="outline"
                              size="icon"
                              aria-label="Choose jumpscare image file"
                              className="h-7 w-7 bg-transparent sm:h-8 sm:w-8"
                              onClick={() => jumpscarePresetFileRef.current?.click()}
                            >
                              <Upload className="h-3 w-3" />
                            </Button>
                          </div>
                          <div className="grid grid-cols-2 gap-2">
                            <label className="min-w-0 space-y-1 text-xs">
                              <span>Hold (s)</span>
                              <Input
                                type="number"
                                min={0}
                                max={60}
                                step={0.1}
                                value={jumpscarePresetHold}
                                onChange={(event) => setJumpscarePresetHold(event.target.value)}
                                placeholder={String(pointPricing?.obs_rewards.jumpscare_hold_seconds ?? "")}
                                aria-label="Jumpscare hold seconds"
                              />
                            </label>
                            <label className="min-w-0 space-y-1 text-xs">
                              <span>Fade (s)</span>
                              <Input
                                type="number"
                                min={0}
                                max={30}
                                step={0.1}
                                value={jumpscarePresetFade}
                                onChange={(event) => setJumpscarePresetFade(event.target.value)}
                                placeholder={String(pointPricing?.obs_rewards.jumpscare_fade_seconds ?? "")}
                                aria-label="Jumpscare fade seconds"
                              />
                            </label>
                            <label className="col-span-2 min-w-0 space-y-1 text-xs">
                              <span>Use price</span>
                              <Input
                                type="number"
                                min={0}
                                step={1}
                                value={jumpscarePresetUsePrice}
                                onChange={(event) => setJumpscarePresetUsePrice(event.target.value)}
                                placeholder={String(pointPricing?.obs_rewards.prices.jumpscare_preset ?? "")}
                                aria-label="Jumpscare use price"
                              />
                            </label>
                          </div>
                          {jumpscarePresetFile && (
                            <div className="flex w-full min-w-0 max-w-full items-center gap-2 text-xs">
                              <p className="min-w-0 flex-1 truncate text-muted-foreground">{jumpscarePresetFile.name}</p>
                              <Button
                                type="button"
                                variant="outline"
                                size="sm"
                                className="h-7 shrink-0 px-2 sm:h-8"
                                onClick={() => setJumpscarePresetFile(null)}
                              >
                                Clear file
                              </Button>
                            </div>
                          )}
                          <div className="pt-2">
                            <Button
                              type="submit"
                              className="w-full"
                              disabled={jumpscarePresetSaving || !jumpscarePresetName.trim()}
                            >
                              {jumpscarePresetSaving ? "Adding..." : "Add jumpscare"}
                            </Button>
                          </div>
                          {jumpscarePresetError && (
                            <p role="alert" className="text-sm text-destructive">{jumpscarePresetError}</p>
                          )}
                        </form>
                      </details>
                      <section className="min-w-0 space-y-2 rounded-md border p-3">
                        <h3 className="text-sm font-semibold">Manage existing jumpscares</h3>
                        {jumpscarePresetLoading && (
                          <p className="text-xs text-muted-foreground">Loading jumpscares…</p>
                        )}
                        {!jumpscarePresetLoading && jumpscarePresets.length === 0 && (
                          <p className="text-xs text-muted-foreground">No jumpscares available.</p>
                        )}
                        <form
                          className="flex items-end gap-2"
                          onSubmit={(event) => {
                            event.preventDefault()
                            const lookup = jumpscarePresetLookup.trim().toLocaleLowerCase()
                            const match = jumpscarePresets.find((preset) =>
                              preset.name.trim().toLocaleLowerCase() === lookup)
                            setSelectedJumpscarePresetName(match?.name ?? null)
                            setJumpscarePresetEditName(match?.name ?? "")
                            setJumpscarePresetEditHold(match ? String(match.hold_seconds) : "")
                            setJumpscarePresetEditFade(match ? String(match.fade_seconds) : "")
                            setJumpscarePresetEditUsePrice(match?.use_price_exception ? String(match.use_price) : "")
                            setJumpscarePresetEditUrl("")
                            setJumpscarePresetEditFile(null)
                            setJumpscarePresetManageError(match ? "" : "No jumpscare found with that name.")
                          }}
                        >
                          <label className="min-w-0 flex-1 space-y-1 text-xs">
                            <span>Find jumpscare by name</span>
                            <Input
                              value={jumpscarePresetLookup}
                              onChange={(event) => {
                                setJumpscarePresetLookup(event.target.value)
                                setSelectedJumpscarePresetName(null)
                              }}
                              placeholder="Jumpscare Name"
                              aria-label="Find jumpscare by name"
                            />
                          </label>
                          <Button type="submit" disabled={jumpscarePresetLoading || jumpscarePresetSaving}>Load</Button>
                        </form>
                        {(() => {
                          const selectedPreset = jumpscarePresets.find(
                            (preset) => preset.name === selectedJumpscarePresetName,
                          )
                          if (!selectedPreset) return null
                          return (
                            <div key={selectedPreset.name} className="space-y-2 border-t pt-3">
                              <div className="flex items-end gap-2">
                                <img src={selectedPreset.url} alt="" className="h-12 w-12 rounded object-cover" />
                                <label className="min-w-0 flex-1 space-y-1 text-xs">
                                  <span>Jumpscare name</span>
                                  <Input
                                    value={jumpscarePresetEditName}
                                    onChange={(event) => setJumpscarePresetEditName(event.target.value)}
                                    maxLength={80}
                                    placeholder="Jumpscare Name"
                                    aria-label="Edit jumpscare name"
                                  />
                                </label>
                              </div>
                              <div className="flex min-w-0 items-end gap-2">
                                <label className="min-w-0 flex-1 space-y-1 text-xs">
                                  <span>File URL</span>
                                  <Input
                                    type="url"
                                    aria-label="Replacement jumpscare file URL"
                                    value={jumpscarePresetEditUrl}
                                    onChange={(event) => {
                                      setJumpscarePresetEditUrl(event.target.value)
                                      if (event.target.value) {
                                        setJumpscarePresetEditFile(null)
                                        if (jumpscarePresetEditFileRef.current) jumpscarePresetEditFileRef.current.value = ""
                                      }
                                    }}
                                    placeholder="URL..."
                                    className="h-7 w-full min-w-0 sm:h-8"
                                  />
                                </label>
                                <Input
                                  ref={jumpscarePresetEditFileRef}
                                  type="file"
                                  accept="image/jpeg,image/png,image/gif,image/webp,image/bmp"
                                  aria-label="Replacement jumpscare image file"
                                  className="hidden"
                                  onChange={(event) => {
                                    const file = event.currentTarget.files?.[0] ?? null
                                    event.currentTarget.value = ""
                                    setJumpscarePresetEditFile(file)
                                    if (file) setJumpscarePresetEditUrl("")
                                  }}
                                />
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="icon"
                                  aria-label="Choose replacement jumpscare image file"
                                  className="h-7 w-7 bg-transparent sm:h-8 sm:w-8"
                                  onClick={() => jumpscarePresetEditFileRef.current?.click()}
                                >
                                  <Upload className="h-3 w-3" />
                                </Button>
                              </div>
                              <div className="grid grid-cols-2 gap-2">
                                <label className="min-w-0 space-y-1 text-xs">
                                  <span>Hold (s)</span>
                                  <Input
                                    type="number"
                                    min={0}
                                    max={60}
                                    step={0.1}
                                    value={jumpscarePresetEditHold}
                                    onChange={(event) => setJumpscarePresetEditHold(event.target.value)}
                                    placeholder={String(pointPricing?.obs_rewards.jumpscare_hold_seconds ?? "")}
                                    aria-label="Edit jumpscare hold seconds"
                                  />
                                </label>
                                <label className="min-w-0 space-y-1 text-xs">
                                  <span>Fade (s)</span>
                                  <Input
                                    type="number"
                                    min={0}
                                    max={30}
                                    step={0.1}
                                    value={jumpscarePresetEditFade}
                                    onChange={(event) => setJumpscarePresetEditFade(event.target.value)}
                                    placeholder={String(pointPricing?.obs_rewards.jumpscare_fade_seconds ?? "")}
                                    aria-label="Edit jumpscare fade seconds"
                                  />
                                </label>
                                <label className="col-span-2 min-w-0 space-y-1 text-xs">
                                  <span>Use price</span>
                                  <Input
                                    type="number"
                                    min={0}
                                    step={1}
                                    value={jumpscarePresetEditUsePrice}
                                    onChange={(event) => setJumpscarePresetEditUsePrice(event.target.value)}
                                    placeholder={String(pointPricing?.obs_rewards.prices.jumpscare_preset ?? "")}
                                    aria-label="Edit jumpscare use price"
                                  />
                                </label>
                              </div>
                              {jumpscarePresetEditFile && (
                                <div className="flex w-full min-w-0 max-w-full items-center gap-2 text-xs">
                                  <p className="min-w-0 flex-1 truncate text-muted-foreground">
                                    {jumpscarePresetEditFile.name}
                                  </p>
                                  <Button
                                    type="button"
                                    variant="outline"
                                    size="sm"
                                    className="h-7 shrink-0 px-2 sm:h-8"
                                    onClick={() => setJumpscarePresetEditFile(null)}
                                  >
                                    Clear file
                                  </Button>
                                </div>
                              )}
                              <div className="grid grid-cols-2 gap-2 pt-2">
                                <Button
                                  type="button"
                                  variant="outline"
                                  className="w-full"
                                  disabled={jumpscarePresetSaving || !jumpscarePresetEditName.trim()}
                                  onClick={() => void updateJumpscarePreset(selectedPreset)}
                                >
                                  Save changes
                                </Button>
                                <Button
                                  type="button"
                                  variant="destructive"
                                  className="w-full"
                                  disabled={jumpscarePresetSaving}
                                  onClick={() => void removeJumpscarePreset(selectedPreset)}
                                >
                                  Remove
                                </Button>
                              </div>
                            </div>
                          )
                        })()}
                        {jumpscarePresetManageError && (
                          <p role="alert" className="text-sm text-destructive">{jumpscarePresetManageError}</p>
                        )}
                      </section>
                      {jumpscarePresetNotice && (
                        <p role="status" className="text-sm text-muted-foreground">{jumpscarePresetNotice}</p>
                      )}
                    </TabsContent>
                  )}
                  {permission("admin_console") && (
                    <TabsContent value="running-memes" className="mt-0 flex flex-col gap-4 landscape:flex-1 landscape:min-h-0 landscape:overflow-y-auto landscape:scrollbar-outset">
                      <section className="order-last space-y-3 rounded-md border p-3">
                        <h3 className="text-sm font-semibold">Speed modifier</h3>
                        <Input
                          aria-label="Running meme speed modifier"
                          type="number"
                          min={0}
                          max={10}
                          step={0.1}
                          disabled={runningMemeSpeedLoading || runningMemeSpeedSaving}
                          value={runningMemeSpeedModifier}
                          onChange={(event) => setRunningMemeSpeedModifier(event.target.value)}
                          onBlur={(event) => {
                            const value = Number(event.currentTarget.value)
                            if (Number.isFinite(value)) setRunningMemeSpeedModifier(value.toFixed(1))
                          }}
                        />
                        <Button
                          type="button"
                          variant="outline"
                          className="w-full"
                          disabled={runningMemeSpeedLoading || runningMemeSpeedSaving}
                          onClick={() => void saveRunningMemeSpeedSettings()}
                        >
                          {runningMemeSpeedSaving ? "Saving..." : "Save speed modifier"}
                        </Button>
                        {runningMemeSpeedNotice && (
                          <p role="status" className="text-sm text-muted-foreground">
                            {runningMemeSpeedNotice}
                          </p>
                        )}
                      </section>
                      <details className="rounded-md border">
                        <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">Upload running meme</summary>
                        <form
                          className="space-y-2 px-3 pb-3"
                          onSubmit={(event) => {
                            event.preventDefault()
                            void createRunningMeme()
                          }}
                        >
                          <label className="block space-y-1 text-xs">
                            <span>Running meme name</span>
                            <Input
                              value={runningMemeDisplayName}
                              onChange={(event) => setRunningMemeDisplayName(event.target.value)}
                              maxLength={80}
                              placeholder="Running meme name"
                              aria-label="Running meme name"
                              required
                            />
                          </label>
                          <div className="grid grid-cols-2 gap-2">
                            <label className="block space-y-1 text-xs">
                              <span>Purchase price</span>
                              <Input
                                type="number"
                                min={-1}
                                step={1}
                                value={runningMemePurchasePrice}
                                onChange={(event) => setRunningMemePurchasePrice(event.target.value)}
                                placeholder={String(pointPricing?.catalog.running_meme.purchase_default ?? "")}
                                aria-label="Running meme purchase price"
                              />
                            </label>
                            <label className="block space-y-1 text-xs">
                              <span>Use price</span>
                              <Input
                                type="number"
                                min={0}
                                step={1}
                                value={runningMemeUsePrice}
                                onChange={(event) => setRunningMemeUsePrice(event.target.value)}
                                placeholder={String(pointPricing?.catalog.running_meme.use_default ?? "")}
                                aria-label="Running meme use price"
                              />
                            </label>
                          </div>
                          <div className="space-y-1">
                            <div className="flex items-end gap-2">
                              <label className="min-w-0 flex-1 space-y-1 text-xs">
                                <span>File URL</span>
                                <Input
                                  type="url"
                                  value={runningMemeUrl}
                                  onChange={(event) => {
                                    setRunningMemeUrl(event.target.value)
                                    if (event.target.value) setRunningMemeFile(null)
                                  }}
                                  placeholder="URL..."
                                  className="h-7 w-full sm:h-8"
                                  aria-label="Running meme file URL"
                                />
                              </label>
                              <div className="relative">
                                <Input
                                  ref={runningMemeFileInputRef}
                                  type="file"
                                  accept=".jpg,.jpeg,.png,.gif,image/jpeg,image/png,image/gif"
                                  onChange={(event) => {
                                    const file = event.target.files?.[0] ?? null
                                    event.currentTarget.value = ""
                                    setRunningMemeFile(file)
                                    if (file) setRunningMemeUrl("")
                                  }}
                                  className="hidden"
                                  id="admin-running-meme-file"
                                  aria-label="Running meme image file"
                                />
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="icon"
                                  className="h-7 w-7 bg-transparent sm:h-8 sm:w-8"
                                  asChild
                                >
                                  <label htmlFor="admin-running-meme-file" className="flex cursor-pointer items-center justify-center">
                                    <Upload className="h-3 w-3" />
                                  </label>
                                </Button>
                              </div>
                            </div>
                            {runningMemeFile && (
                              <div className="flex min-w-0 items-center gap-2 text-xs">
                                <p className="min-w-0 flex-1 truncate text-muted-foreground">{runningMemeFile.name}</p>
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="sm"
                                  className="h-7 shrink-0 px-2 sm:h-8"
                                  onClick={() => {
                                    setRunningMemeFile(null)
                                    if (runningMemeFileInputRef.current) runningMemeFileInputRef.current.value = ""
                                  }}
                                >
                                  Clear file
                                </Button>
                              </div>
                            )}
                          </div>
                          <Button
                            type="submit"
                            disabled={runningMemeSaving || (!runningMemeFile && !runningMemeUrl.trim()) || !runningMemeDisplayName.trim() || !pointPricing}
                            className="w-full"
                          >
                            {runningMemeSaving ? "Uploading..." : "Upload running meme"}
                          </Button>
                        </form>
                      </details>

                      <section className="space-y-2 rounded-md border p-3">
                        <h3 className="text-sm font-semibold">Manage existing running memes</h3>
                        {runningMemeLoading && <p className="text-xs text-muted-foreground">Loading...</p>}
                        {!runningMemeLoading && runningMemePositions.length === 0 && (
                          <p className="text-xs text-muted-foreground">No running memes yet.</p>
                        )}
                        <form
                          className="flex items-end gap-2"
                          onSubmit={(event) => {
                            event.preventDefault()
                            const lookup = runningMemeLookup.trim().toLocaleLowerCase()
                            const match = runningMemePositions.find((item) =>
                              [item.display_name, item.filename].some((value) => value.trim().toLocaleLowerCase() === lookup),
                            )
                            setSelectedRunningMemeId(match?.id ?? null)
                            if (match) {
                              setRunningMemePositionDrafts((current) => ({
                                ...current,
                                [match.id]: {
                                  ...current[match.id],
                                  display_name: match.display_name,
                                  purchase_price: pointPricing?.catalog.running_meme.purchase_items[match.id] === undefined
                                    ? ""
                                    : String(pointPricing.catalog.running_meme.purchase_items[match.id]),
                                  use_price: pointPricing?.catalog.running_meme.use_items[match.id] === undefined
                                    ? ""
                                    : String(pointPricing.catalog.running_meme.use_items[match.id]),
                                },
                              }))
                              setRunningMemeError("")
                            } else {
                              setRunningMemeError("No running meme found with that name.")
                            }
                          }}
                        >
                          <label className="min-w-0 flex-1 space-y-1 text-xs">
                            <span>Find running meme by name</span>
                            <Input
                              value={runningMemeLookup}
                              onChange={(event) => {
                                setRunningMemeLookup(event.target.value)
                                setSelectedRunningMemeId(null)
                              }}
                              placeholder="Running meme name"
                              aria-label="Find running meme by name"
                            />
                          </label>
                          <Button type="submit" disabled={runningMemeLoading || pricingLoading || !pointPricing}>Load</Button>
                        </form>
                        {selectedRunningMemeId && (() => {
                          const meme = runningMemePositions.find((item) => item.id === selectedRunningMemeId)
                          if (!meme) return null
                          const draft = runningMemePositionDrafts[meme.id] ?? {
                            display_name: meme.display_name,
                            purchase_price: "",
                            use_price: "",
                          }
                          return (
                            <form
                              className="space-y-2 border-t pt-3"
                              onSubmit={(event) => {
                                event.preventDefault()
                                void saveRunningMemePosition(meme)
                              }}
                            >
                              <div className="flex items-center gap-2">
                                {meme.url && <img src={meme.url} alt="" className="h-8 w-8 rounded-sm object-fill" />}
                                <span className="min-w-0 flex-1 truncate text-xs">{meme.filename}</span>
                              </div>
                              <label className="block space-y-1 text-xs">
                                <span>Running meme name</span>
                                <Input
                                  value={draft.display_name}
                                  onChange={(event) => updateRunningMemePositionDraft(meme.id, "display_name", event.target.value)}
                                  maxLength={80}
                                  placeholder="Running meme name"
                                  aria-label="Edit running meme name"
                                  required
                                />
                              </label>
                              <div className="grid grid-cols-2 gap-2">
                                <label className="block space-y-1 text-xs">
                                  <span>Purchase price</span>
                                  <Input
                                    type="number"
                                    min={-1}
                                    step={1}
                                    value={draft.purchase_price}
                                    onChange={(event) => updateRunningMemePositionDraft(meme.id, "purchase_price", event.target.value)}
                                    placeholder={String(pointPricing?.catalog.running_meme.purchase_default ?? "")}
                                    aria-label="Edit running meme purchase price"
                                  />
                                </label>
                                <label className="block space-y-1 text-xs">
                                  <span>Use price</span>
                                  <Input
                                    type="number"
                                    min={0}
                                    step={1}
                                    value={draft.use_price}
                                    onChange={(event) => updateRunningMemePositionDraft(meme.id, "use_price", event.target.value)}
                                    placeholder={String(pointPricing?.catalog.running_meme.use_default ?? "")}
                                    aria-label="Edit running meme use price"
                                  />
                                </label>
                              </div>
                              <div className="grid grid-cols-2 gap-2">
                                <Button
                                  type="submit"
                                  disabled={runningMemeSaving || !draft.display_name.trim() || !pointPricing}
                                >
                                  {runningMemeSaving ? "Saving..." : "Save changes"}
                                </Button>
                                <Button
                                  type="button"
                                  variant="destructive"
                                  disabled={runningMemeSaving}
                                  onClick={() => void removeRunningMemePosition(meme)}
                                >
                                  Remove
                                </Button>
                              </div>
                            </form>
                          )
                        })()}
                        {runningMemeError && <p role="alert" className="text-sm text-destructive">{runningMemeError}</p>}
                        {runningMemeNotice && <p role="status" className="text-sm text-muted-foreground">{runningMemeNotice}</p>}
                      </section>
                    </TabsContent>
                  )}
                  {permission("admin_console") && (
                    <TabsContent value="soundboard" className="mt-0 landscape:flex-1 landscape:min-h-0 landscape:overflow-y-auto landscape:scrollbar-outset">
                      {renderAdminAssetManagement("sound")}
                    </TabsContent>
                  )}
                  {permission("admin_console") && (
                    <TabsContent value="emoji" className="mt-0 landscape:flex-1 landscape:min-h-0 landscape:overflow-y-auto landscape:scrollbar-outset">
                      {renderAdminAssetManagement("emoji")}
                    </TabsContent>
                  )}
                  {permission("admin_console") && (
                    <TabsContent value="themes" className="mt-0 space-y-4 landscape:flex-1 landscape:min-h-0 landscape:overflow-y-auto landscape:scrollbar-outset">
                      <details
                        className="rounded-md border"
                        onToggle={(event) => {
                          if (!event.currentTarget.open) clearAdminThemePreview()
                        }}
                      >
                        <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">Upload theme</summary>
                        <form className="space-y-2 px-3 pb-3" onSubmit={(event) => void createAdminTheme(event)}>
                          <label className="block space-y-1 text-xs">
                            <span>Theme name</span>
                            <Input
                              value={adminThemeName}
                              onChange={(event) => setAdminThemeName(event.target.value)}
                              maxLength={80}
                              placeholder="Theme Name"
                              required
                              aria-label="Theme name"
                            />
                          </label>
                          <div className="grid grid-cols-3 gap-2">
                            <label className="block space-y-1 text-xs">
                              <span>Background</span>
                              <Input
                                type="color"
                                value={adminThemePrimary}
                                onChange={(event) => setAdminThemePrimary(event.target.value)}
                                aria-label="Theme background color"
                                className="h-9 p-1"
                              />
                            </label>
                            <label className="block space-y-1 text-xs">
                              <span>Panels</span>
                              <Input
                                type="color"
                                value={adminThemePanel}
                                onChange={(event) => setAdminThemePanel(event.target.value)}
                                aria-label="Theme panel color"
                                className="h-9 p-1"
                              />
                            </label>
                            <label className="block space-y-1 text-xs">
                              <span>Accents</span>
                              <Input
                                type="color"
                                value={adminThemeAccent}
                                onChange={(event) => setAdminThemeAccent(event.target.value)}
                                aria-label="Theme accent color"
                                className="h-9 p-1"
                              />
                            </label>
                          </div>
                          <div className="space-y-1">
                            <div className="flex items-end gap-2">
                              <label className="min-w-0 flex-1 space-y-1 text-xs">
                                <span>Background image URL</span>
                                <Input
                                  type="url"
                                  value={adminThemeBackgroundUrl}
                                  onChange={(event) => {
                                    setAdminThemeBackgroundUrl(event.target.value)
                                    if (event.target.value) {
                                      setAdminThemeBackgroundFile(null)
                                      if (adminThemeBackgroundInputRef.current) {
                                        adminThemeBackgroundInputRef.current.value = ""
                                      }
                                    }
                                  }}
                                  placeholder="URL..."
                                  className="h-7 w-full sm:h-8"
                                  aria-label="Theme background image URL"
                                />
                              </label>
                              <div className="relative">
                                <Input
                                  type="file"
                                  accept=".jpg,.jpeg,.png,image/jpeg,image/png"
                                  ref={adminThemeBackgroundInputRef}
                                  onChange={(event) => {
                                    const file = event.target.files?.[0] ?? null
                                    event.currentTarget.value = ""
                                    setAdminThemeBackgroundFile(file)
                                    if (file) setAdminThemeBackgroundUrl("")
                                  }}
                                  className="hidden"
                                  id="admin-theme-background-file"
                                  aria-label="Theme background image file"
                                />
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="icon"
                                  className="h-7 w-7 bg-transparent sm:h-8 sm:w-8"
                                  asChild
                                >
                                  <label htmlFor="admin-theme-background-file" className="flex cursor-pointer items-center justify-center">
                                    <Upload className="h-3 w-3" />
                                  </label>
                                </Button>
                              </div>
                            </div>
                            {adminThemeBackgroundFile && (
                              <div className="flex min-w-0 items-center gap-2 text-xs">
                                <p className="min-w-0 flex-1 truncate text-muted-foreground">{adminThemeBackgroundFile.name}</p>
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="sm"
                                  className="h-7 shrink-0 px-2 sm:h-8"
                                  onClick={() => {
                                    setAdminThemeBackgroundFile(null)
                                    if (adminThemeBackgroundInputRef.current) {
                                      adminThemeBackgroundInputRef.current.value = ""
                                    }
                                    clearAdminThemePreview()
                                  }}
                                >
                                  Clear file
                                </Button>
                              </div>
                            )}
                          </div>
                          {(adminThemeBackgroundFile || adminThemeBackgroundUrl.trim()) && (
                            <Button
                              type="button"
                              variant="outline"
                              className="w-full"
                              onClick={() => {
                                setAdminThemeBackgroundFile(null)
                                setAdminThemeBackgroundUrl("")
                                if (adminThemeBackgroundInputRef.current) {
                                  adminThemeBackgroundInputRef.current.value = ""
                                }
                                clearAdminThemePreview()
                              }}
                            >
                              Remove background
                            </Button>
                          )}
                          {(adminThemeBackgroundFile || adminThemeBackgroundUrl.trim()) && (
                            <label className="block space-y-1 text-xs">
                              <span>Background opacity</span>
                              <Input
                                type="number"
                                min={0}
                                max={1}
                                step={0.05}
                                value={adminThemeBackgroundOpacity}
                                onChange={(event) => setAdminThemeBackgroundOpacity(event.target.value)}
                                placeholder="0.2"
                                aria-label="Theme background opacity"
                              />
                            </label>
                          )}
                          <label className="block space-y-1 text-xs">
                            <span>Price</span>
                            <Input
                              type="number"
                              min={-1}
                              step={1}
                              value={adminThemePrice}
                              onChange={(event) => setAdminThemePrice(event.target.value)}
                              placeholder={String(pointPricing?.catalog.theme.default ?? "")}
                              aria-label="Theme price"
                            />
                          </label>
                          <div className="space-y-2 pt-2">
                            <div className="grid grid-cols-2 gap-2">
                              <Button type="button" variant="outline" className="w-full" onClick={() => void previewAdminTheme()}>
                                Preview
                              </Button>
                              <Button type="button" variant="outline" className="w-full" onClick={clearAdminThemePreview}>
                                Clear
                              </Button>
                            </div>
                            <Button type="submit" className="w-full" disabled={adminThemeSaving}>
                              {adminThemeSaving ? "Uploading..." : "Upload theme"}
                            </Button>
                          </div>
                          {adminThemeCreateError && <p role="alert" className="text-xs text-destructive">{adminThemeCreateError}</p>}
                          {adminThemeCreateNotice && <p role="status" className="text-xs text-muted-foreground">{adminThemeCreateNotice}</p>}
                        </form>
                      </details>
                      <section className="space-y-2 rounded-md border p-3">
                        <h3 className="text-sm font-semibold">Manage existing themes</h3>
                        <form
                          className="flex items-end gap-2"
                          onSubmit={(event) => {
                            event.preventDefault()
                            const match = adminThemes.find((themeOption) =>
                              themeOption.name.trim().toLocaleLowerCase() === adminThemeLookup.trim().toLocaleLowerCase(),
                            )
                            setSelectedAdminThemeId(match?.asset_id ?? null)
                            setAdminThemeManageError(match ? "" : "No theme found with that name.")
                            if (match) {
                              setAdminThemeDrafts((current) => ({
                                ...current,
                                [match.asset_id]: {
                                  name: match.name,
                                  primary_color: match.primary_color,
                                  panel_color: match.panel_color,
                                  accent_color: match.accent_color,
                                  price: match.price_overridden ? String(match.price) : "",
                                  background_url: "",
                                  background_opacity: String(match.background_opacity),
                                  background_file: null,
                                  remove_background: false,
                                },
                              }))
                            }
                          }}
                        >
                          <label className="min-w-0 flex-1 space-y-1 text-xs">
                            <span>Find theme by name</span>
                            <Input
                              value={adminThemeLookup}
                              onChange={(event) => {
                                setAdminThemeLookup(event.target.value)
                                setSelectedAdminThemeId(null)
                              }}
                              placeholder="Theme name"
                              aria-label="Find theme by name"
                            />
                          </label>
                          <Button type="submit">Load</Button>
                        </form>
                        {selectedAdminThemeId && !adminThemes.find((item) => item.asset_id === selectedAdminThemeId) && (
                          <p className="text-xs text-muted-foreground">No themes available.</p>
                        )}
                        {selectedAdminThemeId && adminThemeDrafts[selectedAdminThemeId] && (() => {
                          const themeOption = adminThemes.find((item) => item.asset_id === selectedAdminThemeId)
                          const draft = adminThemeDrafts[selectedAdminThemeId]
                          if (!themeOption) return null
                          return (
                            <form
                              className="space-y-2 border-t pt-3"
                              onSubmit={(event) => {
                                event.preventDefault()
                                void saveAdminTheme(themeOption)
                              }}
                            >
                              <div className="flex items-center gap-2">
                                {renderThemeSwatch(themeOption, "h-8 w-8", "rounded-sm border")}
                                <span className="min-w-0 flex-1 truncate text-xs">{themeOption.name}</span>
                              </div>
                              <label className="block space-y-1 text-xs">
                                <span>Theme name</span>
                                <Input
                                  value={draft.name}
                                  onChange={(event) => setAdminThemeDrafts((current) => ({
                                    ...current,
                                    [themeOption.asset_id]: { ...draft, name: event.target.value },
                                  }))}
                                  maxLength={80}
                                  placeholder="Theme Name"
                                  required
                                  aria-label="Edit theme name"
                                />
                              </label>
                              <div className="grid grid-cols-3 gap-2">
                                <label className="block space-y-1 text-xs">
                                  <span>Background</span>
                                  <Input
                                    type="color"
                                    value={draft.primary_color}
                                    onChange={(event) => setAdminThemeDrafts((current) => ({
                                      ...current,
                                      [themeOption.asset_id]: { ...draft, primary_color: event.target.value },
                                    }))}
                                    aria-label="Edit theme background color"
                                    className="h-9 p-1"
                                  />
                                </label>
                                <label className="block space-y-1 text-xs">
                                  <span>Panels</span>
                                  <Input
                                    type="color"
                                    value={draft.panel_color}
                                    onChange={(event) => setAdminThemeDrafts((current) => ({
                                      ...current,
                                      [themeOption.asset_id]: { ...draft, panel_color: event.target.value },
                                    }))}
                                    aria-label="Edit theme panel color"
                                    className="h-9 p-1"
                                  />
                                </label>
                                <label className="block space-y-1 text-xs">
                                  <span>Accents</span>
                                  <Input
                                    type="color"
                                    value={draft.accent_color}
                                    onChange={(event) => setAdminThemeDrafts((current) => ({
                                      ...current,
                                      [themeOption.asset_id]: { ...draft, accent_color: event.target.value },
                                    }))}
                                    aria-label="Edit theme accent color"
                                    className="h-9 p-1"
                                  />
                                </label>
                              </div>
                              {!themeOption.is_standard && (
                                <label className="block space-y-1 text-xs">
                                  <span>Price</span>
                                  <Input
                                    type="number"
                                    min={-1}
                                    step={1}
                                    value={draft.price}
                                    placeholder={String(pointPricing?.catalog.theme.default ?? "")}
                                    onChange={(event) => setAdminThemeDrafts((current) => ({
                                      ...current,
                                      [themeOption.asset_id]: { ...draft, price: event.target.value },
                                    }))}
                                    aria-label="Edit theme price"
                                  />
                                </label>
                              )}
                              <div className="space-y-1">
                                <div className="flex items-end gap-2">
                                  <label className="min-w-0 flex-1 space-y-1 text-xs">
                                    <span>Background image URL</span>
                                    <Input
                                      type="url"
                                      value={draft.background_url}
                                      onChange={(event) => setAdminThemeDrafts((current) => ({
                                        ...current,
                                        [themeOption.asset_id]: {
                                          ...draft,
                                          background_url: event.target.value,
                                          ...(event.target.value ? { background_file: null } : {}),
                                          ...(event.target.value ? { remove_background: false } : {}),
                                        },
                                      }))}
                                      placeholder="URL..."
                                      className="h-7 w-full sm:h-8"
                                      aria-label="Edit theme background URL"
                                    />
                                  </label>
                                  <div className="relative">
                                    <Input
                                      type="file"
                                      accept=".jpg,.jpeg,.png,image/jpeg,image/png"
                                      onChange={(event) => {
                                        const file = event.target.files?.[0] ?? null
                                        event.currentTarget.value = ""
                                        setAdminThemeDrafts((current) => ({
                                          ...current,
                                          [themeOption.asset_id]: {
                                            ...draft,
                                            background_file: file,
                                            ...(file ? { background_url: "" } : {}),
                                            ...(file ? { remove_background: false } : {}),
                                          },
                                        }))
                                      }}
                                      className="hidden"
                                      id={`admin-theme-background-file-${themeOption.asset_id}`}
                                      aria-label="Edit theme background upload"
                                    />
                                    <Button
                                      type="button"
                                      variant="outline"
                                      size="icon"
                                      className="h-7 w-7 bg-transparent sm:h-8 sm:w-8"
                                      asChild
                                    >
                                      <label
                                        htmlFor={`admin-theme-background-file-${themeOption.asset_id}`}
                                        className="flex cursor-pointer items-center justify-center"
                                      >
                                        <Upload className="h-3 w-3" />
                                      </label>
                                    </Button>
                                  </div>
                                </div>
                                {draft.background_file && (
                                  <div className="flex min-w-0 items-center gap-2 text-xs">
                                    <p className="min-w-0 flex-1 truncate text-muted-foreground">{draft.background_file.name}</p>
                                    <Button
                                      type="button"
                                      variant="outline"
                                      size="sm"
                                      className="h-7 shrink-0 px-2 sm:h-8"
                                      onClick={() => setAdminThemeDrafts((current) => ({
                                        ...current,
                                        [themeOption.asset_id]: { ...draft, background_file: null },
                                      }))}
                                    >
                                      Clear file
                                    </Button>
                                  </div>
                                )}
                              </div>
                              {themeOption.background_image_exists && (
                                <label className="flex items-center gap-2 text-xs">
                                  <input
                                    type="checkbox"
                                    checked={draft.remove_background}
                                    onChange={(event) => setAdminThemeDrafts((current) => ({
                                      ...current,
                                      [themeOption.asset_id]: { ...draft, remove_background: event.target.checked },
                                    }))}
                                  />
                                  Remove background
                                </label>
                              )}
                              {(themeOption.background_image_exists || draft.background_file || draft.background_url.trim()) && (
                                <label className="block space-y-1 text-xs">
                                  <span>Background opacity</span>
                                  <Input
                                    type="number"
                                    min={0}
                                    max={1}
                                    step={0.05}
                                    value={draft.background_opacity}
                                    onChange={(event) => setAdminThemeDrafts((current) => ({
                                      ...current,
                                      [themeOption.asset_id]: { ...draft, background_opacity: event.target.value },
                                    }))}
                                    aria-label="Edit theme background opacity"
                                  />
                                </label>
                              )}
                              <div className="space-y-2 pt-2">
                                <div className="grid grid-cols-2 gap-2">
                                  <Button
                                    type="button"
                                    variant="outline"
                                    className="w-full"
                                    onClick={() => void previewManagedAdminTheme(themeOption, draft)}
                                  >
                                    Preview
                                  </Button>
                                  <Button
                                    type="button"
                                    variant="outline"
                                    className="w-full"
                                    onClick={clearAdminThemePreview}
                                  >
                                    Clear
                                  </Button>
                                </div>
                                <div className="grid grid-cols-2 gap-2">
                                  <Button
                                    type="button"
                                    variant="outline"
                                    className="w-full"
                                    disabled={adminThemeSaving}
                                    onClick={() => void saveAdminTheme(themeOption)}
                                  >
                                    {adminThemeSaving ? "Saving..." : "Save changes"}
                                  </Button>
                                  <Button
                                    type="button"
                                    variant="destructive"
                                    className="w-full"
                                    disabled={adminThemeSaving}
                                    onClick={() => void removeAdminTheme(themeOption)}
                                  >
                                    Remove
                                  </Button>
                                </div>
                              </div>
                            </form>
                          )
                        })()}
                        {adminThemeManageError && <p role="alert" className="text-sm text-destructive">{adminThemeManageError}</p>}
                        {adminThemeManageNotice && <p role="status" className="text-sm text-muted-foreground">{adminThemeManageNotice}</p>}
                      </section>
                    </TabsContent>
                  )}
                  {permission("admin_console") && (
                    <TabsContent value="badges" className="mt-0 space-y-4 landscape:flex-1 landscape:min-h-0 landscape:overflow-y-auto landscape:scrollbar-outset">
                      <details className="rounded-md border">
                        <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">Upload badge</summary>
                        <form className="space-y-2 px-3 pb-3" onSubmit={(event) => void createAdminBadge(event)}>
                          <label className="block space-y-1 text-xs">
                            <span>Badge name</span>
                            <Input
                              value={adminBadgeName}
                              onChange={(event) => setAdminBadgeName(event.target.value)}
                              maxLength={120}
                              placeholder="Badge Name"
                              aria-label="Badge name"
                              required
                            />
                          </label>
                          <div className="space-y-1">
                            <div className="flex items-end gap-2">
                              <label className="min-w-0 flex-1 space-y-1 text-xs">
                                <span>File URL</span>
                                <Input
                                  type="url"
                                  value={adminBadgeUrl}
                                  onChange={(event) => {
                                    setAdminBadgeUrl(event.target.value)
                                    if (event.target.value) setAdminBadgeFile(null)
                                  }}
                                  placeholder="URL..."
                                  className="h-7 w-full sm:h-8"
                                  aria-label="Badge file URL"
                                />
                              </label>
                              <div className="relative">
                                <Input
                                  type="file"
                                  accept=".jpg,.jpeg,.png,.gif,image/jpeg,image/png,image/gif"
                                  onChange={(event) => {
                                    const file = event.target.files?.[0] ?? null
                                    event.currentTarget.value = ""
                                    setAdminBadgeFile(file)
                                    if (file) setAdminBadgeUrl("")
                                  }}
                                  className="hidden"
                                  id="admin-badge-file"
                                  aria-label="Badge image file"
                                />
                                <Button type="button" variant="outline" size="icon" className="h-7 w-7 bg-transparent sm:h-8 sm:w-8" asChild>
                                  <label htmlFor="admin-badge-file" className="flex cursor-pointer items-center justify-center">
                                    <Upload className="h-3 w-3" />
                                  </label>
                                </Button>
                              </div>
                            </div>
                            {adminBadgeFile && (
                              <div className="flex min-w-0 items-center gap-2 text-xs">
                                <p className="min-w-0 flex-1 truncate text-muted-foreground">{adminBadgeFile.name}</p>
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="sm"
                                  className="h-7 shrink-0 px-2 sm:h-8"
                                  onClick={() => setAdminBadgeFile(null)}
                                >
                                  Clear file
                                </Button>
                              </div>
                            )}
                          </div>
                          <Button type="submit" className="w-full" disabled={adminBadgeSaving}>
                            {adminBadgeSaving ? "Uploading…" : "Upload badge"}
                          </Button>
                        </form>
                      </details>

                      <section ref={adminBadgeManageRef} className="space-y-2 rounded-md border p-3">
                        <h3 className="text-sm font-semibold">Manage existing badges</h3>
                        {adminBadgeError && <p role="alert" className="text-sm text-destructive">{adminBadgeError}</p>}
                        {adminBadgeNotice && <p role="status" className="text-sm text-muted-foreground">{adminBadgeNotice}</p>}
                        <form
                          className="flex items-end gap-2"
                          onSubmit={(event) => {
                            event.preventDefault()
                            const match = adminBadges.find((badge) =>
                              badge.name.trim().toLocaleLowerCase() === adminBadgeLookup.trim().toLocaleLowerCase(),
                            )
                            setSelectedAdminBadgeId(match?.asset_id ?? null)
                            setAdminBadgeError(match ? "" : "No badge found with that name.")
                          }}
                        >
                          <label className="min-w-0 flex-1 space-y-1 text-xs">
                            <span>Find badge by name</span>
                            <Input
                              value={adminBadgeLookup}
                              onChange={(event) => {
                                setAdminBadgeLookup(event.target.value)
                                setSelectedAdminBadgeId(null)
                              }}
                              placeholder="Badge Name"
                              aria-label="Find badge by name"
                            />
                          </label>
                          <Button type="submit">Load</Button>
                        </form>
                        {!adminBadges.length && <p className="text-xs text-muted-foreground">No badges have been created.</p>}
                        {selectedAdminBadgeId && adminBadges.filter((badge) => badge.asset_id === selectedAdminBadgeId).map((badge) => (
                        <div key={badge.asset_id} className="space-y-2">
                          <div className="flex min-w-0 items-center gap-2 text-xs">
                            <img src={badge.url} alt="" className="h-8 w-8 shrink-0 object-contain" />
                            <span className="min-w-0 truncate text-muted-foreground">{badge.file}</span>
                          </div>
                          <div className="flex items-end gap-2">
                            <label className="min-w-0 flex-1 space-y-1 text-xs">
                              <span>Badge name</span>
                              <Input
                                value={adminBadgeDrafts[badge.asset_id]?.name ?? badge.name}
                                onChange={(event) => setAdminBadgeDrafts((current) => ({
                                  ...current,
                                  [badge.asset_id]: { name: event.target.value },
                                }))}
                                maxLength={120}
                                placeholder="Badge Name"
                                aria-label={`Edit ${badge.name} badge name`}
                              />
                            </label>
                          </div>
                          <div className="space-y-1">
                            <div className="flex items-end gap-2">
                              <label className="min-w-0 flex-1 space-y-1 text-xs">
                                <span>File URL</span>
                                <Input
                                  type="url"
                                  value={adminBadgeReplacementUrls[badge.asset_id] ?? ""}
                                  onChange={(event) => {
                                    setAdminBadgeReplacementUrls((current) => ({ ...current, [badge.asset_id]: event.target.value }))
                                    if (event.target.value) setAdminBadgeReplacementFiles((current) => ({ ...current, [badge.asset_id]: null }))
                                  }}
                                  placeholder="URL..."
                                  className="h-7 w-full sm:h-8"
                                  aria-label={`Replace ${badge.name} file URL`}
                                />
                              </label>
                              <div className="relative">
                                <Input
                                  type="file"
                                  accept=".jpg,.jpeg,.png,.gif,image/jpeg,image/png,image/gif"
                                  onChange={(event) => {
                                    const file = event.target.files?.[0] ?? null
                                    event.currentTarget.value = ""
                                    setAdminBadgeReplacementFiles((current) => ({ ...current, [badge.asset_id]: file }))
                                    if (file) setAdminBadgeReplacementUrls((current) => ({ ...current, [badge.asset_id]: "" }))
                                  }}
                                  className="hidden"
                                  id={`admin-badge-replacement-${badge.asset_id}`}
                                  aria-label={`Replace ${badge.name} image file`}
                                />
                                <Button type="button" variant="outline" size="icon" className="h-7 w-7 bg-transparent sm:h-8 sm:w-8" asChild>
                                  <label htmlFor={`admin-badge-replacement-${badge.asset_id}`} className="flex cursor-pointer items-center justify-center">
                                    <Upload className="h-3 w-3" />
                                  </label>
                                </Button>
                              </div>
                            </div>
                            {adminBadgeReplacementFiles[badge.asset_id] && (
                              <div className="flex min-w-0 items-center gap-2 text-xs">
                                <p className="min-w-0 flex-1 truncate text-muted-foreground">
                                  {adminBadgeReplacementFiles[badge.asset_id]?.name}
                                </p>
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="sm"
                                  className="h-7 shrink-0 px-2 sm:h-8"
                                  onClick={() => setAdminBadgeReplacementFiles((current) => ({
                                    ...current,
                                    [badge.asset_id]: null,
                                  }))}
                                >
                                  Clear file
                                </Button>
                              </div>
                            )}
                          </div>
                          <div className="grid grid-cols-2 gap-2">
                            <Button type="button" variant="outline" disabled={adminBadgeSaving} onClick={() => void saveAdminBadge(badge)}>
                              Save changes
                            </Button>
                            <Button
                              type="button"
                              variant="destructive"
                              disabled={adminBadgeSaving}
                              onClick={() => void removeAdminBadge(badge)}
                            >
                              Remove
                            </Button>
                          </div>
                          <Button
                            type="button"
                            variant="outline"
                            className="w-full"
                            disabled={adminBadgeGranting}
                            onClick={() => void grantBadgeOnline(badge)}
                          >
                            {adminBadgeGranting ? "Granting…" : "Grant to currently online users"}
                          </Button>
                        </div>
                        ))}
                      </section>
                      <details className="rounded-md border">
                        <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">
                          All badges ({adminBadges.length})
                        </summary>
                        <div className="max-h-64 overflow-y-auto overscroll-contain px-3 pb-3">
                          {adminBadges.length ? (
                            <ul className="divide-y">
                              {adminBadges.map((badge) => (
                                <li key={badge.asset_id} className="flex items-center gap-2 py-2">
                                  <img src={badge.url} alt="" className="h-8 w-8 shrink-0 object-contain" />
                                  <span className="min-w-0 flex-1 truncate text-sm">{badge.name}</span>
                                  <Button
                                    type="button"
                                    variant="outline"
                                    size="sm"
                                    onClick={() => {
                                      setAdminBadgeLookup(badge.name)
                                      setSelectedAdminBadgeId(badge.asset_id)
                                      setAdminBadgeError("")
                                      adminBadgeManageRef.current?.scrollIntoView({
                                        behavior: "smooth",
                                        block: "nearest",
                                      })
                                    }}
                                  >
                                    Edit
                                  </Button>
                                </li>
                              ))}
                            </ul>
                          ) : (
                            <p className="pt-1 text-xs text-muted-foreground">No badges have been created.</p>
                          )}
                        </div>
                      </details>
                    </TabsContent>
                  )}
                </Tabs>
              </CardContent>
            </Card>
          </div>
          )}

          {username && (!isAdmin || adminShowPointShop) && (
            <div className="relative z-10 order-4 md:order-4 landscape:order-2">
              <Card className="card-hover flex h-[780px] max-h-[120dvh] flex-col overflow-hidden md:h-[975px] landscape:h-[calc(100dvh_-_12rem)] landscape:min-h-[500px] landscape:max-h-none landscape:overflow-visible landscape:!transition-[transform,box-shadow]">
                <CardHeader className="pb-2 sm:pb-3 flex-shrink-0">
                  <CardTitle className="text-base sm:text-lg">Point Shop</CardTitle>
                  <CardDescription className="text-xs">Spend your points to unlock stuff</CardDescription>
                </CardHeader>
                <CardContent className="min-h-0 flex-1 overflow-hidden p-3 sm:p-6">
                  <Tabs
                    value={shopCategory}
                    onValueChange={(value) => setShopCategory(value as ShopCategory)}
                    className="flex h-full min-h-0 flex-col"
                  >
                    <TabsList data-columns="3" className="joined-tabs grid w-full grid-cols-6 grid-rows-2 mb-3 h-auto flex-shrink-0">
                      <TabsTrigger value="emoji" className="col-span-2 gap-1 text-[10px] sm:text-xs px-1">
                        <Smile className="h-3 w-3" /> Emoji
                      </TabsTrigger>
                      <TabsTrigger value="sound" className="col-span-2 gap-1 text-[10px] sm:text-xs px-1">
                        <Volume2 className="h-3 w-3" /> Sounds
                      </TabsTrigger>
                      <TabsTrigger value="running_meme" className="col-span-2 gap-1 text-[10px] sm:text-xs px-1">
                        <Footprints className="h-3 w-3" />
                        Run
                      </TabsTrigger>
                      <TabsTrigger value="theme" className="col-span-2 gap-1 text-[10px] sm:text-xs px-1">
                        <Palette className="h-3 w-3" /> Themes
                      </TabsTrigger>
                      <TabsTrigger value="button" className="col-span-2 gap-1 text-[10px] sm:text-xs px-1">
                        <MousePointerClick className="h-3 w-3" /> Button
                      </TabsTrigger>
                      <TabsTrigger value="add" className="col-span-2 gap-1 text-[10px] sm:text-xs px-1">
                        <Upload className="h-3 w-3" /> Add
                      </TabsTrigger>
                    </TabsList>
                    {(["emoji", "sound", "theme", "running_meme", "add", "button"] as const).map((category) => (
                      <TabsContent
                        key={category}
                        value={category}
                        className="mt-0 min-h-0 flex-1 overflow-hidden"
                      >
                        {category === "button" ? (
                          <div className="flex h-full flex-col items-center justify-center gap-8 p-2">
                            <button
                              type="button"
                              aria-label={buttonAlreadyPressed ? "Button pressed" : "Press the Button"}
                              aria-pressed={buttonAlreadyPressed}
                              className="button-reward w-full"
                              disabled={
                                buttonPressing
                                || shopLoading
                                || shopAssets.button_price === null
                                || shopAssets.button_price < 0
                                || currentPoints === null
                                || currentPoints < shopAssets.button_price
                                || buttonAlreadyPressed
                              }
                              onClick={() => void pressShopButton()}
                            >
                              <span className="button-reward-side" aria-hidden="true" />
                              <span className="button-reward-cap" aria-hidden="true" />
                            </button>
                            <p className="text-sm font-semibold">
                              {shopAssets.button_price === null
                                ? "Loading..."
                                : shopAssets.button_price === -1
                                  ? "Unavailable"
                                  : `${formatPoints(shopAssets.button_price)}❖`}
                            </p>
                          </div>
                        ) : category === "add" ? (
                          <ScrollArea className="h-full min-h-0 min-w-0 !me-0 [&>[data-radix-scroll-area-viewport]>div]:!block">
                            <div className="space-y-4">
                              {(["emoji", "sound"] as const).map((assetType) => {
                                const draft = proposalDrafts[assetType]
                                const prices = shopProposalPrices?.[assetType]
                                const normalizedName = draft.name.toLowerCase().replace(/[^a-z0-9]/g, "")
                                const regularPrice = prices
                                  ? prices.items[normalizedName] ?? prices.default
                                  : null
                                const submissionPrice = prices
                                  ? draft.exclusive ? prices.exclusive : regularPrice
                                  : null
                                const title = assetType === "emoji" ? "Upload emoji" : "Upload sound"
                                const submitLabel = assetType === "emoji" ? "Add emoji" : "Add sound"
                                const submitText = submissionPrice === null
                                  ? submitLabel
                                  : submissionPrice === -1
                                    ? `${submitLabel} · Unavailable`
                                    : `${submitLabel} · ${formatPoints(submissionPrice)}❖`
                                return (
                                  <form
                                    key={assetType}
                                    data-chaos-control-sizing
                                    className="space-y-2 rounded-md border p-3"
                                    autoComplete="off"
                                    onSubmit={(event) => void submitAssetProposal(event, assetType)}
                                  >
                                    <h3 className="text-sm font-semibold">{title}</h3>
                                    <Input
                                      value={draft.name}
                                      onChange={(event) => setProposalDrafts((current) => ({
                                        ...current,
                                        [assetType]: { ...current[assetType], name: event.target.value },
                                      }))}
                                      maxLength={120}
                                      placeholder={assetType === "emoji" ? "emojiname" : "Sound Name"}
                                      aria-label={assetType === "emoji" ? "Emoji name" : "Sound name"}
                                      required
                                    />
                                    {assetType === "sound" && (
                                      <Input
                                        type="text"
                                        inputMode="decimal"
                                        value={draft.loudness}
                                        onChange={(event) => setProposalDrafts((current) => ({
                                          ...current,
                                          sound: { ...current.sound, loudness: event.target.value },
                                        }))}
                                        placeholder="1.00"
                                        aria-label="New sound loudness"
                                      />
                                    )}
                                    <div className="space-y-1">
                                      <div className="flex gap-2">
                                        <Input
                                          type="url"
                                          value={draft.sourceUrl}
                                          placeholder="URL..."
                                          onChange={(event) => {
                                            setProposalDrafts((current) => ({
                                              ...current,
                                              [assetType]: { ...current[assetType], sourceUrl: event.target.value },
                                            }))
                                            if (event.target.value) {
                                              setProposalFiles((current) => ({ ...current, [assetType]: null }))
                                            }
                                          }}
                                          className="h-7 flex-1 sm:h-8"
                                          aria-label={`${assetType === "sound" ? "Sound" : "Emoji"} file URL`}
                                        />
                                        <div className="relative">
                                          <Input
                                            type="file"
                                            accept={assetType === "sound" ? ".mp3,audio/mpeg" : ".jpg,.jpeg,.png,.gif,image/jpeg,image/png,image/gif"}
                                            onChange={(event) => {
                                              const file = event.target.files?.[0] ?? null
                                              event.currentTarget.value = ""
                                              setProposalFiles((current) => ({ ...current, [assetType]: file }))
                                              if (file) {
                                                setProposalDrafts((current) => ({
                                                  ...current,
                                                  [assetType]: { ...current[assetType], sourceUrl: "" },
                                                }))
                                              }
                                            }}
                                            className="hidden"
                                            id={`proposal-${assetType}-file`}
                                            aria-label={`${assetType === "sound" ? "Sound" : "Emoji"} file to upload`}
                                          />
                                          <Button
                                            type="button"
                                            variant="outline"
                                            size="icon"
                                            className="h-7 w-7 bg-transparent sm:h-8 sm:w-8"
                                            asChild
                                          >
                                            <label htmlFor={`proposal-${assetType}-file`} className="flex cursor-pointer items-center justify-center">
                                              <Upload className="h-3 w-3" />
                                            </label>
                                          </Button>
                                        </div>
                                      </div>
                                      {proposalFiles[assetType] && (
                                        <div className="flex min-w-0 items-center gap-2 text-xs">
                                          <p className="min-w-0 flex-1 truncate text-muted-foreground">{proposalFiles[assetType]?.name}</p>
                                          <Button
                                            type="button"
                                            variant="outline"
                                            size="sm"
                                            className="h-7 shrink-0 px-2 sm:h-8"
                                            onClick={() => setProposalFiles((current) => ({
                                              ...current,
                                              [assetType]: null,
                                            }))}
                                          >
                                            Clear file
                                          </Button>
                                        </div>
                                      )}
                                    </div>
                                    <label className="flex items-center gap-2 text-xs">
                                      <input
                                        type="checkbox"
                                        checked={draft.exclusive}
                                        onChange={(event) => setProposalDrafts((current) => ({
                                          ...current,
                                          [assetType]: { ...current[assetType], exclusive: event.target.checked },
                                        }))}
                                      />
                                      Exclusive
                                    </label>
                                    <Button
                                      type="submit"
                                      disabled={proposalSaving !== null || submissionPrice === null || submissionPrice === -1}
                                      className="mt-3 h-7 w-full text-xs disabled:grayscale sm:h-8 sm:text-sm"
                                    >
                                      {proposalSaving === assetType ? "Adding..." : submitText}
                                    </Button>
                                  </form>
                                )
                              })}
                            </div>
                          </ScrollArea>
                        ) : (
                          <div className="flex h-full min-h-0 min-w-0 flex-col gap-2">
                            <Input
                              value={
                                category === "emoji"
                                  ? emojiShopSearch
                                  : category === "sound"
                                    ? soundShopSearch
                                    : category === "theme"
                                      ? themeShopSearch
                                      : runningMemeShopSearch
                              }
                              onChange={(event) => {
                                if (category === "emoji") setEmojiShopSearch(event.target.value)
                                else if (category === "sound") setSoundShopSearch(event.target.value)
                                else if (category === "theme") setThemeShopSearch(event.target.value)
                                else setRunningMemeShopSearch(event.target.value)
                              }}
                              placeholder={`Search ${category === "theme" ? "themes" : category === "sound" ? "sounds" : category === "running_meme" ? "running memes" : "emojis"}...`}
                              aria-label={`Search shop ${category === "theme" ? "themes" : category === "sound" ? "sounds" : category === "running_meme" ? "running memes" : "emojis"}`}
                              className="h-7 flex-shrink-0 text-xs sm:h-8 sm:text-sm"
                            />
                            <ScrollArea className="min-h-0 min-w-0 flex-1 !me-0 [&>[data-radix-scroll-area-viewport]>div]:!block">
                              {shopLoading && (
                                <p role="status" className="py-4 text-center text-xs text-muted-foreground">
                                  Loading shop items...
                                </p>
                              )}
                              {!shopLoading && filteredShopAssets(category).length === 0 && (
                                <p className="py-4 text-center text-xs text-muted-foreground">
                                  {shopAssets[category].length === 0
                                    ? `No ${category === "theme" ? "themes" : category === "sound" ? "sounds" : category === "running_meme" ? "running memes" : "emojis"} available.`
                                    : `No ${category === "theme" ? "themes" : category === "sound" ? "sounds" : category === "running_meme" ? "running memes" : "emojis"} match your search.`}
                                </p>
                              )}
                              <div className="w-full min-w-0 space-y-2" data-testid={`shop-${category}-items`}>
                                {filteredShopAssets(category).map((asset) => {
                                  const themeOption = category === "theme"
                                    ? shopAssets.theme.find((option) => option.asset_id === asset.asset_id)
                                    : undefined
                                  return (
                                    <div
                                      key={asset.asset_id}
                                      className="grid w-full min-w-0 grid-cols-[2rem_minmax(0,1fr)_auto] items-center gap-2 overflow-hidden rounded-md border p-2"
                                    >
                                      {category === "emoji" ? (
                                        <img
                                          src={asset.url}
                                          alt={asset.name}
                                          className="h-8 w-8 flex-shrink-0 object-contain"
                                        />
                                      ) : category === "running_meme" ? (
                                        asset.url ? (
                                          <img
                                            src={asset.url}
                                            alt={asset.name}
                                            className="h-8 w-8 flex-shrink-0 object-fill"
                                          />
                                        ) : (
                                          <span className="flex h-8 w-8 flex-shrink-0 items-center justify-center">
                                            <ImageIcon className="h-4 w-4 text-muted-foreground" />
                                          </span>
                                        )
                                      ) : themeOption ? (
                                        <Button
                                          type="button"
                                          size="icon"
                                          variant="ghost"
                                          aria-label={`Preview ${themeOption.name} theme`}
                                          onClick={() => {
                                            clearAdminThemePreview()
                                            setShopThemePreview({ ...themeOption })
                                            trackActivity("theme_preview", themeOption.asset_id)
                                          }}
                                          className="h-8 w-8 flex-shrink-0 p-0"
                                        >
                                          {renderThemeSwatch(themeOption, "h-8 w-8", "rounded-sm border")}
                                        </Button>
                                      ) : (
                                        <Button
                                          type="button"
                                          size="icon"
                                          variant="outline"
                                          aria-label={`Preview ${asset.title || asset.name}`}
                                          onClick={() => previewShopSound(asset)}
                                          className="h-8 w-8 flex-shrink-0"
                                        >
                                          <Volume2 className="h-3 w-3" />
                                        </Button>
                                      )}
                                      <div className="min-w-0 flex-1">
                                        <p className="max-w-full truncate text-xs font-medium" title={asset.title || asset.name}>
                                          {asset.title || asset.name}
                                        </p>
                                        <p className="text-[10px] text-muted-foreground">
                                          {asset.status === "owned"
                                            ? "Owned"
                                            : asset.status === "unavailable"
                                              ? "Unavailable"
                                              : `${formatPoints(asset.price)}❖`}
                                        </p>
                                      </div>
                                      {asset.status === "available" && (
                                        <Button
                                          type="button"
                                          size="sm"
                                          disabled={
                                            purchasingAssetId === asset.asset_id
                                            || currentPoints === null
                                            || currentPoints < asset.price
                                          }
                                          onClick={() => void purchaseShopAsset(category, asset)}
                                          className="h-7 shrink-0 px-2 text-[10px] sm:text-xs"
                                        >
                                          {purchasingAssetId === asset.asset_id ? "Buying..." : "Buy"}
                                        </Button>
                                      )}
                                    </div>
                                  )
                                })}
                              </div>
                            </ScrollArea>
                          </div>
                        )}
                      </TabsContent>
                    ))}
                  </Tabs>
                  {shopError && <p role="alert" className="mt-2 text-xs text-destructive">{shopError}</p>}
                  {shopNotice && <p role="status" className="mt-2 text-xs text-muted-foreground">{shopNotice}</p>}
                </CardContent>
              </Card>
            </div>
          )}

          {/* --- Right Column: Chat + Online Users --- */}
          <div data-chat-panel className="relative z-10 order-2 md:order-2 landscape:order-4 flex flex-col gap-3 sm:gap-4 landscape:h-[calc(100dvh_-_12rem)]">
            <Card data-chat-card className="card-hover flex max-h-[80dvh] flex-col overflow-hidden landscape:flex-1 landscape:min-h-0 landscape:max-h-none landscape:!transition-[transform,box-shadow]">
              <CardHeader className="flex flex-row items-center justify-between pb-1 sm:pb-2 flex-shrink-0">
                <CardTitle className={`flex items-center gap-2 ${isChatOnly ? "text-lg" : "text-base sm:text-lg"}`}>
                  <MessageSquare className="h-3 w-3 sm:h-4 sm:w-4 text-primary" /> Chat
                </CardTitle>
                <div className="flex items-center gap-2">
                  {!isChatOnly && (
                    <Button
                      type="button"
                      size="icon"
                      variant="ghost"
                      className="h-7 w-7"
                      aria-label="Open chat in a separate window"
                      title="Open chat in a separate window"
                      onClick={openChatWindow}
                    >
                      <ExternalLink className="h-3.5 w-3.5" />
                    </Button>
                  )}
                  <span className="flex items-center gap-2 text-xs text-muted-foreground" title={isStreaming ? "Streaming on" : "Streaming off"}>
                    <span className={`h-2.5 w-2.5 rounded-full ${isStreaming ? "bg-green-500 shadow-[0_0_8px_2px_rgba(34,197,94,0.75)]" : "bg-red-500"}`} />
                    <span className="sr-only">{isStreaming ? "Streaming on" : "Streaming off"}</span>
                  </span>
                </div>
              </CardHeader>
              <CardContent className="flex min-h-0 flex-1 flex-col space-y-2 overflow-hidden p-3 sm:p-4 landscape:max-h-full">
                {chatPopoutBlocked && !isChatOnly && (
                  <p role="status" className="text-xs text-muted-foreground">
                    Pop-up blocked. <a href="/chat" className="underline">Open chat page</a>
                  </p>
                )}
                {chatEvents.length > 0 && selectedChatEvent && (
                  <section aria-label="Active polls and bets" className="shrink-0 space-y-2 rounded-md border bg-card/80 p-2">
                    {chatEvents.length > 1 && (
                      <div className="flex gap-1 overflow-x-auto pb-1">
                        {chatEvents.map((event) => (
                          <Button
                            key={event.id}
                            type="button"
                            size="sm"
                            variant={event.id === selectedChatEvent.id ? "default" : "outline"}
                            aria-pressed={event.id === selectedChatEvent.id}
                            onClick={() => {
                              setSelectedChatEventId(event.id)
                              setChatEventCollapsed(false)
                            }}
                            className="h-7 shrink-0 px-2 text-[10px]"
                          >
                            {event.kind === "poll" ? "Poll" : "Bet"} · {event.question}
                          </Button>
                        ))}
                      </div>
                    )}
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="text-[10px] font-medium uppercase text-muted-foreground">
                          {selectedChatEvent.kind === "poll" ? "Poll" : "Bet"}
                          {selectedChatEvent.status !== "active" ? " · Closed" : ""}
                        </p>
                        <p className="break-words text-xs font-semibold">{selectedChatEvent.question}</p>
                      </div>
                      <Button
                        type="button"
                        size="icon"
                        variant="ghost"
                        className="h-6 w-6 shrink-0"
                        aria-label={chatEventCollapsed ? "Expand poll or bet" : "Collapse poll or bet"}
                        aria-expanded={!chatEventCollapsed}
                        onClick={() => setChatEventCollapsed((collapsed) => !collapsed)}
                      >
                        {chatEventCollapsed
                          ? <ChevronDown className="h-3.5 w-3.5" />
                          : <ChevronUp className="h-3.5 w-3.5" />}
                      </Button>
                    </div>
                    {!chatEventCollapsed && (
                      <div className="space-y-1.5">
                        {selectedChatEvent.choices.map((choice) => {
                          const count = selectedChatEvent.votes[choice.id] ?? 0
                          const stakeTotal = selectedChatEvent.stakes[choice.id] ?? 0
                          const alreadyVoted = selectedChatEvent.my_vote !== null
                          const alreadyStaked = selectedChatEvent.my_stake !== null
                          const hasVotedForChoice = selectedChatEvent.my_vote?.includes(choice.id) ?? false
                          const selectedForVote = chatEventSelectedVoteChoices[selectedChatEvent.id]?.includes(choice.id) ?? false
                          return (
                            <div key={choice.id} className="flex flex-wrap items-center gap-2">
                              <Button
                                type="button"
                                size="sm"
                                variant={hasVotedForChoice || selectedForVote || selectedChatEvent.my_stake?.choice_id === choice.id ? "secondary" : "outline"}
                                disabled={
                                  selectedChatEvent.status !== "active"
                                  || (selectedChatEvent.kind === "poll" && alreadyVoted)
                                  || (selectedChatEvent.kind === "bet" && alreadyStaked)
                                }
                                onClick={() => {
                                  setChatEventInteractionError("")
                                  setChatEventSelectedVoteChoices((current) => {
                                    const selected = current[selectedChatEvent.id] ?? []
                                    const choiceIds = selectedChatEvent.multiple_choice
                                      ? selected.includes(choice.id)
                                        ? selected.filter((choiceId) => choiceId !== choice.id)
                                        : [...selected, choice.id]
                                      : [choice.id]
                                    return { ...current, [selectedChatEvent.id]: choiceIds }
                                  })
                                }}
                                aria-pressed={selectedForVote || hasVotedForChoice || selectedChatEvent.my_stake?.choice_id === choice.id}
                                className="h-7 min-w-0 flex-1 justify-between gap-2 text-[11px]"
                              >
                                <span className="truncate">{choice.label}</span>
                                <span className="shrink-0 text-muted-foreground">
                                  {selectedChatEvent.kind === "poll" ? count : `${stakeTotal} pts`}
                                </span>
                              </Button>
                              {permission("panel_access")
                                && selectedChatEvent.kind === "bet"
                                && (
                                  selectedChatEvent.status === "closed"
                                  || (
                                    selectedChatEvent.status === "settling"
                                    && selectedChatEvent.settlement?.outcome === choice.id
                                  )
                                )
                                && (
                                <Button
                                  type="button"
                                  size="sm"
                                  onClick={() => void resolveChatBet(selectedChatEvent, choice.id)}
                                  className="h-7 px-2 text-[10px]"
                                >
                                  {selectedChatEvent.status === "settling" ? "Continue" : "Resolve"}
                                </Button>
                              )}
                            </div>
                          )
                        })}
                        {selectedChatEvent.kind === "bet" && selectedChatEvent.status === "active" && !selectedChatEvent.my_stake
                          && (
                          <label className="flex items-center gap-2 text-[10px] text-muted-foreground">
                            Bet
                            <Input
                              type="number"
                              min={1}
                              max={1_000_000_000}
                              step={1}
                              value={chatEventStakeAmount}
                              onChange={(event) => {
                                setChatEventStakeAmount(event.target.value)
                                setChatEventInteractionError("")
                              }}
                              className="h-7 w-24 text-xs"
                              aria-label="Bet stake amount"
                            />
                            points
                          </label>
                        )}
                        {selectedChatEvent.my_stake && (
                          <p className="text-[10px] text-muted-foreground">
                            Your stake: {formatPoints(selectedChatEvent.my_stake.amount)} points
                          </p>
                        )}
                        {selectedChatEvent.kind === "poll"
                          && !selectedChatEvent.multiple_choice
                          && selectedChatEvent.status === "active"
                          && !selectedChatEvent.my_vote
                          && (
                          <Button
                            type="button"
                            size="sm"
                            className="h-7 w-full text-[10px]"
                            onClick={() => void voteInChatEvent(
                              selectedChatEvent,
                              chatEventSelectedVoteChoices[selectedChatEvent.id] ?? [],
                            )}
                          >
                            Confirm choice
                          </Button>
                        )}
                        {selectedChatEvent.kind === "bet"
                          && selectedChatEvent.status === "active"
                          && !selectedChatEvent.my_stake
                          && (
                          <Button
                            type="button"
                            size="sm"
                            className="h-7 w-full text-[10px]"
                            onClick={() => void stakeOnChatEvent(
                              selectedChatEvent,
                              chatEventSelectedVoteChoices[selectedChatEvent.id]?.[0],
                            )}
                          >
                            Confirm choice
                          </Button>
                        )}
                        {selectedChatEvent.kind === "poll"
                          && selectedChatEvent.multiple_choice
                          && selectedChatEvent.status === "active"
                          && !selectedChatEvent.my_vote && (
                          <Button
                            type="button"
                            size="sm"
                            className="h-7 w-full text-[10px]"
                            onClick={() => void voteInChatEvent(
                              selectedChatEvent,
                              chatEventSelectedVoteChoices[selectedChatEvent.id] ?? [],
                            )}
                          >
                            Confirm choice
                          </Button>
                        )}
                        {chatEventInteractionError && (
                          <p role="alert" className="text-[10px] text-destructive">
                            {chatEventInteractionError}
                          </p>
                        )}
                      </div>
                    )}
                  </section>
                )}
                <div
			  className="min-h-0 flex-1 overflow-y-auto scrollbar-outset"
			  ref={chatBoxRef}
			  style={{ display: "flex", flexDirection: "column" }}
			>
			  <div className="space-y-1.5 sm:space-y-2">
				{Array.isArray(chatMessages) && chatMessages.length > 0 ? (
				  [...chatMessages].map((msg, idx) => {
            const canDeleteAnyMessage =
              isAdmin || ["admin", "administrator"].includes(currentRank.toLowerCase())
            const canDeleteOwnMessage = [
              "user",
              "vip",
              "mod",
              "moderator",
              "vip moderator",
              "admin",
              "administrator",
            ].includes(currentRank.toLowerCase())
            const canDeleteThisMessage = Boolean(
              msg.id &&
              (
                canDeleteAnyMessage ||
                (!msg.system && canDeleteOwnMessage && (
                  msg.user.toLowerCase() === username.toLowerCase() ||
                  (
                    ["mod", "moderator", "vip moderator"].includes(currentRank.toLowerCase()) &&
                    ["user", "vip"].includes((msg.rank ?? "").toLowerCase())
                  )
                ))
              ),
            )
            const handleMessageTouch = (event: React.TouchEvent<HTMLDivElement>) => {
              if (event.target instanceof Element && event.target.closest("button")) return
              if (msg.id && canDeleteThisMessage) {
                setMobileSelectedChatMessageId((current) => current === msg.id ? null : msg.id!)
              }
            }
					if (msg.system || msg.deleted) {
					  return (
						<div
						  key={msg.id || idx}
						  className={`group flex items-start justify-between gap-2 rounded px-1 py-0.5 leading-tight sm:px-1.5 sm:py-0.5 ${isChatOnly ? "text-[13px]" : "text-[10px] sm:text-[13px]"}`}
              onTouchStart={handleMessageTouch}
						  style={{
                backgroundColor: "var(--chat-system-message-background)",
                color: "var(--chat-system-message-foreground)",
              }}
						>
              <span
                className="min-w-0 flex-1 break-words"
              >
						    {msg.system && msg.actor && <span>{msg.actor}: </span>}
						    <span className={msg.system && msg.rainbow ? "chat-rainbow-message" : ""}>
                  {msg.deleted
                    ? "message deleted"
                    : msg.system && msg.rainbow
                    ? msg.message.replace(/^\[([^\]]+)\] JUST PRESSED THE BUTTON!!!$/, "$1 JUST PRESSED THE BUTTON!!!")
                    : msg.message}
                </span>
              </span>
              {!msg.deleted && canDeleteThisMessage && (
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label="Delete message"
                  title="Delete message"
                  data-control-size-exempt
                  data-mobile-selected={mobileSelectedChatMessageId === msg.id ? "true" : undefined}
                  className={`h-4 w-4 flex-shrink-0 -translate-x-0.5 text-red-500/80 ${mobileSelectedChatMessageId === msg.id ? "opacity-80" : "opacity-0"} transition-opacity group-hover:opacity-80 hover:!opacity-100 hover:text-red-500 focus-visible:opacity-100 sm:-translate-x-1`}
                  onClick={() => {
                    setMobileSelectedChatMessageId(null)
                    deleteMessage(msg.id!)
                  }}
                >
                  <X className="h-3 w-3" />
                </Button>
              )}
						</div>
					  )
					}

					const isMentioned = new RegExp(`@${username}\\b`, "i").test(msg.message)

					return (
					  <div
						key={idx} // Add stable key
						className={`group ${isChatOnly ? "text-sm" : "text-[11px] sm:text-sm"} flex items-start justify-between gap-2 rounded px-1 py-0.5 leading-tight sm:px-1.5 sm:py-0.5 ${
						  isMentioned ? "mention-highlight-self" : ""
						}`}
            onTouchStart={handleMessageTouch}
					  >
						<div className="flex-1 min-w-0 break-words">
						  <span
                className="relative"
                onMouseEnter={() => setHoveredChatMessage(idx)}
                onMouseLeave={() => setHoveredChatMessage(null)}
              >
                <span style={{ color: msg.rank_color ?? undefined }} className="font-semibold">
                  {msg.user}
                </span>
                {msg.badge && (
                  <img
                    src={msg.badge.url}
                    alt=""
                    title={msg.badge.name}
                    className="mx-0.5 inline-block h-3.5 w-3.5 align-[-2px] object-contain"
                  />
                )}
                <span>:</span>
                <span className={`absolute bottom-full left-0 z-20 inline-flex items-baseline gap-1 whitespace-nowrap ${hoveredChatMessage === idx ? "pointer-events-auto" : "pointer-events-none"}`}>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className={`h-5 px-1 py-0 text-[10px] transition-opacity ${hoveredChatMessage === idx ? "opacity-100" : "opacity-0"} focus-visible:opacity-100`}
                    onClick={() => handleUsernameClick(msg.user)}
                  >
                    Reply
                  </Button>
                  {canInspectChatUsers && msg.user.toLowerCase() !== username.toLowerCase() && (
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      className={`h-5 px-1 py-0 text-[10px] transition-opacity ${hoveredChatMessage === idx ? "opacity-100" : "opacity-0"} focus-visible:opacity-100`}
                      onClick={() => inspectChatUser(msg.user)}
                    >
                      Inspect
                    </Button>
                  )}
                </span>
              </span>{" "}
						  <span
                className="break-words"
                style={{ color: "var(--card-foreground)" }}
              >
                {renderMessageWithEmojis(msg.message, msg.literal_emojis, msg.user, msg.mention_ranks)}
              </span>
						</div>

            {canDeleteThisMessage && (
						  <Button
                type="button"
							variant="ghost"
							size="icon"
							aria-label="Delete message"
							title="Delete message"
							data-control-size-exempt
							data-mobile-selected={mobileSelectedChatMessageId === msg.id ? "true" : undefined}
							className={`h-4 w-4 sm:h-5 sm:w-5 flex-shrink-0 text-red-500/80 ${mobileSelectedChatMessageId === msg.id ? "opacity-80" : "opacity-0"} group-hover:opacity-80 hover:!opacity-100 hover:text-red-500 focus-visible:opacity-100 transition-opacity`}
							onClick={() => {
                  setMobileSelectedChatMessageId(null)
                  deleteMessage(msg.id!)
                }}
						  >
							<X className="h-3 w-3" />
						  </Button>
						)}
					  </div>
					)
				  })
				) : (
				  <div className="text-center text-muted-foreground text-[10px] sm:text-xs py-4 sm:py-8 flex-1 flex items-center justify-center">
					No messages yet. Start the conversation!
				  </div>
				)}
			  </div>
			</div>

                <fieldset
                  disabled={isChatRestricted}
                  className={`flex flex-col gap-2 border-0 p-0 ${isChatRestricted ? "opacity-50 grayscale pointer-events-none" : ""}`}
                >
                  <div className="relative">
                    <Card
                      aria-hidden={!showEmojiPanel}
                      inert={!showEmojiPanel}
                      className={`absolute bottom-full left-0 right-0 z-10 mb-2 gap-0 py-1 origin-bottom transition-all duration-200 ease-out motion-reduce:transition-none ${
                        showEmojiPanel
                          ? "visible translate-y-0 opacity-100"
                          : "invisible translate-y-2 opacity-0"
                      }`}
                    >
                        <CardContent className="p-2">
                          <div className="flex items-center justify-between mb-2">
                            <span className="text-xs font-medium">Emojis</span>
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => setShowEmojiPanel(false)}
                              className="h-6 w-6 p-0"
                            >
                              <X className="h-3 w-3" />
                            </Button>
                          </div>
                          {assetLoadError && <p role="alert" className="mb-2 text-xs text-destructive">{assetLoadError}</p>}
<div className="max-h-[108px] overflow-y-auto scrollbar-outset sm:max-h-[116px]">
  {assetListsLoading ? (
    <p role="status" className="py-2 text-xs text-muted-foreground">Loading usable emojis...</p>
  ) : usableEmojis.length > 0 ? (
    <div
      aria-label="Usable emojis"
      data-testid="usable-emoji-picker"
      className="flex flex-wrap items-start gap-0.5 sm:gap-1 emoji-panel"
    >
      {usableEmojis.map((emoji) => (
        <button
          key={emoji.asset_id}
          type="button"
          onClick={() => insertEmoji(emoji.name)}
          className="p-0 m-0 flex items-center justify-center"
          title={emoji.name}
        >
          <img src={emoji.url} alt={emoji.name} className="h-5 w-5" />
        </button>
      ))}
    </div>
  ) : (
    <p className="py-2 text-xs text-muted-foreground">
      {assetLoadError ? "Usable emojis are unavailable." : "No usable emojis yet."}
    </p>
  )}
</div>


                        </CardContent>
                    </Card>
                  </div>

                <div className="flex gap-2">
                  <Button
                    variant="outline"
                    size="icon"
                    disabled={isChatRestricted}
                    onClick={() => setShowEmojiPanel(!showEmojiPanel)}
                    className="h-7 w-7 sm:h-8 sm:w-8"
                    aria-label={showEmojiPanel ? "Close emoji picker" : "Open emoji picker"}
                  >
                    <Smile className="h-3 w-3" />
                  </Button>
                  <Input
                    ref={chatInputRef}
                    autoComplete="off"
                    value={chatInput}
                    onChange={(e) => {
                      setChatInput(e.target.value)
                      setChatError("")
                    }}
                    onKeyDown={(e) => e.key === "Enter" && sendChatMessage()}
                    placeholder="Type a message..."
                    maxLength={100}
                    disabled={isChatRestricted}
                    className={`flex-1 h-7 sm:h-8 ${isChatOnly ? "text-sm" : "text-xs sm:text-sm"}`}
                  />
                  <Button disabled={isChatRestricted} onClick={sendChatMessage} size="icon" className="h-7 w-7 sm:h-8 sm:w-8">
                    <Send className="h-3 w-3" />
                  </Button>
                </div>
                </fieldset>
                {chatError && <p role="alert" className="mt-1 text-xs text-destructive">{chatError}</p>}
              </CardContent>
            </Card>

            {username && !isChatOnly && (
              <Card
                data-user-info-panel
                onTransitionEnd={(event) => {
                  if (event.target !== event.currentTarget || event.propertyName !== "height") return
                  const content = event.currentTarget.querySelector<HTMLElement>("[data-user-info-content]")
                  if (content) content.style.overflowY = "auto"
                  if (!showUserInfoPanel || !window.matchMedia("(orientation: landscape)").matches) {
                    event.currentTarget.style.height = "auto"
                  }
                }}
                className={`card-hover flex flex-col gap-0 overflow-hidden transition-[height,transform,box-shadow] duration-300 ease-in-out motion-reduce:transition-none landscape:flex-shrink-0 landscape:!transition-[height,transform,box-shadow] ${
                  showUserInfoPanel ? "landscape:max-h-[calc(100dvh_-_20rem)]" : ""
                }`}
              >
                <CardHeader
                  className="flex cursor-pointer flex-row items-center justify-between py-2 sm:py-3 flex-shrink-0"
                  role="button"
                  tabIndex={0}
                  aria-expanded={showUserInfoPanel}
                  aria-label={showUserInfoPanel ? "Collapse account information" : "Expand account information"}
                  onClick={toggleUserInfoPanel}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault()
                      toggleUserInfoPanel()
                    }
                  }}
                >
                  <div className="flex min-w-0 items-center gap-2">
                    <Users className="h-3 w-3 sm:h-4 sm:w-4 text-primary" />
                    <CardTitle className="truncate text-xs sm:text-sm">
                      Account information
                    </CardTitle>
                  </div>
                  <span
                    className="inline-flex h-5 w-5 items-center justify-center rounded-md transition-all hover:bg-accent hover:text-accent-foreground dark:hover:bg-accent/50 sm:h-6 sm:w-6"
                    aria-hidden="true"
                  >
                    {showUserInfoPanel
                      ? <ChevronDown className="size-4" />
                      : <ChevronUp className="size-4" />}
                  </span>
                </CardHeader>
                <div
                  ref={userInfoPanelBodyRef}
                  aria-hidden={!showUserInfoPanel}
                  inert={!showUserInfoPanel}
                  onTransitionEnd={(event) => {
                    if (event.target === event.currentTarget && event.propertyName === "height" && showUserInfoPanel && !window.matchMedia("(orientation: landscape)").matches) {
                      event.currentTarget.style.height = "auto"
                    }
                  }}
                  className="min-h-0 overflow-hidden transition-[height] duration-300 ease-in-out motion-reduce:transition-none landscape:flex-none"
                  style={{ height: 0 }}
                >
                  <div className="flex h-full min-h-0 flex-col overflow-hidden">
                  <CardContent
                    data-user-info-content
                    className="min-h-0 space-y-3 overflow-y-auto p-3 pt-6 text-xs sm:p-4 sm:pt-6 landscape:flex-1"
                  >
                    {userInfoLoading && <p role="status">Loading profile…</p>}
                    {userInfoError && <p role="alert" className="text-destructive">{userInfoError}</p>}
                    {userInfo && (
                      <>
                        {isPublicUserInspection && (
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            className="h-7 px-2 text-[10px]"
                            onClick={() => void loadUserInfo(username)}
                          >
                            Back
                          </Button>
                        )}
                        <details open={isPublicUserInspection}>
                          <summary className="cursor-pointer font-medium">{userInfo.username}</summary>
                          <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
                            <dt className="text-muted-foreground">Rank</dt>
                            <dd>{userInfo.rank}</dd>
                            <dt className="text-muted-foreground">Messages</dt>
                            <dd>{userInfo.message_count}</dd>
                            {!isPublicUserInspection && (
                              <>
                                <dt className="text-muted-foreground">Email</dt>
                                <dd className="break-all">{userInfo.email || "Not set"}</dd>
                              </>
                            )}
                            <dt className="text-muted-foreground">Ban</dt>
                            <dd>
                              {userInfo.chat_timeout_until && isActiveTimeout(userInfo.chat_timeout_until)
                                ? `Until ${formatBanUntil(userInfo.chat_timeout_until)}`
                                : userInfo.banned ? "Banned" : "Not banned"}
                            </dd>
                            <dt className="text-muted-foreground">Points</dt>
                            <dd>{formatPoints(userInfo.points)}❖</dd>
                          </dl>
                        </details>

                        <details
                          hidden={isPublicUserInspection}
                          className="border-t pt-2"
                          onToggle={(event) => {
                            if (event.currentTarget.open) {
                              setUserBadgeSelection(userInfo.visible_badge_id ?? "")
                            }
                          }}
                        >
                          <summary className="cursor-pointer font-medium">Badges</summary>
                          <div className="space-y-2 pt-2">
                            <div className="flex flex-wrap gap-2">
                              {userInfo.badges.length ? (
                                userInfo.badges.map((badge) => (
                                  <button
                                    key={badge.asset_id}
                                    type="button"
                                    className={`flex h-8 w-8 items-center justify-center rounded border p-1 ${
                                      userInfo.username === username && userBadgeSelection === badge.asset_id
                                        ? "border-primary"
                                        : "border-border"
                                    }`}
                                    aria-pressed={userInfo.username === username && userBadgeSelection === badge.asset_id}
                                    disabled={userInfo.username !== username}
                                    onClick={() => {
                                      setUserBadgeSelection(badge.asset_id)
                                    }}
                                    title={badge.name}
                                    aria-label={badge.name}
                                  >
                                    <img src={badge.url} alt="" className="h-full w-full object-contain" />
                                  </button>
                                ))
                              ) : (
                                <p className="basis-full text-muted-foreground">No badges yet.</p>
                              )}
                              {userInfo.username === username && (
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="icon"
                                  className={`h-8 w-8 p-1 ${!userBadgeSelection ? "border-primary dark:border-primary" : "border-border"}`}
                                  aria-pressed={!userBadgeSelection}
                                  aria-label="No badge"
                                  onClick={() => {
                                    setUserBadgeSelection("")
                                  }}
                                >
                                  <X className="h-4 w-4" />
                                </Button>
                              )}
                              <p className="basis-full">
                                {userBadgeSelection
                                  ? userInfo.badges.find((badge) => badge.asset_id === userBadgeSelection)?.name ?? "No badge"
                                  : "No badge"}
                              </p>
                            </div>
                            {userInfo.username === username && (
                              <Button
                                type="button"
                                variant="outline"
                                size="sm"
                                className="h-7 w-full px-2 text-[10px]"
                                disabled={userBadgeSaving || userBadgeSelection === (userInfo.visible_badge_id ?? "")}
                                onClick={() => void saveUserBadgeSelection()}
                              >
                                {userBadgeSaving ? "Saving…" : "Save visible badge"}
                              </Button>
                            )}
                          </div>
                        </details>

                        {userInfo.username === username && (
                          <details className="pt-2">
                            <summary className="cursor-pointer font-medium">Account recovery</summary>
                            <div className="space-y-2 pt-2">
                            <div className="grid grid-cols-2 gap-2">
                              <Button type="button" variant="outline" size="sm" className="w-full" onClick={() => void issueUserRecoveryCode("password")}>
                                Reset password
                              </Button>
                              <Button type="button" variant="outline" size="sm" className="w-full" onClick={() => void issueUserRecoveryCode("email")}>
                                Reset email
                              </Button>
                            </div>
                            {userRecoveryNotice && <p role="status" className="text-muted-foreground">{userRecoveryNotice}</p>}
                            {userRecoveryError && <p role="alert" className="text-destructive">{userRecoveryError}</p>}
                            {userRecoveryToken && (
                              <p className="break-all text-sm text-muted-foreground">
                                Recovery code:{" "}
                                <code
                                  className="select-all cursor-pointer"
                                  role="button"
                                  tabIndex={0}
                                  aria-label="Copy one-time account recovery code"
                                  onClick={() => void copyRecoveryCode(userRecoveryToken, setUserRecoveryCopyNotice, setUserRecoveryError)}
                                  onKeyDown={(event) => {
                                    if (event.key === "Enter" || event.key === " ") {
                                      event.preventDefault()
                                      void copyRecoveryCode(userRecoveryToken, setUserRecoveryCopyNotice, setUserRecoveryError)
                                    }
                                  }}
                                >
                                  {userRecoveryToken}
                                </code>
                              </p>
                            )}
                            {userRecoveryToken && (
                              <>
                                <p className="text-sm text-muted-foreground">After copying the recovery code, log out and press &quot;Account recovery&quot; button.</p>
                                {userRecoveryCopyNotice && <p role="status" className="text-sm text-muted-foreground">{userRecoveryCopyNotice}</p>}
                              </>
                            )}
                            </div>
                          </details>
                        )}
                        <AchievementsDetails username={userInfo.username} className="pt-2" />
                      </>
                    )}
                  </CardContent>
                  </div>
                </div>
              </Card>
            )}

            {/* Online Users */}
            <Card data-online-users className="card-hover flex flex-col gap-0 transition-all duration-200 ease-in-out motion-reduce:!transition-none landscape:flex-shrink-0 landscape:max-h-[250px] landscape:!transition-all">
              <CardHeader
                className="flex flex-row items-center justify-between pb-2 sm:pb-3 cursor-pointer py-2 sm:py-3 flex-shrink-0"
                onClick={() => setShowOnlineList(!showOnlineList)}
              >
                <div className="flex items-center gap-2">
                  <Users className="h-3 w-3 sm:h-4 sm:w-4 text-primary" />
                  <CardTitle className="text-xs sm:text-sm">Online {onlineUsers.length}</CardTitle>
                </div>
                <Button
                  variant="ghost"
                  size="icon"
                  className="h-5 w-5 sm:h-6 sm:w-6"
                  aria-label={showOnlineList ? "Collapse online users" : "Expand online users"}
                  aria-expanded={showOnlineList}
                >
                  {showOnlineList ? (
                    <ChevronDown className="h-2.5 w-2.5 sm:h-3 sm:w-3" />
                  ) : (
                    <ChevronUp className="h-2.5 w-2.5 sm:h-3 sm:w-3" />
                  )}
                </Button>
              </CardHeader>
              <div
                aria-hidden={!showOnlineList}
                inert={!showOnlineList}
                className="grid min-h-0 overflow-hidden transition-all duration-200 ease-in-out motion-reduce:transition-none landscape:flex-1"
                style={{ gridTemplateRows: showOnlineList ? "1fr" : "0fr" }}
              >
                <div className="flex min-h-0 flex-col overflow-hidden">
                <CardContent className="pt-6 p-3 sm:p-6 landscape:flex-1 landscape:min-h-0 landscape:overflow-hidden">
                  <div
                    ref={onlineUsersScrollRef}
                    data-online-users-scroll
                    className="landscape:h-full landscape:max-h-[180px] landscape:overflow-y-auto landscape:scrollbar-outset"
                  >
                    <div className="flex flex-wrap gap-1 sm:gap-1.5">
                      {onlineUsers.map((user, idx) => (
                        <Badge
                          key={idx}
                          variant="secondary"
                          className="cursor-pointer hover:opacity-80 transition-opacity text-[10px] sm:text-xs px-1.5 sm:px-2 py-0.5"
                          style={{
                            backgroundColor: onlineUserRanks[user]?.rank_color
                              ? `${onlineUserRanks[user].rank_color}20`
                              : undefined,
                            color: onlineUserRanks[user]?.rank_color || undefined,
                          }}
                          onClick={() => handleUsernameClick(user)}
                        >
                          {user}
                        </Badge>
                      ))}
                    </div>
                  </div>
                </CardContent>
                </div>
              </div>
            </Card>
          </div>
        </div>
      </div>
    </div>
  )
}
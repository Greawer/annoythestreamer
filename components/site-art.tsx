import type React from "react"

// Every image and sound that is not in the repository, with the placeholder shown instead.
// To use your own files, see "Private files and placeholders" in docs/CONFIGURATION.md.
const PLACEHOLDERS = {
  "clicker-button": "/img/clicker/clicker-button-placeholder.png",
  "clicker-cursor": "/img/clicker/clicker-cursor-placeholder.png",
  "facememe-template": "/img/meme/facememe/facememe-template-placeholder.png",
  "obsfilter-preview": "/img/obsfilter/obsfilter-preview-template-placeholder.png",
  "easter-egg": "/img/easter-egg/easter-egg-placeholder.png",
  "easter-egg-sound": "/sounds/easter-egg/easter-egg-placeholder.mp3",
  "achievement-sound": "/sounds/achievement/achievement-placeholder.mp3",
  "button-sound": "/sounds/button/button-placeholder.mp3",
  "button-reward-sound": "/sounds/button/yay-placeholder.mp3",
  "jumpscare-sound": "/sounds/jumpscare/jumpscare-placeholder.mp3",
  "garden-sound": "/sounds/garden/garden-ping-placeholder.mp3",
}
export type SiteArt = keyof typeof PLACEHOLDERS

export const siteArt = (name: SiteArt): string => PLACEHOLDERS[name]

// The sprites of a game share one placeholder per category, the first word of their name.
export const gameSprite = (game: "garden" | "casino", name: string): string =>
  `/img/${game}/${name.split("-")[0]}-placeholder.png`

// Links on the credits page, by item (see "Credits" in docs/CONFIGURATION.md).
export const creditLinksFile = (): string => "/credits-links.json"

// Place for an extra setting at the end of the Admin tab; nothing by default.
export const AdminExtra = (): React.ReactNode => null

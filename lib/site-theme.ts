export type SiteTheme = {
  primary_color: string
  panel_color: string
  accent_color: string
  background_image_exists: boolean
  background_opacity: number
  url: string
}

export function contrastingTextColor(color: string): "#000000" | "#ffffff" {
  const match = /^#([0-9a-f]{6})$/i.exec(color)
  if (!match) return "#ffffff"
  const channels = [0, 2, 4].map((offset) => {
    const value = Number.parseInt(match[1].slice(offset, offset + 2), 16) / 255
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4
  })
  const luminance = 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
  return luminance > 0.179 ? "#000000" : "#ffffff"
}

export function applySiteTheme(theme: SiteTheme) {
  const root = document.documentElement
  root.classList.add("dark")
  const backgroundText = contrastingTextColor(theme.primary_color)
  const panelText = contrastingTextColor(theme.panel_color)
  const mutedText = `color-mix(in srgb, ${panelText}, ${panelText === "#ffffff" ? "#000000" : "#ffffff"} 40%)`
  const accentText = contrastingTextColor(theme.accent_color)
  const borderColor = `color-mix(in srgb, ${theme.panel_color}, ${panelText} 35%)`
  const values: Record<string, string> = {
    "--background": theme.primary_color, "--foreground": backgroundText,
    "--card": theme.panel_color, "--card-foreground": panelText,
    "--popover": theme.panel_color, "--popover-foreground": panelText,
    "--primary": theme.accent_color, "--primary-foreground": accentText,
    "--ring": theme.accent_color, "--secondary": theme.panel_color,
    "--secondary-foreground": panelText, "--muted": theme.panel_color,
    "--muted-foreground": mutedText, "--accent": theme.accent_color,
    "--accent-foreground": accentText, "--destructive-foreground": "#ffffff",
    "--border": borderColor, "--input": borderColor,
    "--sidebar": theme.panel_color, "--sidebar-foreground": panelText,
    "--sidebar-primary": theme.accent_color, "--sidebar-primary-foreground": accentText,
    "--sidebar-accent": theme.panel_color, "--sidebar-accent-foreground": panelText,
    "--sidebar-border": borderColor, "--sidebar-ring": theme.accent_color,
    "--chat-system-message-background": `color-mix(in srgb, ${theme.panel_color}, ${panelText === "#ffffff" ? "#000000" : "#ffffff"} 10%)`,
    "--chat-system-message-foreground": mutedText,
  }
  for (const [name, value] of Object.entries(values)) root.style.setProperty(name, value)
}

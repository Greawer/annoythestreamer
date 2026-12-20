"use client"

import { useLayoutEffect, useRef, useState, type CSSProperties } from "react"

interface MemeOverlayTextProps {
  text: string
  position: "top" | "bottom"
  className?: string
  style?: CSSProperties
  /**
   * "classic" is the original Impact + text-stroke look (no longer used by the memes).
   * "outline-font" draws the self-hosted Anton Meme fonts as two stacked layers (black
   * outline font underneath, white fill on top). The server renders Image Meme archives
   * from the same two font files, so the live page, previews and archive match.
   */
  variant?: "classic" | "outline-font"
}

export function getMemeOverlayStyle(): CSSProperties {
  return {
    color: "white",
    fontSize: "8cqw",
    fontWeight: "bold",
    WebkitTextStroke: "0.25cqw black",
    textShadow: "0.5cqw 0.5cqw 1cqw black",
    textAlign: "center",
    fontFamily: '"Impact", "Arial Black", sans-serif',
    letterSpacing: "0.25cqw",
    lineHeight: 1.1,
    whiteSpace: "pre-wrap",
  }
}

// Fonts are declared in app/globals.css and live in public/fonts.
const MEME_FILL_FONT = '"Anton Meme", "Meme Fallback", sans-serif'
const MEME_OUTLINE_FONT = '"Anton Meme Outline", "Meme Fallback", sans-serif'

export function getImageMemeTextStyle(layer: "fill" | "outline"): CSSProperties {
  return {
    fontSize: "8cqw",
    fontWeight: 400,
    textAlign: "center",
    letterSpacing: "0.25cqw",
    lineHeight: 1.1,
    whiteSpace: "pre-wrap",
    ...(layer === "fill"
      ? { color: "white", fontFamily: MEME_FILL_FONT }
      : {
          color: "black",
          fontFamily: MEME_OUTLINE_FONT,
          // Two stacked copies, exactly like the server renderer.
          textShadow: "0.5cqw 0.5cqw 1cqw black, 0.5cqw 0.5cqw 1cqw black",
        }),
  }
}

export function MemeOverlayText({
  text,
  position,
  className,
  style,
  variant = "classic",
}: MemeOverlayTextProps) {
  const textRef = useRef<HTMLDivElement>(null)
  const [overflowOffset, setOverflowOffset] = useState(0)
  const lines = text.toUpperCase().split("\n")

  useLayoutEffect(() => {
    if (position !== "bottom") return
    const element = textRef.current
    if (!element) return

    const updateOverflowOffset = () => {
      const lineTops = new Set<number>()
      Array.from(element.children).forEach((line) => {
        const range = document.createRange()
        range.selectNodeContents(line)
        Array.from(range.getClientRects()).forEach((rect) => lineTops.add(Math.round(rect.top)))
      })
      const computedLineHeight = Number.parseFloat(getComputedStyle(element).lineHeight)
      if (!Number.isFinite(computedLineHeight)) return
      setOverflowOffset(Math.max(0, lineTops.size - 3) * computedLineHeight)
    }

    updateOverflowOffset()
    // Re-measure when the web fonts finish loading (they change the line wrapping).
    void document.fonts?.ready.then(updateOverflowOffset)
    const observer = new ResizeObserver(updateOverflowOffset)
    observer.observe(element)
    return () => observer.disconnect()
  }, [position, text, variant])

  const renderLines = () => lines.map((line, index) => (
    <span key={index} style={{ display: "block" }}>
      {line || "\u00a0"}
    </span>
  ))

  const placement: CSSProperties = {
    position: "absolute",
    left: 0,
    right: 0,
    textAlign: "center",
    overflowWrap: "anywhere",
    ...(position === "top"
      ? { top: 0 }
      : { bottom: `-${overflowOffset}px` }),
  }

  if (variant === "outline-font") {
    return (
      <div className={className} style={{ ...placement, ...style }}>
        <div
          aria-hidden="true"
          style={{
            ...getImageMemeTextStyle("outline"),
            position: "absolute",
            inset: 0,
            padding: "2cqw",
            pointerEvents: "none",
          }}
        >
          {renderLines()}
        </div>
        <div
          ref={textRef}
          style={{
            ...getImageMemeTextStyle("fill"),
            position: "relative",
            padding: "2cqw",
          }}
        >
          {renderLines()}
        </div>
      </div>
    )
  }

  return (
    <div
      ref={textRef}
      className={className}
      style={{
        ...placement,
        ...style,
      }}
    >
      {renderLines()}
    </div>
  )
}

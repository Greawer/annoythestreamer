"use client"

import { MemeOverlayText } from "@/components/meme-overlay-text"
import { siteArt } from "@/components/site-art"

interface FaceMemeArtworkProps {
  toptext: string
  bottomtext: string
  preview?: boolean
  transparentBackground?: boolean
}

export function FaceMemeArtwork({
  toptext,
  bottomtext,
  preview = false,
  transparentBackground = false,
}: FaceMemeArtworkProps) {
  const frameStyle = preview
    ? {
        width: "100%",
        height: "100%",
        boxSizing: "border-box" as const,
        containerType: "inline-size" as const,
        display: "flex",
        flexDirection: "column" as const,
        justifyContent: "space-between",
        position: "relative" as const,
        overflow: "hidden",

        isolation: "isolate" as const,
      }
    : { containerType: "inline-size" as const, isolation: "isolate" as const }

  return (
    <div
      className={preview
        ? "flex h-full w-full flex-col justify-between"
        : "fixed inset-0 pointer-events-none z-50 flex flex-col justify-between"}
      style={frameStyle}
    >
      {!transparentBackground && (
        <>
          <img
            src={siteArt("facememe-template")}
            alt=""
            style={{
              position: "absolute",
              inset: 0,
              width: "100%",
              height: "100%",
              objectFit: "fill",
              background: "black",
              zIndex: 0,
            }}
          />
          <div
            aria-hidden="true"
            style={{
              position: "absolute",
              inset: 0,
              background: "rgba(0,0,0,0.3)",
              pointerEvents: "none",
              zIndex: 1,
            }}
          />
        </>
      )}
      <MemeOverlayText
        text={toptext}
        position="top"
        variant="outline-font"
        style={{ zIndex: 2 }}
      />
      <MemeOverlayText
        text={bottomtext}
        position="bottom"
        variant="outline-font"
        style={{ zIndex: 2 }}
      />
    </div>
  )
}

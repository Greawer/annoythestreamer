"use client"

import { getMemeOverlayStyle, MemeOverlayText } from "@/components/meme-overlay-text"

interface FaceMemeArtworkProps {
  toptext: string
  bottomtext: string
  preview?: boolean
  previewText?: boolean
  transparentBackground?: boolean
}

export function FaceMemeArtwork({
  toptext,
  bottomtext,
  preview = false,
  previewText = preview,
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
  const textStyle = getMemeOverlayStyle(previewText)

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
            src="/img/meme/facememe/facememe-template-placeholder.png"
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
        style={{
          ...textStyle,
          padding: previewText ? "4cqw 4cqw 4cqw" : "1rem 1rem 1rem",
          zIndex: 2,
        }}
      />
      <MemeOverlayText
        text={bottomtext}
        position="bottom"
        style={{
          ...textStyle,
          padding: previewText ? "4cqw 4cqw 4cqw" : "1rem 1rem 1rem",
          zIndex: 2,
        }}
      />
    </div>
  )
}

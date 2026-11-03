"use client"

import { getMemeOverlayStyle, MemeOverlayText } from "@/components/meme-overlay-text"

interface ImageMemeArtworkProps {
  image?: string
  toptext?: string
  bottomtext?: string
  preview?: boolean
}

export function ImageMemeArtwork({ image, toptext, bottomtext, preview = false }: ImageMemeArtworkProps) {
  const textStyle = getMemeOverlayStyle(preview)

  return (
    <div style={{
      position: "relative",
      width: "100%",
      height: "100%",
      containerType: "inline-size",
      background: "black",
    }}>
      {image ? (
        <img
          src={image}
          alt="Image Meme preview"
          style={{
            position: "absolute",
            inset: 0,
            width: "100%",
            height: "100%",
            objectFit: "fill",
            objectPosition: "center",
          }}
        />
      ) : (
        <div
          style={{
            position: "absolute",
            inset: 0,
            background: "linear-gradient(45deg, #333, #666)",
          }}
        />
      )}
      {toptext ? (
        <MemeOverlayText
          text={toptext}
          position="top"
          style={{
            ...textStyle,
            padding: preview ? "4cqw 4cqw 4cqw" : "1rem 1rem 1rem",
          }}
        />
      ) : null}
      {bottomtext ? (
        <MemeOverlayText
          text={bottomtext}
          position="bottom"
          style={{
            ...textStyle,
            padding: preview ? "4cqw 4cqw 4cqw" : "1rem 1rem 1rem",
          }}
        />
      ) : null}
    </div>
  )
}

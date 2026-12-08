"use client"

import { getMemeOverlayStyle, MemeOverlayText } from "@/components/meme-overlay-text"

interface ImageMemeArtworkProps {
  image?: string
  toptext?: string
  bottomtext?: string
  fullScreen?: boolean
}

export function ImageMemeArtwork({
  image,
  toptext,
  bottomtext,
  fullScreen = false,
}: ImageMemeArtworkProps) {
  const textStyle = getMemeOverlayStyle()

  return (
    <div style={{
      position: fullScreen ? "fixed" : "relative",
      inset: fullScreen ? 0 : undefined,
      width: fullScreen ? "100vw" : "100%",
      height: fullScreen ? "100vh" : "100%",
      zIndex: fullScreen ? 9999 : undefined,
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
            padding: "2cqw",
          }}
        />
      ) : null}
      {bottomtext ? (
        <MemeOverlayText
          text={bottomtext}
          position="bottom"
          style={{
            ...textStyle,
            padding: "2cqw",
          }}
        />
      ) : null}
    </div>
  )
}

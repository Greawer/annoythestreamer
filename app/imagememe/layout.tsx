import type { Metadata } from "next"
import type { ReactNode } from "react"

export const metadata: Metadata = {
  title: "ATS: Image Meme",
}

export default function ImageMemeLayout({ children }: { children: ReactNode }) {
  return children
}

import type { Metadata } from "next"
import type { ReactNode } from "react"

export const metadata: Metadata = {
  title: "ATS: Running Meme",
}

export default function RunningMemeLayout({ children }: { children: ReactNode }) {
  return children
}

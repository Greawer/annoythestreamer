import type { Metadata } from "next"
import type { ReactNode } from "react"

export const metadata: Metadata = {
  title: "ATS: Stream Overlay",
}

export default function StreamOverlayLayout({ children }: { children: ReactNode }) {
  return children
}

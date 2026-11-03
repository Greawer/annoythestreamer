import type { Metadata } from "next"
import type { ReactNode } from "react"

export const metadata: Metadata = {
  title: "ATS: Jumpscare Meme",
}

export default function JumpscareMemeLayout({ children }: { children: ReactNode }) {
  return children
}

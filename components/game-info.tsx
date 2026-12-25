import type React from "react"
import { Info } from "lucide-react"

// The "i" in the header of a game drawer. It does nothing when clicked; the text shows on
// hover, on keyboard focus and after a tap. The header has to be `relative`: the text spans it.
export function GameInfo({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="group/info flex">
      <button
        type="button"
        aria-label={label}
        onClick={(event) => event.currentTarget.focus()}
        className="flex size-8 cursor-default items-center justify-center rounded-md text-muted-foreground outline-none hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/50"
      >
        <Info className="size-4" />
      </button>
      <div
        role="note"
        className="pointer-events-none invisible absolute inset-x-0 top-full z-30 mt-1 space-y-2 rounded-md border bg-popover p-3 text-xs leading-relaxed text-popover-foreground shadow-md group-focus-within/info:visible group-hover/info:visible"
      >
        {children}
      </div>
    </div>
  )
}

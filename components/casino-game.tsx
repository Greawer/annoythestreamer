"use client"

import type React from "react"
import { useCallback, useEffect, useRef, useState } from "react"
import { GameInfo } from "@/components/game-info"
import { Button } from "@/components/ui/button"
import { GameConfigForm, useGameConfigChange, type ConfigGroup } from "@/components/clicker-game"
import { gameSprite } from "@/components/site-art"
import { createRequestId, formatPoints } from "@/lib/utils"

const spriteUrl = (name: string) => gameSprite("casino", name)

const REFRESH_MS = 30_000
const MESSAGE_MS = 3000
const ACTION_TIMEOUT_MS = 5000
const ACTION_TRIES = 3
const NO_ANSWER = "The casino did not respond. Try again."
// How long results stay hidden behind their animation. The server announces the new balance
// a little later than this (REVEAL_SECONDS in backend/casino.py).
const COIN_FRAME_MS = 130
const COIN_FRAMES = 6
const DICE_MS = 600
const CARD_MS = 200

const SUITS = ["clubs", "diamonds", "hearts", "spades"]
const RANKS = ["ace", "2", "3", "4", "5", "6", "7", "8", "9", "10", "jack", "queen", "king"]
const SPRITES = [
  ...["silver", "gold"].flatMap((skin) => ["1", "2", "3", "4", "5", "6", "heads", "tails"].map((part) => `coin-${skin}-${part}`)),
  ...["white", "black", "light", "dark"].flatMap((look) => [0, 1, 2, 3, 4, 5, 6].map((value) => `dice-${look}-${value}`)),
  ...["classic", "stripes", "grid", "snake", "checkered"].flatMap((design) => ["red", "blue", "yellow", "green", "black"].map((color) => `card-back-${design}-${color}`)),
  ...SUITS.flatMap((suit) => RANKS.map((rank) => `card-face-${rank}-${suit}`)),
]

type Side = "heads" | "tails"
type Outcome = "win" | "lose" | "tie"
type LookKind = "coin" | "dice" | "design" | "color"
type Look = { id: string; name: string; unlocked: boolean; condition: string; progress: number; needed: number }
type Levels = { start_bet: number; max_bet: number; up: number; down: number; ceiling: number; bet: number; payout: number; enabled: boolean }
type DiceResult = { hand: string; name: string; chance: number; payout: number; value_chance: number | null; value_payout: number | null; values?: Record<string, { chance: number; payout: number }> }
type DiceRound = {
  mode: "house" | "result"
  bet: number
  payout: number
  target: string | null
  dice: number[]
  rolls_left: number
  hand: string
  house: number[] | null
  house_rerolled: number[]
  house_hand: string | null
  outcome: Outcome | null
  paid: number
}
type PokerRound = Omit<DiceRound, "dice" | "rolls_left" | "house" | "house_rerolled"> & {
  cards: string[]
  swaps_left: number
  house: string[] | null
  house_swapped: number[]
}
type CardRound = {
  bet: number
  player: string[]
  dealer: string[]
  player_value: number
  dealer_value: number
  doubled: boolean
  natural: boolean
  can_double: boolean
  outcome: Outcome | null
  paid: number
}
type CasinoState = {
  version: number
  points: number
  look: Record<LookKind, string>
  looks: Record<LookKind, Look[]>
  coin: Levels & { last: { side: Side; result: Side; won: boolean; bet: number; paid: number } | null }
  dice: { enabled: boolean; bets: number[]; payout: number; result_bet: number; results: DiceResult[]; round: DiceRound | null }
  blackjack: Levels & { natural_payout: number; double_enabled: boolean; round: CardRound | null }
  poker: Omit<CasinoState["dice"], "round"> & { round: PokerRound | null }
}
type Game = "coin" | "dice" | "blackjack" | "poker"
type Act = (game: Game | "looks", action: string, body?: Record<string, unknown>, animationMs?: number) => Promise<void>
type GameProps = { state: CasinoState; busy: boolean; act: Act }

const GAMES: { id: Game; label: string }[] = [
  { id: "coin", label: "Coin Flip" },
  { id: "dice", label: "Dice" },
  { id: "poker", label: "Poker" },
  { id: "blackjack", label: "Blackjack" },
]

const price = (points: number) => `${formatPoints(points)}❖`
const signed = (points: number) => (points < 0 ? `−${price(-points)}` : `+${price(points)}`)
const percent = (chance: number) => `${(chance * 100).toFixed(chance < 0.01 ? 3 : 1)}%`
const times = (value: number) => `×${value}`
const fold = (value: number) => `${value}×`
const multiply = (points: number, by: number) => Math.floor(Number((points * by).toFixed(6)))
const calm = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches
const pause = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms))

function Sprite({ name, w, h, className = "", style }: {
  name: string
  w: number
  h: number
  className?: string
  style?: React.CSSProperties
}) {
  return (
    <img
      decoding="sync"
      src={spriteUrl(name)}
      alt=""
      aria-hidden="true"
      draggable={false}
      className={`pointer-events-none max-w-none select-none ${className}`}
      style={{ width: w, height: h, imageRendering: "pixelated", ...style }}
    />
  )
}

// The coin lies in the lower third of its sprite; this shows only that part.
function SmallCoin({ skin }: { skin: string }) {
  return (
    <span className="relative block h-5 w-8 overflow-hidden">
      <Sprite name={`coin-${skin}-heads`} w={32} h={48} className="absolute bottom-0 left-0" />
    </span>
  )
}

// Both card games use the same cards; a face-down card is called "back-<design>-<color>".
const cardBack = (look: CasinoState["look"]) => `back-${look.design}-${look.color}`

function CardSprite({ card, w, h }: { card: string; w: number; h: number }) {
  return <Sprite name={card.startsWith("back") ? `card-${card}` : `card-face-${card}`} w={w} h={h} />
}

function LookPicker({ title, hint, kind, state, busy, act, render }: GameProps & {
  title: string
  hint: string
  kind: LookKind
  render: (look: string) => React.ReactNode
}) {
  // the look that is pointed at, focused or tapped explains under the row how it is unlocked
  const [shown, setShown] = useState<string | null>(null)
  const pointed = state.looks[kind].find((look) => look.id === shown)
  return (
    <section className="flex flex-col gap-1.5">
      <h3 className="text-sm font-semibold">{title}</h3>
      <div className="grid grid-cols-5 gap-1.5" role="group" aria-label={title}>
        {state.looks[kind].map((look) => {
          const chosen = state.look[kind] === look.id
          return (
            <button
              key={look.id}
              type="button"
              data-control-size-exempt
              aria-label={look.unlocked ? look.name : `${look.name}, locked. ${look.condition} (${look.progress}/${look.needed})`}
              aria-pressed={chosen}
              aria-disabled={!look.unlocked || busy}
              onMouseEnter={() => setShown(look.id)}
              onMouseLeave={() => setShown(null)}
              onFocus={() => setShown(look.id)}
              onBlur={() => setShown(null)}
              onClick={() => {
                setShown(look.id)
                if (look.unlocked && !chosen && !busy) void act("looks", "choose", { kind, look: look.id })
              }}
              className={`flex min-w-0 flex-col items-center gap-1 rounded-md border px-0.5 py-1.5 outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50 ${chosen ? "border-primary bg-muted" : ""} ${look.unlocked ? "hover:bg-muted" : "cursor-not-allowed"}`}
            >
              <span className={look.unlocked ? "" : "opacity-40"}>{render(look.id)}</span>
              <span className="text-[0.6875rem] leading-tight">{look.name}</span>
              {!look.unlocked && <span className="text-[0.6875rem] leading-tight text-muted-foreground">{look.progress}/{look.needed}</span>}
            </button>
          )
        })}
      </div>
      <p className="min-h-8 text-xs text-muted-foreground">{pointed ? pointed.condition || "Unlocked from the start" : hint}</p>
    </section>
  )
}

function Customize(props: GameProps) {
  const { design, color } = props.state.look
  const card = (back: string) => <CardSprite card={back} w={39} h={55} />
  return (
    <>
      <LookPicker {...props} title="Card designs" hint="Unlocked by playing poker" kind="design" render={(look) => card(cardBack({ ...props.state.look, design: look, color }))} />
      <LookPicker {...props} title="Card colors" hint="Unlocked by playing blackjack" kind="color" render={(look) => card(cardBack({ ...props.state.look, design, color: look }))} />
      <LookPicker {...props} title="Dice" hint="Unlocked by playing dice" kind="dice" render={(look) => <Sprite name={`dice-${look}-5`} w={33} h={33} />} />
      <LookPicker {...props} title="Coin" hint="Unlocked by flipping coins" kind="coin" render={(look) => <SmallCoin skin={look} />} />
    </>
  )
}

function BetPicker({ levels, bet, disabled, onChange }: {
  levels: Levels
  bet: number
  disabled: boolean
  onChange: (bet: number) => void
}) {
  const lower = Math.max(levels.start_bet, multiply(bet, levels.down))
  const higher = Math.min(levels.ceiling, multiply(bet, levels.up))
  return (
    <div className="grid grid-cols-[4.5rem_1fr_4.5rem] items-center gap-2" role="group" aria-label="Bet">
      <Button type="button" variant="outline" disabled={disabled || lower >= bet} onClick={() => onChange(lower)}>
        {times(levels.down)}
      </Button>
      <div aria-live="polite" className="text-center text-sm">
        <span className="text-xs text-muted-foreground">Bet </span>
        <span className="font-semibold">{price(bet)}</span>
      </div>
      <Button type="button" variant="outline" disabled={disabled || higher <= bet} onClick={() => onChange(higher)}>
        {times(levels.up)}
      </Button>
    </div>
  )
}

// The button that starts a round, with the reason next to it when it cannot be pressed.
function StartButton({ label, bet, points, enabled, busy, missing = "", onClick }: {
  label: string
  bet: number
  points: number
  enabled: boolean
  busy: boolean
  missing?: string
  onClick: () => void
}) {
  const reason = !enabled ? "This game is closed right now" : missing || (points < bet ? "You don't have enough points for this bet" : "")
  return (
    <div className="flex flex-col gap-1">
      <Button type="button" disabled={busy || Boolean(reason)} onClick={onClick}>
        {label}
      </Button>
      <p className="min-h-4 text-center text-xs text-muted-foreground">{reason}</p>
    </div>
  )
}

function Result({ outcome, children }: { outcome: Outcome | null; children: React.ReactNode }) {
  return (
    <p
      role="status"
      className={`flex min-h-6 items-center justify-center text-center text-sm font-semibold ${outcome === "win" ? "text-green-600 dark:text-green-400" : outcome === "lose" ? "text-red-600 dark:text-red-400" : ""}`}
    >
      {children}
    </p>
  )
}

// The bet the player set, or the server's suggestion until they change it. A finished round
// that changes the suggestion or the limit makes the page forget the player's choice, so an
// earlier raise never comes back by itself.
function useBet(levels: Levels) {
  const round = `${levels.bet}:${levels.ceiling}`
  const [own, setOwn] = useState<{ round: string; bet: number } | null>(null)
  if (own && own.round !== round) setOwn(null)
  const bet = own?.round === round ? own.bet : levels.bet
  return [Math.max(levels.start_bet, Math.min(bet, levels.ceiling)), (next: number) => setOwn({ round, bet: next })] as const
}

function CoinFlip({ state, busy, act }: GameProps) {
  const { coin, points } = state
  const [side, setSide] = useState<Side>("heads")
  const [frame, setFrame] = useState<number | null>(null)
  const [bet, setBet] = useBet(coin)
  const { last } = coin
  const flip = async () => {
    let timer = 0
    if (!calm()) {
      setFrame(0)
      timer = window.setInterval(() => setFrame((value) => Math.min((value ?? 0) + 1, COIN_FRAMES - 1)), COIN_FRAME_MS)
    }
    await act("coin", "flip", { side, bet }, COIN_FRAME_MS * COIN_FRAMES)
    window.clearInterval(timer)
    setFrame(null)
  }
  const part = frame === null ? last?.result ?? "heads" : String(frame + 1)
  return (
    <>
      <div className="relative mx-auto" style={{ width: 192, height: 288 }}>
        <Sprite name={`coin-${state.look.coin}-${part}`} w={192} h={288} />
        {frame === null && last && (
          <div className="absolute inset-x-0 top-24">
            <Result outcome={last.won ? "win" : "lose"}>
              {last.result === "heads" ? "Heads!" : "Tails!"} {signed(last.paid - last.bet)}
            </Result>
          </div>
        )}
      </div>
      <div className="grid grid-cols-2 gap-2" role="group" aria-label="Your guess">
        {(["heads", "tails"] as const).map((name) => (
          <Button key={name} type="button" variant={side === name ? "default" : "outline"} aria-pressed={side === name} disabled={busy} className="capitalize" onClick={() => setSide(name)}>
            {name}
          </Button>
        ))}
      </div>
      <BetPicker levels={coin} bet={bet} disabled={busy} onChange={setBet} />
      <StartButton label="Flip" bet={bet} points={points} enabled={coin.enabled} busy={busy} onClick={() => void flip()} />
    </>
  )
}

function DiceRow({ look, dice, chosen, rolling, disabled, onToggle }: {
  look: string
  dice: number[]
  chosen?: number[]
  rolling?: number[]
  disabled?: boolean
  onToggle?: (index: number) => void
}) {
  const [, setTick] = useState(0)
  const moving = Boolean(rolling?.length)
  useEffect(() => {
    if (!moving) return
    const timer = window.setInterval(() => setTick((value) => value + 1), 80)
    return () => window.clearInterval(timer)
  }, [moving])
  return (
    <div className="flex justify-center gap-2">
      {dice.map((value, index) => {
        const shown = rolling?.includes(index) ? 1 + Math.floor(Math.random() * 6) : value
        const picked = chosen?.includes(index)
        const art = <Sprite name={`dice-${look}-${shown}`} w={44} h={44} />
        return onToggle ? (
          <button
            key={index}
            type="button"
            data-control-size-exempt
            aria-label={`Die ${index + 1}: ${value}`}
            aria-pressed={picked}
            disabled={disabled}
            onClick={() => onToggle(index)}
            className={`rounded-lg outline-none transition-transform focus-visible:ring-[3px] focus-visible:ring-ring/50 motion-reduce:transition-none ${picked ? "-translate-y-2 ring-2 ring-primary" : "enabled:hover:-translate-y-0.5"}`}
          >
            {art}
          </button>
        ) : (
          <div key={index}>{art}</div>
        )
      })}
    </div>
  )
}

// How many numbers can be chosen for a hand; "straight" has its own choice.
const VALUE_COUNT: Record<string, number> = { bust: 1, pair: 1, three: 1, four: 1, poker: 1, two_pairs: 2, full_house: 2 }

function describeTarget(target: string, results: DiceResult[]) {
  const [hand, value] = target.split(":")
  const name = results.find((result) => result.hand === hand)?.name ?? hand
  if (!value) return name
  if (hand === "bust") return `${name} without a ${value}`
  if (hand === "straight") return value === "low" ? "Straight 1-5" : "Straight 2-6"
  return `${name} of ${value.split("-").sort().map((number) => `${number}s`).join(" and ")}`
}

type BetMode = "house" | "result"
type HandRound = Pick<DiceRound, "mode" | "bet" | "payout" | "target" | "outcome" | "paid">

// What dice and poker have in common: the bet, the list of hands and the line with the result.
function BetModes({ mode, high, bets, busy, onMode, onHigh }: {
  mode: BetMode
  high: boolean
  bets: number[]
  busy: boolean
  onMode: (mode: BetMode) => void
  onHigh: (high: boolean) => void
}) {
  return (
    <>
      <div className="grid grid-cols-2 gap-2" role="group" aria-label="What to bet on">
        {([["house", "Against the house"], ["result", "Bet on a hand"]] as const).map(([id, label]) => (
          <Button key={id} type="button" size="sm" variant={mode === id ? "default" : "outline"} aria-pressed={mode === id} disabled={busy} className="px-1 text-xs" onClick={() => onMode(id)}>
            {label}
          </Button>
        ))}
      </div>
      {mode === "house" && (
        <div className="grid grid-cols-2 gap-2" role="group" aria-label="Bet">
          {bets.map((amount, index) => (
            <Button key={index} type="button" variant={high === Boolean(index) ? "default" : "outline"} aria-pressed={high === Boolean(index)} disabled={busy} onClick={() => onHigh(Boolean(index))}>
              {price(amount)}
            </Button>
          ))}
        </div>
      )}
    </>
  )
}

function HandList({ results, hand, busy, onPick }: { results: DiceResult[]; hand: string; busy: boolean; onPick: (hand: string) => void }) {
  return (
    <div className="flex flex-col gap-0.5" role="group" aria-label="Hand">
      {results.map((item) => (
        <button
          key={item.hand}
          type="button"
          aria-pressed={hand === item.hand}
          disabled={busy}
          onClick={() => onPick(item.hand)}
          className={`grid grid-cols-[1fr_4rem_4rem] rounded-md px-2 py-1 text-left text-xs outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50 ${hand === item.hand ? "bg-primary text-primary-foreground" : "hover:bg-muted"}`}
        >
          <span className="font-medium">{item.name}</span>
          <span className="text-right">{percent(item.chance)}</span>
          <span className="text-right">{times(item.payout)}</span>
        </button>
      ))}
    </div>
  )
}

function HandOutcome({ round, waiting, describe }: { round: HandRound | null; waiting: boolean; describe: (target: string) => string }) {
  return (
    <Result outcome={waiting ? null : round?.outcome ?? null}>
      {!waiting && round && (
        round.outcome === "tie"
          ? "Tie, you get your bet back"
          : round.outcome
            ? `${round.outcome === "win" ? "You win!" : "You lose."} ${signed(round.paid - round.bet)}`
            : round.target
              ? <span className="font-normal">{price(round.bet)} on {describe(round.target).toLowerCase()}, pays <span className="whitespace-nowrap">{price(multiply(round.bet, round.payout))}</span></span>
              : <span className="font-normal">Bet {price(round.bet)}</span>
      )}
    </Result>
  )
}

function Dice({ state, busy, act }: GameProps) {
  const { dice, points } = state
  const { round, results } = dice
  const [mode, setMode] = useState<BetMode>(round?.mode ?? "house")
  const [high, setHigh] = useState(false)
  const [hand, setHand] = useState(round?.target?.split(":")[0] ?? "pair")
  const [values, setValues] = useState<string[]>([])
  const [chosen, setChosen] = useState<number[]>([])
  const [rolling, setRolling] = useState<number[]>([])
  const active = Boolean(round && !round.outcome)
  const result = results.find((item) => item.hand === hand) ?? results[0]
  const count = VALUE_COUNT[hand] ?? 0
  const specific = values.length > 0
  const complete = !specific || hand === "straight" || values.length === count
  const target = specific ? `${hand}:${[...values].sort().reverse().join("-")}` : hand
  const chance = specific ? result.value_chance ?? result.chance : result.chance
  const payout = specific ? result.value_payout ?? result.payout : result.payout
  const bet = mode === "house" ? dice.bets[high ? 1 : 0] : dice.result_bet

  const roll = async (indexes: number[], action: string, body: Record<string, unknown>) => {
    if (!calm()) setRolling(indexes)
    await act("dice", action, body, DICE_MS)
    setRolling([])
    setChosen([])
  }
  const pickValue = (value: string) => setValues((current) =>
    current.includes(value) ? current.filter((other) => other !== value) : [...current, value].slice(-Math.max(1, count)))
  const showHouse = round ? round.mode === "house" : mode === "house"
  const rerolled = round?.house_rerolled ?? []

  return (
    <>
      <div className="flex flex-col gap-2">
        {showHouse && (
          <div className="flex flex-col gap-1">
            <div className="flex justify-between text-xs text-muted-foreground">
              <span>House</span>
              <span>{rolling.length ? "" : round?.house_hand ?? ""}</span>
            </div>
            <DiceRow look={state.look.dice} dice={(!rolling.length && round?.house) || [0, 0, 0, 0, 0]} />
            <p className="min-h-4 text-center text-xs text-muted-foreground">
              {!rolling.length && rerolled.length > 0 && `Rerolled ${rerolled.join(", then ")}`}
            </p>
          </div>
        )}
        <div className="flex justify-between text-xs text-muted-foreground">
          <span>You</span>
          <span>{rolling.length || !round ? "" : round.hand}</span>
        </div>
        <DiceRow
          look={state.look.dice}
          dice={round?.dice ?? [0, 0, 0, 0, 0]}
          chosen={chosen}
          rolling={rolling}
          disabled={!active || busy}
          onToggle={(index) => setChosen((current) => current.includes(index) ? current.filter((other) => other !== index) : [...current, index])}
        />
        <HandOutcome round={round} waiting={rolling.length > 0} describe={(value) => describeTarget(value, results)} />
      </div>

      {active && round ? (
        <div className="flex flex-col gap-1">
          <div className="grid grid-cols-2 gap-2">
            <Button type="button" disabled={busy || !chosen.length} onClick={() => void roll(chosen, "reroll", { dice: chosen })}>
              Reroll{chosen.length ? ` ${chosen.length}` : ""}
            </Button>
            <Button type="button" variant="outline" disabled={busy} onClick={() => { setChosen([]); void act("dice", "stand") }}>
              Stand
            </Button>
          </div>
          <p className="text-center text-xs text-muted-foreground">
            Click the dice you want to reroll. {round.rolls_left === 1 ? "1 reroll" : `${round.rolls_left} rerolls`} left.
          </p>
        </div>
      ) : (
        <>
          <BetModes mode={mode} high={high} bets={dice.bets} busy={busy} onMode={setMode} onHigh={setHigh} />
          {mode === "result" && (
            <div className="flex flex-col gap-2">
              <HandList results={results} hand={hand} busy={busy} onPick={(next) => { setHand(next); setValues([]) }} />
              {/* always the same height, so the Roll button stays where it is */}
              <div className="flex h-9 items-center justify-center gap-1.5" role="group" aria-label="Exact numbers (optional)">
                {hand === "straight" && ([["low", "1 to 5"], ["high", "2 to 6"]] as const).map(([id, label]) => (
                  <Button key={id} type="button" size="sm" variant={values.includes(id) ? "default" : "outline"} aria-pressed={values.includes(id)} disabled={busy} onClick={() => pickValue(id)}>
                    {label}
                  </Button>
                ))}
                {/* a bust always has a 1 and a 6, so only one of the others can be missing */}
                {count > 0 && (hand === "bust" ? ["2", "3", "4", "5"] : ["1", "2", "3", "4", "5", "6"]).map((value) => (
                  <button
                    key={value}
                    type="button"
                    data-control-size-exempt
                    aria-label={`${value}s`}
                    aria-pressed={values.includes(value)}
                    disabled={busy}
                    onClick={() => pickValue(value)}
                    className={`rounded-md outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50 ${values.includes(value) ? "ring-2 ring-primary" : "opacity-60 hover:opacity-100"}`}
                  >
                    <Sprite name={`dice-${state.look.dice}-${value}`} w={33} h={33} />
                  </button>
                ))}
              </div>
              <p className="min-h-8 text-center text-xs text-muted-foreground">
                {complete && <>{describeTarget(target, results)}: {percent(chance)}, {price(bet)} pays <span className="whitespace-nowrap">{price(multiply(bet, payout))}</span></>}
                {!specific && (count > 0 || hand === "straight") && <><br />Pick {count === 2 ? "two numbers" : hand === "straight" ? "one" : hand === "bust" ? "the missing number" : "a number"} for a bigger payout</>}
              </p>
            </div>
          )}
          <StartButton
            label="Roll"
            bet={bet}
            points={points}
            enabled={dice.enabled}
            busy={busy}
            missing={mode === "result" && !complete ? "Pick a second number" : ""}
            onClick={() => {
              setChosen([])
              void roll([0, 1, 2, 3, 4], "roll", mode === "house" ? { mode, bet } : { mode, target })
            }}
          />
        </>
      )}
    </>
  )
}

const CARD_W = 117
const CARD_H = 165
const TABLE_W = 318

function Hand({ label, cards, value, delayFrom }: { label: string; cards: string[]; value: string; delayFrom: number }) {
  const step = Math.min(72, (TABLE_W - CARD_W) / Math.max(1, cards.length - 1))
  return (
    <div className="flex flex-col gap-1">
      <div className="flex justify-between text-xs text-muted-foreground">
        <span>{label}</span>
        <span>{value}</span>
      </div>
      <div className="relative" style={{ height: CARD_H }}>
        {cards.map((card, index) => (
          <div
            key={`${index}-${card}`}
            className="absolute top-0"
            style={{ left: index * step, animation: `casino-card ${CARD_MS}ms ease-out ${Math.max(0, index - delayFrom) * CARD_MS}ms both` }}
          >
            <CardSprite card={card} w={CARD_W} h={CARD_H} />
          </div>
        ))}
      </div>
    </div>
  )
}

const cardNames = (cards: string[]) => cards.map((card) => card.replace("-", " of ")).join(", ")

function Blackjack({ state, busy, act }: GameProps) {
  const { blackjack, points } = state
  const { round } = blackjack
  const [bet, setBet] = useBet(blackjack)
  const active = Boolean(round && !round.outcome)
  const play = (action: string, body: Record<string, unknown> = {}) => act("blackjack", action, body)
  // The dealer's cards are turned over one after the other; the result waits for the last one.
  const cards = round ? [...round.player, "", ...round.dealer].join() : ""
  const dealt = round?.outcome ? round.dealer.length : 0
  const [settledCards, setSettledCards] = useState(cards)
  useEffect(() => {
    const timer = window.setTimeout(() => setSettledCards(cards), calm() ? 0 : Math.min(1100, dealt * CARD_MS))
    return () => window.clearTimeout(timer)
  }, [cards, dealt])
  const settled = active || settledCards === cards
  const finished = Boolean(round?.outcome) && settled
  const back = cardBack(state.look)
  const waiting = busy || !settled
  const stake = round ? round.bet * (round.doubled ? 2 : 1) : 0
  return (
    <>
      <Hand
        label="Dealer"
        cards={round ? active ? [...round.dealer, back] : round.dealer : [back, back]}
        value={round && (active || finished) ? String(round.dealer_value) : ""}
        delayFrom={round && !active ? 0 : 1}
      />
      <Result outcome={finished ? round?.outcome ?? null : null}>
        {finished && round && (
          round.outcome === "tie"
            ? "Tie, you get your bet back"
            : `${round.natural ? "Blackjack!" : round.outcome === "win" ? "You win!" : round.player_value > 21 ? "Bust." : "You lose."} ${signed(round.paid - stake)}`
        )}
        {active && round && <span className="font-normal">Bet {price(stake)}</span>}
      </Result>
      <Hand label="You" cards={round?.player ?? [back, back]} value={round ? String(round.player_value) : ""} delayFrom={round && round.player.length > 2 ? round.player.length - 1 : 0} />
      <p className="sr-only" aria-live="polite">
        {round && `You have ${cardNames(round.player)}. The dealer shows ${cardNames(round.dealer)}.`}
      </p>
      {active && round ? (
        <div className="flex flex-col gap-1">
          <div className="grid grid-cols-3 gap-2">
            <Button type="button" disabled={busy} onClick={() => void play("hit")}>Hit</Button>
            <Button type="button" variant="outline" disabled={busy} onClick={() => void play("stand")}>Stand</Button>
            <Button type="button" variant="outline" disabled={busy || !round.can_double || points < round.bet} onClick={() => void play("double")}>Double</Button>
          </div>
          <p className="min-h-4 text-center text-xs text-muted-foreground">
            {round.can_double && points < round.bet ? "You don't have enough points to double" : ""}
          </p>
        </div>
      ) : (
        <>
          <BetPicker levels={blackjack} bet={bet} disabled={waiting} onChange={setBet} />
          <StartButton label="Deal" bet={bet} points={points} enabled={blackjack.enabled} busy={waiting} onClick={() => void play("deal", { bet })} />
        </>
      )}
    </>
  )
}

type Pick2 = { id: string; label: string; name: string }
const CARD_VALUES: Pick2[] = [
  ...["2", "3", "4", "5", "6", "7", "8", "9", "10"].map((id) => ({ id, label: id, name: `${id}s` })),
  { id: "jack", label: "J", name: "jacks" },
  { id: "queen", label: "Q", name: "queens" },
  { id: "king", label: "K", name: "kings" },
  { id: "ace", label: "A", name: "aces" },
]
const SUIT_PICKS: Pick2[] = [
  { id: "clubs", label: "♣", name: "clubs" },
  { id: "diamonds", label: "♦", name: "diamonds" },
  { id: "hearts", label: "♥", name: "hearts" },
  { id: "spades", label: "♠", name: "spades" },
]
// What can be chosen for a hand on top of the hand itself.
function cardPicks(hand: string): { count: number; options: Pick2[]; hint: string } {
  if (hand === "high_card") return { count: 1, options: CARD_VALUES.slice(5), hint: "Pick the highest card" }
  if (hand.endsWith("flush")) return { count: 1, options: SUIT_PICKS, hint: "Pick a suit" }
  if (hand === "straight") return { count: 1, options: CARD_VALUES.slice(3), hint: "Pick its highest card" }
  if (hand === "two_pairs" || hand === "full_house") return { count: 2, options: CARD_VALUES, hint: "Pick two cards" }
  return { count: 1, options: CARD_VALUES, hint: "Pick a card" }
}

function describeCards(target: string, results: DiceResult[]) {
  const [hand, value] = target.split(":")
  const name = results.find((result) => result.hand === hand)?.name ?? hand.replaceAll("_", " ")
  if (!value) return name
  const { options } = cardPicks(hand)
  if (hand === "straight") return `${name} up to ${value}`
  if (hand === "high_card") return `${name}: ${value[0].toUpperCase()}${value.slice(1)}`
  return `${name} of ${value.split("-").map((id) => options.find((option) => option.id === id)?.name).join(" and ")}`
}

// Big enough to read, and overlapping no more than the suit in the middle of an ace allows.
const POKER_CARD_W = 86
const POKER_CARD_H = 121
const SWAP_MS = 350

function CardRow({ cards, chosen, disabled, onToggle }: {
  cards: string[]
  chosen?: number[]
  disabled?: boolean
  onToggle?: (index: number) => void
}) {
  const place = (card: string, index: number) => {
    const picked = chosen?.includes(index)
    const marginLeft = index ? (TABLE_W - POKER_CARD_W) / 4 - POKER_CARD_W : 0
    const art = (
      <div key={card} style={{ animation: `casino-card ${CARD_MS}ms ease-out both` }}>
        <CardSprite card={card} w={POKER_CARD_W} h={POKER_CARD_H} />
      </div>
    )
    return onToggle ? (
      <button
        key={index}
        type="button"
        data-control-size-exempt
        aria-label={`Card ${index + 1}: ${card.startsWith("back") ? "face down" : cardNames([card])}`}
        aria-pressed={picked}
        disabled={disabled}
        onClick={() => onToggle(index)}
        style={{ marginLeft }}
        className={`rounded-lg outline-none transition-transform focus-visible:ring-[3px] focus-visible:ring-ring/50 motion-reduce:transition-none ${picked ? "-translate-y-3 ring-2 ring-primary" : "enabled:hover:-translate-y-0.5"}`}
      >
        {art}
      </button>
    ) : (
      <div key={index} style={{ marginLeft }}>{art}</div>
    )
  }
  return (
    <div className="mt-2 flex justify-center">{cards.map(place)}</div>
  )
}

function Poker({ state, busy, act }: GameProps) {
  const { poker, points } = state
  const { round, results } = poker
  const [mode, setMode] = useState<BetMode>(round?.mode ?? "house")
  const [high, setHigh] = useState(false)
  const [picked, setHand] = useState(round?.target?.split(":")[0] ?? "pair")
  const [values, setValues] = useState<string[]>([])
  const [chosen, setChosen] = useState<number[]>([])
  const [turning, setTurning] = useState<number[]>([])
  const active = Boolean(round && !round.outcome)
  const waiting = turning.length > 0
  // a hand can disappear from the list when its bets are turned off
  const result = results.find((item) => item.hand === picked) ?? results[0]
  const hand = result.hand
  const { count, options, hint } = cardPicks(hand)
  const own = options.filter((option) => values.includes(option.id)).map((option) => option.id)
  const specific = own.length > 0
  const complete = !specific || own.length === count
  const target = specific ? `${hand}:${own.join("-")}` : hand
  const single = result.values?.[own[0]]
  const chance = single?.chance ?? (specific ? result.value_chance ?? result.chance : result.chance)
  const payout = single?.payout ?? (specific ? result.value_payout ?? result.payout : result.payout)
  const bet = mode === "house" ? poker.bets[high ? 1 : 0] : poker.result_bet
  const back = cardBack(state.look)
  const backs = [back, back, back, back, back]

  // Cards that are replaced lie face down until the new ones arrive.
  const play = async (action: string, body: Record<string, unknown> = {}, indexes: number[] = []) => {
    if (!calm()) setTurning(indexes)
    setChosen([])
    await act("poker", action, body, indexes.length ? SWAP_MS : 0)
    setTurning([])
  }
  const pickValue = (value: string) => setValues((current) =>
    current.includes(value) ? current.filter((other) => other !== value) : [...current, value].slice(-Math.max(1, count)))
  const showHouse = (active && round ? round.mode : mode) === "house"
  const swapped = round?.house_swapped ?? []

  return (
    <>
      <div className="flex flex-col gap-2">
        {showHouse && (
          <div className="flex flex-col gap-1">
            <div className="flex justify-between text-xs text-muted-foreground">
              <span>House</span>
              <span>{waiting ? "" : round?.house_hand ?? ""}</span>
            </div>
            <CardRow cards={(!waiting && round?.house) || backs} />
            <p className="min-h-4 text-center text-xs text-muted-foreground">
              {!waiting && swapped.length > 0 && `Swapped ${swapped.join(", then ")}`}
            </p>
          </div>
        )}
        <div className="flex justify-between text-xs text-muted-foreground">
          <span>You</span>
          <span>{waiting || !round ? "" : round.hand}</span>
        </div>
        <CardRow
          cards={(round?.cards ?? backs).map((card, index) => turning.includes(index) ? back : card)}
          chosen={chosen}
          disabled={!active || busy}
          onToggle={(index) => setChosen((current) => current.includes(index) ? current.filter((other) => other !== index) : [...current, index])}
        />
        <HandOutcome round={round} waiting={waiting} describe={(value) => describeCards(value, results)} />
      </div>

      {active && round ? (
        <div className="flex flex-col gap-1">
          <div className="grid grid-cols-2 gap-2">
            <Button type="button" disabled={busy || !chosen.length} onClick={() => void play("swap", { cards: chosen }, chosen)}>
              Swap{chosen.length ? ` ${chosen.length}` : ""}
            </Button>
            <Button type="button" variant="outline" disabled={busy} onClick={() => void play("stand")}>
              Stand
            </Button>
          </div>
          <p className="text-center text-xs text-muted-foreground">
            Click the cards you want to swap. {round.swaps_left === 1 ? "1 swap" : `${round.swaps_left} swaps`} left.
          </p>
        </div>
      ) : (
        <>
          <BetModes mode={mode} high={high} bets={poker.bets} busy={busy} onMode={setMode} onHigh={setHigh} />
          {mode === "result" && (
            <div className="flex flex-col gap-2">
              <HandList results={results} hand={hand} busy={busy} onPick={(next) => { setHand(next); setValues([]) }} />
              {/* always the same height, so the Deal button stays where it is */}
              <div className="flex h-[4.5rem] flex-wrap content-center items-center justify-center gap-1.5" role="group" aria-label={`${hint} (optional)`}>
                {options.map((option) => (
                  <Button key={option.id} type="button" size="sm" variant={own.includes(option.id) ? "default" : "outline"} aria-label={option.name} aria-pressed={own.includes(option.id)} disabled={busy} className="h-8 w-9 px-0" onClick={() => pickValue(option.id)}>
                    {option.label}
                  </Button>
                ))}
              </div>
              <p className="min-h-8 text-center text-xs text-muted-foreground">
                {complete && <>{describeCards(target, results)}: {percent(chance)}, {price(bet)} pays <span className="whitespace-nowrap">{price(multiply(bet, payout))}</span></>}
                {!specific && count > 0 && <><br />{hint} for a bigger payout</>}
              </p>
            </div>
          )}
          <StartButton
            label="Deal"
            bet={bet}
            points={points}
            enabled={poker.enabled}
            busy={busy}
            missing={mode === "result" && !complete ? "Pick a second card" : ""}
            onClick={() => void play("deal", mode === "house" ? { mode, bet } : { mode, target }, [0, 1, 2, 3, 4])}
          />
        </>
      )}
    </>
  )
}

// The rules use the values from Admin -> Casino, so they change together with the settings.
function BetRules({ levels }: { levels: Levels }) {
  if (levels.max_bet <= levels.start_bet) return <p>The bet is always {price(levels.start_bet)}.</p>
  return (
    <p>
      Betting starts at {price(levels.start_bet)} and goes up to {price(levels.max_bet)}. After a win you can choose
      to {fold(levels.up)} the stakes and while above {price(levels.start_bet)} you can always choose
      to {fold(levels.down)} the stakes. On a loss, {fold(levels.down)} multiplier is automatically applied.
    </p>
  )
}

function HandBetRules({ game, picks }: { game: Pick<CasinoState["dice"], "bets" | "payout" | "result_bet">; picks: string }) {
  const [low, high] = game.bets
  return (
    <>
      <p>
        When playing against the house both of you aim to get the best possible hand while not seeing the other
        player&apos;s hand. Bet {low === high ? price(low) : `either ${price(low)} or ${price(high)}`} and beat the house
        and win {fold(game.payout)} the bet amount.
      </p>
      <p>
        When betting on a hand you bet {price(game.result_bet)} and choose the outcome you want to aim for. You can either
        bet on just a hand or a hand with specific {picks}. The winnings are based off of the probability of such hand
        occurring.
      </p>
    </>
  )
}

function Rules({ game, state }: { game: Game; state: CasinoState | null }) {
  if (!state) return <p>Loading...</p>
  if (game === "coin") {
    return (
      <>
        <p>
          Bet on heads or tails and flip the coin for a possibility to win {fold(state.coin.payout)} the amount of points.
        </p>
        <BetRules levels={state.coin} />
      </>
    )
  }
  if (game === "dice") {
    return (
      <>
        <p>Roll five dice and reroll any number of them up to two times aiming for the best hand.</p>
        <HandBetRules game={state.dice} picks="dice numbers" />
        <p>
          Hands in order from weakest to strongest: {state.dice.results.map((result) => result.name.toLowerCase()).join(", ")}.
        </p>
      </>
    )
  }
  if (game === "poker") {
    return (
      <>
        <p>
          Get dealt five cards and swap any number of them up to two times aiming for the best hand. Swapped cards or cards
          the opponent got cannot be dealt to you.
        </p>
        <HandBetRules game={state.poker} picks="card values or suits" />
        <p>
          Hands in order from weakest to strongest: high card, one pair, two pairs, three of a kind, straight, flush, full
          house, four of a kind, straight flush, royal flush.
        </p>
      </>
    )
  }
  return (
    <>
      <p>
        Aim to get closer to 21 than the dealer without going over. Aces count as either 1 or 11, face cards as 10. The
        dealer will draw until he matches or beats 17.
      </p>
      <p>
        A win pays {fold(state.blackjack.payout)} the bet, a natural blackjack
        pays {fold(state.blackjack.natural_payout)}. A tie returns the bet and doesn&apos;t ruin the streak.
        {state.blackjack.double_enabled && " By doubling you can double your bet for exactly one more card."}
      </p>
      <BetRules levels={state.blackjack} />
    </>
  )
}

export function CasinoDrawer({ username, open, animate, onOpenChange }: {
  username: string
  open: boolean
  animate: boolean
  onOpenChange: (open: boolean) => void
}) {
  const [state, setState] = useState<CasinoState | null>(null)
  const [game, setGame] = useState<Game>("coin")
  const [customizing, setCustomizing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState("")
  const busyRef = useRef(false)
  const versionRef = useRef(-1)

  // Answers can arrive out of order; an older casino never replaces a newer one.
  const receive = useCallback((next: CasinoState) => {
    if (next.version < versionRef.current) return
    versionRef.current = next.version
    setState(next)
  }, [])

  const load = useCallback(async () => {
    try {
      const response = await fetch("/api/casino/state", { cache: "no-store" })
      if (!response.ok) return
      const next = await response.json()
      // a running animation shows its own result when it ends
      if (!busyRef.current) receive(next)
    } catch {
      // The next refresh tries again.
    }
  }, [receive])

  useEffect(() => {
    versionRef.current = -1
    setState(null)
  }, [username])

  useEffect(() => {
    if (!open) return
    void load()
    const timer = window.setInterval(() => void load(), REFRESH_MS)
    return () => window.clearInterval(timer)
  }, [open, username, load])

  useGameConfigChange("casino", load)

  // Load every sprite when the casino is first opened, so cards never appear late.
  const preloadedRef = useRef<HTMLImageElement[]>([])
  useEffect(() => {
    if (!open || preloadedRef.current.length) return
    preloadedRef.current = [...new Set(SPRITES.map(spriteUrl))].map((url) => {
      const image = new Image()
      image.src = url
      return image
    })
  }, [open])

  useEffect(() => {
    if (!message) return
    const timer = window.setTimeout(() => setMessage(""), MESSAGE_MS)
    return () => window.clearTimeout(timer)
  }, [message])

  // A request that hangs is sent again; the server counts the same id only once.
  const post = async (body: Record<string, unknown>) => {
    for (let attempt = 1; ; attempt++) {
      try {
        const response = await fetch("/api/casino/action", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
          signal: AbortSignal.timeout(ACTION_TIMEOUT_MS),
        })
        const result = await response.json().catch(() => null)
        if (result && response.ok) return { result: result as CasinoState, error: "" }
        if (response.status < 500) return { result: null, error: String(result?.message || NO_ANSWER) }
      } catch {
        // no connection or no answer in time
      }
      if (attempt === ACTION_TRIES) return { result: null, error: NO_ANSWER }
      await pause(300 * attempt)
    }
  }

  const act: Act = async (target, action, body = {}, animationMs = 0) => {
    if (busyRef.current) return
    busyRef.current = true
    setBusy(true)
    setMessage("")
    const started = performance.now()
    const { result, error } = await post({ game: target, action, request_id: createRequestId(), ...body })
    if (result && !calm()) {
      await pause(Math.max(0, animationMs - (performance.now() - started)))
    }
    busyRef.current = false
    if (result) receive(result)
    else {
      setMessage(error)
      await load()
    }
    setBusy(false)
  }

  if (!username) return null

  return (
    <aside
      id="casino-drawer"
      aria-label="Casino"
      aria-hidden={!open}
      inert={!open}
      onKeyDown={(event) => event.key === "Escape" && onOpenChange(false)}
      className={`fixed left-0 top-0 z-50 flex h-[var(--app-dvh,100dvh)] w-[min(22rem,calc(100vw_-_2rem))] flex-col gap-4 overflow-y-auto overflow-x-hidden border-r bg-card p-4 ${animate ? "transition-transform duration-200 ease-in-out motion-reduce:transition-none" : ""} ${open ? "translate-x-0 shadow-xl" : "-translate-x-full"}`}
    >
      <div className="relative z-30 flex items-center justify-between">
        <h2 className="text-base font-semibold">Casino</h2>
        <div className="flex items-center gap-1">
          <Button type="button" variant={customizing ? "default" : "outline"} size="sm" aria-pressed={customizing} disabled={!state} onClick={() => setCustomizing(!customizing)}>
            Customize
          </Button>
          <GameInfo label={`About ${GAMES.find(({ id }) => id === game)?.label}`}>
            <Rules game={game} state={state} />
          </GameInfo>
          <Button type="button" variant="ghost" size="sm" onClick={() => onOpenChange(false)} aria-label="Close casino">
            ✕
          </Button>
        </div>
      </div>

      <div className="grid shrink-0 grid-cols-2 gap-2" role="group" aria-label="Casino games">
        {GAMES.map(({ id, label }) => (
          <Button key={id} type="button" size="sm" variant={game === id && !customizing ? "default" : "outline"} aria-pressed={game === id && !customizing} disabled={busy} className="px-1 text-xs" onClick={() => { setGame(id); setCustomizing(false) }}>
            {label}
          </Button>
        ))}
      </div>

      {!state && <p className="text-sm text-muted-foreground">Loading...</p>}
      {state && customizing && <Customize state={state} busy={busy} act={act} />}
      {/* only hidden while customizing, so a chosen bet or hand is still there afterwards */}
      <div className={customizing ? "hidden" : "contents"}>
        {state && game === "coin" && <CoinFlip state={state} busy={busy} act={act} />}
        {state && game === "dice" && <Dice state={state} busy={busy} act={act} />}
        {state && game === "blackjack" && <Blackjack state={state} busy={busy} act={act} />}
        {state && game === "poker" && <Poker state={state} busy={busy} act={act} />}
      </div>
      {message && <p role="alert" className="text-center text-xs text-destructive">{message}</p>}
      <style>{`@keyframes casino-card{from{opacity:0;transform:translateY(-12px)}}@media (prefers-reduced-motion:reduce){#casino-drawer *{animation:none!important}}`}</style>
    </aside>
  )
}

const LEVEL_FIELDS = (game: string) => [
  { key: `${game}_start_bet`, label: "Starting bet", step: "1" },
  { key: `${game}_max_bet`, label: "Highest bet", step: "1" },
  { key: `${game}_up`, label: "Raise multiplier", step: "any" },
  { key: `${game}_down`, label: "Lower multiplier", step: "any" },
  { key: `${game}_payout`, label: "Payout multiplier", step: "any" },
]
const NATURAL_FIELD = { key: "blackjack_natural_payout", label: "Blackjack payout", step: "any" }
const HAND_SECTIONS = (game: string, extra: ConfigGroup["fields"] = []): ConfigGroup[] => [
  {
    title: "Against the house",
    fields: [
      { key: `${game}_bet_low`, label: "Lower bet", step: "1" },
      { key: `${game}_bet_high`, label: "Higher bet", step: "1" },
      { key: `${game}_payout`, label: "Payout multiplier", step: "any" },
    ],
  },
  {
    title: "Bet on a hand",
    fields: [
      { key: `${game}_result_bet`, label: "Bet", step: "1" },
      { key: `${game}_return_percent`, label: "Return (%)", step: "1" },
      ...extra,
    ],
  },
]
const PRICE_GROUPS: ConfigGroup[] = [
  { title: "Coin Flip", fields: LEVEL_FIELDS("coin") },
  { title: "Dice", fields: [], sections: HAND_SECTIONS("dice") },
  { title: "Poker", fields: [], sections: HAND_SECTIONS("poker") },
  { title: "Blackjack", fields: [...LEVEL_FIELDS("blackjack"), NATURAL_FIELD] },
]
const openField = (game: string) => ({ key: `${game}_enabled`, label: "Open", step: "1", toggle: true })
const ADMIN_GROUPS: ConfigGroup[] = [
  { title: "Coin Flip", fields: [openField("coin"), ...LEVEL_FIELDS("coin")] },
  { title: "Dice", fields: [openField("dice")], sections: HAND_SECTIONS("dice") },
  {
    title: "Poker",
    fields: [openField("poker")],
    sections: HAND_SECTIONS("poker", [
      { key: "poker_rare_flushes_enabled", label: "Allow straight flush and royal flush", step: "1", toggle: true },
    ]),
  },
  {
    title: "Blackjack",
    fields: [
      openField("blackjack"),
      ...LEVEL_FIELDS("blackjack"),
      NATURAL_FIELD,
      { key: "blackjack_double_enabled", label: "Allow doubling", step: "1", toggle: true },
    ],
  },
  {
    // the same order as on the Customize screen
    title: "Customization",
    fields: [],
    sections: [
      {
        title: "Poker (card designs)",
        rows: true,
        fields: [
          { key: "poker_stripes_wins", label: "Stripes: wins against the house", step: "1" },
          { key: "poker_grid_wins", label: "Grid: won bets on a hand", step: "1" },
          { key: "poker_snake_streak", label: "Snake: wins in a row against the house", step: "1" },
          { key: "poker_checkered_chance", label: "Checkered: win on a hand with at most this chance (%)", step: "any" },
        ],
      },
      {
        title: "Blackjack (card colors)",
        rows: true,
        fields: [
          { key: "blackjack_blue_wins", label: "Blue: wins", step: "1" },
          { key: "blackjack_yellow_streak", label: "Yellow: wins in a row", step: "1" },
          { key: "blackjack_green_doubles", label: "Green: wins by doubling", step: "1" },
          { key: "blackjack_black_naturals", label: "Black: natural blackjacks", step: "1" },
        ],
      },
      {
        title: "Dice",
        rows: true,
        fields: [
          { key: "dice_black_wins", label: "Black: wins against the house", step: "1" },
          { key: "dice_light_wins", label: "Light wood: won bets on a hand", step: "1" },
          { key: "dice_dark_chance", label: "Dark wood: win on a hand with at most this chance (%)", step: "any" },
        ],
      },
      { title: "Coin", rows: true, fields: [{ key: "coin_gold_wins", label: "Gold: wins", step: "1" }] },
    ],
  },
]

export function CasinoAdminPanel() {
  return <GameConfigForm endpoint="/api/admin/casino" name="casino" groups={ADMIN_GROUPS} collapsible />
}

export function CasinoPricingPanel({ saveRef }: { saveRef: React.MutableRefObject<(() => Promise<void>) | null> }) {
  return <GameConfigForm endpoint="/api/admin/casino" name="casino" groups={PRICE_GROUPS} saveRef={saveRef} />
}

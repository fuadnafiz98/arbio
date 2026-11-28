import * as React from "react"

import { Button } from "@workspace/ui/components/button"
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@workspace/ui/components/empty"
import * as Icons from "@workspace/ui/components/icons"
import {
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
  InputGroupText,
} from "@workspace/ui/components/input-group"
import { ArbioWordmark, Logo } from "@workspace/ui/components/logo"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@workspace/ui/components/table"
import { toast } from "@workspace/ui/components/toast"
import { cn } from "@workspace/ui/lib/utils"

import { DocSection, Preview, PreviewGrid } from "@/components/doc-section"

/* ---------- live theme reading ---------- */

/* Bumps whenever the theme class on <html> changes, so computed values are read again. */
function useThemeVersion() {
  const [version, setVersion] = React.useState(0)
  React.useEffect(() => {
    const observer = new MutationObserver(() => setVersion((v) => v + 1))
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["class", "style"],
    })
    return () => observer.disconnect()
  }, [])
  return version
}

function usePrefersReducedMotion() {
  const [reduced, setReduced] = React.useState(false)
  React.useEffect(() => {
    const query = window.matchMedia("(prefers-reduced-motion: reduce)")
    const update = () => setReduced(query.matches)
    update()
    query.addEventListener("change", update)
    return () => query.removeEventListener("change", update)
  }, [])
  return reduced
}

type RGBA = [number, number, number, number]

let colorCanvas: CanvasRenderingContext2D | null = null

/* Any computed colour string to sRGB 0–255 plus alpha. rgb()/rgba() are parsed; anything else goes through a canvas. */
function parseColor(css: string): RGBA {
  const match = css.match(/^rgba?\(([^)]+)\)$/)
  if (match) {
    const parts = match[1]
      .split(/[\s,/]+/)
      .filter(Boolean)
      .map(Number)
    return [parts[0], parts[1], parts[2], parts[3] ?? 1]
  }
  colorCanvas ??= document
    .createElement("canvas")
    .getContext("2d", { willReadFrequently: true })
  if (!colorCanvas) return [0, 0, 0, 1]
  colorCanvas.clearRect(0, 0, 1, 1)
  colorCanvas.fillStyle = css
  colorCanvas.fillRect(0, 0, 1, 1)
  const d = colorCanvas.getImageData(0, 0, 1, 1).data
  return [d[0], d[1], d[2], d[3] / 255]
}

function over(top: RGBA, bottom: RGBA): RGBA {
  const a = top[3]
  return [
    top[0] * a + bottom[0] * (1 - a),
    top[1] * a + bottom[1] * (1 - a),
    top[2] * a + bottom[2] * (1 - a),
    1,
  ]
}

function luminance([r, g, b]: RGBA) {
  const channel = (c: number) => {
    const s = c / 255
    return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
  }
  return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)
}

/* WCAG 2 contrast ratio of text on a surface; both are flattened onto the page background first. */
function contrast(text: RGBA, surface: RGBA, page: RGBA) {
  const bg = over(surface, page)
  const fg = over(text, bg)
  const [hi, lo] = [luminance(fg), luminance(bg)].sort((a, b) => b - a)
  return (hi + 0.05) / (lo + 0.05)
}

function grade(ratio: number) {
  if (ratio >= 7) return "AAA"
  if (ratio >= 4.5) return "AA"
  if (ratio >= 3) return "AA large"
  return "Fails"
}

/* ---------- brand ---------- */

const brandNotes = [
  "The mark draws in currentColor, so set its colour with a text-* token, never a fill.",
  "Use the Arbio brand tile (bg-brand #ddf299 with text-brand-foreground #121212) for signature badges and app icons.",
  "Keep clear space of half the mark’s width on every side; don’t go below 16px.",
  "Pair the Arbio wordmark with Allo at 550/600 for UI copy and Maple Mono for IDs, codes, and category pills.",
]

function BrandSection() {
  const sizes = [16, 24, 32, 48]
  return (
    <DocSection
      id="brand"
      title="Brand"
      description="Arbio’s architectural mark, wordmark, and #ddf299 highlight integrated into the Mono design system."
    >
      <PreviewGrid>
        <Preview label="On the canvas">
          <div className="flex min-h-40 flex-wrap items-end justify-center gap-6 rounded-lg bg-background p-6 text-title ring-1 ring-border/50 ring-inset">
            {sizes.map((size) => (
              <div key={size} className="flex flex-col items-center gap-2">
                <Logo
                  title={`Arbio, ${size}px`}
                  style={{ width: size, height: size }}
                />
                <span className="text-xs text-faint tabular-nums">
                  {size}px
                </span>
              </div>
            ))}
          </div>
        </Preview>
        <Preview label="Arbio brand highlight">
          <div className="flex min-h-40 flex-wrap items-end justify-center gap-6 rounded-lg bg-brand p-6 text-brand-foreground">
            {sizes.map((size) => (
              <div key={size} className="flex flex-col items-center gap-2">
                <Logo
                  title={`Arbio on brand, ${size}px`}
                  style={{ width: size, height: size }}
                />
                <span className="text-xs tabular-nums opacity-70">
                  {size}px
                </span>
              </div>
            ))}
          </div>
        </Preview>
        <Preview label="Wordmark and app icons">
          <div className="flex min-h-40 flex-col items-center justify-center gap-6">
            <ArbioWordmark title="Arbio" className="h-7 w-auto text-title" />
            <div className="flex items-end gap-3">
              {[
                ["size-7 rounded-md", "size-4"],
                ["size-9 rounded-lg", "size-5"],
                ["size-12 rounded-xl", "size-6"],
              ].map(([tile, mark]) => (
                <div
                  key={tile}
                  className={cn(
                    "flex shrink-0 items-center justify-center bg-brand text-brand-foreground",
                    tile
                  )}
                >
                  <Logo title="Arbio app icon" className={mark} />
                </div>
              ))}
            </div>
          </div>
        </Preview>
        <Preview label="Usage">
          <ul role="list" className="flex flex-col gap-2.5">
            {brandNotes.map((note, i) => (
              <li
                key={i}
                className="flex gap-2.5 text-sm text-pretty text-muted-foreground"
              >
                <Icons.CheckIcon
                  className="mt-0.5 size-4 shrink-0 text-foreground"
                  aria-hidden="true"
                />
                <span>{note}</span>
              </li>
            ))}
          </ul>
        </Preview>
      </PreviewGrid>
    </DocSection>
  )
}

/* ---------- colours ---------- */

type Token = string | { name: string; on: string[] }

const colorGroups: { title: string; tokens: Token[] }[] = [
  {
    title: "Arbio Brand",
    tokens: [
      "brand",
      { name: "brand-foreground", on: ["brand"] },
      "brand-hover",
      "brand-muted",
    ],
  },
  {
    title: "Surfaces",
    tokens: ["background", "panel", "card", "popover", "muted"],
  },
  {
    title: "Text",
    tokens: [
      { name: "title", on: ["background", "panel"] },
      { name: "foreground", on: ["background", "panel"] },
      { name: "muted-foreground", on: ["background", "panel", "chip"] },
      { name: "faint", on: ["background", "panel"] },
      { name: "card-foreground", on: ["card"] },
      { name: "popover-foreground", on: ["popover"] },
      { name: "primary-foreground", on: ["primary"] },
      { name: "secondary-foreground", on: ["secondary"] },
      { name: "accent-foreground", on: ["accent"] },
    ],
  },
  {
    title: "Fills",
    tokens: [
      "primary",
      "secondary",
      "accent",
      "chip",
      "chip-hover",
      "tactile-fill",
      "tactile-fill-hover",
      "tactile-soft-fill",
      "tactile-soft-fill-hover",
      "sheen-from",
      "sheen-to",
      "sheen-inverse-from",
      "sheen-inverse-to",
    ],
  },
  { title: "Borders", tokens: ["border", "input", "ring"] },
  {
    title: "Status",
    tokens: [
      { name: "destructive", on: ["background", "destructive-muted"] },
      { name: "success", on: ["background", "success-muted"] },
      { name: "warning", on: ["background", "warning-muted"] },
      "destructive-muted",
      "success-muted",
      "warning-muted",
    ],
  },
  {
    title: "Charts",
    tokens: ["chart-1", "chart-2", "chart-3", "chart-4", "chart-5"],
  },
  {
    title: "Sidebar",
    tokens: [
      { name: "sidebar-foreground", on: ["sidebar"] },
      { name: "sidebar-primary-foreground", on: ["sidebar-primary"] },
      { name: "sidebar-accent-foreground", on: ["sidebar-accent"] },
      "sidebar",
      "sidebar-primary",
      "sidebar-accent",
      "sidebar-border",
      "sidebar-ring",
    ],
  },
]

function ColorSwatch({ name, version }: { name: string; version: number }) {
  const ref = React.useRef<HTMLDivElement>(null)
  const [value, setValue] = React.useState("")
  React.useLayoutEffect(() => {
    if (ref.current)
      setValue(
        getComputedStyle(ref.current).getPropertyValue(`--${name}`).trim()
      )
  }, [name, version])
  return (
    <li className="flex min-w-0 flex-col gap-2">
      <div
        ref={ref}
        className="h-14 rounded-lg ring-1 ring-foreground/10 ring-inset"
        style={{ background: `var(--${name})` }}
      />
      <div className="flex min-w-0 flex-col">
        <code className="truncate text-xs text-foreground [:not(pre)>&]:bg-transparent [:not(pre)>&]:p-0">
          --{name}
        </code>
        <span className="truncate font-mono text-xs text-faint">
          {value || "…"}
        </span>
      </div>
    </li>
  )
}

function TextSwatch({
  name,
  on,
  version,
}: {
  name: string
  on: string[]
  version: number
}) {
  const textRef = React.useRef<HTMLSpanElement>(null)
  const surfaceRefs = React.useRef<(HTMLDivElement | null)[]>([])
  const [value, setValue] = React.useState("")
  const [ratios, setRatios] = React.useState<number[]>([])

  React.useLayoutEffect(() => {
    const text = textRef.current
    if (!text) return
    const style = getComputedStyle(text)
    setValue(style.getPropertyValue(`--${name}`).trim())
    const page = parseColor(getComputedStyle(document.body).backgroundColor)
    const fg = parseColor(style.color)
    setRatios(
      surfaceRefs.current
        .slice(0, on.length)
        .map((el) =>
          el
            ? contrast(
                fg,
                parseColor(getComputedStyle(el).backgroundColor),
                page
              )
            : 0
        )
    )
  }, [name, on, version])

  return (
    <li className="flex min-w-0 flex-col gap-3 rounded-lg bg-background p-3 ring-1 ring-border/50 ring-inset">
      <div className="flex min-w-0 items-baseline justify-between gap-3">
        <code className="truncate text-xs text-foreground [:not(pre)>&]:bg-transparent [:not(pre)>&]:p-0">
          --{name}
        </code>
        <span
          ref={textRef}
          className="sr-only"
          style={{ color: `var(--${name})` }}
        />
        <span className="shrink-0 font-mono text-xs text-faint">
          {value || "…"}
        </span>
      </div>
      <ul role="list" className="flex flex-col gap-1.5">
        {on.map((surface, i) => {
          const ratio = ratios[i]
          const result = ratio ? grade(ratio) : ""
          return (
            <li key={surface} className="flex items-center gap-2.5">
              <div
                ref={(el) => {
                  surfaceRefs.current[i] = el
                }}
                className="flex h-8 w-12 shrink-0 items-center justify-center rounded-md text-sm font-semibold ring-1 ring-foreground/10 ring-inset"
                style={{
                  background: `var(--${surface})`,
                  color: `var(--${name})`,
                }}
                aria-hidden="true"
              >
                Aa
              </div>
              <span className="min-w-0 flex-1 text-xs break-words text-muted-foreground">
                on {surface}
              </span>
              <span className="shrink-0 text-xs text-foreground tabular-nums">
                {ratio ? `${ratio.toFixed(2)}:1` : "…"}
              </span>
              <span
                className={cn(
                  "w-16 shrink-0 text-right text-xs",
                  result === "Fails"
                    ? "text-destructive"
                    : result === "AA large"
                      ? "text-warning"
                      : "text-faint"
                )}
              >
                {result}
              </span>
            </li>
          )
        })}
      </ul>
    </li>
  )
}

function ColorsSection() {
  const version = useThemeVersion()
  return (
    <DocSection
      id="colors"
      title="Colors"
      description="Every colour token in the theme, read live from the page so it follows light and dark, with measured contrast for text."
    >
      {colorGroups.map((group) => {
        const text = group.tokens.filter(
          (t): t is { name: string; on: string[] } => typeof t !== "string"
        )
        const plain = group.tokens.filter(
          (t): t is string => typeof t === "string"
        )
        return (
          <Preview key={group.title} label={group.title}>
            <div className="flex flex-col gap-4">
              {text.length ? (
                <ul
                  role="list"
                  className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3"
                >
                  {text.map((t) => (
                    <TextSwatch
                      key={t.name}
                      name={t.name}
                      on={t.on}
                      version={version}
                    />
                  ))}
                </ul>
              ) : null}
              {plain.length ? (
                <ul
                  role="list"
                  className="grid grid-cols-2 gap-x-3 gap-y-4 sm:grid-cols-3 lg:grid-cols-5"
                >
                  {plain.map((name) => (
                    <ColorSwatch key={name} name={name} version={version} />
                  ))}
                </ul>
              ) : null}
            </div>
          </Preview>
        )
      })}
    </DocSection>
  )
}

/* ---------- radius ---------- */

const radii: [string, string][] = [
  ["rounded-sm", "--radius × 0.6"],
  ["rounded-md", "--radius × 0.8"],
  ["rounded-lg", "--radius"],
  ["rounded-xl", "--radius-panel"],
  ["rounded-2xl", "--radius-panel × 1.3"],
  ["rounded-3xl", "--radius-panel × 1.6"],
  ["rounded-4xl", "--radius-panel × 1.9"],
]

function RadiusTile({
  className,
  label,
  formula,
  version,
}: {
  className: string
  label: string
  formula: string
  version: number
}) {
  const ref = React.useRef<HTMLDivElement>(null)
  const [px, setPx] = React.useState("")
  React.useLayoutEffect(() => {
    if (ref.current) setPx(getComputedStyle(ref.current).borderTopLeftRadius)
  }, [version])
  return (
    <li className="flex flex-col gap-2">
      <div
        ref={ref}
        className={cn("aspect-square w-full bg-primary", className)}
      />
      <div className="flex flex-col">
        <span className="text-sm text-foreground">{label}</span>
        <span className="text-xs text-faint">{formula}</span>
        <span className="text-xs text-faint tabular-nums">
          {px
            ? Number.parseFloat(px).toFixed(1).replace(/\.0$/, "") + "px"
            : "…"}
        </span>
      </div>
    </li>
  )
}

function RadiusSection() {
  const version = useThemeVersion()
  const native = CSS.supports("corner-shape", "squircle")
  return (
    <DocSection
      id="radius"
      title="Radius"
      description="The corner scale: controls take --radius (12px), panels --radius-panel (20px), and every rounded-* class draws a squircle."
    >
      <Preview label="Scale">
        <ul
          role="list"
          className="grid grid-cols-3 gap-4 sm:grid-cols-4 lg:grid-cols-7"
        >
          {radii.map(([cls, formula]) => (
            <RadiusTile
              key={cls}
              className={cls}
              label={cls}
              formula={formula}
              version={version}
            />
          ))}
        </ul>
      </Preview>
      <PreviewGrid>
        <Preview label="Squircle and round, side by side">
          <div className="grid grid-cols-2 gap-4">
            <div className="flex flex-col gap-2">
              <div className="flex h-32 items-center justify-center rounded-4xl bg-background text-sm ring-1 ring-border/50 ring-inset">
                Squircle
              </div>
              <span className="text-xs text-faint">rounded-4xl</span>
            </div>
            <div className="flex flex-col gap-2">
              <div className="flex h-32 items-center justify-center rounded-4xl bg-background text-sm ring-1 ring-border/50 corner-round ring-inset">
                Round
              </div>
              <span className="text-xs text-faint">
                rounded-4xl corner-round
              </span>
            </div>
          </div>
        </Preview>
        <Preview label="Overlaid">
          <div className="flex flex-col gap-2">
            <div className="relative h-32">
              <div className="absolute inset-0 rounded-4xl bg-chip" />
              <div className="absolute inset-0 rounded-4xl border border-dashed border-foreground/40 corner-round" />
            </div>
            <span className="text-xs text-pretty text-faint">
              {native
                ? "This browser draws corner-shape natively: the fill is the squircle, the dashed line the circular arc."
                : "This browser has no corner-shape, so both corners are round at 0.6× the radius, the closest round match."}
            </span>
          </div>
        </Preview>
      </PreviewGrid>
    </DocSection>
  )
}

/* ---------- shadows ---------- */

function TokenValue({ name, version }: { name: string; version: number }) {
  const ref = React.useRef<HTMLDivElement>(null)
  const [value, setValue] = React.useState("")
  React.useLayoutEffect(() => {
    if (ref.current)
      setValue(
        getComputedStyle(ref.current).getPropertyValue(`--${name}`).trim()
      )
  }, [name, version])
  return (
    <div ref={ref} className="flex min-w-0 flex-col gap-0.5">
      <code className="text-xs text-foreground [:not(pre)>&]:bg-transparent [:not(pre)>&]:p-0">
        --{name}
      </code>
      <span className="font-mono text-xs/5 break-words text-faint">
        {value || "…"}
      </span>
    </div>
  )
}

function ShadowsSection() {
  const version = useThemeVersion()
  return (
    <DocSection
      id="shadows"
      title="Shadows"
      description="Shadows mark what floats above the page and what can be pressed; everything else stays flat."
    >
      <PreviewGrid>
        <Preview label="shadow-float, on menus, popovers and tooltips">
          <div className="flex flex-col gap-4">
            <div className="flex min-h-48 items-center justify-center rounded-lg bg-background p-6 ring-1 ring-border/50 ring-inset">
              <div className="flex w-52 flex-col rounded-xl bg-popover p-1 text-sm text-popover-foreground shadow-float ring-1 ring-foreground/10">
                {[
                  [Icons.PenIcon, "Rename"],
                  [Icons.CopyIcon, "Duplicate"],
                  [Icons.ShareIcon, "Share preview"],
                ].map(([Icon, label]) => {
                  const I = Icon as typeof Icons.PenIcon
                  return (
                    <div
                      key={label as string}
                      className="flex h-8 items-center gap-2 rounded-lg px-2 first:bg-accent"
                    >
                      <I
                        className="size-4 text-muted-foreground"
                        aria-hidden="true"
                      />
                      {label as string}
                    </div>
                  )
                })}
              </div>
            </div>
            <TokenValue name="float-shadow" version={version} />
          </div>
        </Preview>
        <Preview label="Tactile, on pressable buttons">
          <div className="flex flex-col gap-4">
            <div className="grid min-h-48 grid-cols-2 place-items-center gap-4 rounded-lg bg-background p-6 ring-1 ring-border/50 ring-inset">
              <div className="flex flex-col items-center gap-2">
                <Button variant="tactile">
                  <Icons.SendIcon data-icon="inline-start" />
                  Deploy
                </Button>
                <span className="text-xs text-faint">shadow-tactile</span>
              </div>
              <div className="flex flex-col items-center gap-2">
                <Button
                  variant="tactile"
                  className="shadow-tactile-pressed"
                  tabIndex={-1}
                  aria-hidden="true"
                >
                  <Icons.SendIcon data-icon="inline-start" />
                  Deploy
                </Button>
                <span className="text-xs text-faint">pressed</span>
              </div>
              <div className="flex flex-col items-center gap-2">
                <Button variant="tactile-soft">
                  <Icons.SparklesIcon data-icon="inline-start" />
                  Suggest a fix
                </Button>
                <span className="text-xs text-faint">shadow-tactile-soft</span>
              </div>
              <div className="flex flex-col items-center gap-2">
                <Button
                  variant="tactile-soft"
                  className="shadow-tactile-soft-pressed"
                  tabIndex={-1}
                  aria-hidden="true"
                >
                  <Icons.SparklesIcon data-icon="inline-start" />
                  Suggest a fix
                </Button>
                <span className="text-xs text-faint">pressed</span>
              </div>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <TokenValue name="tactile-shadow" version={version} />
              <TokenValue name="tactile-shadow-pressed" version={version} />
              <TokenValue name="tactile-soft-shadow" version={version} />
              <TokenValue
                name="tactile-soft-shadow-pressed"
                version={version}
              />
            </div>
          </div>
        </Preview>
      </PreviewGrid>
    </DocSection>
  )
}

/* ---------- motion ---------- */

const easings: {
  token: string
  value: [number, number, number, number]
  use: string
  duration: number
}[] = [
  {
    token: "ease-out",
    value: [0.23, 1, 0.32, 1],
    use: "Anything entering or leaving, and press feedback.",
    duration: 200,
  },
  {
    token: "ease-in-out",
    value: [0.77, 0, 0.175, 1],
    use: "Things moving from one place on screen to another.",
    duration: 400,
  },
  {
    token: "ease-drawer",
    value: [0.32, 0.72, 0, 1],
    use: "Sheets, drawers and the sidebar.",
    duration: 400,
  },
]

const durations: [string, string, string, string][] = [
  ["Press feedback", "150ms", "150ms", "ease-out"],
  ["Tooltips and menus", "150ms", "100ms", "ease-out"],
  ["Context menus", "Instant", "100ms", "ease-out"],
  ["Submenus, menubar, comboboxes", "None", "None", "–"],
  ["Command palette", "None", "None", "–"],
  ["Navigation menu", "250ms", "150ms", "ease-out"],
  ["Dialogs", "200ms", "150ms", "ease-out"],
  ["Sheets", "300ms", "200ms", "ease-drawer"],
  ["Toasts", "400ms", "250ms", "ease-out"],
  ["Drawers", "400ms", "400ms", "ease-drawer"],
]

function Curve({ value }: { value: [number, number, number, number] }) {
  const [x1, y1, x2, y2] = value
  const p = (x: number, y: number) => `${4 + x * 92},${96 - y * 92}`
  return (
    <svg
      viewBox="0 0 100 100"
      className="size-16 shrink-0 overflow-visible text-foreground"
      aria-hidden="true"
    >
      <path
        d={`M${p(0, 0)}L${p(1, 1)}`}
        className="stroke-border"
        strokeWidth="1"
        fill="none"
      />
      <path
        d={`M${p(0, 0)}L${p(x1, y1)}M${p(1, 1)}L${p(x2, y2)}`}
        className="stroke-faint"
        strokeWidth="1"
        fill="none"
      />
      <path
        d={`M${p(0, 0)}C${p(x1, y1)} ${p(x2, y2)} ${p(1, 1)}`}
        stroke="currentColor"
        strokeWidth="2.5"
        fill="none"
        strokeLinecap="round"
      />
    </svg>
  )
}

function EasingDemo({ token, value, use, duration }: (typeof easings)[number]) {
  const [on, setOn] = React.useState(false)
  const reduced = usePrefersReducedMotion()
  const timing = {
    transitionDuration: `${duration}ms`,
    transitionTimingFunction: `var(--${token})`,
  }

  let stage: React.ReactNode
  if (token === "ease-out") {
    // a popover entering: scale from 0.95 with a fade; reduced motion keeps only the fade
    stage = (
      <div className="flex flex-col items-center gap-2">
        <span className="flex h-7 items-center gap-1.5 rounded-md bg-chip px-2.5 text-xs text-foreground">
          <Icons.EyeIcon className="size-3.5" aria-hidden="true" />
          Preview
        </span>
        <div
          style={timing}
          className={cn(
            "w-44 origin-top rounded-xl bg-popover p-3 text-sm text-popover-foreground shadow-float ring-1 ring-foreground/10 transition-[opacity,scale]",
            on
              ? "scale-100 opacity-100"
              : "scale-95 opacity-0 motion-reduce:scale-100"
          )}
        >
          Preview is live
          <span className="block truncate text-xs text-muted-foreground">
            acme-web-git-fix.preview.app
          </span>
        </div>
      </div>
    )
  } else if (token === "ease-in-out") {
    // a marker moving along a track; reduced motion makes it jump
    stage = (
      <div className="relative h-8 w-full max-w-64 rounded-full bg-chip">
        <div
          style={timing}
          className={cn(
            "absolute inset-y-1 left-1 w-[calc(100%-0.5rem-1.5rem)] transition-[translate] motion-reduce:transition-none",
            on ? "translate-x-full" : "translate-x-0"
          )}
        >
          <div className="size-6 rounded-full bg-primary" />
        </div>
      </div>
    )
  } else {
    // a sheet sliding in from the edge of a frame; reduced motion fades it in place
    stage = (
      <div className="relative h-28 w-full max-w-64 overflow-hidden rounded-lg bg-background ring-1 ring-border/50 ring-inset">
        <div className="flex flex-col gap-1.5 p-3" aria-hidden="true">
          <span className="h-1.5 w-1/2 rounded-full bg-chip" />
          <span className="h-1.5 w-3/4 rounded-full bg-chip" />
          <span className="h-1.5 w-2/3 rounded-full bg-chip" />
          <span className="h-1.5 w-1/3 rounded-full bg-chip" />
        </div>
        <div
          style={timing}
          className={cn(
            "absolute inset-y-0 right-0 flex w-2/3 flex-col gap-1.5 border-l border-border bg-popover p-3 transition-[translate,opacity]",
            on
              ? "translate-x-0 opacity-100"
              : "translate-x-full opacity-100 motion-reduce:translate-x-0 motion-reduce:opacity-0"
          )}
        >
          <span className="text-xs text-foreground">Run #1042</span>
          <span className="h-1.5 w-full rounded-full bg-chip" />
          <span className="h-1.5 w-2/3 rounded-full bg-chip" />
        </div>
      </div>
    )
  }

  return (
    <Preview>
      <div className="flex h-full flex-col gap-4">
        <div className="flex items-start gap-3">
          <Curve value={value} />
          <div className="flex min-w-0 flex-col gap-0.5">
            <code className="text-sm text-foreground [:not(pre)>&]:bg-transparent [:not(pre)>&]:p-0">
              --{token}
            </code>
            <span className="font-mono text-xs text-faint">
              cubic-bezier({value.join(", ")})
            </span>
            <span className="text-xs text-pretty text-muted-foreground">
              {use}
            </span>
          </div>
        </div>
        <div className="flex min-h-32 flex-1 items-center justify-center">
          {stage}
        </div>
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs text-faint tabular-nums">
            {duration}ms{reduced ? ", reduced motion" : ""}
          </span>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => setOn((v) => !v)}
          >
            <Icons.RefreshIcon data-icon="inline-start" />
            {on ? "Reverse" : "Play"}
          </Button>
        </div>
      </div>
    </Preview>
  )
}

function MotionSection() {
  return (
    <DocSection
      id="motion"
      title="Motion"
      description="Three easing curves and a short list of durations; motion confirms an action or shows where something came from, and nothing passes 400ms."
    >
      <PreviewGrid cols={3}>
        {easings.map((e) => (
          <EasingDemo key={e.token} {...e} />
        ))}
      </PreviewGrid>
      <Preview label="Durations">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Surface</TableHead>
              <TableHead>In</TableHead>
              <TableHead>Out</TableHead>
              <TableHead>Easing</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {durations.map(([what, enter, exit, ease]) => (
              <TableRow key={what}>
                <TableCell className="text-foreground">{what}</TableCell>
                <TableCell className="text-muted-foreground">{enter}</TableCell>
                <TableCell className="text-muted-foreground">{exit}</TableCell>
                <TableCell className="font-mono text-xs text-muted-foreground">
                  {ease}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        <p className="mt-3 text-xs text-pretty text-faint">
          Popups use transitions on Base UI’s data-starting-style and
          data-ending-style, so a close mid-open reverses from where it is. With
          reduced motion, fades stay and movement goes.
        </p>
      </Preview>
    </DocSection>
  )
}

/* ---------- icons ---------- */

type IconComponent = React.ComponentType<{
  className?: string
  open?: boolean
  "aria-hidden"?: boolean
}>

const iconList = Object.entries(Icons)
  .filter(([name]) => name.endsWith("Icon"))
  .map(([name, Icon]) => ({ name, Icon: Icon as unknown as IconComponent }))
  .sort((a, b) => a.name.localeCompare(b.name))

function IconsSection() {
  const [query, setQuery] = React.useState("")
  const q = query.trim().toLowerCase()
  const shown = q
    ? iconList.filter(({ name }) => name.toLowerCase().includes(q))
    : iconList

  const copy = (name: string) => {
    navigator.clipboard
      .writeText(name)
      .then(() =>
        toast.add({
          title: `Copied ${name}`,
          description: "Import it from @workspace/ui/components/icons.",
        })
      )
      .catch(() =>
        toast.add({
          type: "error",
          title: "Couldn’t copy",
          description: "The clipboard isn’t available here.",
        })
      )
  }

  return (
    <DocSection
      id="icons"
      title="Icons"
      description="Every icon in the set, Nucleo’s Micro Bold; search by name and click one to copy it."
    >
      <Preview>
        <div className="flex flex-col gap-4">
          <InputGroup className="bg-background sm:max-w-xs">
            <InputGroupAddon>
              <Icons.SearchIcon />
            </InputGroupAddon>
            <InputGroupInput
              name="icon-search"
              aria-label="Search icons"
              placeholder="Search icons"
              autoComplete="off"
              spellCheck={false}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            <InputGroupAddon align="inline-end">
              <InputGroupText className="tabular-nums">
                {shown.length}
              </InputGroupText>
            </InputGroupAddon>
          </InputGroup>
          {shown.length ? (
            <ul
              role="list"
              className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-6"
            >
              {shown.map(({ name, Icon }) => (
                <li key={name}>
                  <button
                    type="button"
                    onClick={() => copy(name)}
                    className="flex w-full flex-col items-center gap-2.5 rounded-lg bg-background px-2 pt-4 pb-3 text-foreground ring-1 ring-border/50 transition-colors duration-150 outline-none ring-inset hover:bg-chip focus-visible:ring-2 focus-visible:ring-ring/25"
                    aria-label={`Copy ${name}`}
                  >
                    <Icon
                      className="size-5"
                      open={name === "SidebarToggleIcon" ? false : undefined}
                      aria-hidden
                    />
                    <span className="w-full truncate text-center text-xs text-muted-foreground">
                      {name.replace(/Icon$/, "")}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <Empty>
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <Icons.SearchIcon />
                </EmptyMedia>
                <EmptyTitle>No icons match “{query.trim()}”</EmptyTitle>
                <EmptyDescription>
                  Try a shorter name, such as arrow or file.
                </EmptyDescription>
              </EmptyHeader>
            </Empty>
          )}
        </div>
      </Preview>
    </DocSection>
  )
}

export function FoundationsSections() {
  return (
    <>
      <BrandSection />
      <ColorsSection />
      <RadiusSection />
      <ShadowsSection />
      <MotionSection />
      <IconsSection />
    </>
  )
}

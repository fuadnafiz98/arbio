import * as React from "react"

import {
  CodeBlock,
  CodeBlockActions,
  CodeBlockContent,
  CodeBlockCopyButton,
  CodeBlockFooter,
  CodeBlockHeader,
  CodeBlockLine,
  CodeBlockTitle,
} from "@workspace/ui/components/code-block"
import { Badge } from "@workspace/ui/components/badge"
import {
  FileIcon,
  TerminalIcon,
  TriangleAlertIcon,
} from "@workspace/ui/components/icons"
import { Kbd, KbdGroup } from "@workspace/ui/components/kbd"
import { Slider } from "@workspace/ui/components/slider"
import {
  ToggleGroup,
  ToggleGroupItem,
} from "@workspace/ui/components/toggle-group"
import { cn } from "@workspace/ui/lib/utils"

import { DocSection, Preview, PreviewGrid } from "@/components/doc-section"
import { useHighlightedCode } from "@/hooks/use-highlighted-code"
import { SchemaDiff } from "@/pages/docs/diff"

/* Reads an element's computed size, line height and weight, so each specimen labels itself. */
function useComputedType<T extends HTMLElement>() {
  const ref = React.useRef<T>(null)
  const [label, setLabel] = React.useState("")
  React.useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const read = () => {
      const s = getComputedStyle(el)
      const px = (v: string) =>
        v === "normal" ? v : `${Math.round(Number.parseFloat(v) * 10) / 10}px`
      setLabel(`${px(s.fontSize)} / ${px(s.lineHeight)} · ${s.fontWeight}`)
    }
    read()
    const observer = new ResizeObserver(read)
    observer.observe(el)
    return () => observer.disconnect()
  }, [])
  return [ref, label] as const
}

/* A row in a type scale: the class names on the left, the live measurement under them, the specimen on the right. */
function ScaleRow({
  name,
  classes,
  children,
}: {
  name: string
  classes: string
  children: (ref: React.RefObject<HTMLElement | null>) => React.ReactNode
}) {
  const [ref, label] = useComputedType<HTMLElement>()
  return (
    <div className="grid gap-x-8 gap-y-2 border-t border-border py-4 first:border-t-0 first:pt-0 last:pb-0 md:grid-cols-[13rem_1fr] md:items-start">
      <div className="flex flex-col gap-0.5">
        <span className="text-sm text-foreground">{name}</span>
        <span className="font-mono text-xs text-muted-foreground">
          {classes}
        </span>
        <span className="text-xs text-faint tabular-nums">{label || "…"}</span>
      </div>
      <div className="min-w-0">{children(ref)}</div>
    </div>
  )
}

/* ---------- font families ---------- */

type Feature = {
  tag: string
  name: string
  sample: string
  on: React.CSSProperties
  off: React.CSSProperties
}

const features: Feature[] = [
  {
    tag: "ss01",
    name: "Single-story a",
    sample: "A calm, data-heavy dashboard",
    on: { fontFeatureSettings: '"ss01" 1' },
    off: { fontFeatureSettings: '"ss01" 0' },
  },
  {
    tag: "ss02",
    name: "Disambiguation",
    sample: "Il1 O0 — tokenId lIl0O",
    on: { fontFeatureSettings: '"ss02" 1' },
    off: { fontFeatureSettings: '"ss02" 0' },
  },
  {
    tag: "ss03",
    name: "Open figures",
    sample: "0123456789",
    on: { fontFeatureSettings: '"ss03" 1' },
    off: { fontFeatureSettings: '"ss03" 0' },
  },
  {
    tag: "tnum",
    name: "Tabular figures",
    sample: "111.11\n888.88",
    on: { fontVariantNumeric: "tabular-nums" },
    off: { fontVariantNumeric: "proportional-nums" },
  },
  {
    tag: "zero",
    name: "Slashed zero",
    sample: "Build 2010, 0 errors",
    on: { fontVariantNumeric: "slashed-zero" },
    off: { fontVariantNumeric: "normal" },
  },
  {
    tag: "frac",
    name: "Fractions",
    sample: "1/2 · 3/4 · 7/8 of the quota",
    on: { fontVariantNumeric: "diagonal-fractions" },
    off: { fontVariantNumeric: "normal" },
  },
  {
    tag: "case",
    name: "Case-sensitive forms",
    sample: "(DEPLOY) [V2] 12:30 – OK",
    on: { fontFeatureSettings: '"case" 1' },
    off: { fontFeatureSettings: '"case" 0' },
  },
  {
    tag: "clig",
    name: "Typed arrows",
    sample: "Draft -> Review -> Ship",
    on: { fontFeatureSettings: '"clig" 1' },
    off: { fontFeatureSettings: '"clig" 0, "calt" 0' },
  },
]

/* font-feature-settings and font-variant-numeric for a set of feature tags. */
function featureStyle(tags: string[]): React.CSSProperties {
  const settings = ["ss01", "ss02", "ss03", "case"].map(
    (t) => `"${t}" ${tags.includes(t) ? 1 : 0}`
  )
  settings.push(
    `"clig" ${tags.includes("clig") ? 1 : 0}`,
    `"calt" ${tags.includes("clig") ? 1 : 0}`
  )
  const numeric = [
    tags.includes("tnum") ? "tabular-nums" : "",
    tags.includes("zero") ? "slashed-zero" : "",
    tags.includes("frac") ? "diagonal-fractions" : "",
  ].filter(Boolean)
  return {
    fontFeatureSettings: settings.join(", "),
    fontVariantNumeric: numeric.join(" ") || "normal",
  }
}

function FeatureCard({ feature }: { feature: Feature }) {
  return (
    <li className="flex min-w-0 flex-col gap-3 rounded-lg bg-background p-3 ring-1 ring-border/50 ring-inset">
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-sm text-foreground">{feature.name}</span>
        <code className="text-xs text-muted-foreground">{feature.tag}</code>
      </div>
      <div className="grid grid-cols-[2rem_1fr] items-baseline gap-x-2 gap-y-1.5">
        <span className="text-xs text-faint">Off</span>
        <span
          className="text-lg/snug whitespace-pre-line text-muted-foreground"
          style={feature.off}
        >
          {feature.sample}
        </span>
        <span className="text-xs text-faint">On</span>
        <span
          className="text-lg/snug whitespace-pre-line text-foreground"
          style={feature.on}
        >
          {feature.sample}
        </span>
      </div>
    </li>
  )
}

function FeaturePlayground() {
  const [tags, setTags] = React.useState<string[]>(["clig"])
  return (
    <Preview label="Try the features together">
      <div className="flex flex-col gap-4">
        <ToggleGroup
          multiple
          variant="outline"
          size="sm"
          value={tags}
          onValueChange={(value) => setTags(value as string[])}
          className="flex-wrap"
          aria-label="OpenType features"
        >
          {features.map((f) => (
            <ToggleGroupItem
              key={f.tag}
              value={f.tag}
              aria-label={f.name}
              className="font-mono"
            >
              {f.tag}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
        <div
          className="flex flex-col gap-1 rounded-lg bg-background p-4 ring-1 ring-border/50 ring-inset"
          style={featureStyle(tags)}
        >
          <p className="text-2xl text-title">{"Invoice 1042 -> Paid"}</p>
          <p className="text-prose text-pretty">
            {
              "Atlas billed 3/4 of the plan in March (EUR 1,180.00, ID Il10O). Usage -> 98,406 calls, 0 failed."
            }
          </p>
          <p className="text-xs text-faint">
            font-feature-settings and font-variant-numeric:{" "}
            {tags.length ? tags.join(", ") : "defaults off"}
          </p>
        </div>
      </div>
    </Preview>
  )
}

function WeightAxis() {
  const [weight, setWeight] = React.useState(550)
  return (
    <Preview label="Weight axis, wght 100–900">
      <div className="flex flex-col gap-4">
        <p
          className="truncate text-5xl text-title"
          style={{ fontWeight: weight }}
        >
          Ship it
        </p>
        <div className="flex items-center gap-3">
          <Slider
            value={[weight]}
            min={100}
            max={900}
            step={10}
            onValueChange={(v) => setWeight(Array.isArray(v) ? v[0] : v)}
            aria-label="Font weight"
          />
          <span className="w-10 shrink-0 text-right text-sm text-foreground tabular-nums">
            {weight}
          </span>
        </div>
        <p className="text-xs text-pretty text-faint">
          The UI sets everything at 550; headings and bold are 600.
        </p>
      </div>
    </Preview>
  )
}

function OpticalSize() {
  const sizes = [9, 13, 17, 24, 32]
  return (
    <Preview label="Optical size, opsz 9–32">
      <div className="flex flex-col gap-2">
        {sizes.map((size) => (
          <div key={size} className="flex items-baseline gap-3">
            <span className="w-9 shrink-0 text-xs text-faint tabular-nums">
              {size}px
            </span>
            <span
              className="truncate text-title"
              style={{ fontSize: size, lineHeight: 1.3 }}
            >
              Quiet afternoon builds
            </span>
          </div>
        ))}
        <p className="pt-1 text-xs text-pretty text-faint">
          font-optical-sizing: auto picks the cut from the size: open and sturdy
          at 9px, tighter and finer at 32px.
        </p>
      </div>
    </Preview>
  )
}

function FontFamiliesSection() {
  return (
    <DocSection
      id="font-families"
      title="Font families"
      description="Allo sets every word of the interface and Maple Mono sets code; these are the axes and features you can reach."
    >
      <PreviewGrid>
        <Preview label="Allo 1.1.0, variable">
          <div className="flex flex-col gap-3">
            <p className="text-6xl/none font-semibold tracking-tight text-title">
              Aa
            </p>
            <p className="text-lg/snug text-pretty text-foreground">
              ABCDEFGHIJKLMNOPQRSTUVWXYZ abcdefghijklmnopqrstuvwxyz 0123456789
              &amp;?!@#
            </p>
            <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-sm">
              <dt className="text-faint">Axes</dt>
              <dd className="text-muted-foreground">wght 100–900, opsz 9–32</dd>
              <dt className="text-faint">UI weight</dt>
              <dd className="text-muted-foreground">550, headings 600</dd>
              <dt className="text-faint">Italic</dt>
              <dd className="text-muted-foreground">Medium oblique</dd>
              <dt className="text-faint">Stack</dt>
              <dd className="font-mono text-xs/5 text-muted-foreground">
                font-sans
              </dd>
            </dl>
          </div>
        </Preview>
        <Preview label="Maple Mono, for code">
          <div className="flex flex-col gap-3">
            <p className="font-mono text-6xl/none text-title">Aa</p>
            <p className="font-mono text-base/snug text-pretty text-foreground">
              {"0Oo 1lI| {}[]() => != === -> <= ;"}
            </p>
            <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-sm">
              <dt className="text-faint">Build</dt>
              <dd className="text-muted-foreground">
                No ligatures, so -&gt; stays two characters
              </dd>
              <dt className="text-faint">Used in</dt>
              <dd className="text-muted-foreground">code, kbd, pre, samp</dd>
              <dt className="text-faint">Stack</dt>
              <dd className="font-mono text-xs/5 text-muted-foreground">
                font-mono
              </dd>
            </dl>
          </div>
        </Preview>
        <WeightAxis />
        <OpticalSize />
      </PreviewGrid>
      <Preview label="OpenType features, off and on">
        <ul role="list" className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {features.map((f) => (
            <FeatureCard key={f.tag} feature={f} />
          ))}
        </ul>
      </Preview>
      <FeaturePlayground />
    </DocSection>
  )
}

/* ---------- headings ---------- */

function HeadingsSection() {
  return (
    <DocSection
      id="headings"
      title="Headings"
      description="Display sizes and h1–h4 as this system sets them: weight 600 in the title ink, balanced, tight tracking only at display sizes."
    >
      <Preview>
        <div className="flex flex-col">
          <ScaleRow name="Display" classes="text-5xl tracking-tight">
            {(ref) => (
              <p
                ref={ref as React.RefObject<HTMLParagraphElement>}
                className="text-5xl font-semibold tracking-tight text-balance text-title"
              >
                Ship previews, not screenshots
              </p>
            )}
          </ScaleRow>
          <ScaleRow name="Display small" classes="text-3xl tracking-tight">
            {(ref) => (
              <p
                ref={ref as React.RefObject<HTMLParagraphElement>}
                className="text-3xl font-semibold tracking-tight text-balance text-title"
              >
                Every branch gets a live URL
              </p>
            )}
          </ScaleRow>
          <ScaleRow name="Heading 1" classes="h1 · text-2xl tracking-tight">
            {(ref) => (
              <h1
                ref={ref as React.RefObject<HTMLHeadingElement>}
                className="text-2xl tracking-tight"
              >
                Deployments
              </h1>
            )}
          </ScaleRow>
          <ScaleRow name="Heading 2" classes="h2 · text-lg">
            {(ref) => (
              <h2
                ref={ref as React.RefObject<HTMLHeadingElement>}
                className="text-lg"
              >
                Production
              </h2>
            )}
          </ScaleRow>
          <ScaleRow name="Heading 3" classes="h3 · text-base">
            {(ref) => (
              <h3
                ref={ref as React.RefObject<HTMLHeadingElement>}
                className="text-base"
              >
                Environment variables
              </h3>
            )}
          </ScaleRow>
          <ScaleRow name="Heading 4" classes="h4 · text-sm">
            {(ref) => (
              <h4
                ref={ref as React.RefObject<HTMLHeadingElement>}
                className="text-sm"
              >
                Build settings
              </h4>
            )}
          </ScaleRow>
        </div>
      </Preview>
    </DocSection>
  )
}

/* ---------- text ---------- */

const bodySizes: [string, string, string][] = [
  ["Extra small", "Metadata, badges and keyboard hints.", "text-xs"],
  ["Small, the UI size", "Buttons, menus, inputs and table cells.", "text-sm"],
  ["Base", "Descriptions on phones, where 13px is too small.", "text-base"],
  ["Large", "Section titles and short emphasis.", "text-lg"],
  ["Extra large", "Lockups and large numbers.", "text-xl"],
]

function TextSection() {
  return (
    <DocSection
      id="text"
      title="Text"
      description="Body sizes from text-xs to text-xl, the long-form prose size, and the three text greys."
    >
      <Preview label="Sizes">
        <div className="flex flex-col">
          {bodySizes.map(([name, sample, cls]) => (
            <ScaleRow key={name} name={name} classes={cls}>
              {(ref) => (
                <p
                  ref={ref as React.RefObject<HTMLParagraphElement>}
                  className={cn("text-pretty text-foreground", cls)}
                >
                  {sample}
                </p>
              )}
            </ScaleRow>
          ))}
          <ScaleRow name="Prose" classes="text-prose">
            {(ref) => (
              <p
                ref={ref as React.RefObject<HTMLParagraphElement>}
                className="max-w-[65ch] text-prose text-pretty text-foreground"
              >
                A preview is a full copy of your app, built from one branch.
                Share the link and anyone can click through the change before it
                ships; comments pinned to the page show up in the run.
              </p>
            )}
          </ScaleRow>
        </div>
      </Preview>
      <PreviewGrid>
        <Preview label="Greys">
          <div className="flex flex-col gap-3">
            <div className="flex flex-col gap-0.5">
              <p className="text-sm text-foreground">Fix flaky checkout test</p>
              <p className="text-sm text-muted-foreground">
                Retries the payment mock once before failing the run.
              </p>
              <p className="text-xs text-faint">
                Opened by Mira Chen · 2 hours ago
              </p>
            </div>
            <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-xs">
              <dt className="font-mono text-faint">text-foreground</dt>
              <dd className="text-muted-foreground">Primary text</dd>
              <dt className="font-mono text-faint">text-muted-foreground</dt>
              <dd className="text-muted-foreground">
                Secondary text and descriptions
              </dd>
              <dt className="font-mono text-faint">text-faint</dt>
              <dd className="text-muted-foreground">
                Metadata, timestamps and captions
              </dd>
            </dl>
          </div>
        </Preview>
        <Preview label="Emphasis">
          <div className="flex flex-col gap-3">
            <p className="text-prose text-pretty">
              Builds run on every push.{" "}
              <strong>Production deploys need an approval</strong>, and{" "}
              <em>previews expire after 30 days</em> unless you pin them.
            </p>
            <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-xs">
              <dt className="font-mono text-faint">strong, b</dt>
              <dd className="text-muted-foreground">Allo at 600</dd>
              <dt className="font-mono text-faint">em, i</dt>
              <dd className="text-muted-foreground">
                Allo medium oblique, a separate cut
              </dd>
            </dl>
          </div>
        </Preview>
      </PreviewGrid>
    </DocSection>
  )
}

/* ---------- caption ---------- */

const p95: [string, number][] = [
  ["Mon", 182],
  ["Tue", 344],
  ["Wed", 361],
  ["Thu", 198],
  ["Fri", 174],
  ["Sat", 166],
  ["Sun", 158],
]

const invoices: [string, string][] = [
  ["Compute", "1,180.00"],
  ["Bandwidth", "94.11"],
  ["Build minutes", "311.70"],
  ["Storage", "8.04"],
]

function CaptionSection() {
  const max = Math.max(...p95.map(([, v]) => v))
  return (
    <DocSection
      id="caption"
      title="Caption"
      description="The small print: labels above fields, captions under figures, and figures that line up in columns."
    >
      <PreviewGrid cols={3}>
        <Preview label="Figure caption">
          <figure className="flex flex-col gap-2">
            <div
              className="flex h-28 items-end gap-1.5 rounded-lg bg-background p-3 ring-1 ring-border/50 ring-inset"
              aria-hidden="true"
            >
              {p95.map(([day, v]) => (
                <div
                  key={day}
                  className="flex-1 rounded-sm bg-chart-3"
                  style={{ height: `${(v / max) * 100}%` }}
                />
              ))}
            </div>
            <figcaption className="text-xs text-pretty text-faint">
              p95 latency on /api/runs, last 7 days. The spike on Tuesday
              follows migration 0042.
            </figcaption>
          </figure>
        </Preview>
        <Preview label="Labels and hints">
          <div className="flex flex-col gap-3">
            <div className="flex flex-col gap-1">
              <span className="text-xs text-faint">Region</span>
              <span className="text-sm text-foreground">
                Europe (Frankfurt)
              </span>
            </div>
            <div className="flex flex-col gap-1">
              <span className="text-xs text-faint">Status</span>
              <span className="flex items-center gap-2">
                <Badge variant="secondary">Ready</Badge>
                <span className="text-xs text-muted-foreground">
                  Built in 48s
                </span>
              </span>
            </div>
            <div className="flex flex-col gap-1">
              <span className="text-xs text-faint">Shortcut</span>
              <KbdGroup>
                <Kbd>⌘</Kbd>
                <Kbd>K</Kbd>
              </KbdGroup>
            </div>
          </div>
        </Preview>
        <Preview label="Tabular figures">
          <div className="grid grid-cols-2 gap-4">
            {(["proportional-nums", "tabular-nums"] as const).map((mode) => (
              <div key={mode} className="flex flex-col gap-1.5">
                <span className="text-xs text-faint">
                  {mode === "tabular-nums" ? "tabular-nums" : "Proportional"}
                </span>
                <ul
                  role="list"
                  className="flex flex-col gap-0.5 text-right text-sm text-foreground"
                  style={{ fontVariantNumeric: mode }}
                >
                  {invoices.map(([label, amount]) => (
                    <li key={label} title={label}>
                      {amount}
                    </li>
                  ))}
                  <li className="border-t border-border pt-0.5">1,593.85</li>
                </ul>
              </div>
            ))}
          </div>
          <p className="mt-3 text-xs text-pretty text-faint">
            Tables and badges use tabular figures by default.
          </p>
        </Preview>
      </PreviewGrid>
    </DocSection>
  )
}

/* ---------- code ---------- */

const buttonSource = `import { Button } from "@workspace/ui/components/button"
import { SendIcon } from "@workspace/ui/components/icons"

export function DeployButton({ pending }: { pending: boolean }) {
  return (
    <Button variant="tactile" disabled={pending}>
      <SendIcon data-icon="inline-start" />
      {pending ? "Deploying…" : "Deploy"}
    </Button>
  )
}
`

const tokensSource = `:root {
  --radius: 12px;
  --radius-panel: 20px;
  --background: #ffffff;
  --foreground: #1a1a1a;
}
`

const buildLog = `$ bun run build
vite v7.1.4 building for production…
✓ 1,284 modules transformed.
error TS2322: Type 'string' is not assignable to type 'number'.
  src/routes/runs.ts:42:7
`

function HighlightedBlock({
  code,
  language,
  title,
  size,
  lineNumbers = true,
}: {
  code: string
  language: string
  title: string
  size?: "default" | "sm"
  lineNumbers?: boolean
}) {
  const lines = useHighlightedCode(code, language)
  return (
    <CodeBlock size={size}>
      <CodeBlockHeader>
        <CodeBlockTitle>
          <FileIcon />
          {title}
        </CodeBlockTitle>
        <CodeBlockActions>
          <CodeBlockCopyButton value={code} />
        </CodeBlockActions>
      </CodeBlockHeader>
      <CodeBlockContent lineNumbers={lineNumbers} aria-label={title}>
        {lines.map((line, i) => (
          <CodeBlockLine key={i}>{line}</CodeBlockLine>
        ))}
      </CodeBlockContent>
    </CodeBlock>
  )
}

function CodeSection() {
  return (
    <DocSection
      id="code"
      title="Code"
      description="Maple Mono for inline code and the CodeBlock component, highlighted with Pierre through useHighlightedCode. Diffs use Pierre's own diff view."
    >
      <Preview label="Inline">
        <p className="max-w-[65ch] text-prose text-pretty [&_code]:whitespace-nowrap">
          Pass <code>variant="tactile"</code> to make a button pressable, and
          put icons in it with <code>data-icon="inline-start"</code>. Press{" "}
          <KbdGroup>
            <Kbd>⌘</Kbd>
            <Kbd>K</Kbd>
          </KbdGroup>{" "}
          to search for a component.
        </p>
      </Preview>
      <PreviewGrid>
        <Preview label="Highlighted, with line numbers">
          <HighlightedBlock
            code={buttonSource}
            language="tsx"
            title="deploy-button.tsx"
          />
        </Preview>
        <div className="flex min-w-0 flex-col gap-4">
          <Preview label="Diff">
            <SchemaDiff />
          </Preview>
          <Preview label="Small, no header">
            <SmallBlock />
          </Preview>
        </div>
      </PreviewGrid>
      <Preview label="Destructive, wrapped">
        <CodeBlock variant="destructive" size="sm">
          <CodeBlockHeader>
            <CodeBlockTitle>
              <TerminalIcon />
              Build failed
            </CodeBlockTitle>
          </CodeBlockHeader>
          <CodeBlockContent wrap aria-label="Build log">
            {buildLog}
          </CodeBlockContent>
          <CodeBlockFooter>
            <TriangleAlertIcon className="size-3.5" aria-hidden="true" />
            <span className="text-xs">Exited with code 2 after 31s.</span>
          </CodeBlockFooter>
        </CodeBlock>
      </Preview>
    </DocSection>
  )
}

function SmallBlock() {
  const lines = useHighlightedCode(tokensSource, "css")
  return (
    <CodeBlock size="sm">
      <CodeBlockActions>
        <CodeBlockCopyButton value={tokensSource} />
      </CodeBlockActions>
      <CodeBlockContent aria-label="Radius and colour tokens">
        {lines.map((line, i) => (
          <CodeBlockLine key={i}>{line}</CodeBlockLine>
        ))}
      </CodeBlockContent>
    </CodeBlock>
  )
}

export function TypographySections() {
  return (
    <>
      <FontFamiliesSection />
      <HeadingsSection />
      <TextSection />
      <CaptionSection />
      <CodeSection />
    </>
  )
}

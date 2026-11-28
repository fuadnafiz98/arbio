import * as React from "react"
import { MultiFileDiff } from "@pierre/diffs/react"
import type { FileContents, FileDiffOptions } from "@pierre/diffs/react"

import { DocSection, Preview } from "@/components/doc-section"
import { useTheme } from "@/components/theme-provider"

const schemaBefore: FileContents = {
  name: "apps/api/db/schema.sql",
  contents: `create table runs (
  id uuid primary key,
  project_id uuid not null,
  started_at timestamptz not null
);

create index runs_started_at_idx on runs (started_at);
`,
}

const schemaAfter: FileContents = {
  name: "apps/api/db/schema.sql",
  contents: `create table runs (
  id uuid primary key,
  project_id uuid not null,
  started_at timestamptz not null
);

create index runs_project_started_idx
  on runs (project_id, started_at desc);
`,
}

const buttonBefore: FileContents = {
  name: "deploy-button.tsx",
  contents: `export function DeployButton({ pending }: { pending: boolean }) {
  return (
    <Button disabled={pending}>
      {pending ? "Deploying..." : "Deploy"}
    </Button>
  )
}
`,
}

const buttonAfter: FileContents = {
  name: "deploy-button.tsx",
  contents: `export function DeployButton({ pending }: { pending: boolean }) {
  return (
    <Button variant="tactile" disabled={pending}>
      <SendIcon data-icon="inline-start" />
      {pending ? "Deploying…" : "Deploy"}
    </Button>
  )
}
`,
}

/*
  Pierre draws each diff inside its own shadow root. The system's type reaches it through Pierre's
  CSS variables, which inherit across that boundary: Maple Mono for code, Allo for the file header.
*/
const diffVariables = {
  "--diffs-font-family": "var(--font-mono)",
  "--diffs-header-font-family": "var(--font-sans)",
  "--diffs-font-size": "12px",
  "--diffs-line-height": "20px",
} as React.CSSProperties

/*
  GitHub's dark theme paints a blue-grey surface (#24292e). Pierre derives every surface (lines,
  gaps, collapsed-hunk bars) from one background per mode, so pointing both at the page background
  keeps the diff on the system's neutral greys. The theme sets these inside the shadow root, hence
  unsafeCSS rather than a variable on the wrapper.
*/
const neutralSurfaces = `:host, :host * {
  --diffs-light-bg: var(--background) !important;
  --diffs-dark-bg: var(--background) !important;
}`

function useDiffOptions(diffStyle: "unified" | "split"): FileDiffOptions<undefined, undefined> {
  const { theme } = useTheme()
  return React.useMemo(
    () => ({
      diffStyle,
      theme: { light: "github-light", dark: "github-dark" },
      themeType: theme,
      preferredHighlighter: "highlights",
      overflow: "scroll",
      unsafeCSS: neutralSurfaces,
    }),
    [diffStyle, theme]
  )
}

function DiffFrame({ children }: { children: React.ReactNode }) {
  return (
    <div style={diffVariables} className="overflow-hidden rounded-lg ring-1 ring-border/70">
      {children}
    </div>
  )
}

/** The schema change on its own, unified, for narrow columns such as the Code section in Typography. */
export function SchemaDiff() {
  const unified = useDiffOptions("unified")
  return (
    <DiffFrame>
      <MultiFileDiff oldFile={schemaBefore} newFile={schemaAfter} options={unified} />
    </DiffFrame>
  )
}

export function DiffSection() {
  const unified = useDiffOptions("unified")
  const split = useDiffOptions("split")
  return (
    <DocSection
      id="diff"
      title="Diff"
      description="Changes between two versions of a file, highlighted, from @pierre/diffs. Unified for narrow columns, split side by side when there is room."
    >
      <Preview label="Unified">
        <DiffFrame>
          <MultiFileDiff oldFile={schemaBefore} newFile={schemaAfter} options={unified} />
        </DiffFrame>
      </Preview>
      <Preview label="Split">
        <DiffFrame>
          <MultiFileDiff oldFile={buttonBefore} newFile={buttonAfter} options={split} />
        </DiffFrame>
      </Preview>
    </DocSection>
  )
}

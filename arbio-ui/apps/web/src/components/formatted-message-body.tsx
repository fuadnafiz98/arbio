import * as React from "react"

// Some welcome messages arrive without paragraph breaks. Use their section labels
// to restore the layout while keeping the stored message and its values intact.
function formatArrivalMessage(text: string) {
  if (!/\bAddress:/i.test(text) || !/\bWi-?Fi:/i.test(text)) return text
  if (!/\b(?:Entry instructions:|Your personal code for all doors:)/i.test(text)) return text

  const formatted = text
    .replace(/(?:[ \t]+|(?<=[.!?])(?=Address:))(?=Check-in(?::| from)|Address:)/gi, "\n\n")
    .replace(/[ \t]+·[ \t]+(?=Check-out:)/gi, "\n")
    .replace(/(?:[ \t]+|(?<=[.!?])(?=Your personal code))(?=Entry instructions:|Your personal code for all doors:|Wi-?Fi:|Wishing you a wonderful stay)/gi, "\n\n")

  return formatted.replace(
    /((?:Entry instructions:|Your personal code for all doors:)[\s\S]*?)(?=Wi-?Fi:)/i,
    (_match, entry: string) => entry.replace(/[ \t]+(?=\b[1-9]\.\s+(?:Courtyard|Back building|Apartment)\b)/gi, (spacing, offset: number) =>
      entry[offset - 1] === "\n" ? spacing : "\n"
    )
  )
}

/** Pure-React inline Markdown renderer (**bold**, *italic*, `code`, [label](https://...)). */
function renderInlineMarkdown(text: string, keyPrefix: string): React.ReactNode[] {
  const nodes: React.ReactNode[] = []
  const tokenRe =
    /(\*\*[^*\n]+\*\*|\*[^*\n]+\*|`[^`\n]+`|\[[^\]]+\]\(https?:\/\/[^)\s]+\))/g
  let lastIndex = 0
  let match: RegExpExecArray | null
  let idx = 0

  while ((match = tokenRe.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index))
    }
    const token = match[0]
    if (token.startsWith("**") && token.endsWith("**")) {
      nodes.push(
        <strong key={`${keyPrefix}-b-${idx++}`} className="font-semibold">
          {token.slice(2, -2)}
        </strong>
      )
    } else if (token.startsWith("*") && token.endsWith("*")) {
      nodes.push(
        <em key={`${keyPrefix}-i-${idx++}`} className="italic">
          {token.slice(1, -1)}
        </em>
      )
    } else if (token.startsWith("`") && token.endsWith("`")) {
      nodes.push(
        <code
          key={`${keyPrefix}-c-${idx++}`}
          className="rounded bg-foreground/10 px-1 py-0.5 font-mono text-[0.85em]"
        >
          {token.slice(1, -1)}
        </code>
      )
    } else if (token.startsWith("[")) {
      const linkMatch = /^\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)$/.exec(token)
      if (linkMatch) {
        nodes.push(
          <a
            key={`${keyPrefix}-a-${idx++}`}
            href={linkMatch[2]}
            target="_blank"
            rel="noopener noreferrer"
            className="underline underline-offset-2 hover:opacity-80"
          >
            {linkMatch[1]}
          </a>
        )
      } else {
        nodes.push(token)
      }
    }
    lastIndex = match.index + token.length
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex))
  }
  return nodes
}

/** Renders AI & guest chat messages cleanly without literal Markdown syntax (** / * bullets). */
export function FormattedMessageBody({ text }: { text: string }) {
  const lines = formatArrivalMessage(text).split(/\r?\n/)
  const blocks: React.ReactNode[] = []
  let i = 0

  while (i < lines.length) {
    const line = lines[i] ?? ""
    if (!line.trim()) {
      i += 1
      continue
    }

    // Unordered list block (- item, * item, • item)
    if (/^\s*[-*•]\s+/.test(line)) {
      const items: string[] = []
      while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i] ?? "")) {
        items.push((lines[i] ?? "").replace(/^\s*[-*•]\s+/, ""))
        i += 1
      }
      blocks.push(
        <ul key={`ul-${i}`} className="flex list-disc flex-col gap-1 pl-4">
          {items.map((item, idx) => (
            <li key={idx} className="leading-relaxed">
              {renderInlineMarkdown(item, `ul-${i}-${idx}`)}
            </li>
          ))}
        </ul>
      )
      continue
    }

    // Ordered list block (1. item)
    if (/^\s*\d+\.\s+/.test(line)) {
      const items: string[] = []
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i] ?? "")) {
        items.push((lines[i] ?? "").replace(/^\s*\d+\.\s+/, ""))
        i += 1
      }
      blocks.push(
        <ol key={`ol-${i}`} className="flex list-decimal flex-col gap-1 pl-4">
          {items.map((item, idx) => (
            <li key={idx} className="leading-relaxed">
              {renderInlineMarkdown(item, `ol-${i}-${idx}`)}
            </li>
          ))}
        </ol>
      )
      continue
    }

    // Heading line (### Title) -> bold paragraph
    if (/^\s*#{1,3}\s+/.test(line)) {
      const heading = line.replace(/^\s*#{1,3}\s+/, "")
      blocks.push(
        <p key={`h-${i}`} className="font-semibold">
          {renderInlineMarkdown(heading, `h-${i}`)}
        </p>
      )
      i += 1
      continue
    }

    // Regular paragraph (merge consecutive plain lines)
    const paraLines: string[] = []
    while (
      i < lines.length &&
      (lines[i] ?? "").trim() !== "" &&
      !/^\s*[-*•]\s+/.test(lines[i] ?? "") &&
      !/^\s*\d+\.\s+/.test(lines[i] ?? "") &&
      !/^\s*#{1,3}\s+/.test(lines[i] ?? "")
    ) {
      paraLines.push(lines[i] ?? "")
      i += 1
    }
    blocks.push(
      <p key={`p-${i}`} className="leading-relaxed">
        {paraLines.map((pl, idx) => (
          <React.Fragment key={idx}>
            {idx > 0 && <br />}
            {renderInlineMarkdown(pl, `p-${i}-${idx}`)}
          </React.Fragment>
        ))}
      </p>
    )
  }

  return <div className="flex flex-col gap-2">{blocks}</div>
}

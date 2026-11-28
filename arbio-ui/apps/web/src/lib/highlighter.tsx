import * as React from "react"
import { getSharedHighlighter } from "@pierre/diffs"

/*
  Syntax highlighting through @pierre/diffs with its Highlights backend: hand-written lexers rather
  than TextMate grammars, so there are no regexes to compile. Shiki's grammars took 150-250ms (TSX
  nearly a second) the first time a language was highlighted, freezing the page as code examples came
  on screen; Highlights does the same first pass in about 13ms. Colours are GitHub light and dark,
  emitted as --shiki-light / --shiki-dark, which the token classes below read.
*/
const themes = { light: "github-light", dark: "github-dark" } as const

const languages = new Set([
  "bash",
  "css",
  "diff",
  "html",
  "javascript",
  "json",
  "jsx",
  "markdown",
  "python",
  "sql",
  "tsx",
  "typescript",
  "yaml",
  "ansi",
])

const aliases: Record<string, string> = {
  js: "javascript",
  md: "markdown",
  py: "python",
  sh: "bash",
  shell: "bash",
  shellscript: "bash",
  ts: "typescript",
  yml: "yaml",
  zsh: "bash",
}

function getLanguage(language: string) {
  const name = language.toLowerCase()
  if (languages.has(name)) return name
  return aliases[name] ?? null
}

// Loads a language and returns a highlighter for it, or null for a language that is not listed.
export async function loadHighlighter(language: string) {
  const lang = getLanguage(language)
  if (!lang) return null

  const highlighter = await getSharedHighlighter({
    preferredHighlighter: "highlights",
    themes: [themes.light, themes.dark],
    langs: [lang],
  })

  return {
    // Returns one React node per line.
    highlight(code: string) {
      const { tokens } = highlighter.codeToTokens(code, {
        lang,
        themes,
        defaultColor: false,
        cssVariablePrefix: "--shiki-",
      })

      return {
        lines: tokens.map((line) =>
          line.map((token, index) => (
            <span
              key={index}
              style={token.htmlStyle as React.CSSProperties}
              className="text-(--shiki-light) dark:text-(--shiki-dark)"
            >
              {token.content}
            </span>
          ))
        ),
      }
    },
  }
}

// Returns one React node per line, or null for a language that is not listed.
export async function highlightCode(code: string, language: string) {
  const highlighter = await loadHighlighter(language)
  return highlighter ? highlighter.highlight(code).lines : null
}

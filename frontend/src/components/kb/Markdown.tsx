import type { ReactNode } from 'react'
import { parseBlocks } from '../../lib/markdown'

/**
 * Minimal, safe Markdown for knowledge articles: headings, ordered and unordered lists,
 * paragraphs, **bold** and `code`. Everything is rendered as React text nodes (no HTML injection).
 */
function inline(text: string, key: string): ReactNode[] {
  const parts: ReactNode[] = []
  let last = 0
  let i = 0
  for (const m of text.matchAll(/\*\*([^*]+)\*\*|`([^`]+)`/g)) {
    if (m.index > last) parts.push(text.slice(last, m.index))
    parts.push(
      m[1] !== undefined ? (
        <strong key={`${key}-${i++}`}>{m[1]}</strong>
      ) : (
        <code key={`${key}-${i++}`} className="rounded bg-surface-2 px-1 font-mono text-[0.85em]">
          {m[2]}
        </code>
      ),
    )
    last = m.index + m[0].length
  }
  if (last < text.length) parts.push(text.slice(last))
  return parts
}

export function Markdown({ source }: { source: string }) {
  return (
    <div className="space-y-3 text-sm leading-relaxed">
      {parseBlocks(source).map((b, i) => {
        const key = `b${i}`
        if (b.kind === 'h')
          return b.level <= 1 ? (
            <h2 key={key} className="pt-2 text-base font-semibold">
              {inline(b.text, key)}
            </h2>
          ) : (
            <h3 key={key} className="pt-1 font-semibold">
              {inline(b.text, key)}
            </h3>
          )
        if (b.kind === 'p')
          return (
            <p key={key} className="text-text/90">
              {inline(b.text, key)}
            </p>
          )
        const List = b.kind === 'ol' ? 'ol' : 'ul'
        return (
          <List key={key} className={b.kind === 'ol' ? 'list-decimal space-y-1 pl-5' : 'list-disc space-y-1 pl-5'}>
            {b.items.map((item, j) => (
              <li key={`${key}-${j}`}>{inline(item, `${key}-${j}`)}</li>
            ))}
          </List>
        )
      })}
    </div>
  )
}

/** Block structure of the small Markdown subset used by knowledge articles. */
export type Block = { kind: 'h'; level: number; text: string } | { kind: 'ol' | 'ul'; items: string[] } | { kind: 'p'; text: string }

export function parseBlocks(source: string): Block[] {
  const blocks: Block[] = []
  let para: string[] = []
  const flush = () => {
    if (para.length) blocks.push({ kind: 'p', text: para.join(' ') })
    para = []
  }
  for (const raw of source.replace(/\r\n/g, '\n').split('\n')) {
    const line = raw.trimEnd()
    const heading = /^(#{1,6})\s+(.*)$/.exec(line)
    const ol = /^\s*\d+[.)]\s+(.*)$/.exec(line)
    const ul = /^\s*[-*]\s+(.*)$/.exec(line)
    const prev = blocks[blocks.length - 1]
    if (heading) {
      flush()
      blocks.push({ kind: 'h', level: heading[1].length, text: heading[2] })
    } else if (ol || ul) {
      flush()
      const kind = ol ? 'ol' : 'ul'
      const text = (ol ?? ul)![1]
      if (prev && prev.kind === kind) prev.items.push(text)
      else blocks.push({ kind, items: [text] })
    } else if (!line.trim()) {
      flush()
    } else if (/^\s{2,}\S/.test(raw) && prev && (prev.kind === 'ol' || prev.kind === 'ul') && !para.length) {
      prev.items[prev.items.length - 1] += ` ${line.trim()}` // continuation of a list item
    } else {
      para.push(line.trim())
    }
  }
  flush()
  return blocks
}

export type MathPart = { kind: 'text' | 'inline' | 'block'; value: string }

// $$…$$ (may span lines) or $…$ on one line; no space right after the opening or
// before the closing $, so "5 $ und 6 $" stays text. An unclosed $ never matches.
const MATH = /\$\$([\s\S]+?)\$\$|\$(?!\s)([^$\n]*[^$\s])\$/g

/** Splits text into plain text, inline formulas ($…$) and block formulas ($$…$$). */
export function splitMath(text: string): MathPart[] {
  const parts: MathPart[] = []
  let last = 0
  for (const match of text.matchAll(MATH)) {
    const index = match.index ?? 0
    if (index > last) parts.push({ kind: 'text', value: text.slice(last, index) })
    if (match[1] !== undefined) parts.push({ kind: 'block', value: match[1].trim() })
    else parts.push({ kind: 'inline', value: match[2] })
    last = index + match[0].length
  }
  if (last < text.length) parts.push({ kind: 'text', value: text.slice(last) })
  return parts
}

const SYMBOLS: Record<string, string> = {
  cdot: '·', times: '×', div: ':', pm: '±', le: '≤', leq: '≤', ge: '≥', geq: '≥', ne: '≠', neq: '≠', approx: '≈', infty: '∞',
  to: '→', rightarrow: '→', circ: '°', in: '∈', ldots: '…', dots: '…', alpha: 'α', beta: 'β', gamma: 'γ', pi: 'π', Delta: 'Δ',
}
/** Brackets around what would read as something else on one line. */
const group = (tex: string): string => (/^[\p{L}\p{N}.,√^_]*$/u.test(tex.trim()) ? tex.trim() : `(${tex.trim()})`)

/** A formula in plain characters, for the name of a button or heading: enough to tell it by, not to calculate with. */
export function formulaText(tex: string): string {
  let text = tex
    .replace(/\\(?:left|right)(?![A-Za-z])/g, '')
    .replace(/\\(?:text|mathrm|mathbf|mathbb|operatorname)\s*\{([^{}]*)\}/g, '$1')
    .replace(/\{,\}/g, ',')
    .replace(/\\[,;:! ]/g, ' ')
  for (let before = ''; before !== text;) {
    before = text
    text = text
      .replace(/([\^_])\{([^{}]*)\}/g, (_match, sign: string, inner: string) => sign + group(inner))
      .replace(/\\sqrt\s*\{([^{}]*)\}/g, (_match, inner: string) => `√${group(inner)}`)
      .replace(/\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}/g, (_match, above: string, below: string) => `${group(above)}/${group(below)}`)
  }
  return text
    .replace(/\\([A-Za-z]+)/g, (_match, name: string) => SYMBOLS[name] ?? name)
    .replace(/[\\{}]/g, '').replace(/\s+/g, ' ').trim()
}

import { useMemo } from 'react'
import katex from 'katex'
import 'katex/dist/katex.min.css'

import { formulaText, splitMath } from '../../mathSplit'

/** In em: no rule or space the agent writes gets bigger. */
const GROESSE_MAX = 10

/**
 * What the agent writes, with its formulas set. As `MathTitle` does for names, but nobody has looked over this
 * text: formulas have a limit to their size here. Nothing else of it is more than plain characters.
 */
export default function Formeltext({ text, math }: { text: string; math: boolean }) {
  if (!math) return <>{text}</>
  return (
    <>
      {splitMath(text).map(({ kind, value }, stelle) => (
        kind === 'text' ? value : <Formel key={stelle} tex={value.replace(/\s+/g, ' ')} />
      ))}
    </>
  )
}

function Formel({ tex }: { tex: string }) {
  const html = useMemo(() => {
    try {
      // Without `trust` it makes no links, pictures or attributes; everything else it escapes.
      return katex.renderToString(tex, { errorColor: '#b91c1c', maxSize: GROESSE_MAX, strict: 'ignore', throwOnError: true, trust: false })
    } catch {
      return null
    }
  }, [tex])
  if (html === null) return <>{`$${tex}$`}</>
  return (
    <>
      <span aria-hidden="true" dangerouslySetInnerHTML={{ __html: html }} />
      <span className="sr-only">{formulaText(tex)}</span>
    </>
  )
}

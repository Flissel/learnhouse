import MathText from './MathText'
import { formulaText, splitMath } from './mathSplit'

/**
 * `MathText` for a line that names something, such as a button or a heading: its formulas are read out once
 * and in plain characters. A name is flat text, and a flattened fraction 1/2 would be 12.
 */
export default function MathTitle({ text, math }: { text: string; math?: boolean }) {
  if (!math) return <>{text}</>
  return (
    <>
      {splitMath(text).map(({ kind, value }, index) => (kind === 'text' ? value : (
        <span key={index}>
          <span aria-hidden="true"><MathText math text={`$${value.replace(/\s+/g, ' ')}$`} /></span>
          <span className="sr-only">{formulaText(value)}</span>
        </span>
      )))}
    </>
  )
}

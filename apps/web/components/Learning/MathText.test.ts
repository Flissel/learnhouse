// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { describe, expect, test } from 'bun:test'

import { formulaText, splitMath } from './mathSplit'

describe('splitMath', () => {
  test('splits inline and block formulas from text', () => {
    expect(splitMath('a $x^2$ b $$y$$')).toEqual([
      { kind: 'text', value: 'a ' },
      { kind: 'inline', value: 'x^2' },
      { kind: 'text', value: ' b ' },
      { kind: 'block', value: 'y' },
    ])
  })

  test('leaves a lone or currency dollar sign as text', () => {
    expect(splitMath('5 $ heute')).toEqual([{ kind: 'text', value: '5 $ heute' }])
    expect(splitMath('Es kostet 5 $ und 6 $ morgen')).toEqual([{ kind: 'text', value: 'Es kostet 5 $ und 6 $ morgen' }])
  })

  test('plain text and empty input', () => {
    expect(splitMath('Hallo')).toEqual([{ kind: 'text', value: 'Hallo' }])
    expect(splitMath('')).toEqual([])
  })
})

describe('formulaText', () => {
  test('says a formula in plain characters', () => {
    for (const [tex, text] of [
      ['15', '15'], ['1\\,200', '1 200'], ['2{,}5\\,\\%', '2,5 %'], ['\\frac{1}{2}', '1/2'], ['\\dfrac{x^{2}+1}{\\sqrt{3}}', '(x^2+1)/√3'],
      ['x_{1} \\cdot x^{n+1}', 'x_1 · x^(n+1)'], ['a \\le \\pi', 'a ≤ π'], ['20\\,\\text{cm}', '20 cm'], ['\\left(a+b\\right)', '(a+b)'],
      ['\\sin x', 'sin x'], ['\\frac{1}{', 'frac1'],
    ]) expect(formulaText(tex)).toBe(text)
  })
})

// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { expect, test } from 'bun:test'

import { personDesZugangs } from './person'

const zugang = (inhalt: unknown) => `e30.${Buffer.from(JSON.stringify(inhalt)).toString('base64url')}.unterschrift`

test('zwei Zugänge derselben Person nennen dieselbe, die einer anderen eine andere', () => {
  // The second one needs the URL-safe letters of the encoding.
  for (const sub of ['person1@example.invalid', 'ü?>~ÿ@example.invalid']) {
    expect(personDesZugangs(zugang({ sub, exp: 1 }))).toBeDefined()
    expect(personDesZugangs(zugang({ exp: 2, sub }))).toBe(personDesZugangs(zugang({ sub, exp: 1 })))
    expect(personDesZugangs(zugang({ sub: `x${sub}` }))).not.toBe(personDesZugangs(zugang({ sub })))
  }
})

test('was sich nicht lesen lässt, nennt niemanden', () => {
  for (const unlesbar of [undefined, null, '', 'zugang', 'a.b.c', 'e30.%%%.x', zugang({}), zugang({ sub: '' }), zugang({ sub: 7 }), zugang(null)]) {
    expect(personDesZugangs(unlesbar)).toBeUndefined()
  }
})

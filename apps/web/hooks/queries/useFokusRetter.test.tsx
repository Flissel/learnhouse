// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, expect, test } from 'bun:test'
import { act, useRef, useState } from 'react'

import '@/tests/navigation'
import { A, buehne, buehneAbbauen } from '@/tests/kontobuehne'
import { useFokusRetter } from './useVerwaltung'

afterEach(buehneAbbauen)

function Probe() {
  const ziel = useRef<HTMLHeadingElement>(null)
  const retten = useFokusRetter()
  const [da, setDa] = useState(false)
  return (
    <>
      {da ? <h2 ref={ziel} tabIndex={-1}>Ziel</h2> : null}
      <button onClick={(event) => retten(() => ziel.current, event.currentTarget)} type="button">Geht gleich</button>
      <button onClick={() => retten(() => ziel.current)} type="button">Bleibt</button>
      <button onClick={() => setDa(true)} type="button">Ziel holen</button>
    </>
  )
}

test('das Ziel darf später kommen; der benutzte Knopf hält die Tastatur nicht, jeder andere schon', async () => {
  const { druecken, knopf, seite, zeigen } = await buehne(<Probe />, () => new Response())
  await zeigen(A)
  await druecken('Geht gleich')
  expect(seite.activeElement).toBe(knopf('Geht gleich') ?? null)
  // Not `druecken`, which moves the keyboard as well.
  await act(async () => knopf('Ziel holen')?.click())
  expect(seite.activeElement?.textContent).toBe('Ziel')

  await druecken('Bleibt')
  expect(seite.activeElement).toBe(knopf('Bleibt') ?? null)
})

// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, mock, test } from 'bun:test'
import { useState } from 'react'

import { queryKeys } from '@lib/query/keys'
import { useActivity } from './useActivity'

const navigation = await import('next/navigation')
mock.module('next/navigation', () => ({
  ...navigation,
  useRouter: () => ({ push: () => undefined, refresh: () => undefined }),
}))
const { A, ABGEMELDET, B, buehne, buehneAbbauen, LAEDT } = await import('@/tests/kontobuehne')

afterEach(buehneAbbauen)

/** Built like the lesson page: closes what it shows, answers included, while there is no lesson. */
function Lektion() {
  const { data } = useActivity('l1')
  const [antwort, setAntwort] = useState('')
  return data ? <label>{data.name}<textarea onChange={(event) => setAntwort(event.target.value)} value={antwort} /></label> : <p>lädt</p>
}
const aufbauen = () => buehne(<Lektion />, (_url, von) => Response.json({ name: `Lektion von ${von}` }))
const eintraege = (seite: Awaited<ReturnType<typeof aufbauen>>) => seite.client.getQueryCache().getAll().map(({ queryKey }) => queryKey)

describe('Eine Lektion gehört zur Person, die sie liest', () => {
  test('was ohne Anmeldung kam, gilt nach dem Anmelden nicht weiter', async () => {
    const seite = await aufbauen()
    await seite.zeigen(LAEDT)
    expect(seite.anfragen).toEqual([])

    await seite.zeigen(ABGEMELDET)
    expect(seite.text()).toBe('Lektion von anon')

    await seite.zeigen(A)
    expect(seite.text()).toBe('Lektion von 1')
    expect(eintraege(seite)).toContainEqual(['activity', 'l1', 1])

    await seite.zeigen(B)
    expect(seite.text()).toBe('Lektion von 2')
  })

  test('beim Abmelden bleibt sie samt Eingabe stehen, und niemand fragt unter ihrem Namen nach', async () => {
    const seite = await aufbauen()
    await seite.zeigen(A)
    await seite.tippen('nicht gespeichert')

    await seite.zeigen(ABGEMELDET)
    await seite.client.invalidateQueries({ queryKey: queryKeys.activity.detail('l1') })
    await seite.ruhe()

    expect(seite.feld()?.value).toBe('nicht gespeichert')
    expect(seite.anfragen.filter((anfrage) => anfrage.startsWith('anon'))).toEqual([])
  })
})

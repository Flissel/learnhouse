// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, mock, test } from 'bun:test'
import { useState } from 'react'

import { useLHSession } from '@components/Contexts/LHSessionContext'
import { useAutoSave } from './useAutoSave'

const navigation = await import('next/navigation')
mock.module('next/navigation', () => ({
  ...navigation,
  useRouter: () => ({ push: () => undefined, refresh: () => undefined }),
}))
const { A, ABGEMELDET, B, buehne, buehneAbbauen } = await import('@/tests/kontobuehne')

afterEach(buehneAbbauen)

function Antwort() {
  const zugang = useLHSession()?.data?.tokens?.access_token
  const [text, setText] = useState('')
  const [gespeichert, setGespeichert] = useState('')
  useAutoSave({
    currentValue: text,
    savedValue: gespeichert,
    enabled: true,
    debounceMs: 40,
    save: async () => {
      // Like the services: without a token the browser's cookie decides whose answer this is.
      const headers = zugang ? { Authorization: `Bearer ${zugang}` } : undefined
      const { ok } = await fetch('/antwort', { method: 'POST', headers, body: text })
      if (ok) setGespeichert(text)
      return ok
    },
  })
  return <textarea onChange={(event) => setText(event.target.value)} value={text} />
}

const seiteMitAntwort = async () => {
  const seite = await buehne(<Antwort />, (_url, von) => Response.json({}, { status: von === 'anon' ? 401 : 200 }))
  await seite.zeigen(A)
  await seite.tippen('meine Antwort')
  return seite
}
const abwarten = async (seite: { ruhe: () => Promise<void> }) => {
  for (let runde = 0; runde < 4; runde += 1) await seite.ruhe()
}

describe('Selbsttätiges Speichern', () => {
  test('die Antwort der einen Person geht nie unter der Anmeldung einer anderen hinaus', async () => {
    const seite = await seiteMitAntwort()

    await seite.zeigen(ABGEMELDET)
    await abwarten(seite)
    await seite.zeigen(B)
    await abwarten(seite)

    expect(seite.anfragen).toEqual([])
  })

  test('bei direktem Wechsel wird noch unter der ersten Person gespeichert', async () => {
    const seite = await seiteMitAntwort()

    await seite.zeigen(B)
    await abwarten(seite)

    expect([...new Set(seite.anfragen)]).toEqual(['1 /antwort'])
  })

  test('abgemeldet bleibt die Antwort offen und wird gespeichert, sobald die Person zurück ist', async () => {
    const seite = await seiteMitAntwort()
    await seite.zeigen(ABGEMELDET)
    await abwarten(seite)
    expect(seite.feld()?.value).toBe('meine Antwort')

    await seite.zeigen(A)
    await abwarten(seite)

    expect(seite.anfragen).toEqual(['1 /antwort'])
  })
})

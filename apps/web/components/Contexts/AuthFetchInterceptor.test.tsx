// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, expect, mock, test } from 'bun:test'

import { getAPIUrl } from '@services/config/config'

const navigation = await import('next/navigation')
mock.module('next/navigation', () => ({
  ...navigation,
  useRouter: () => ({ push: () => undefined, refresh: () => undefined }),
}))
const { anmeldungAbbauen, buehneMitAnmeldung } = await import('@/tests/anmeldung')

afterEach(anmeldungAbbauen)

test('eine Schreibanfrage mit API-Schlüssel geht unverändert hinaus, auch wenn jemand angemeldet ist', async () => {
  const gesendet: Array<string | null> = []
  const seite = await buehneMitAnmeldung(<p>Testseite</p>, (_url, _von, init) => {
    gesendet.push(new Headers(init?.headers).get('Authorization'))
    return Response.json({})
  })

  await fetch(`${getAPIUrl()}courses`, { method: 'POST', headers: { Authorization: 'Bearer lh_probe' }, body: '{}' })

  expect(gesendet).toEqual(['Bearer lh_probe'])
  expect(seite.anfragen).toHaveLength(1)
})

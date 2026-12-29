// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { describe, expect, mock, test } from 'bun:test'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'

import { SessionContext } from '@components/Contexts/LHSessionContext'
import { OrgContext } from '@components/Contexts/OrgContext'
import '@/lib/i18n'
import { queryKeys } from '@/lib/query/keys'

let params: Record<string, string> = {}
const navigation = await import('next/navigation')
mock.module('next/navigation', () => ({ ...navigation, useParams: () => params }))

const { OrgJoinBanner, OrgJoinBannerProvider, useJoinBannerVisible } = await import('./OrgJoinBanner')

const GEOEFFNET = 1
const FREMD = 2

function Menue() {
  return <i>{useJoinBannerVisible().isVisible ? 'Menü rückt' : 'Menü bleibt'}</i>
}

/** Whether the banner shows; the menu below it has to agree. */
function zeigt(kurs?: { org_id: number; sichtbarkeit: 'alle' | 'bestimmte' | null } | 'laden', mitgliedBei: number[] = []): boolean {
  params = kurs ? { orgslug: 'anbieter-a', courseuuid: 'kurs-a' } : { orgslug: 'anbieter-a' }
  const client = new QueryClient()
  if (kurs && kurs !== 'laden') client.setQueryData(queryKeys.courses.metaFor('kurs-a', 3), kurs)
  const roles = mitgliedBei.map((id) => ({ org: { id } })) as unknown as string[]
  const html = renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <SessionContext.Provider
        value={{ data: { user: { id: 3 }, roles, tokens: { access_token: 'zugang' } }, status: 'authenticated', update: async () => undefined }}
      >
        <OrgContext.Provider value={{ org: { id: GEOEFFNET, name: 'Anbieter A' }, isUserPartOfTheOrg: mitgliedBei.includes(GEOEFFNET), orgslug: 'anbieter-a' }}>
          <OrgJoinBannerProvider><OrgJoinBanner /><Menue /></OrgJoinBannerProvider>
        </OrgContext.Provider>
      </SessionContext.Provider>
    </QueryClientProvider>,
  )
  const da = html.includes('/signup')
  expect(html).toContain(da ? 'Menü rückt' : 'Menü bleibt')
  return da
}

describe('Balken „Mitglied werden“', () => {
  test('steht außerhalb von Kursen da, solange man beim geöffneten Anbieter nicht Mitglied ist', () => {
    expect(zeigt()).toBe(true)
    expect(zeigt(undefined, [GEOEFFNET])).toBe(false)
  })

  test('folgt auf Kursseiten derselben Regel wie die Aktionen zum Kurs', () => {
    expect(zeigt({ org_id: GEOEFFNET, sichtbarkeit: 'bestimmte' })).toBe(true)
    expect(zeigt({ org_id: GEOEFFNET, sichtbarkeit: 'alle' })).toBe(false)
    expect(zeigt({ org_id: FREMD, sichtbarkeit: 'bestimmte' })).toBe(false)
  })

  test('wartet, bis feststeht, wessen Kurs es ist', () => {
    expect(zeigt('laden')).toBe(false)
  })
})

// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { describe, expect, mock, test } from 'bun:test'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'

import { SessionContext } from '@components/Contexts/LHSessionContext'
import { OrgContext } from '@components/Contexts/OrgContext'
import { queryKeys } from '@/lib/query/keys'
import type { Kursuebersicht } from '@/services/learning/verwaltung'
import MenuLinks from './OrgMenuLinks'

let pfad = '/'
const navigation = await import('next/navigation')
mock.module('next/navigation', () => ({ ...navigation, usePathname: () => pfad }))

type Eintrag = { type: string; enabled: boolean; order: number; label?: string; url?: string }

const kurseEintrag: Eintrag = { type: 'courses', enabled: true, order: 0 }
const eigener = (label: string, url: string, order = 5, enabled = true): Eintrag =>
  ({ type: 'custom', enabled, order, label, url })

function menue({ items, darfVerwalten = false, angemeldet = true, kompakt }: {
  items?: Eintrag[]
  darfVerwalten?: boolean
  angemeldet?: boolean
  kompakt?: boolean
} = {}) {
  const client = new QueryClient()
  const daten: Kursuebersicht = { kurse: [], rollen: [], darf_verwalten: darfVerwalten }
  if (angemeldet) client.setQueryData(queryKeys.learning.kursuebersicht(3), daten)
  const org = {
    slug: 'anbieter-a',
    config: { config: { resolved_features: { courses: { enabled: true } }, customization: { menu: { items } } } },
  }
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <SessionContext.Provider
        value={{
          data: angemeldet ? { user: { id: 3 }, tokens: { access_token: 'zugang' } } : null,
          status: angemeldet ? 'authenticated' : 'unauthenticated',
          update: async () => undefined,
        }}
      >
        <OrgContext.Provider value={{ org, isUserPartOfTheOrg: true, orgslug: 'anbieter-a' }}>
          <MenuLinks kompakt={kompakt} orgslug="anbieter-a" />
        </OrgContext.Provider>
      </SessionContext.Provider>
    </QueryClientProvider>,
  )
}

/** The paths of all entries, in order. */
const pfade = (html: string): string[] =>
  [...html.matchAll(/href="([^"]*)"/g)].map(([, href]) => href.replace(/^https?:\/\/[^/]+/, ''))

describe('Das eine Menü', () => {
  test('führt Kurse, Lernen und Notizen in dieser Reihenfolge', () => {
    const html = menue()

    expect(pfade(html)).toEqual(['/courses', '/learning', '/learning/notizen'])
    expect(html).toContain('Lernen')
    expect(html).toContain('Notizen')
    expect(html).not.toContain('Verwaltung')
  })

  test('„Verwaltung“ steht nur für Personen da, die verwalten dürfen', () => {
    const html = menue({ darfVerwalten: true })

    expect(pfade(html)).toEqual(['/courses', '/learning', '/learning/notizen', '/verwaltung'])
    expect(html).toContain('Verwaltung')
  })

  test('führt der Anbieter „Lernen“ oder „Notizen“ selbst, gibt es keine Doppelten', () => {
    const beide = menue({ items: [kurseEintrag, eigener('Mein Lernen', '/learning'), eigener('Merkzettel', '/learning/notizen/', 6)] })
    expect(pfade(beide)).toEqual(['/courses', '/learning', '/learning/notizen'])
    expect(beide).toContain('Mein Lernen')

    // Ours stands behind the provider's own entry, wherever that one is.
    const nurEiner = menue({ items: [kurseEintrag, eigener('Hilfe', '/hilfe'), eigener('Lernen', '/learning', 6)] })
    expect(pfade(nurEiner)).toEqual(['/courses', '/hilfe', '/learning', '/learning/notizen'])
    expect(nurEiner.match(/Lernen/g)).toHaveLength(1)
  })

  test('ein abgeschalteter eigener Eintrag nimmt den Weg nicht weg', () => {
    expect(pfade(menue({ items: [kurseEintrag, eigener('Lernen', '/learning', 5, false)] })))
      .toEqual(['/courses', '/learning', '/learning/notizen'])
  })

  test('eigene Einträge mit anderem Ziel bleiben daneben stehen', () => {
    const html = menue({ items: [kurseEintrag, eigener('Im Browser', '/learning?bereich=browser'), eigener('Extern', 'https://beispiel.example/learning', 6)] })

    expect(html).toContain('Im Browser')
    expect(html).toContain('https://beispiel.example/learning')
    expect(html).toContain('>Lernen<')
  })

  test('Abgemeldete sehen nur den öffentlichen Teil', () => {
    expect(pfade(menue({ angemeldet: false }))).toEqual(['/courses'])
  })

  test('schmal umbricht die Liste und zeigt jede Beschriftung', () => {
    const schmal = menue({ darfVerwalten: true })
    expect(schmal).toContain('flex-wrap')
    expect(schmal).not.toContain('sr-only')

    // In the bar a tablet has room for the icons only; the names stay readable for screen readers.
    expect(menue({ kompakt: true })).toContain('max-lg:sr-only')
  })

  test('die geöffnete Seite ist gekennzeichnet, und nur sie', () => {
    const aktuell = (adresse: string) => {
      pfad = adresse
      return [...menue().matchAll(/<a [^>]*>/g)].map(([a]) => a).filter((a) => a.includes('aria-current="page"')).join()
    }

    expect(aktuell('/learning/notizen')).toMatch(/^<a [^>]*href="[^"]*\/learning\/notizen"[^>]*>$/)
    expect(aktuell('/learning')).toMatch(/^<a [^>]*href="[^"]*\/learning"[^>]*>$/)
    expect(aktuell('/courses')).toContain('/courses"')
    expect(aktuell('/course/kurs-a')).toBe('')
  })
})

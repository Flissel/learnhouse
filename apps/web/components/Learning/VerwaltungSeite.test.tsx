// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { describe, expect, test } from 'bun:test'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'

import type { UebersichtZustand } from '@/hooks/queries/useKursuebersicht'
import { LERNBEREICH_AUS, type AnbieterRolle } from '@/services/learning/verwaltung'
import { VerwaltungAnsicht } from './VerwaltungSeite'

const rolle = (darf_verwalten: boolean): AnbieterRolle =>
  ({ org_id: 1, org_name: 'Anbieter A', slug: 'anbieter-a', demo: false, rolle: 'teilnehmend', darf_verwalten })

const bereit = (darf: boolean): UebersichtZustand => ({
  art: 'bereit',
  daten: {
    kurse: [], rollen: [rolle(darf)], darf_verwalten: darf,
    verwaltbare_kurse: [{ course_uuid: 'course_kurs-c', titel: 'Privat mit Gruppe', org_id: 1 }],
  },
})

const seite = (zustand: UebersichtZustand) =>
  renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <VerwaltungAnsicht onNeuLaden={() => undefined} orgslug="anbieter-a" zustand={zustand} />
    </QueryClientProvider>,
  )

describe('Seite /verwaltung', () => {
  test('zeigt Berechtigten den Inhalt mit den verwaltbaren Kursen', () => {
    const html = seite(bereit(true))

    expect(html).toContain('data-testid="verwaltung"')
    expect(html).toContain('value="course_kurs-c"')
  })

  test('ohne Recht steht ein Satz und der Weg zu den Kursen, kein Inhalt', () => {
    const html = seite(bereit(false))

    expect(html).not.toContain('data-testid="verwaltung"')
    expect(html).toContain('Sie dürfen hier nichts verwalten')
    expect(html).toMatch(/href="[^"]*\/courses"/)
  })

  test('laden, Fehler und abgemeldet sind verschieden', () => {
    expect(seite({ art: 'laden' })).toContain('Verwaltung wird geladen')
    expect(seite({ art: 'fehler', text: 'Gerade nicht erreichbar.' })).toContain('role="alert"')
    expect(seite({ art: 'aus' })).toContain(LERNBEREICH_AUS)
    expect(seite({ art: 'aus' })).not.toContain('Erneut versuchen')
    expect(seite({ art: 'abgemeldet' })).toContain('/login?next=%2Fverwaltung')
  })
})

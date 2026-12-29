// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { describe, expect, test } from 'bun:test'
import { isValidElement, type ReactElement, type ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

import '@/lib/i18n'
import en from '@/locales/en.json'
import { alsKatalogKurs, giltAlterKatalog, passendeKurse } from '@/lib/learning/kursliste'
import type { AnbieterRolle, Kurs, Kursuebersicht } from '@/services/learning/verwaltung'
import KursKarte from './KursKarte'
import { KursListeAnsicht, type KursListeAnsichtProps } from './KursListe'

const kurs = (felder: Partial<Kurs> & Pick<Kurs, 'course_uuid' | 'titel'>): Kurs => ({
  course_id: felder.course_uuid.replace(/^course_/, ''), beschreibung: '', bild: null, org_id: 1, org_uuid: 'org_a',
  sichtbarkeit: null, leitet: false, besucht_am: null, zuletzt: null, hat_uebungen: false, gruppen: [], ...felder,
})

const offen = kurs({ course_uuid: 'course_offen', titel: 'Bruchrechnen', beschreibung: 'Zähler und Nenner', hat_uebungen: true })
const beschraenkt = kurs({ course_uuid: 'course_eng', titel: 'Geometrie', sichtbarkeit: 'bestimmte' })
const begonnen = kurs({ course_uuid: 'course_begonnen', titel: 'Kurvendiskussion', besucht_am: '2026-12-01T08:00:00', hat_uebungen: true })
const ohneKennung = kurs({ course_uuid: 'course_ohne', titel: 'Alter Kurs', course_id: null, hat_uebungen: true })

const teilnehmend: AnbieterRolle[] = [{ org_id: 1, org_name: 'Anbieter A', slug: 'anbieter-a', demo: false, rolle: 'teilnehmend', darf_verwalten: false }]

const uebersicht = (kurse: Kurs[], rollen = teilnehmend): Kursuebersicht => ({ kurse, rollen, darf_verwalten: false })

type Props = { children?: ReactNode; onClick?: () => void }

function buttons(node: ReactNode): ReactElement<Props>[] {
  if (Array.isArray(node)) return node.flatMap((child) => buttons(child as ReactNode))
  if (!isValidElement<Props>(node)) return []
  return [...(node.type === 'button' ? [node] : []), ...buttons(node.props.children)]
}

function ansicht(props: Partial<KursListeAnsichtProps> = {}) {
  return renderToStaticMarkup(
    <KursListeAnsicht
      onNeuLaden={() => undefined}
      onOeffnen={() => undefined}
      onSuche={() => undefined}
      orgslug="anbieter-a"
      suche=""
      zustand={{ art: 'bereit', daten: uebersicht([offen, beschraenkt, begonnen, ohneKennung]) }}
      {...props}
    />,
  )
}

const karte = (eintrag: Kurs) =>
  renderToStaticMarkup(<KursKarte ansicht="kurse" kurs={eintrag} onOeffnen={() => undefined} orgslug="anbieter-a" />)

describe('Seite „Kurse“', () => {
  test('zeigt alle Kurse, auch nicht begonnene', () => {
    const html = ansicht()

    for (const eintrag of [offen, beschraenkt, begonnen, ohneKennung]) expect(html).toContain(eintrag.titel)
    expect(html.match(/>Lesen</g)).toHaveLength(4)
  })

  test('„Lesen“ führt immer auf die Kursseite', () => {
    for (const eintrag of [offen, beschraenkt, ohneKennung]) {
      expect(karte(eintrag)).toContain(`/course/${eintrag.course_uuid.replace('course_', '')}"`)
      expect(karte(eintrag)).toContain('>Lesen<')
    }
  })

  test('„Üben“ nur mit Übungen und mit Learning-Kennung', () => {
    expect(karte(offen)).toContain('>Üben<')
    expect(karte(beschraenkt)).not.toContain('Üben')
    expect(karte(ohneKennung)).not.toContain('Üben')
  })

  test('ein Klick auf „Üben“ öffnet genau diesen Kurs', () => {
    const geoeffnet: unknown[] = []
    const knoepfe = buttons(KursKarte({
      ansicht: 'kurse', kurs: offen, onOeffnen: (id, gruppe) => geoeffnet.push([id, gruppe]), orgslug: 'anbieter-a',
    }))

    expect(knoepfe).toHaveLength(1)
    knoepfe[0].props.onClick?.()
    expect(geoeffnet).toEqual([['offen', undefined]])
  })

  test('„Angefangen“ steht nur an besuchten Kursen', () => {
    expect(karte(begonnen)).toContain('Angefangen')
    expect(karte(offen)).not.toContain('Angefangen')
  })

  test('ein Schloss mit Text nur bei „Nur bestimmte Personen“', () => {
    expect(karte(beschraenkt)).toContain('Nur bestimmte Personen')
    expect(karte(offen)).not.toContain('Nur bestimmte Personen')
    expect(karte({ ...offen, sichtbarkeit: 'alle' })).not.toContain('Nur bestimmte Personen')
  })

  test('das Bild liegt beim Anbieter des Kurses, ohne Bild steht der Platzhalter', () => {
    const fremd = karte({ ...offen, bild: 'bild.png', org_uuid: 'org_fremd' })

    expect(fremd).toContain('/orgs/org_fremd/courses/course_offen/')
    expect(karte(offen)).toContain('/empty_thumbnail.png')
  })

  test('die Suche geht über Titel und Beschreibung', () => {
    const alle = [offen, beschraenkt, begonnen]

    expect(passendeKurse(alle, 'geometrie')).toEqual([beschraenkt])
    expect(passendeKurse(alle, 'nenner')).toEqual([offen])
    expect(passendeKurse(alle, '  ')).toEqual(alle)

    const html = ansicht({ suche: 'nenner' })
    expect(html).toContain('Bruchrechnen')
    expect(html).not.toContain('Geometrie')
  })

  test('laden, Fehler, leer und ohne Treffer sind verschiedene Zustände', () => {
    const laden = ansicht({ zustand: { art: 'laden' } })
    const fehler = ansicht({ zustand: { art: 'fehler', text: 'Gerade nicht erreichbar.' } })
    const leer = ansicht({ zustand: { art: 'bereit', daten: uebersicht([]) } })
    const ohneTreffer = ansicht({ suche: 'gibt es nicht' })

    expect(laden).toContain('Kurse werden geladen')
    expect(fehler).toContain('role="alert"')
    expect(fehler).toContain('Gerade nicht erreichbar.')
    expect(fehler).toContain('Erneut versuchen')
    expect(leer).toContain('Es gibt noch keine Kurse für Sie')
    expect(ohneTreffer).toContain(en.courses.no_search_results)
    for (const html of [laden, fehler, ohneTreffer]) expect(html).not.toContain('Es gibt noch keine Kurse für Sie')
  })

  test('das Zeichen zum Leeren der Suche hat genug Kontrast', () => {
    expect(ansicht({ suche: 'nenner' })).toMatch(/aria-label="Suche leeren" class="[^"]* text-gray-600/)
  })

  test('der Knopf „Neuer Kurs“ steht in jedem Zustand oben', () => {
    const neuerKurs = <button type="button">Neuer Kurs</button>

    expect(ansicht({ neuerKurs })).toContain('Neuer Kurs')
    expect(ansicht({ neuerKurs, zustand: { art: 'fehler', text: 'Fehler' } })).toContain('Neuer Kurs')
    expect(ansicht()).not.toContain('Neuer Kurs')
  })
})

describe('Welche Liste gilt', () => {
  test('ohne Anmeldung und ohne Lernmodus bleibt der öffentliche Katalog', () => {
    expect(giltAlterKatalog({ art: 'abgemeldet' })).toBe(true)
    expect(giltAlterKatalog({ art: 'aus' })).toBe(true)
  })

  test('Angemeldete haben immer die neue Liste, auch ohne Mitgliedschaft', () => {
    expect(giltAlterKatalog({ art: 'bereit', daten: uebersicht([], []) })).toBe(false)
    expect(giltAlterKatalog({ art: 'laden' })).toBe(false)
    expect(giltAlterKatalog({ art: 'fehler', text: '' })).toBe(false)
    expect(giltAlterKatalog({ art: 'bereit', daten: uebersicht([]) })).toBe(false)
  })

  test('die Startseite bekommt Bild und Anbieter des Kurses', () => {
    expect(alsKatalogKurs({ ...offen, bild: 'bild.png', org_uuid: 'org_fremd', org_id: 5 })).toMatchObject({
      course_uuid: 'course_offen', name: 'Bruchrechnen', description: 'Zähler und Nenner',
      thumbnail_image: 'bild.png', org_id: 5, org_uuid: 'org_fremd',
    })
  })
})

describe('Zwei Quellen', () => {
  test('„Keine Kurse gefunden“ steht erst da, wenn beide Quellen geantwortet haben', () => {
    const suche = { suche: 'Astronomie' }

    expect(ansicht({ ...suche, liste: 'laden' })).not.toContain('Alle Kurse zeigen')
    expect(ansicht({ ...suche, liste: 'laden' })).toContain('Kurse werden geladen')
    expect(ansicht({ ...suche, liste: 'fehler' })).not.toContain('Alle Kurse zeigen')
    expect(ansicht({ ...suche, liste: 'fehler' })).toContain('Erneut versuchen')
    expect(ansicht({ ...suche, liste: 'bereit' })).toContain('Alle Kurse zeigen')
  })

  test('fehlt nur die Übersicht, stehen die Kurse da und darüber, dass Üben gerade nicht geht', () => {
    const html = ansicht({ uebenFehlt: true })

    expect(html).toContain('Üben ist gerade nicht erreichbar.')
    expect(html).toContain('Erneut versuchen')
    expect(html.indexOf('Üben ist gerade')).toBeLessThan(html.indexOf(offen.titel))
    expect(ansicht()).not.toContain('Üben ist gerade')
  })
})

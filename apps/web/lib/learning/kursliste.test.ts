// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { describe, expect, test } from 'bun:test'

import type { UebersichtZustand } from '@/hooks/queries/useKursuebersicht'
import type { Kurs } from '@/services/learning/verwaltung'
import { ausAnbieterliste, begonneneKurse, kannUeben, kurseImBrowser, mitAnbieterliste, type Anbieterliste } from './kursliste'

const kurs = (name: string, felder: Partial<Kurs> = {}): Kurs => ({
  course_id: name, course_uuid: `course_${name}`, titel: name, beschreibung: '', bild: null, org_id: 1, org_uuid: 'org_a',
  sichtbarkeit: null, leitet: false, besucht_am: null, zuletzt: null, hat_uebungen: true, gruppen: [], ...felder,
})
const eintrag = (name: string, felder: Record<string, unknown> = {}) => ({
  id: 1, course_uuid: `course_${name}`, name, description: 'Text', thumbnail_image: 'bild.png', org_id: 1, published: true, ...felder,
})

const bereit = (...kurse: Kurs[]): UebersichtZustand =>
  ({ art: 'bereit', daten: { kurse, rollen: [], darf_verwalten: true } })
const liste = (...namen: string[]): Anbieterliste =>
  ({ art: 'bereit', kurse: ausAnbieterliste(namen.map((name) => eintrag(name)), 'org_a') })
const fehler: UebersichtZustand = { art: 'fehler', text: 'Gerade nicht erreichbar.' }

const namen = (zustand: UebersichtZustand) =>
  zustand.art === 'bereit' ? zustand.daten.kurse.map((k) => k.course_uuid.replace('course_', '')) : zustand.art

describe('Übersicht, ergänzt um die Liste des geöffneten Anbieters', () => {
  test('fehlende Kurse kommen dazu, gleiche erscheinen einmal und behalten ihren Stand', () => {
    const begonnen = kurs('a', { besucht_am: '2026-12-01T08:00:00', sichtbarkeit: 'bestimmte' })
    const zusammen = mitAnbieterliste(bereit(begonnen, kurs('b')), liste('b', 'a', 'c', 'c'))

    expect(namen(zusammen)).toEqual(['a', 'b', 'c'])
    expect(zusammen.art === 'bereit' && zusammen.daten.kurse[0]).toEqual(begonnen)
    expect(zusammen.art === 'bereit' && zusammen.daten.darf_verwalten).toBe(true)
  })

  test('ein ergänzter Kurs lässt sich nur lesen', () => {
    const [ergaenzt] = ausAnbieterliste([eintrag('c')], 'org_a')

    expect(ergaenzt).toMatchObject({ titel: 'c', beschreibung: 'Text', bild: 'bild.png', org_id: 1, org_uuid: 'org_a' })
    expect(kannUeben(ergaenzt)).toBe(false)
    expect(ergaenzt).toMatchObject({ besucht_am: null, sichtbarkeit: null, gruppen: [], leitet: false })
    expect(begonneneKurse([ergaenzt])).toEqual([])
  })

  test('ohne jede Mitgliedschaft bleibt die Liste des Anbieters', () => {
    expect(namen(mitAnbieterliste(bereit(), liste('offen')))).toEqual(['offen'])
  })

  test('fällt eine Quelle aus, bleibt die andere stehen; Fehler erst ohne beide', () => {
    expect(namen(mitAnbieterliste(bereit(kurs('a')), { art: 'fehler' }))).toEqual(['a'])
    expect(namen(mitAnbieterliste(fehler, liste('b')))).toEqual(['b'])
    expect(mitAnbieterliste(fehler, { art: 'fehler' })).toEqual(fehler)
  })

  test('eine leere Übersicht heißt nicht „keine Kurse“, solange die Liste fehlt', () => {
    expect(mitAnbieterliste(bereit(), { art: 'laden' }).art).toBe('laden')
    expect(mitAnbieterliste(fehler, { art: 'laden' }).art).toBe('laden')
    expect(mitAnbieterliste(bereit(), { art: 'fehler' }).art).toBe('fehler')
    expect(namen(mitAnbieterliste(bereit(), liste()))).toEqual([])
    expect(namen(mitAnbieterliste(bereit(kurs('a')), { art: 'laden' }))).toEqual(['a'])
  })

  test('laden, abgemeldet und ausgeschaltet bleiben, was sie sind', () => {
    for (const art of ['laden', 'abgemeldet', 'aus'] as const) expect(mitAnbieterliste({ art }, liste('b'))).toEqual({ art })
  })

  test('Entwürfe kommen nicht in die Liste, auch nicht ohne Angabe', () => {
    const antwort = [eintrag('fertig'), eintrag('entwurf', { published: false }), eintrag('unklar', { published: undefined })]

    expect(ausAnbieterliste(antwort, 'org_a').map((k) => k.titel)).toEqual(['fertig'])
  })

  test('unbrauchbare Antworten werden übergangen', () => {
    expect(ausAnbieterliste({ detail: 'x' }, 'org_a')).toEqual([])
    expect(ausAnbieterliste([null, { name: 'ohne Kennung' }, eintrag('c', { description: null, thumbnail_image: '' })], 'org_a'))
      .toMatchObject([{ course_uuid: 'course_c', beschreibung: '', bild: null }])
  })
})

describe('Im Browser üben', () => {
  test('auch Kurse ohne Übungen sind wählbar, dort liegt das Course Studio; ohne Learning-Kennung nicht', () => {
    const kurse = [kurs('a'), kurs('b', { hat_uebungen: false }), kurs('c', { course_id: null })]

    expect(kurseImBrowser(kurse).map((k) => k.id)).toEqual(['course_a', 'course_b'])
  })
})

// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, test } from 'bun:test'

import '@/tests/navigation'
import { dienst, kursZeile, person, type Stand } from '@/tests/verwaltungsdienst'
import { A, buehne, buehneAbbauen } from '@/tests/kontobuehne'
import type { Rolle } from '@/services/learning/verwaltung'
import PersonenBereich from './PersonenBereich'

afterEach(buehneAbbauen)

const KURS_1 = { course_uuid: 'course_k1', titel: 'Kurs 1' }
const KURS_2 = { course_uuid: 'course_k2', titel: 'Kurs 2' }

async function bereich(anfang: Partial<Stand>, rolle: Rolle = 'admin') {
  const api = dienst(anfang)
  const buehnenbild = await buehne(<PersonenBereich orgId={1} rolle={rolle} />, api.antworten)
  await buehnenbild.zeigen(A)
  const zeile = (name: string) =>
    Array.from(buehnenbild.seite.querySelectorAll('li')).find((li) => li.querySelector('h3')?.textContent?.includes(name))
  const aufklappen = (name: string) => buehnenbild.druecken(zeile(name)?.querySelector('h3 button'))
  const dialog = () => buehnenbild.seite.querySelector('[role="dialog"]')
  return { ...buehnenbild, api, aufklappen, dialog, zeile }
}

describe('Personen', () => {
  test('die Zeile zählt, aufgeklappt stehen die Kurse da, ohne neue Anfrage', async () => {
    const { api, aufklappen, zeile } = await bereich({
      kurse: [kursZeile(1), kursZeile(2)],
      personen: [person(7, {
        rolle: 'kursleiter', gruppen: ['Montag'], leitet: [KURS_1, KURS_2],
        besucht: [{ course_uuid: 'course_k3', titel: 'Kurs 3', begonnen_am: '2026-12-12T09:30:00Z' }],
      })],
    })
    const knopf = zeile('Person 7')?.querySelector('h3 button')
    expect(knopf?.textContent).toContain('Kursleiter (Anbieter)')
    expect(knopf?.textContent).toContain('Montag')
    expect(knopf?.textContent).toContain('leitet 2')
    expect(knopf?.textContent).toContain('besucht 1')
    expect(knopf?.getAttribute('aria-expanded')).toBe('false')
    expect(zeile('Person 7')?.textContent).not.toContain('Kurs 3')
    const zuvor = api.aufrufe.length

    await aufklappen('Person 7')

    expect(knopf?.getAttribute('aria-expanded')).toBe('true')
    expect(zeile('Person 7')?.textContent).toContain('Kurs 2')
    expect(zeile('Person 7')?.textContent).toContain('Kurs 3')
    expect(zeile('Person 7')?.textContent).toContain('begonnen am 12.12.2026')
    expect(api.aufrufe.length).toBe(zuvor)
  })

  test('einen Kurs zuweisen und entziehen, danach stimmt die Zeile', async () => {
    const { api, aufklappen, druecken, eingeben, knopf, zeile } = await bereich({
      kurse: [kursZeile(1), kursZeile(2), kursZeile(3, { darf_leitung: false })], personen: [person(7, { leitet: [KURS_1] })],
    })
    await aufklappen('Person 7')
    await druecken('Kurs zuweisen')
    const wahl = zeile('Person 7')?.querySelector('select')
    // Neither what she leads already nor what may not be given.
    expect(Array.from(wahl?.options ?? []).map((option) => option.textContent)).toEqual(['Kurs 2'])

    await eingeben(wahl, 'course_k2')
    await druecken('Zuweisen')

    expect(api.geaendert()).toEqual([{ weg: 'PUT kurse/course_k2/leitung/7', body: undefined }])
    expect(zeile('Person 7')?.textContent).toContain('leitet 2')
    expect(knopf('Kurs zuweisen')).toBeUndefined()

    await druecken(zeile('Person 7')?.querySelector('ul button'))
    expect(api.geaendert()[1]).toEqual({ weg: 'DELETE kurse/course_k1/leitung/7', body: undefined })
    expect(zeile('Person 7')?.textContent).toContain('leitet 1')
    // The course list is somebody else's page, so it only has to be asked again.
    expect(api.aufrufe.slice(-3).map(({ weg }) => weg)).toContain('GET kurse?org_id=1')
  })

  test('verschwindet der Kurs vor dem Zuweisen, rückt kein anderer still nach', async () => {
    const { api, aufklappen, client, druecken, knopf, ruhe, zeile } = await bereich({
      kurse: [kursZeile(1), kursZeile(2)], personen: [person(7)],
    })
    await aufklappen('Person 7')
    await druecken('Kurs zuweisen')
    expect(zeile('Person 7')?.querySelector('select')?.value).toBe('course_k1')
    api.stand.kurse.shift()
    void client.invalidateQueries()
    await ruhe()

    expect(zeile('Person 7')?.querySelector('select')?.value).toBe('')
    expect(knopf('Zuweisen')?.disabled).toBe(true)
  })

  test('ohne darf_leitung gibt es weder zuweisen noch entziehen', async () => {
    const { aufklappen, zeile } = await bereich({
      kurse: [kursZeile(1, { darf_leitung: false }), kursZeile(2, { darf_leitung: false })], personen: [person(7, { leitet: [KURS_1] })],
    }, 'kursleiter')
    await aufklappen('Person 7')

    expect(zeile('Person 7')?.textContent).not.toContain('Kurs zuweisen')
    expect(zeile('Person 7')?.textContent).not.toContain('entziehen')
    expect(zeile('Person 7')?.textContent).toContain('Entfernen')
  })

  test('die Leitung ohne Anbieterrolle kann niemanden entfernen', async () => {
    const { aufklappen, zeile } = await bereich({ personen: [person(7)] }, 'teilnehmend')
    await aufklappen('Person 7')

    expect(zeile('Person 7')?.textContent).not.toContain('Entfernen')
  })

  test('wer nicht Mitglied ist, wird weder entfernt noch Leitung', async () => {
    const { aufklappen, zeile } = await bereich({ kurse: [kursZeile(1)], personen: [person(9, { rolle: null })] }, 'root')
    await aufklappen('Person 9')

    expect(zeile('Person 9')?.textContent).toContain('Nicht Mitglied')
    expect(zeile('Person 9')?.textContent).not.toContain('Entfernen')
    expect(zeile('Person 9')?.textContent).not.toContain('Kurs zuweisen')
  })

  test('Entfernen fragt vorher und nennt die Folgen', async () => {
    const { api, aufklappen, dialog, druecken, knopf, zeile } = await bereich({
      kurse: [kursZeile(1)], personen: [person(7, { leitet: [KURS_1] }), person(8)],
    })
    await aufklappen('Person 7')
    await druecken('Entfernen')
    expect(dialog()?.textContent).toContain('Person 7')
    expect(dialog()?.textContent).toContain('Lernstand und Mappen bleiben erhalten')
    expect(dialog()?.textContent).toContain('Kursleitung')

    await druecken('Abbrechen')
    expect(dialog()).toBeNull()
    expect(api.geaendert()).toEqual([])

    await druecken('Entfernen')
    await druecken(knopf('Entfernen', dialog()))
    expect(api.geaendert()).toEqual([{ weg: 'DELETE personen/7?org_id=1', body: undefined }])
    expect(zeile('Person 7')).toBeUndefined()
    expect(zeile('Person 8')).toBeDefined()
  })

  test('Fehlertexte stehen unverändert an der Person, die Zwei-Faktor-Regel verständlich', async () => {
    const { api, aufklappen, dialog, druecken, knopf, zeile } = await bereich({ kurse: [kursZeile(1)], personen: [person(7), person(8)] })
    api.statt('DELETE personen/7?org_id=1', () =>
      Response.json({ detail: 'Diese Person leitet Kurse. Entfernen kann sie nur ein Admin.' }, { status: 403 }))
    api.statt('PUT kurse/course_k1/leitung/7', () =>
      Response.json({ detail: { code: 'MFA_REQUIRED_BY_ORG', message: 'Your organization requires …' } }, { status: 403 }))
    await aufklappen('Person 7')
    await druecken('Entfernen')
    await druecken(knopf('Entfernen', dialog()))
    expect(zeile('Person 7')?.querySelector('[role="alert"]')?.textContent)
      .toBe('Diese Person leitet Kurse. Entfernen kann sie nur ein Admin.')
    expect(zeile('Person 8')?.querySelector('[role="alert"]')).toBeNull()

    await druecken('Kurs zuweisen')
    await druecken('Zuweisen')
    expect(zeile('Person 7')?.textContent).toContain('Anmeldung mit zwei Faktoren')
    expect(zeile('Person 7')?.textContent).not.toContain('Your organization')
  })

  test('eine laufende Änderung sperrt nur den eigenen Knopf', async () => {
    const { api, aufklappen, druecken, knopf, zeile } = await bereich({ kurse: [kursZeile(1)], personen: [person(7), person(8)] })
    api.statt('PUT kurse/course_k1/leitung/7', () => new Promise<Response>(() => undefined))
    for (const name of ['Person 7', 'Person 8']) {
      await aufklappen(name)
      await druecken(knopf('Kurs zuweisen', zeile(name)))
    }
    await druecken(knopf('Zuweisen', zeile('Person 7')))
    await druecken(knopf('Zuweisen', zeile('Person 7')))

    expect(api.geaendert().length).toBe(1)
    expect(knopf('Zuweisen', zeile('Person 7'))?.disabled).toBe(true)
    expect(knopf('Entfernen', zeile('Person 7'))?.disabled).toBe(false)
    expect(knopf('Zuweisen', zeile('Person 8'))?.disabled).toBe(false)
  })

  test('die Suche gibt es ab zehn Personen', async () => {
    const wenige = await bereich({ personen: Array.from({ length: 9 }, (_, i) => person(i + 1)) })
    expect(wenige.seite.querySelector('input')).toBeNull()
    buehneAbbauen()

    const viele = await bereich({ personen: Array.from({ length: 10 }, (_, i) => person(i + 1, i === 4 ? { anzeigename: 'Jörg Öst' } : {})) })
    await viele.eingeben(viele.seite.querySelector('input'), 'jörg')
    expect(viele.seite.querySelectorAll('h3').length).toBe(1)
    expect(viele.seite.querySelector('[role="status"]')?.textContent).toBe('1 von 10 Personen')

    await viele.eingeben(viele.seite.querySelector('input'), 'gibt es nicht')
    expect(viele.text()).toContain('Keine Person gefunden')
  })

  test('laden, Fehler und leer sind verschieden', async () => {
    const leer = await bereich({})
    expect(leer.text()).toContain('Noch keine Personen bei diesem Anbieter.')
    buehneAbbauen()

    const api = dienst({ personen: [person(7)] })
    const weg = 'GET personen?org_id=1'
    api.statt(weg, () => new Response(null, { status: 500 }))
    const seite = await buehne(<PersonenBereich orgId={1} rolle="admin" />, api.antworten)
    await seite.zeigen(A)
    expect(seite.text()).not.toContain('Noch keine Personen')
    api.statt(weg)
    await seite.druecken('Erneut versuchen')
    expect(seite.text()).toContain('Person 7')
  })
})

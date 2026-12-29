// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, test } from 'bun:test'

import '@/tests/navigation'
import { dienst, kursZeile, person, type Stand } from '@/tests/verwaltungsdienst'
import { A, buehne, buehneAbbauen } from '@/tests/kontobuehne'
import KurseBereich from './KurseBereich'

afterEach(buehneAbbauen)

const FRAGE = 'Dieser Kurs ist für die Kundengruppe Musterkunde beschränkt. Möchten Sie ihn trotzdem für alle in VibeMind öffnen?'

async function bereich(anfang: Partial<Stand>, demo = false) {
  const api = dienst(anfang)
  const buehnenbild = await buehne(<KurseBereich demo={demo} orgId={1} orgslug="anbieter-a" />, api.antworten)
  await buehnenbild.zeigen(A)
  const zeile = (titel: string) =>
    Array.from(buehnenbild.seite.querySelectorAll('li')).find((li) => li.querySelector('h3')?.textContent === titel)
  const wahl = (titel: string) => zeile(titel)?.querySelector('select')
  const dialog = () => buehnenbild.seite.querySelector('[role="dialog"]')
  return { ...buehnenbild, api, dialog, wahl, zeile }
}

describe('Kurse', () => {
  test('die Zeile nennt Stand, Sichtbarkeit und Leitung', async () => {
    const { zeile, wahl } = await bereich({ kurse: [
      kursZeile(1, { sichtbarkeit: 'alle', leitung: [{ user_id: 7, anzeigename: 'Person 7' }, { user_id: 8, anzeigename: 'Person 8' }] }),
      kursZeile(2, { veroeffentlicht: false, sichtbarkeit: null, kundengruppen: ['Musterkunde'] }),
    ] })

    expect(zeile('Kurs 1')?.textContent).toContain('Veröffentlicht')
    expect(zeile('Kurs 1')?.textContent).toContain('Person 7, Person 8')
    expect(wahl('Kurs 1')?.value).toBe('alle')
    expect(Array.from(wahl('Kurs 1')?.options ?? []).map((option) => option.textContent))
      .toEqual(['Alle in VibeMind', 'Nur bestimmte Personen'])

    expect(zeile('Kurs 2')?.textContent).toContain('Entwurf')
    expect(zeile('Kurs 2')?.textContent).toContain('Noch keine Kursleitung')
    expect(zeile('Kurs 2')?.textContent).toContain('Musterkunde')
    const bisher = wahl('Kurs 2')?.options[0]
    expect(bisher?.textContent).toBe('Wie bisher')
    expect(bisher?.disabled).toBe(true)
    expect(bisher?.selected).toBe(true)
  })

  test('ohne darf_einstellen steht die Sichtbarkeit nur da, ohne darf_bearbeiten fehlt „Bearbeiten“', async () => {
    const { knopf, zeile, wahl } = await bereich({ kurse: [
      kursZeile(1, { sichtbarkeit: null, darf_einstellen: false, darf_bearbeiten: false }), kursZeile(2, { aus_werkstatt: true }),
    ] })

    expect(wahl('Kurs 1')).toBeNull()
    expect(zeile('Kurs 1')?.textContent).toContain('Wie bisher')
    expect(knopf('Bearbeiten', zeile('Kurs 1'))).toBeUndefined()
    expect(knopf('Bearbeiten', zeile('Kurs 2'))?.getAttribute('href')).toMatch(/\/dash\/courses\/course\/k2\/content$/)
    const hinweis = 'Änderungen im Editor werden bei der nächsten Freigabe aus der Werkstatt überschrieben.'
    expect(zeile('Kurs 2')?.textContent).toContain(hinweis)
    expect(zeile('Kurs 1')?.textContent).not.toContain(hinweis)
  })

  test('„Bearbeiten“ führt für Kurse der Werkstatt auf die Kursseite, sonst in den Text-Editor', async () => {
    const seite = (nummer: number) => `/verwaltung/kurse/k${nummer}`
    const editor = (nummer: number) => `/dash/courses/course/k${nummer}/content`
    const faelle: Array<[Parameters<typeof kursZeile>[1], (_nummer: number) => string[][], boolean]> = [
      [{ werkstatt: 'aendern', aus_werkstatt: true }, (n) => [['Bearbeiten', seite(n)]], false],
      [{ werkstatt: 'aendern', veroeffentlicht: false }, (n) => [['Bearbeiten', seite(n)]], false],
      [{ werkstatt: 'ansehen', aus_werkstatt: true }, (n) => [['Aufgaben ansehen', seite(n)]], false],
      [{ werkstatt: 'ansehen', darf_bearbeiten: false }, (n) => [['Aufgaben ansehen', seite(n)]], false],
      [{ uebernehmbar: true }, (n) => [['Bearbeiten', editor(n)], ['In die Werkstatt übernehmen', seite(n)]], false],
      [{ uebernehmbar: true, darf_bearbeiten: false }, (n) => [['In die Werkstatt übernehmen', seite(n)]], false],
      [{}, (n) => [['Bearbeiten', editor(n)]], false],
      [{ aus_werkstatt: true }, (n) => [['Bearbeiten', editor(n)]], true],
      [{ aus_werkstatt: true, darf_bearbeiten: false }, () => [], false],
      [{ aus_werkstatt: true, uebernehmbar: true }, (n) => [['Bearbeiten', editor(n)], ['In die Werkstatt übernehmen', seite(n)]], false],
    ]
    const { zeile } = await bereich({ kurse: faelle.map(([mehr], stelle) => kursZeile(stelle + 1, mehr)) })

    faelle.forEach(([, wege, hinweis], stelle) => {
      const eine = zeile(`Kurs ${stelle + 1}`)
      const links = Array.from(eine?.querySelectorAll('a') ?? [])
      expect(links.map((link) => [link.textContent, link.getAttribute('href')])).toEqual(wege(stelle + 1))
      for (const link of links) {
        const beschreibung = (link.getAttribute('aria-describedby') ?? '').split(' ')
        expect(document.getElementById(beschreibung[0])?.textContent).toBe(`Kurs ${stelle + 1}`)
      }
      expect(eine?.textContent?.includes('Änderungen im Editor werden')).toBe(hinweis)
    })
  })

  test('zählt die Besuche, auch die aus anderen Organisationen', async () => {
    const besucht = [{ course_uuid: 'course_k1', titel: 'Kurs 1', begonnen_am: '2026-12-12T09:30:00Z' }]
    const eigene = [person(7, { besucht }), person(8)]
    const gaeste = [person(9, { rolle: null, besucht }), person(10, { rolle: null, besucht })]
    // Guests come once: to Root by name among the people, to everybody else as a number of the course.
    for (const stand of [
      { kurse: [kursZeile(1), kursZeile(2)], personen: [...eigene, ...gaeste] },
      { kurse: [kursZeile(1, { weitere_besuche: 2 }), kursZeile(2)], personen: eigene },
    ]) {
      const { zeile } = await bereich(stand)
      expect(zeile('Kurs 1')?.textContent).toContain('1 Person und 2 weitere aus anderen Organisationen')
      expect(zeile('Kurs 2')?.textContent).not.toContain('anderen Organisationen')
      buehneAbbauen()
    }
  })

  test('die Sichtbarkeit gilt erst mit „Speichern“, danach stimmt die Zeile', async () => {
    const { api, druecken, eingeben, knopf, wahl } = await bereich({ kurse: [kursZeile(1, { sichtbarkeit: null }), kursZeile(2)] })
    expect(knopf('Speichern')).toBeUndefined()

    await eingeben(wahl('Kurs 1'), 'alle')
    expect(api.geaendert()).toEqual([])
    await druecken('Speichern')

    expect(api.geaendert()).toEqual([
      { weg: 'PUT kurse/course_k1/sichtbarkeit', body: { sichtbarkeit: 'alle', bestaetigt: false } },
    ])
    expect(wahl('Kurs 1')?.value).toBe('alle')
    expect(wahl('Kurs 1')?.textContent).not.toContain('Wie bisher')
    expect(knopf('Speichern')).toBeUndefined()
  })

  test('bei einer Kundengruppe fragt die Seite nach und schickt erst dann bestaetigt', async () => {
    const { api, dialog, druecken, eingeben, seite, wahl } = await bereich({ kurse: [kursZeile(1, { kundengruppen: ['Musterkunde'] })] })
    const weg = 'PUT kurse/course_k1/sichtbarkeit'
    api.statt(weg, () => Response.json({ detail: FRAGE, gruppen: ['Musterkunde'] }, { status: 409 }))

    await eingeben(wahl('Kurs 1'), 'alle')
    await druecken('Speichern')
    expect(dialog()?.textContent).toContain(FRAGE)
    await druecken('Abbrechen')
    expect(dialog()).toBeNull()
    expect(wahl('Kurs 1')?.value).toBe('bestimmte')
    // The button that asked is gone, so the keyboard goes on at the choice.
    expect(seite.activeElement).toBe(wahl('Kurs 1') ?? null)
    expect(api.geaendert().length).toBe(1)

    await eingeben(wahl('Kurs 1'), 'alle')
    await druecken('Speichern')
    api.statt(weg)
    await druecken('Für alle öffnen')
    expect(api.geaendert().map(({ body }) => body)).toEqual([
      { sichtbarkeit: 'alle', bestaetigt: false }, { sichtbarkeit: 'alle', bestaetigt: false }, { sichtbarkeit: 'alle', bestaetigt: true },
    ])
    expect(wahl('Kurs 1')?.value).toBe('alle')
  })

  test('ist ein Kurs auch ohne Anmeldung lesbar, steht das unter der Sichtbarkeit', async () => {
    const satz = 'Auch ohne Anmeldung lesbar'
    const { wahl, zeile } = await bereich({ kurse: [
      kursZeile(1, { ohne_anmeldung: true }), kursZeile(2, { ohne_anmeldung: true, darf_einstellen: false }), kursZeile(3),
    ] })

    expect(zeile('Kurs 1')?.textContent).toContain(satz)
    expect(document.getElementById(wahl('Kurs 1')?.getAttribute('aria-describedby')?.split(' ')[1] ?? '')?.textContent).toBe(satz)
    expect(zeile('Kurs 2')?.textContent).toContain(satz)
    expect(zeile('Kurs 3')?.textContent).not.toContain(satz)
  })

  test('„Nur bestimmte Personen“ lässt sich dann auch speichern, wenn es schon gewählt ist, nach einer Rückfrage', async () => {
    const { api, dialog, druecken, knopf, seite, wahl, zeile } = await bereich({ kurse: [kursZeile(1, { ohne_anmeldung: true }), kursZeile(2)] })
    expect(knopf('Speichern', zeile('Kurs 2'))).toBeUndefined()
    expect(knopf('Abbrechen', zeile('Kurs 1'))).toBeUndefined()

    await druecken('Speichern')
    expect(dialog()?.textContent).toContain(
      'Dieser Kurs ist heute auch ohne Anmeldung lesbar. Danach sehen ihn nur noch bestimmte Personen.')
    await druecken(knopf('Abbrechen', dialog()))
    expect(dialog()).toBeNull()
    expect(api.geaendert()).toEqual([])

    await druecken('Speichern')
    await druecken(knopf('Nur bestimmte Personen', dialog()))
    expect(api.geaendert().map(({ weg, body }) => [weg, (body as { sichtbarkeit: string }).sichtbarkeit])).toEqual([
      ['PUT kurse/course_k1/sichtbarkeit', 'bestimmte'],
    ])
    expect(zeile('Kurs 1')?.textContent).not.toContain('ohne Anmeldung')
    expect(knopf('Speichern')).toBeUndefined()
    expect(seite.activeElement).toBe(wahl('Kurs 1') ?? null)
  })

  test('die Tastatur kehrt zur Auswahl zurück, auch wenn die Rückfrage längst zu ist, bis gespeichert ist', async () => {
    const { api, dialog, druecken, knopf, ruhe, seite, wahl } = await bereich({ kurse: [kursZeile(1, { ohne_anmeldung: true })] })
    let antworten: (_antwort: Response) => void = () => undefined
    api.statt('PUT kurse/course_k1/sichtbarkeit', () => new Promise<Response>((fertig) => { antworten = fertig }))
    await druecken('Speichern')
    await druecken(knopf('Nur bestimmte Personen', dialog()))
    expect(dialog()).toBeNull()
    expect(wahl('Kurs 1')?.disabled).toBe(true)

    antworten(new Response(null, { status: 204 }))
    await ruhe()
    expect(wahl('Kurs 1')?.disabled).toBe(false)
    expect(seite.activeElement).toBe(wahl('Kurs 1') ?? null)
  })

  test('gefragt wird nur auf dem Weg zu „bestimmte“ und nur, wenn der Kurs ohne Anmeldung lesbar ist', async () => {
    const { api, dialog, druecken, eingeben, wahl, zeile } = await bereich({ kurse: [
      kursZeile(1, { ohne_anmeldung: true }), kursZeile(2, { sichtbarkeit: 'alle' }),
    ] })
    await eingeben(wahl('Kurs 1'), 'alle')
    await druecken('Speichern')
    expect(dialog()).toBeNull()
    expect(zeile('Kurs 1')?.textContent).toContain('Auch ohne Anmeldung lesbar')

    await eingeben(wahl('Kurs 2'), 'bestimmte')
    await druecken('Speichern')
    expect(dialog()).toBeNull()
    expect(api.geaendert().length).toBe(2)
  })

  test('auch bei einem Entwurf, der erst nach dem Veröffentlichen ohne Anmeldung lesbar wäre', async () => {
    const { api, dialog, druecken, knopf, zeile } = await bereich({ kurse: [
      kursZeile(1, { veroeffentlicht: false, spaeter_ohne_anmeldung: true }), kursZeile(2, { veroeffentlicht: false }),
    ] })
    expect(zeile('Kurs 1')?.textContent).not.toContain('Auch ohne Anmeldung lesbar')
    expect(knopf('Speichern', zeile('Kurs 2'))).toBeUndefined()

    await druecken(knopf('Speichern', zeile('Kurs 1')))
    expect(dialog()?.textContent).toContain('Dieser Kurs wäre nach dem Veröffentlichen auch ohne Anmeldung lesbar.')
    expect(dialog()?.textContent).not.toContain('heute')
    await druecken(knopf('Nur bestimmte Personen', dialog()))
    expect(api.geaendert().map(({ body }) => (body as { sichtbarkeit: string }).sichtbarkeit)).toEqual(['bestimmte'])
    expect(knopf('Speichern', zeile('Kurs 1'))).toBeUndefined()
  })

  test('während des Speicherns ist die Auswahl gesperrt', async () => {
    const { api, druecken, eingeben, ruhe, wahl } = await bereich({ kurse: [kursZeile(1)] })
    let antworten: (_antwort: Response) => void = () => undefined
    api.statt('PUT kurse/course_k1/sichtbarkeit', () => new Promise<Response>((fertig) => { antworten = fertig }))
    await eingeben(wahl('Kurs 1'), 'alle')
    await druecken('Speichern')
    expect([wahl('Kurs 1')?.disabled, wahl('Kurs 1')?.value]).toEqual([true, 'alle'])

    antworten(Response.json({ detail: 'Nein.' }, { status: 403 }))
    await ruhe()
    expect([wahl('Kurs 1')?.disabled, wahl('Kurs 1')?.value]).toEqual([false, 'alle'])
  })

  test('bestätigt wird, wonach gefragt wurde, auch wenn der Kurs sich inzwischen geändert hat', async () => {
    const { api, client, dialog, druecken, knopf, ruhe } = await bereich({ kurse: [kursZeile(1, { ohne_anmeldung: true })] })
    await druecken('Speichern')
    api.stand.kurse[0] = kursZeile(1, { ohne_anmeldung: true, sichtbarkeit: 'alle' })
    void client.invalidateQueries()
    await ruhe()
    await druecken(knopf('Nur bestimmte Personen', dialog()))

    expect(api.geaendert().map(({ body }) => (body as { sichtbarkeit: string }).sichtbarkeit)).toEqual(['bestimmte'])
  })

  test('lässt sich die Liste danach nicht neu laden, bleibt der gespeicherte Wert stehen', async () => {
    const { api, dialog, druecken, eingeben, knopf, text, wahl, zeile } = await bereich({ kurse: [
      kursZeile(1), kursZeile(2, { ohne_anmeldung: true }),
    ] })
    api.statt('GET kurse?org_id=1', () => Response.json({ detail: 'weg' }, { status: 500 }))
    await eingeben(wahl('Kurs 1'), 'alle')
    await druecken(knopf('Speichern', zeile('Kurs 1')))
    await druecken(knopf('Speichern', zeile('Kurs 2')))
    await druecken(knopf('Nur bestimmte Personen', dialog()))

    expect(text()).toContain('Das hat gerade nicht geklappt.')
    expect(wahl('Kurs 1')?.value).toBe('alle')
    expect(zeile('Kurs 2')?.textContent).not.toContain('ohne Anmeldung')
    expect(knopf('Speichern')).toBeUndefined()
  })

  test('in der Demo wird „Alle in VibeMind“ nicht angeboten', async () => {
    const { text, wahl } = await bereich({ kurse: [kursZeile(1, { sichtbarkeit: null })] }, true)
    expect(Array.from(wahl('Kurs 1')?.options ?? []).map((option) => option.textContent)).toEqual(['Wie bisher', 'Nur bestimmte Personen'])
    expect(text()).not.toContain('Alle in VibeMind')
  })

  test('409 ohne Gruppen ist nur eine Meldung', async () => {
    const { api, dialog, druecken, eingeben, wahl, zeile } = await bereich({ kurse: [kursZeile(1)] })
    const text = 'Kurse der Demo lassen sich nicht für alle öffnen.'
    api.statt('PUT kurse/course_k1/sichtbarkeit', () => Response.json({ detail: text, gruppen: [] }, { status: 409 }))
    await eingeben(wahl('Kurs 1'), 'alle')
    await druecken('Speichern')

    expect(dialog()).toBeNull()
    expect(zeile('Kurs 1')?.querySelector('[role="alert"]')?.textContent).toBe(text)
  })

  test('ohne Kurse steht ein Satz', async () => {
    expect((await bereich({})).text()).toContain('Noch keine Kurse bei diesem Anbieter.')
  })
})

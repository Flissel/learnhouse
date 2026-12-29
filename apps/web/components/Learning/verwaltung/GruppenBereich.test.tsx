// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'

import type { AktiverLink, Rolle } from '@/services/learning/verwaltung'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import '@/tests/navigation'
import { dienst } from '@/tests/verwaltungsdienst'
import { A, buehne, buehneAbbauen } from '@/tests/kontobuehne'
import GruppenBereich, { LinkAnzeige } from './GruppenBereich'

afterEach(buehneAbbauen)

const gruppe = (link_id: number, name: string, mitglieder: number | null, kapazitaet: number | null): AktiverLink => ({
  link_id, art: 'gruppe', gruppe_id: link_id + 100, gruppe: name, erstellt_am: '2026-11-12T08:00:00Z',
  laeuft_ab: null, mitglieder, kapazitaet,
})
const kursleiterLink: AktiverLink = {
  link_id: 5, art: 'kursleiter', gruppe_id: null, gruppe: null, erstellt_am: '2026-11-12T08:00:00Z', laeuft_ab: '2026-11-19T08:00:00Z',
}
const KURSE = [
  { course_uuid: 'course_kurs-a', titel: 'Bruchrechnen', org_id: 1 }, { course_uuid: 'course_kurs-b', titel: 'Geometrie', org_id: 2 },
]

async function bereich(links: AktiverLink[], rolle: Rolle = 'admin') {
  const api = dienst({ links })
  const buehnenbild = await buehne(<GruppenBereich kurse={KURSE} orgId={1} rolle={rolle} />, api.antworten)
  await buehnenbild.zeigen(A)
  return { ...buehnenbild, api }
}

describe('Gruppen und Einladungen', () => {
  test('ein neuer Link wird angezeigt und lässt sich kopieren', () => {
    const html = renderToStaticMarkup(<LinkAnzeige url="https://lernen.example/einladung/tok" />)

    expect(html).toContain('value="https://lernen.example/einladung/tok"')
    expect(html).toContain('Kopieren')
  })

  test('zeigt je Gruppe "n von höchstens N Personen", unbekannt nur "n Personen"', async () => {
    const { text } = await bereich([gruppe(1, 'Montag', 3, 10), gruppe(2, 'Dienstag', 4, null)])

    expect(text()).toContain('Gruppe „Montag“3 von höchstens 10 Personen')
    expect(text()).toContain('Gruppe „Dienstag“4 Personen')
    expect(text()).not.toContain('höchstens null')
    expect(text()).toContain('Gruppe schließen')
  })

  test('Gruppe anlegen bietet nur Kurse dieses Anbieters und zeigt den Link einmal', async () => {
    const { api, druecken, eingeben, seite } = await bereich([])
    expect(Array.from(seite.querySelectorAll('option')).map((option) => option.value)).toEqual(['course_kurs-a'])
    api.statt('POST gruppen', () => Response.json({ gruppe_id: 3, url: 'https://lernen.example/einladung/g' }))

    await eingeben(seite.querySelector('form input'), 'Gruppe Nord')
    await druecken('Gruppe anlegen')

    expect(api.geaendert()).toEqual([
      { weg: 'POST gruppen', body: { org_id: 1, course_uuid: 'course_kurs-a', name: 'Gruppe Nord' } },
    ])
    expect(seite.querySelector<HTMLInputElement>('input[readonly]')?.value).toBe('https://lernen.example/einladung/g')
    expect(seite.querySelector<HTMLInputElement>('form input')?.value).toBe('')
  })

  test('verschwindet der gewählte Kurs, ist die Auswahl leer statt still der erste Kurs', async () => {
    const api = dienst()
    const eigene = [{ course_uuid: 'course_kurs-c', titel: 'Algebra', org_id: 1 }, KURSE[0]]
    let kurse = eigene
    const Seite = () => {
      useLHSession() // a new session object draws the page again, here with what `kurse` holds by then
      return <GruppenBereich kurse={kurse} orgId={1} rolle="admin" />
    }
    const { eingeben, knopf, seite, zeigen } = await buehne(<Seite />, api.antworten)
    const wahl = () => seite.querySelector('select')
    for (const waehlen of [true, false]) {
      kurse = eigene
      await zeigen({ ...A })
      if (waehlen) await eingeben(wahl(), 'course_kurs-a')
      // A name typed below the course shown first belongs to that course as well.
      else await eingeben(seite.querySelector('form input'), 'Gruppe Nord')
      const gewaehlt = wahl()?.value
      expect(gewaehlt).toBe('course_kurs-a')
      kurse = eigene.filter((kurs) => kurs.course_uuid !== gewaehlt)
      await zeigen({ ...A })

      expect(wahl()?.value).toBe('')
      expect(wahl()?.selectedOptions[0]?.textContent).toBe('Bitte wählen')
      expect(knopf('Gruppe anlegen')?.disabled).toBe(true)
    }
  })

  test('mit Anbieterrolle: Kursleiter einladen und Links zurückziehen', async () => {
    const { text } = await bereich([kursleiterLink], 'kursleiter')
    expect(text()).toContain('Kursleiter einladen')
    expect(text()).toContain('Zurückziehen')
  })

  test('die Leitung ohne Anbieterrolle sieht nur die Gruppen', async () => {
    const { text } = await bereich([gruppe(1, 'Montag', 3, 10)], 'teilnehmend')
    expect(text()).toContain('Gruppe schließen')
    expect(text()).not.toContain('Kursleiter einladen')
    expect(text()).not.toContain('Zurückziehen')
  })

  test('das Schließen einer Gruppe sperrt nur ihren Knopf', async () => {
    const { api, druecken, seite } = await bereich([gruppe(1, 'Montag', 3, 10), gruppe(2, 'Dienstag', 4, 10)])
    api.statt('POST gruppen/101/schliessen', () => new Promise<Response>(() => undefined))
    await druecken('Gruppe schließen')

    expect(Array.from(seite.querySelectorAll('li button')).map((knopf) => (knopf as HTMLButtonElement).disabled)).toEqual([true, false])
  })
})

// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, test } from 'bun:test'
import { act, useEffect, useState } from 'react'

import '@/tests/navigation'
import { dienst } from '@/tests/verwaltungsdienst'
import { A, B, buehne, buehneAbbauen } from '@/tests/kontobuehne'
import { queryKeys } from '@lib/query/keys'
import type { Kursseite, Kursstand, Uebernahme } from '@/services/learning/werkstatt'
import KursSeite from './KursSeite'

const KURS = '11111111-1111-4111-8111-111111111111'
const WEG = `GET kurse/course_${KURS}/werkstatt`
const VORSCHAU = `${WEG}/uebernahme`
const UEBERNEHMEN = `POST kurse/course_${KURS}/werkstatt/uebernahme`
const KNOPF = 'In die Werkstatt übernehmen'
const NICHT_ERREICHBAR = 'Die Werkstatt ist gerade nicht erreichbar.'

const ohneStand = (darf_aendern = true): Kursseite => ({ kurs: { course_uuid: `course_${KURS}`, titel: 'Kurs A', darf_aendern }, stand: null })
const stand: Kursstand = {
  course_id: KURS, titel: 'Kurs A', fach: 'mathe', quellen_bereit: true, grobentwurf: null, geloescht: [],
  kapitel: [{ titel: 'Ableitungen', aufgaben: [
    { task_id: '22222222-2222-4222-8222-000000000001', nummer: 1, titel: 'Titel 1', art: 'quiz', zustand: 'geprueft', fassung: 1 },
  ] }],
}
const vorschau: Uebernahme = {
  titel: 'Kurs A',
  mit: [
    { activity_id: 'a1', kapitel: 'Ableitungen', art: 'quiz', text: 'Was ist eine Ableitung?' },
    { activity_id: 'a2', kapitel: 'Kurven', art: 'open', text: '' },
  ],
  ohne: [
    { activity_id: 'b1', kapitel: 'Ableitungen', art: 'sketch', text: 'Zeichnen Sie.', grund: 'typ_nicht_uebernehmbar' },
    { activity_id: 'b2', kapitel: 'Kurven', art: 'case', text: 'Ein Fall.', grund: 'inhalt_ungueltig' },
    { activity_id: 'b3', kapitel: 'Kurven', art: null, text: null, grund: 'aktivitaet_fehlt' },
    { activity_id: 'b4', kapitel: null, art: 'video', text: 'Ein Film.', grund: 'ohne_kapitel' },
  ],
  lektionen_ohne: [{ lesson_id: 'l1', titel: 'Einführung' }],
}
const abgelehnt = (status: number, code: string) => () => Response.json({ detail: { code, message: 'roher Text' } }, { status })

afterEach(buehneAbbauen)

async function seite({ kurs = ohneStand(), daten = vorschau }: { kurs?: Kursseite; daten?: Uebernahme | (() => Response) } = {}) {
  const api = dienst()
  api.statt(WEG, () => Response.json(kurs))
  api.statt(`${WEG}/gespraech`, () => Response.json(
    { agent: { zustand: 'bereit', weiter_ab: null }, runde: null, version: 'v1', aeltere: false, nachrichten: [] },
  ))
  api.statt(VORSCHAU, typeof daten === 'function' ? daten : () => Response.json(daten))
  let kursWechseln: (_kennung: string) => void = () => undefined
  function Seite() {
    const [kennungJetzt, setKennung] = useState(KURS)
    useEffect(() => { kursWechseln = setKennung }, [])
    return <KursSeite courseuuid={kennungJetzt} orgslug="anbieter-a" />
  }
  const buehnenbild = await buehne(<Seite />, api.antworten)
  await buehnenbild.zeigen(A)
  const dokument = buehnenbild.seite
  return {
    ...buehnenbild, api,
    wahl: () => dokument.querySelector('select'),
    inDerWerkstatt: () => api.statt(WEG, () => Response.json({ ...kurs, stand })),
    kursWechseln: async (naechster: string, daten: Kursseite) => {
      buehnenbild.client.setQueryData(queryKeys.learning.kursseiteFor(`course_${naechster}`, 1), daten)
      api.statt(`GET kurse/course_${naechster}/werkstatt`, () => Response.json(daten))
      await act(async () => kursWechseln(naechster))
      await buehnenbild.ruhe()
    },
    aufbau: () => dokument.querySelector('#kursseite-aufbau'),
    gefragt: (weg: string) => api.aufrufe.filter((aufruf) => aufruf.weg === weg).length,
    zeilen: (titel: string) => Array.from(dokument.querySelectorAll('details'))
      .filter((klappe) => klappe.querySelector('summary')?.textContent === titel)
      .flatMap((klappe) => Array.from(klappe.querySelectorAll('li')).map((li) => li.textContent?.replace(/\s+/g, ' ').trim())),
    nachFehler: async () => {
      await act(async () => { await new Promise((fertig) => setTimeout(fertig, 1100)) })
      await buehnenbild.ruhe()
    },
  }
}

describe('Übernehmen', () => {
  test('zeigt vorher, was mitkommt und was nicht, mit Kapitel und Grund', async () => {
    const { knopf, seite: dokument, text, wahl, zeilen } = await seite()
    expect(dokument.querySelector('h1')?.textContent).toBe('Kurs A')
    expect(zeilen('Kommt mit (2)')).toEqual(['Was ist eine Ableitung? Auswahl · Ableitungen', 'Ohne Text Offen · Kurven'])
    expect(zeilen('Kommt nicht mit (4)')).toEqual([
      'Zeichnen Sie. Skizze · Ableitungen Diese Aufgabenart lässt sich nicht übernehmen.',
      'Ein Fall. Fall · Kurven Der Inhalt ist nicht lesbar.',
      'Ohne Text Kurven Die Aufgabe fehlt im gespeicherten Entwurf.',
      'Ein Film. Gehört zu keinem Kapitel',
    ])
    expect(zeilen('Lektionen, die nicht mitkommen (1)')).toEqual(['Einführung'])
    expect(text()).toContain('Am veröffentlichten Kurs ändert das Übernehmen nichts.')
    expect(Array.from(wahl()?.options ?? []).map((option) => option.textContent)).toEqual(['Bitte wählen', 'Terminal', 'Mathe', 'Consulting'])
    expect(wahl()?.value).toBe('')
    expect(knopf(KNOPF)?.disabled).toBe(true)
  })

  test('Formeln stehen da, sobald Mathe gewählt ist, sonst der Text, wie er ist', async () => {
    const formel = 'Wie viel sind $15$ % von $200$ €?'
    const { eingeben, seite: dokument, text, wahl } = await seite({ daten: {
      ...vorschau, mit: [{ activity_id: 'a1', kapitel: 'Zu $x$', art: 'quiz', text: formel }], lektionen_ohne: [{ lesson_id: 'l1', titel: formel }],
    } })
    const gesetzt = () => dokument.querySelectorAll('.katex').length
    expect([gesetzt(), text().split(formel).length]).toEqual([0, 3])
    await eingeben(wahl(), 'mathe')
    expect(gesetzt()).toBe(5)
    expect(text()).not.toContain('$')
    for (const fach of ['terminal', 'consulting']) {
      await eingeben(wahl(), fach)
      expect([gesetzt(), text().split(formel).length]).toEqual([0, 3])
    }
  })

  test('eine abgesetzte Formel steht in keinem Absatz, dort dürfte sie nicht stehen', async () => {
    const formel = 'Es gilt $$x^2$$ immer.'
    const { eingeben, seite: dokument, wahl } = await seite({ daten: {
      ...vorschau, mit: [{ activity_id: 'a1', kapitel: formel, art: 'quiz', text: formel }], lektionen_ohne: [{ lesson_id: 'l1', titel: formel }],
    } })
    await eingeben(wahl(), 'mathe')
    expect(dokument.querySelectorAll('.katex-display').length).toBe(3)
    expect(dokument.querySelectorAll('p div').length).toBe(0)
  })

  test('kommt alles mit, fehlen die beiden anderen Listen', async () => {
    const { text } = await seite({ daten: { ...vorschau, ohne: [], lektionen_ohne: [] } })
    expect(text()).toContain('Kommt mit (2)')
    expect(text()).not.toContain('nicht mit')
  })

  test('kommt keine einzige Aufgabe mit, bleibt nur der Text-Editor, und die Gründe stehen da', async () => {
    const { knopf, text, wahl, zeilen } = await seite({ daten: { ...vorschau, mit: [] } })
    expect(text()).toContain('Dieser Kurs lässt sich nicht übernehmen. Sie können ihn im Text-Editor bearbeiten.')
    expect(knopf('Zum Text-Editor')?.getAttribute('href')).toEndWith(`/dash/courses/course/${KURS}/content`)
    expect(knopf(KNOPF)).toBeUndefined()
    expect(wahl()).toBeNull()
    expect(text()).not.toContain('Am veröffentlichten Kurs')
    expect(zeilen('Kommt nicht mit (4)').length).toBe(4)
    expect(zeilen('Lektionen, die nicht mitkommen (1)')).toEqual(['Einführung'])
  })

  test('kam nur die Antwort nicht an, ist es wie nach einer gelungenen Übernahme', async () => {
    const { api, aufbau, druecken, eingeben, inDerWerkstatt, seite: dokument, text, wahl } = await seite()
    api.statt(UEBERNEHMEN, () => { inDerWerkstatt(); return Response.json({}, { status: 503 }) })
    await eingeben(wahl(), 'mathe')
    await druecken(KNOPF)
    expect(aufbau()).not.toBeNull()
    expect(text()).toContain('Der Kurs liegt jetzt in der Werkstatt.')
    expect(text()).not.toContain(NICHT_ERREICHBAR)
    expect(dokument.activeElement).toBe(dokument.querySelector('h1'))
  })

  test('nach der Übernahme steht der Aufbau da, ohne Neuladen; gesendet wird einmal', async () => {
    let weiter: (_antwort: Response) => void = () => undefined
    const { api, aufbau, client, eingeben, gefragt, inDerWerkstatt, knopf, ruhe, seite: dokument, text, wahl } = await seite()
    api.statt(UEBERNEHMEN, () => new Promise<Response>((fertig) => { weiter = fertig }))
    await eingeben(wahl(), 'mathe')
    const los = knopf(KNOPF)
    await act(async () => { los?.focus(); los?.click(); los?.click() })
    await ruhe()
    expect(api.geaendert()).toEqual([{ weg: UEBERNEHMEN, body: { fach: 'mathe' } }])
    expect([knopf('Wird übernommen …')?.disabled, wahl()?.disabled]).toEqual([true, true])
    const angesagt = () => Array.from(dokument.querySelectorAll('[role="status"]')).map((zeile) => zeile.textContent)
    expect(angesagt()).toContain('Wird übernommen …')

    // Asked again in between, as on coming back to the window: the page stays as it is.
    api.statt(VORSCHAU, abgelehnt(409, 'schon_uebernommen'))
    void client.invalidateQueries()
    await ruhe()
    expect(knopf('Wird übernommen …')).toBeDefined()
    expect(text()).toContain('Kommt mit (2)')

    inDerWerkstatt()
    await act(async () => weiter(Response.json({ aufgaben: 2, kapitel: 2, uebersprungen: 4 }, { status: 201 })))
    await ruhe()
    expect(aufbau()).not.toBeNull()
    expect(text()).not.toContain('Kommt mit')
    expect(text()).toContain('Der Kurs liegt jetzt in der Werkstatt.')
    expect(dokument.activeElement).toBe(dokument.querySelector('h1'))
    expect(gefragt(UEBERNEHMEN)).toBe(1)
  })

  test('ein anderer Kurs danach ist nicht eben erst übernommen', async () => {
    const { api, druecken, eingeben, inDerWerkstatt, kursWechseln, text, wahl } = await seite()
    api.statt(UEBERNEHMEN, () => { inDerWerkstatt(); return Response.json({ aufgaben: 2, kapitel: 2, uebersprungen: 4 }, { status: 201 }) })
    await eingeben(wahl(), 'mathe')
    await druecken(KNOPF)
    expect(text()).toContain('Der Kurs liegt jetzt in der Werkstatt.')
    await kursWechseln('33333333-3333-4333-8333-333333333333', { ...ohneStand(), stand: { ...stand, titel: 'Kurs B' } })
    expect(text()).toContain('Kurs B')
    expect(text()).not.toContain('Der Kurs liegt jetzt in der Werkstatt.')
  })

  test('lässt sich der Kurs danach nicht laden, springt die Seite nicht zurück', async () => {
    const { api, aufbau, druecken, eingeben, inDerWerkstatt, knopf, nachFehler, text, wahl } = await seite()
    api.statt(UEBERNEHMEN, () => Response.json({ aufgaben: 2, kapitel: 2, uebersprungen: 4 }, { status: 201 }))
    api.statt(WEG, abgelehnt(503, 'werkstatt_nicht_erreichbar'))
    await eingeben(wahl(), 'mathe')
    await druecken(KNOPF)
    await nachFehler()
    expect(text()).toContain(NICHT_ERREICHBAR)
    expect(knopf(KNOPF)).toBeUndefined()
    expect(text()).not.toContain('Kommt mit')

    inDerWerkstatt()
    await druecken('Erneut versuchen')
    expect(aufbau()).not.toBeNull()
    expect(api.geaendert().length).toBe(1)
  })

  test('schon übernommen lädt den Kurs statt eines Fehlers', async () => {
    const beimSenden = await seite()
    beimSenden.api.statt(UEBERNEHMEN, () => { beimSenden.inDerWerkstatt(); return abgelehnt(409, 'schon_uebernommen')() })
    await beimSenden.eingeben(beimSenden.wahl(), 'terminal')
    await beimSenden.druecken(KNOPF)
    expect(beimSenden.aufbau()).not.toBeNull()
    expect(beimSenden.seite.querySelector('[role="alert"]')).toBeNull()
    buehneAbbauen()

    const beimOeffnen = await seite({ daten: abgelehnt(409, 'schon_uebernommen') })
    expect(beimOeffnen.gefragt(VORSCHAU)).toBe(1)
    // Asked once, not over and over, while the two answers contradict each other.
    expect(beimOeffnen.gefragt(WEG)).toBe(2)
    beimOeffnen.inDerWerkstatt()
    await beimOeffnen.druecken('Erneut versuchen')
    expect(beimOeffnen.aufbau()).not.toBeNull()
  })

  test('nicht zu übernehmen: der Satz und der Weg in den Text-Editor, beim Öffnen wie beim Senden', async () => {
    for (const [status, code, satz] of [
      [404, 'nicht_veroeffentlicht', 'Dieser Kurs lässt sich nicht übernehmen. Sie können ihn im Text-Editor bearbeiten.'],
      [502, 'entwurf_nicht_lesbar', 'Der gespeicherte Entwurf dieses Kurses ist nicht lesbar.'],
    ] as const) {
      for (const beimSenden of [false, true]) {
        const { api, druecken, eingeben, knopf, seite: dokument, text, wahl } = await seite(beimSenden ? {} : { daten: abgelehnt(status, code) })
        if (beimSenden) {
          api.statt(UEBERNEHMEN, abgelehnt(status, code))
          await eingeben(wahl(), 'mathe')
          await druecken(KNOPF)
        }
        expect(text()).toContain(satz)
        expect(text()).not.toContain('roher Text')
        expect(knopf('Zum Text-Editor')?.getAttribute('href')).toEndWith(`/dash/courses/course/${KURS}/content`)
        expect(knopf(KNOPF)).toBeUndefined()
        expect(knopf('Erneut versuchen')).toBeUndefined()
        if (beimSenden) expect(dokument.activeElement).toBe(dokument.querySelector('h1'))
        buehneAbbauen()
      }
    }
  })

  test('nicht erreichbar: „Erneut versuchen“ für die Vorschau und für das Übernehmen', async () => {
    const { api, aufbau, druecken, eingeben, inDerWerkstatt, knopf, nachFehler, ruhe, seite: dokument, text, wahl } =
      await seite({ daten: abgelehnt(503, 'werkstatt_nicht_erreichbar') })
    await nachFehler()
    expect(text()).toContain(NICHT_ERREICHBAR)
    api.statt(VORSCHAU, () => Response.json(vorschau))
    await druecken('Erneut versuchen')
    expect(text()).toContain('Kommt mit (2)')
    expect(dokument.activeElement).toBe(dokument.querySelector('h1'))

    api.statt(UEBERNEHMEN, () => Response.json({ detail: 'roher Text' }, { status: 500 }))
    await eingeben(wahl(), 'consulting')
    await druecken(KNOPF)
    expect(text()).toContain(NICHT_ERREICHBAR)
    expect(text()).not.toContain('roher Text')
    expect([wahl()?.value, knopf(KNOPF)?.disabled]).toEqual(['consulting', false])
    expect(dokument.activeElement).toBe(knopf(KNOPF) ?? null)

    let weiter: (_antwort: Response) => void = () => undefined
    api.statt(UEBERNEHMEN, () => new Promise<Response>((fertig) => { weiter = fertig }))
    await druecken('Erneut versuchen')
    expect(dokument.activeElement).toBe(dokument.querySelector('h1'))
    await act(async () => weiter(Response.json({}, { status: 503 })))
    await ruhe()
    expect(dokument.activeElement).toBe(knopf(KNOPF) ?? null)

    api.statt(UEBERNEHMEN, () => { inDerWerkstatt(); return Response.json({ aufgaben: 2, kapitel: 2, uebersprungen: 4 }, { status: 201 }) })
    await druecken('Erneut versuchen')
    expect(api.geaendert().map(({ body }) => body)).toEqual(Array.from({ length: 3 }, () => ({ fach: 'consulting' })))
    expect(aufbau()).not.toBeNull()
  })

  test('wer nur ansehen darf, liest einen Satz; gefragt wird nichts', async () => {
    const { api, text } = await seite({ kurs: ohneStand(false) })
    expect(text()).toBe('Dieser Kurs liegt noch nicht in der Werkstatt.')
    expect(api.aufrufe.map(({ weg }) => weg)).toEqual([WEG])
  })

  test('nach einem Personenwechsel ist nichts gewählt und nichts gesendet', async () => {
    const { api, eingeben, knopf, wahl, zeigen } = await seite()
    await eingeben(wahl(), 'mathe')
    const alter = knopf(KNOPF)
    await zeigen(B)
    await act(async () => alter?.click())
    expect(wahl()?.value).toBe('')
    expect(api.geaendert()).toEqual([])
  })
})

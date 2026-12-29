// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, test } from 'bun:test'

import {
  aktiveLinks,
  belegungText,
  gruppeAnlegen,
  kursleiterLinkErzeugen,
  kursuebersichtLaden,
  personEntfernen,
  personenLaden,
  verwaltbareAnbieter,
  verwaltungskurseLaden,
  type AktiverLink,
  type AnbieterRolle,
  type Kurs,
  type Person,
  type VerwaltbarerKurs,
} from '@/services/learning/verwaltung'
import { useKursuebersicht } from '@/hooks/queries/useKursuebersicht'
import '@/tests/navigation'
import { A, ABGEMELDET, buehne, buehneAbbauen } from '@/tests/kontobuehne'
import { dienst, kursZeile, person, type Stand } from '@/tests/verwaltungsdienst'
import Verwaltung from './Verwaltung'
import { VerwaltungAnsicht } from './VerwaltungSeite'

const kurs = (course_id: string, titel: string, org_id: number): Kurs => ({
  course_id, course_uuid: `course_${course_id}`, titel, beschreibung: '', bild: null, org_id, org_uuid: `org_${org_id}`,
  sichtbarkeit: null, leitet: false, besucht_am: null, zuletzt: null, hat_uebungen: false, gruppen: [],
})
const kurse: Kurs[] = [kurs('kurs-a', 'Bruchrechnen', 1)]
const rollen: AnbieterRolle[] = [{ org_id: 1, org_name: 'Anbieter A', slug: 'anbieter-a', demo: false, rolle: 'kursleiter', darf_verwalten: true }]

const ZWEI_ANBIETER: AnbieterRolle[] = [
  { org_id: 1, org_name: 'Anbieter A', slug: 'anbieter-a', demo: false, rolle: 'root', darf_verwalten: true },
  { org_id: 2, org_name: 'Anbieter B', slug: 'anbieter-b', demo: false, rolle: 'root', darf_verwalten: true },
]

type Aufruf = { url: string; init?: RequestInit }

const originalFetch = globalThis.fetch
afterEach(() => {
  globalThis.fetch = originalFetch
  buehneAbbauen()
})

function antwortet(status: number, body?: unknown): Aufruf[] {
  const aufrufe: Aufruf[] = []
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    aufrufe.push({ url: String(input), init })
    return new Response(body === undefined ? null : JSON.stringify(body), { status })
  }) as typeof fetch
  return aufrufe
}

/** The page as it is, on the overview the menu and the course pages share. */
function Seite() {
  const { zustand, neuLaden } = useKursuebersicht({ halten: true })
  return <VerwaltungAnsicht onNeuLaden={neuLaden} orgslug="anbieter-a" zustand={zustand} />
}

async function seite(anfang: Partial<Stand> = {}) {
  const api = dienst(anfang)
  const buehnenbild = await buehne(<Seite />, api.antworten)
  await buehnenbild.zeigen(A)
  const reiter = () => Array.from(buehnenbild.seite.querySelectorAll('[role="tab"]'))
  const offen = () => Array.from(buehnenbild.seite.querySelectorAll('[role="tabpanel"]')).filter((flaeche) => !flaeche.hasAttribute('hidden'))
  return { ...buehnenbild, api, offen, reiter }
}

describe('Verwaltung', () => {
  test('drei Reiter, „Personen“ zuerst; Tasten wechseln', async () => {
    const { offen, reiter, taste } = await seite({ personen: [person(7)], kurse: [kursZeile(1)] })

    expect(reiter().map((tab) => tab.textContent)).toEqual(['Personen', 'Kurse', 'Gruppen und Einladungen'])
    expect(reiter().map((tab) => tab.getAttribute('aria-selected'))).toEqual(['true', 'false', 'false'])
    expect(offen().length).toBe(1)
    expect(offen()[0].textContent).toContain('Person 7')
    expect(offen()[0].getAttribute('aria-labelledby')).toBe(reiter()[0].id)

    ;(reiter()[0] as HTMLElement).focus()
    await taste('ArrowRight')
    expect(reiter().map((tab) => tab.getAttribute('aria-selected'))).toEqual(['false', 'true', 'false'])
    expect(offen()[0].textContent).toContain('Kurs 1')
  })

  test('eine Änderung der Leitung steht danach bei Personen, Kursen und in der Kursliste', async () => {
    const { api, druecken, offen, reiter } = await seite({ personen: [person(7)], kurse: [kursZeile(1)] })
    const uebersichten = () => api.aufrufe.filter(({ weg }) => weg === 'GET kursuebersicht').length
    const zuvor = uebersichten()
    await druecken(offen()[0].querySelector('h3 button'))
    await druecken('Kurs zuweisen')
    await druecken('Zuweisen')

    expect(offen()[0].textContent).toContain('leitet 1')
    expect(uebersichten()).toBeGreaterThan(zuvor)
    await druecken(reiter()[1])
    expect(offen()[0].textContent).toContain('Leitung: Person 7')
  })

  test('Getipptes und ein eben erzeugter Link überstehen den Wechsel des Reiters und das Abmelden', async () => {
    const { api, druecken, eingeben, offen, reiter, zeigen } = await seite({ kurse: [kursZeile(1)] })
    api.statt('POST links', () => Response.json({ link_id: 5, url: 'https://lernen.example/einladung/k', laeuft_ab: null }))
    await druecken(reiter()[2])
    await druecken('Kursleiter-Link erzeugen')
    await eingeben(offen()[0].querySelector('form input'), 'Gruppe Nord')
    const felder = () => Array.from(offen()[0].querySelectorAll('input')).map((feld) => feld.value)

    await druecken(reiter()[0])
    await druecken(reiter()[2])
    await zeigen(ABGEMELDET)
    expect(felder()).toEqual(['Gruppe Nord', 'https://lernen.example/einladung/k'])

    // Without a token the service would go by whatever cookie is there.
    const zuvor = api.aufrufe.length
    await druecken('Gruppe anlegen')
    expect(api.aufrufe.length).toBe(zuvor)
    expect(offen()[0].textContent).toContain('Bitte melden Sie sich neu an.')

    await zeigen(A)
    expect(felder()).toEqual(['Gruppe Nord', 'https://lernen.example/einladung/k'])
  })

  test('wer nur einen Kurs leitet, sieht seinen Anbieter, aber nichts für Anbieterrollen', async () => {
    const leitung: AnbieterRolle[] = [
      { org_id: 1, org_name: 'Anbieter A', slug: 'anbieter-a', demo: false, rolle: 'teilnehmend', darf_verwalten: true },
      { org_id: 2, org_name: 'Anbieter B', slug: 'anbieter-b', demo: false, rolle: 'teilnehmend', darf_verwalten: false },
    ]
    expect(verwaltbareAnbieter(leitung)).toEqual([leitung[0]])

    const { druecken, offen, text } = await seite({ rollen: leitung, personen: [person(7)], kurse: [kursZeile(1, { darf_leitung: false })] })
    expect(text()).toContain('Anbieter A')
    expect(text()).not.toContain('Anbieter B')
    await druecken(offen()[0].querySelector('h3 button'))
    expect(text()).not.toContain('Kursleiter einladen')
    expect(text()).not.toContain('Entfernen')
  })

  test('mit zwei Anbietern gelten Listen und Kurse dem gewählten', async () => {
    const { api, eingeben, seite: dokument, text } = await seite({
      personen: [person(7)], kurse: [kursZeile(1)],
      rollen: ZWEI_ANBIETER,
    })
    expect(text()).toContain('Person 7')
    await eingeben(dokument.querySelector('header select'), '2')

    expect(text()).not.toContain('Person 7')
    expect(text()).not.toContain('Kurs 1')
    expect(api.aufrufe.map(({ weg }) => weg)).toContain('GET personen?org_id=2')
  })

  test('„Bearbeiten“ führt in den Editor des Anbieters, dem der Kurs gehört', async () => {
    const { api, eingeben, knopf, reiter, druecken, seite: dokument } = await seite({ kurse: [kursZeile(1)], rollen: ZWEI_ANBIETER })
    // One address per provider; A is open.
    ;(window as unknown as { happyDOM: { setURL: (_url: string) => void } }).happyDOM.setURL('http://anbieter-a.lernen.example/verwaltung')
    document.cookie = 'LH_tenancy=multi'
    document.cookie = 'LH_frontend_domain=lernen.example'
    api.statt('GET kurse?org_id=2', () => Response.json([kursZeile(2)]))
    await druecken(reiter()[1])
    await eingeben(dokument.querySelector('header select'), '2')
    await druecken(reiter()[1])

    expect(knopf('Bearbeiten')?.getAttribute('href')).toBe('http://anbieter-b.lernen.example/dash/courses/course/k2/content')
  })

  test('solange ein Link erzeugt wird, der nur einmal gezeigt wird, lässt sich der Anbieter nicht wechseln', async () => {
    const { api, druecken, eingeben, offen, reiter, ruhe, seite: dokument, text } = await seite({ kurse: [kursZeile(1)], rollen: ZWEI_ANBIETER })
    const anbieter = () => dokument.querySelector<HTMLSelectElement>('header select')
    await druecken(reiter()[2])
    await eingeben(offen()[0].querySelector('form input'), 'Gruppe Nord')
    for (const [knopf, weg, antwort] of [
      ['Kursleiter-Link erzeugen', 'POST links', { link_id: 5, url: 'https://lernen.example/einladung/k', laeuft_ab: null }],
      ['Gruppe anlegen', 'POST gruppen', { gruppe_id: 3, url: 'https://lernen.example/einladung/g' }],
    ] as const) {
      let antworten: (_antwort: Response) => void = () => undefined
      api.statt(weg, () => new Promise<Response>((fertig) => { antworten = fertig }))
      expect(anbieter()?.disabled).toBe(false)
      await druecken(offen()[0].querySelector(knopf === 'Gruppe anlegen' ? 'form button' : 'section:nth-of-type(2) button'))
      expect(anbieter()?.disabled).toBe(true)
      antworten(Response.json(antwort))
      await ruhe()
      expect(anbieter()?.disabled).toBe(false)
      expect(Array.from(offen()[0].querySelectorAll('input')).map((feld) => feld.value)).toContain(antwort.url)
    }
    expect(text()).toContain('Kopieren')
  })

  test('mit Teilnehmerrolle rendert die Verwaltung nichts', async () => {
    const { text, zeigen } = await buehne(
      <Verwaltung kurse={kurse} rollen={[{ org_id: 1, org_name: 'Anbieter A', slug: 'anbieter-a', demo: false, rolle: 'teilnehmend', darf_verwalten: false }]} />,
      dienst().antworten,
    )
    await zeigen(A)

    expect(text()).toBe('')
  })

  test('Gruppe anlegen nimmt die verwaltbaren Kurse, ohne das Feld (ältere API) die eigenen', async () => {
    const wahl = async (verwaltbareKurse?: VerwaltbarerKurs[]) => {
      const { seite: dokument, zeigen } = await buehne(
        <Verwaltung kurse={kurse} rollen={rollen} verwaltbareKurse={verwaltbareKurse} />, dienst().antworten,
      )
      await zeigen(A)
      return Array.from(dokument.querySelectorAll('form option')).map((option) => option.textContent)
    }

    expect(await wahl([{ course_uuid: 'course_kurs-c', titel: 'Privat mit Gruppe', org_id: 1 }])).toEqual(['Privat mit Gruppe'])
    // An empty list is an answer, not a missing field.
    expect(await wahl([])).toEqual([])
    expect(await wahl()).toEqual(['Bruchrechnen'])
  })

  test('die Kursliste nimmt null als Sichtbarkeit an, unbekannte Werte nicht', async () => {
    const zeile = kursZeile(1, { sichtbarkeit: null, course_id: null, leitung: [{ user_id: 7, anzeigename: 'person-a' }] })
    antwortet(200, [zeile])
    expect(await verwaltungskurseLaden(1, 'zugang')).toEqual([zeile])

    antwortet(200, [{ ...zeile, sichtbarkeit: 'fast alle' }])
    await expect(verwaltungskurseLaden(1, 'zugang')).rejects.toThrow()
  })

  test('die Kursliste nimmt für die Werkstatt nur bekannte Werte an, und „uebernehmbar“ gehört dazu', async () => {
    for (const werkstatt of ['aendern', 'ansehen', null] as const) {
      const zeile = kursZeile(1, { werkstatt, uebernehmbar: werkstatt === null })
      antwortet(200, [zeile])
      expect(await verwaltungskurseLaden(1, 'zugang')).toEqual([zeile])
    }

    const { uebernehmbar: _ohne, ...ohneUebernehmbar } = kursZeile(1)
    for (const kaputt of [{ ...kursZeile(1), werkstatt: 'loeschen' }, { ...kursZeile(1), werkstatt: undefined }, ohneUebernehmbar]) {
      antwortet(200, [kaputt])
      await expect(verwaltungskurseLaden(1, 'zugang')).rejects.toThrow()
    }
  })

  test('die Kursübersicht liest den Anbieter je Kurs und weist Antworten ohne ihn ab', async () => {
    antwortet(200, { kurse: [{ ...kurse[0] }], rollen, darf_verwalten: true })
    expect((await kursuebersichtLaden('zugang')).kurse[0].org_id).toBe(1)

    const { org_id: _ohne, ...ohneAnbieter } = kurse[0]
    antwortet(200, { kurse: [ohneAnbieter], rollen, darf_verwalten: true })
    await expect(kursuebersichtLaden('zugang')).rejects.toThrow()
  })

  test('die Kursübersicht liest die verwaltbaren Kurse, auch ohne das Feld (ältere API)', async () => {
    const verwaltbar = { course_uuid: 'course_kurs-c', titel: 'Privat mit Gruppe', org_id: 1 }
    antwortet(200, { kurse, rollen, darf_verwalten: true, verwaltbare_kurse: [verwaltbar] })
    expect((await kursuebersichtLaden('zugang')).verwaltbare_kurse).toEqual([verwaltbar])

    antwortet(200, { kurse, rollen, darf_verwalten: true })
    expect((await kursuebersichtLaden('zugang')).verwaltbare_kurse).toBeUndefined()

    antwortet(200, { kurse, rollen, darf_verwalten: true, verwaltbare_kurse: [{ course_uuid: 'course_kurs-c' }] })
    await expect(kursuebersichtLaden('zugang')).rejects.toThrow()
  })

  test('die Kursübersicht nimmt Kurse ohne Learning-Kennung und ohne Eintrag an, unbekannte Sichtbarkeit nicht', async () => {
    const ohneKennung: Kurs = { ...kurse[0], course_id: null, bild: 'bild.png', sichtbarkeit: 'bestimmte', zuletzt: '2026-12-02T08:00:00' }
    antwortet(200, { kurse: [ohneKennung, ...kurse], rollen, darf_verwalten: false })
    const daten = await kursuebersichtLaden('zugang')
    expect(daten.kurse).toEqual([ohneKennung, ...kurse])
    expect(daten.darf_verwalten).toBe(false)

    antwortet(200, { kurse: [{ ...kurse[0], sichtbarkeit: 'fast alle' }], rollen, darf_verwalten: false })
    await expect(kursuebersichtLaden('zugang')).rejects.toThrow()
  })

  test('die Personenliste nimmt Personen ohne Mitgliedschaft an', async () => {
    const gast: Person = person(9, { rolle: null, besucht: [{ course_uuid: 'course_k1', titel: 'Kurs 1', begonnen_am: '2026-12-13T09:30:00Z' }] })
    antwortet(200, [gast])
    expect(await personenLaden(1, 'zugang')).toEqual([gast])
  })

  test('Entfernen ruft die Route und reicht den Text aus detail unverändert weiter', async () => {
    const aufrufe = antwortet(403, { detail: 'Der letzte Admin eines Anbieters kann nicht entfernt werden.' })

    await expect(personEntfernen(7, 1, 'zugang')).rejects.toThrow(
      'Der letzte Admin eines Anbieters kann nicht entfernt werden.',
    )
    expect(aufrufe[0].url.endsWith('learning/verwaltung/personen/7?org_id=1')).toBe(true)
    expect(aufrufe[0].init?.method).toBe('DELETE')
  })

  test('Gruppe anlegen und Kursleiter-Link schicken die erwarteten Felder', async () => {
    const gruppe = antwortet(200, { gruppe_id: 3, url: 'https://lernen.example/einladung/g' })
    expect(await gruppeAnlegen(1, 'course_kurs-a', 'Gruppe Nord', 'zugang')).toEqual({
      gruppe_id: 3, url: 'https://lernen.example/einladung/g',
    })
    expect(gruppe[0].url.endsWith('learning/verwaltung/gruppen')).toBe(true)
    expect(JSON.parse(String(gruppe[0].init?.body))).toEqual({ org_id: 1, course_uuid: 'course_kurs-a', name: 'Gruppe Nord' })

    const link = antwortet(200, { link_id: 5, url: 'https://lernen.example/einladung/k', laeuft_ab: null })
    expect((await kursleiterLinkErzeugen(1, 'zugang')).link_id).toBe(5)
    expect(JSON.parse(String(link[0].init?.body))).toEqual({ art: 'kursleiter', org_id: 1 })
  })
})

describe('Gruppenbelegung', () => {
  const gruppe = (link_id: number, name: string, mitglieder: number | null, kapazitaet: number | null): AktiverLink => ({
    link_id, art: 'gruppe', gruppe_id: link_id + 100, gruppe: name, erstellt_am: '2026-11-12T08:00:00Z',
    laeuft_ab: null, mitglieder, kapazitaet,
  })

  test('belegungText: mit Höchstzahl, ohne Höchstzahl, ohne Zahl', () => {
    expect(belegungText({ mitglieder: 3, kapazitaet: 10 })).toBe('3 von höchstens 10 Personen')
    expect(belegungText({ mitglieder: 0, kapazitaet: 1 })).toBe('0 von höchstens 1 Person')
    expect(belegungText({ mitglieder: 3, kapazitaet: null })).toBe('3 Personen')
    expect(belegungText({ mitglieder: 1 })).toBe('1 Person')
    expect(belegungText({ mitglieder: null, kapazitaet: 10 })).toBeNull()
    expect(belegungText({})).toBeNull()
  })

  test('aktiveLinks nimmt mitglieder und kapazitaet an, auch ohne sie (ältere API)', async () => {
    antwortet(200, [
      { ...gruppe(1, 'Montag', 3, 10) },
      { link_id: 2, art: 'kursleiter', gruppe_id: null, gruppe: null, erstellt_am: '2026-11-12T08:00:00Z',
        laeuft_ab: '2026-11-19T08:00:00Z', mitglieder: null, kapazitaet: null },
      { link_id: 3, art: 'gruppe', gruppe_id: 103, gruppe: 'Alt', erstellt_am: '2026-11-12T08:00:00Z', laeuft_ab: null },
    ])
    const links = await aktiveLinks(1, 'zugang')
    expect(links.map(belegungText)).toEqual(['3 von höchstens 10 Personen', null, null])

    antwortet(200, [{ ...gruppe(1, 'Montag', 3, 10), kapazitaet: 'zehn' }])
    await expect(aktiveLinks(1, 'zugang')).rejects.toThrow('Bitte versuchen Sie es')
  })
})

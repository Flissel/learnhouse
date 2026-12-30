// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, test } from 'bun:test'

import {
  HIER_NEU_ANMELDEN, LernFehler, PASSWORT_ABGESCHALTET, ZU_VIELE_VERSUCHE, ZWEI_FAKTOREN_NOETIG,
} from './verwaltung'
import {
  aufgabeLaden, fachSetzen, fehlerCode, KURS_FEHLT, kursseiteLaden, lohntNochmal, uebernahmeLaden, uebernehmen, WERKSTATT_WEG,
  werkstattText, zurueckholen,
} from './werkstatt'

const KURS = 'course_11111111-1111-4111-8111-111111111111'
const AUFGABE = '22222222-2222-4222-8222-222222222222'
const WEG = `learning/verwaltung/kurse/${KURS}/werkstatt`

const echtes = globalThis.fetch
afterEach(() => { globalThis.fetch = echtes })

interface Aufruf { weg: string; von: string | null; body: unknown }

function netz(antwort: () => Response): Aufruf[] {
  const aufrufe: Aufruf[] = []
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    aufrufe.push({
      weg: `${init?.method} ${url.slice(url.indexOf('learning/'))}`,
      von: new Headers(init?.headers).get('Authorization'),
      body: typeof init?.body === 'string' ? JSON.parse(init.body) : undefined,
    })
    return antwort()
  }) as typeof fetch
  return aufrufe
}

const stand = {
  course_id: 'k1', titel: 'Kurs A', fach: 'mathe', quellen_bereit: true, grobentwurf: null,
  kapitel: [{ titel: 'Kapitel 1', aufgaben: [
    { task_id: AUFGABE, nummer: 1, titel: 'Regeln', art: 'quiz', zustand: 'geprueft', fassung: 2 },
    { task_id: 'idee', nummer: 2, titel: 'Später', art: null, zustand: 'idee', fassung: null },
  ] }],
  geloescht: [{ task_id: 'weg', titel: 'Alt', fassung: null }],
}
const seite = { kurs: { course_uuid: KURS, titel: 'Kurs A', darf_aendern: true }, stand }
const aufgabe = {
  task_id: AUFGABE, titel: 'Regeln', nummer: 1, geloescht: false, neueste: 3, fassung: 3, art: 'quiz',
  ansicht_url: 'https://lernen.example.invalid/x', loesung: 'Richtig: A', lektion: null,
  befunde: [{ text: 'Zu kurz', blockiert: false }],
  fassungen: [{ number: 3, art: 'neu', reason: 'Anlass', created_at: '2026-12-12T09:30:00Z' }],
}
const uebernahme = {
  titel: 'Kurs A', mit: [{ activity_id: 'a1', kapitel: 'Kapitel 1', art: 'quiz', text: 'Frage' }],
  ohne: [{ activity_id: 'a2', kapitel: null, art: null, text: null, grund: 'fehlt_im_entwurf' }],
  lektionen_ohne: [{ lesson_id: 'l1', titel: 'Lektion' }],
}

const abgelehnt = (status: number, detail?: unknown) => new LernFehler(status, 'Text aus der Antwort', { detail })
const mitCode = (status: number, code: string) => abgelehnt(status, { code })

describe('Wege der Kursseite', () => {
  test('jeder Aufruf geht an seinen Weg, mit dem Zugang der Person', async () => {
    const faelle: Array<[() => Promise<unknown>, unknown, number, string, unknown, unknown]> = [
      [() => kursseiteLaden(KURS, 'zugang'), seite, 200, `GET ${WEG}`, undefined, seite],
      [() => aufgabeLaden(KURS, AUFGABE, null, 'zugang'), aufgabe, 200, `GET ${WEG}/aufgaben/${AUFGABE}`, undefined, aufgabe],
      [() => aufgabeLaden(KURS, AUFGABE, 2, 'zugang'), aufgabe, 200, `GET ${WEG}/aufgaben/${AUFGABE}?fassung=2`, undefined, aufgabe],
      [() => zurueckholen(KURS, AUFGABE, 1, 3, 'zugang'), { fassung: 4 }, 200,
        `POST ${WEG}/aufgaben/${AUFGABE}/zurueckholen`, { number: 1, based_on: 3 }, 4],
      [() => zurueckholen(KURS, AUFGABE, 1, 3, 'zugang', true), { fassung: 4 }, 200,
        `POST ${WEG}/aufgaben/${AUFGABE}/zurueckholen`, { number: 1, based_on: 3, geloescht: true }, 4],
      [() => zurueckholen(KURS, AUFGABE, null, null, 'zugang'), { fassung: null }, 200,
        `POST ${WEG}/aufgaben/${AUFGABE}/zurueckholen`, { number: null, based_on: null }, null],
      [() => fachSetzen(KURS, 'mathe', 'zugang'), stand, 200, `PUT ${WEG}/fach`, { fach: 'mathe' }, stand],
      [() => uebernahmeLaden(KURS, 'zugang'), uebernahme, 200, `GET ${WEG}/uebernahme`, undefined, uebernahme],
      [() => uebernehmen(KURS, 'terminal', 'zugang'), { aufgaben: 5, kapitel: 2, uebersprungen: 1 }, 201,
        `POST ${WEG}/uebernahme`, { fach: 'terminal' }, { aufgaben: 5, kapitel: 2, uebersprungen: 1 }],
    ]
    for (const [aufrufen, antwort, status, weg, body, ergebnis] of faelle) {
      const aufrufe = netz(() => Response.json(antwort, { status }))
      expect(await aufrufen()).toEqual(ergebnis)
      expect(aufrufe).toEqual([{ weg, von: 'Bearer zugang', body }])
    }
  })

  test('unbekannte zusätzliche Felder stören nicht, falsche oder fehlende schon', async () => {
    netz(() => Response.json({ ...seite, neu: 1, stand: { ...stand, neu: 1 } }))
    expect((await kursseiteLaden(KURS)).stand?.titel).toBe('Kurs A')
    netz(() => Response.json({ ...seite, stand: null }))
    expect((await kursseiteLaden(KURS)).stand).toBeNull()

    const zeile = stand.kapitel[0].aufgaben[0]
    const mitZeile = (mehr: object) => ({ ...seite, stand: { ...stand, kapitel: [{ titel: 'K', aufgaben: [{ ...zeile, ...mehr }] }] } })
    for (const kaputt of [
      null, [], { kurs: seite.kurs }, { ...seite, kurs: { ...seite.kurs, darf_aendern: 'ja' } },
      { ...seite, stand: { ...stand, fach: 'toString' } }, { ...seite, stand: { ...stand, grobentwurf: 'fertig' } },
      mitZeile({ zustand: 'neu' }), mitZeile({ art: 'video' }), mitZeile({ fassung: 0 }), mitZeile({ nummer: '1' }),
    ]) {
      netz(() => Response.json(kaputt))
      const fehler = await kursseiteLaden(KURS).catch((grund: unknown) => grund)
      expect(fehler).toBeInstanceOf(LernFehler)
      expect(werkstattText(fehler)).toBe(WERKSTATT_WEG)
    }
    for (const kaputt of [{ ...aufgabe, ansicht_url: 7 }, { ...aufgabe, befunde: [{ text: 'x' }] }, { ...aufgabe, geloescht: undefined }]) {
      netz(() => Response.json(kaputt))
      expect(await aufgabeLaden(KURS, AUFGABE, null).catch((grund: unknown) => grund)).toBeInstanceOf(LernFehler)
    }
  })
})

describe('Texte für Ablehnungen', () => {
  test('jeder bekannte Code hat seinen Text', () => {
    const codes: Array<[number, string, string]> = [
      [404, 'aufgabe_unbekannt', 'Diese Aufgabe gibt es in diesem Kurs nicht.'],
      [404, 'fassung_unbekannt', 'Diese Fassung gibt es nicht.'],
      [404, 'kurs_unbekannt', 'Dieser Kurs liegt noch nicht in der Werkstatt.'],
      [404, 'nicht_veroeffentlicht', 'Dieser Kurs lässt sich nicht übernehmen. Sie können ihn im Text-Editor bearbeiten.'],
      [409, 'konflikt', 'Die Aufgabe wurde inzwischen geändert. Sie sehen jetzt den neuesten Stand.'],
      [409, 'wird_gebaut', 'Diese Aufgabe wird gerade gebaut. Bitte warten Sie, bis sie fertig ist.'],
      [409, 'schon_uebernommen', 'Dieser Kurs liegt schon in der Werkstatt.'],
      [502, 'entwurf_nicht_lesbar', 'Der gespeicherte Entwurf dieses Kurses ist nicht lesbar.'],
      [503, 'werkstatt_nicht_erreichbar', WERKSTATT_WEG],
      [403, 'MFA_REQUIRED_BY_ORG', ZWEI_FAKTOREN_NOETIG],
      [403, 'AUTH_METHOD_NOT_ALLOWED', PASSWORT_ABGESCHALTET],
      [403, 'SESSION_NOT_BOUND_TO_ORG', HIER_NEU_ANMELDEN],
    ]
    for (const [status, code, text] of codes) expect(werkstattText(mitCode(status, code))).toBe(text)
  })

  test('ohne Code entscheidet der Status; Unbekanntes heißt nicht erreichbar, nie der Text der Antwort', () => {
    expect(werkstattText(abgelehnt(404, 'Not Found'))).toBe(KURS_FEHLT)
    expect(werkstattText(abgelehnt(401, 'Not authenticated'))).toContain('Anmeldung ist abgelaufen')
    expect(werkstattText(abgelehnt(403, 'Nicht erlaubt.'))).toBe('Das dürfen Sie bei diesem Kurs nicht.')
    expect(werkstattText(abgelehnt(429))).toBe(ZU_VIELE_VERSUCHE)
    for (const fehler of [
      mitCode(404, 'etwas_neues'), mitCode(409, 'constructor'), abgelehnt(409, 'learner id belongs to another account'),
      abgelehnt(422, [{ msg: 'roh' }]), abgelehnt(500), new LernFehler(0, 'x'), new Error('intern'), null,
    ]) expect(werkstattText(fehler)).toBe(WERKSTATT_WEG)

    for (const [fehler, lohnt] of [
      [abgelehnt(500), true], [abgelehnt(429), true], [new Error('intern'), true], [mitCode(404, 'etwas_neues'), true],
      [mitCode(409, 'konflikt'), false], [mitCode(502, 'entwurf_nicht_lesbar'), false], [abgelehnt(401), false], [abgelehnt(403), false],
    ] as Array<[unknown, boolean]>) expect(lohntNochmal(fehler)).toBe(lohnt)

    expect(fehlerCode(mitCode(409, 'konflikt'))).toBe('konflikt')
    expect(fehlerCode(abgelehnt(404, 'Not Found'))).toBeNull()
  })
})

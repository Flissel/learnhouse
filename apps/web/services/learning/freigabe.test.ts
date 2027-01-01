// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, test } from 'bun:test'

import { ausgangVon, freigeben, uebungenNachziehen, vergleichen, zeitpunkt } from './freigabe'
import { LernFehler } from './verwaltung'

const KURS = 'course_11111111-1111-4111-8111-111111111111'
const AUFGABE = '22222222-2222-4222-8222-222222222222'
const FREIGABE = '44444444-4444-4444-8444-444444444444'
const WEG = `learning/verwaltung/kurse/${KURS}/werkstatt/freigabe`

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

const aufgabe = {
  art: 'geaendert', task_id: AUFGABE, titel: 'Regeln', nummer: 3, kapitel: 'Kapitel 1', fassung_alt: 2, fassung_neu: 4,
}
const sichtbar = { sichtbarkeit: 'bestimmte', kundengruppen: ['Gruppe A'], weitere_gruppen: ['Montag'], ohne_anmeldung: false, veroeffentlicht: true }
const voll = {
  freigabe_id: FREIGABE, nummer: 7, gueltig_s: 600, letzte: '2026-12-20T10:00:00+00:00',
  freigebbar: true, blockiert: false, nichts_geaendert: false, uebungen_fehlen: false,
  titel: { alt: 'Alt', neu: 'Neu' }, fach: { alt: 'terminal', neu: 'mathe' },
  reihenfolge: { vorher: [{ kapitel: 'A', aufgaben: ['x', 'y'] }], jetzt: [{ kapitel: 'A', aufgaben: ['y', 'x'] }] },
  aufgaben: [
    aufgabe, { ...aufgabe, art: 'neu', fassung_alt: null }, { ...aufgabe, art: 'textkorrektur' },
    { ...aufgabe, art: 'geloescht', nummer: null, fassung_neu: null },
  ],
  unveraendert: 9, lektionen_weg: [{ titel: 'Lektion', zusammengefuehrt: true }],
  code_regeln: [{ text: 'Netzzugriff', alt: 'mit Frage', neu: 'nie' }],
  befunde: [{ text: 'Zu kurz', blockiert: false, task_id: AUFGABE }, { text: 'Allgemein', blockiert: true, task_id: null }],
  sichtbar,
}
const leer = {
  ...voll, letzte: null, titel: null, fach: null, reihenfolge: null, aufgaben: [], lektionen_weg: [], code_regeln: [], befunde: [],
  sichtbar: { ...sichtbar, sichtbarkeit: null, kundengruppen: [], weitere_gruppen: [] },
}

const mitCode = (status: number, code: string) => new LernFehler(status, 'Text aus der Antwort', { detail: { code } })

describe('Wege der Freigabe', () => {
  test('jeder Aufruf geht mit leerem Rumpf an seinen Weg, mit dem Zugang der Person', async () => {
    const faelle: Array<[() => Promise<unknown>, unknown, number, string]> = [
      [() => vergleichen(KURS, 'zugang'), voll, 201, `POST ${WEG}`],
      [() => vergleichen(KURS, 'zugang'), leer, 201, `POST ${WEG}`],
      [() => freigeben(KURS, FREIGABE, 'zugang'), { nummer: 7, uebungen_bereit: false }, 200, `POST ${WEG}/${FREIGABE}/freigeben`],
      [() => uebungenNachziehen(KURS, 'zugang'), { uebungen_bereit: true }, 200, `POST ${WEG}/uebungen`],
    ]
    for (const [aufrufen, antwort, status, weg] of faelle) {
      const aufrufe = netz(() => Response.json(antwort, { status }))
      expect(await aufrufen()).toEqual(antwort)
      expect(aufrufe).toEqual([{ weg, von: 'Bearer zugang', body: {} }])
    }
  })

  test('fehlt ein Feld des Vergleichs, wird er abgelehnt; ein zusätzliches stört nicht', async () => {
    const holen = (daten: unknown) => {
      netz(() => Response.json(daten))
      return vergleichen(KURS, 'zugang').catch((grund: unknown) => grund)
    }
    expect(await holen({ ...voll, neu: 1 })).not.toBeInstanceOf(LernFehler)
    const ohne = (daten: object, feld: string) => Object.fromEntries(Object.entries(daten).filter(([name]) => name !== feld))
    const kaputt: unknown[] = [null, [], ...Object.keys(voll).map((feld) => ohne(voll, feld))]
    for (const [liste, eintrag] of [
      ['aufgaben', aufgabe], ['befunde', voll.befunde[0]], ['code_regeln', voll.code_regeln[0]], ['lektionen_weg', voll.lektionen_weg[0]],
    ] as Array<[string, object]>) {
      kaputt.push(...Object.keys(eintrag).map((feld) => ({ ...voll, [liste]: [ohne(eintrag, feld)] })))
    }
    kaputt.push(...Object.keys(sichtbar).map((feld) => ({ ...voll, sichtbar: ohne(sichtbar, feld) })))
    kaputt.push(
      { ...voll, titel: { alt: 'x' } }, { ...voll, fach: { alt: 'terminal', neu: 'toString' } }, { ...voll, reihenfolge: { vorher: [] } },
      { ...voll, reihenfolge: { vorher: [], jetzt: [{ kapitel: 'A', aufgaben: [1] }] } },
      { ...voll, aufgaben: [{ ...aufgabe, art: 'verschoben' }] }, { ...voll, gueltig_s: 0 }, { ...voll, freigebbar: 'ja' },
      { ...voll, sichtbar: { ...sichtbar, sichtbarkeit: 'niemand' } },
    )
    for (const daten of kaputt) expect(await holen(daten)).toBeInstanceOf(LernFehler)
  })

  test('eine unlesbare Antwort auf das Freigeben ist ein Fehler, der den Ausgang offen lässt', async () => {
    for (const antwort of [
      () => Response.json({ nummer: 7 }), () => Response.json({ uebungen_bereit: true }), () => new Response('kein JSON'),
      () => new Response(null, { status: 204 }), () => { throw new TypeError('Failed to fetch') },
    ]) {
      netz(antwort)
      expect(ausgangVon(await freigeben(KURS, FREIGABE, 'zugang').catch((grund: unknown) => grund))).toBe('unsicher')
    }
  })
})

test('was eine Antwort über das Freigeben sagt', () => {
  const faelle: Array<[unknown, ReturnType<typeof ausgangVon>]> = [
    [mitCode(409, 'freigabe_ueberholt'), 'ueberholt'], [mitCode(409, 'freigabe_abgelaufen'), 'ueberholt'],
    [mitCode(409, 'freigabe_gleichzeitig'), 'ueberholt'], [new LernFehler(409, ''), 'ueberholt'],
    [mitCode(404, 'freigabe_unbekannt'), 'ueberholt'],
    [mitCode(503, 'pruefung_nicht_moeglich'), 'ungeprueft'],
    [mitCode(503, 'werkstatt_nicht_erreichbar'), 'unsicher'], [mitCode(502, 'werkstatt_antwort_ungueltig'), 'unsicher'],
    [mitCode(502, 'pruefung_nicht_moeglich'), 'unsicher'], [new LernFehler(500, ''), 'unsicher'], [new LernFehler(504, ''), 'unsicher'],
    [new LernFehler(0, ''), 'unsicher'], [new Error('intern'), 'unsicher'], [null, 'unsicher'],
    [new LernFehler(401, ''), 'abgelehnt'], [new LernFehler(403, ''), 'abgelehnt'], [new LernFehler(404, ''), 'abgelehnt'],
    [mitCode(404, 'kurs_unbekannt'), 'abgelehnt'], [mitCode(422, 'learnhouse_abgelehnt'), 'abgelehnt'], [new LernFehler(429, ''), 'abgelehnt'],
  ]
  for (const [fehler, ausgang] of faelle) expect(ausgangVon(fehler)).toBe(ausgang)
})

test('ein Zeitpunkt steht mit Tag, Jahr und Uhrzeit da, ein unlesbarer gar nicht', () => {
  expect(zeitpunkt('2025-12-20T09:05:00')).toBe('20.12.2025, 09:05 Uhr')
  expect(zeitpunkt('gestern')).toBeNull()
})

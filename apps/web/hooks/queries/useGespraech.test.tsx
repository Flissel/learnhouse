// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, test } from 'bun:test'
import { act, useState } from 'react'
import { environmentManager } from '@tanstack/react-query'

import '@/tests/navigation'
import { makeQueryClient } from '@lib/query/client'
import { dienst } from '@/tests/verwaltungsdienst'
import { A, ABGEMELDET, B, buehne, buehneAbbauen } from '@/tests/kontobuehne'
import type { Anhang, Verlauf } from '@/services/learning/gespraech'
import { WERKSTATT_WEG } from '@/services/learning/werkstatt'
import { useGespraech } from './useGespraech'
import { useAufgabe, useKursseite } from './useKursseite'

const KURS = 'course_11111111-1111-4111-8111-111111111111'
const ANDERER = 'course_33333333-3333-4333-8333-333333333333'
const AUFGABE = '22222222-2222-4222-8222-222222222222'
const SEITE = `kurse/${KURS}/werkstatt`
const WEG = `${SEITE}/gespraech`

const lauf = (mehr: Partial<Verlauf> = {}) => ({
  agent: { zustand: 'bereit', weiter_ab: null }, runde: null, version: 'v1', ...mehr,
})
const verlauf = (text: string, mehr: Partial<Verlauf> = {}) => ({
  ...lauf(mehr), aeltere: false, nachrichten: [{ id: text, art: 'agent', text, created_at: '2026-12-29T20:00:00Z' }],
})
const runde = (state: 'wartet' | 'laeuft', text = '', id = 'r1') => ({ id, state, text, schritt: null, stopp: false, wartende: 0 })
const pcAus = { zustand: 'pc_aus' as const, weiter_ab: null }
const kurs = {
  kurs: { course_uuid: KURS, titel: 'Kurs A', darf_aendern: true },
  stand: {
    course_id: 'k1', titel: 'Kurs A', fach: 'mathe', quellen_bereit: true, grobentwurf: null, geloescht: [],
    kapitel: [{ titel: 'K', aufgaben: [{ task_id: AUFGABE, nummer: 1, titel: 'T', art: 'quiz', zustand: 'geprueft', fassung: 1 }] }],
  },
}
const aufgabe = {
  task_id: AUFGABE, titel: 'T', nummer: 1, geloescht: false, neueste: 1, fassung: 1, art: 'quiz', ansicht_url: null,
  loesung: null, lektion: null, befunde: [], fassungen: [],
}
const bild: Anhang = { beleg: 'beleg-1', url: 'https://lernen.example.invalid/b.png', width: 6, height: 4, titel: 'Kurve' }

const ausfall = () => Response.json({ detail: { code: 'werkstatt_nicht_erreichbar' } }, { status: 503 })
const netzfehler = () => { throw new TypeError('Failed to fetch') }
const abgelehnt = (status: number, code: string) => () => Response.json({ detail: { code } }, { status })
const angenommen = () => Response.json({ runde_id: 'r9' }, { status: 201 })

// Loaded before there is a page, the library takes this for a server and would never ask again by itself.
environmentManager.setIsServer(() => false)
/** Whatever asks again by itself, run by hand; the milliseconds say how often it would. */
const echt = { setInterval: globalThis.setInterval, clearInterval: globalThis.clearInterval }
const uhr = new Map<unknown, { ms?: number; arbeit: () => void }>()

afterEach(() => {
  buehneAbbauen()
  Object.assign(globalThis, echt)
  uhr.clear()
})

type Gespraech = ReturnType<typeof useGespraech>

async function seite({ an = true, mitKurs = false, vorbereiten }: {
  an?: boolean
  mitKurs?: boolean
  vorbereiten?: (_api: ReturnType<typeof dienst>) => void
} = {}) {
  const api = dienst()
  const stelle = (weg: string, daten: unknown) => api.statt(weg, () => Response.json(daten))
  stelle(`GET ${WEG}`, verlauf('Hallo'))
  stelle(`GET ${WEG}/lauf`, lauf())
  stelle(`GET ${SEITE}`, kurs)
  stelle(`GET ${SEITE}/aufgaben/${AUFGABE}`, aufgabe)
  api.statt(`POST ${WEG}/nachrichten`, angenommen)
  api.statt(`POST ${WEG}/bildwahl`, angenommen)
  vorbereiten?.(api)

  globalThis.setInterval = ((arbeit: () => void, ms?: number) => {
    const nummer = echt.setInterval(() => undefined, 1_000_000)
    uhr.set(nummer, { ms, arbeit })
    return nummer
  }) as typeof setInterval
  globalThis.clearInterval = ((nummer: Parameters<typeof clearInterval>[0]) => {
    uhr.delete(nummer)
    echt.clearInterval(nummer)
  }) as typeof clearInterval

  let jetzt: Gespraech | undefined
  let kursWaehlen: ((_courseUuid: string) => void) | undefined
  function Kursteil() {
    useKursseite(KURS)
    useAufgabe(KURS, AUFGABE, null)
    return null
  }
  function Probe() {
    const [courseUuid, setCourseUuid] = useState(KURS)
    kursWaehlen = setCourseUuid
    jetzt = useGespraech(courseUuid, an)
    return mitKurs ? <Kursteil /> : null
  }
  const buehnenbild = await buehne(<Probe />, api.antworten)
  // What the app sets for all: no asking on coming back, for one.
  buehnenbild.client.setDefaultOptions(makeQueryClient().getDefaultOptions())
  await buehnenbild.zeigen(A)
  const gespraech = () => jetzt!
  return {
    ...buehnenbild, api, gespraech, stelle,
    /** What of the conversation is on the page, and the message next to it. */
    zustand: () => {
      const { zustand } = gespraech()
      if (zustand.art !== 'da') return zustand
      return { texte: zustand.verlauf.nachrichten.map((n) => ('text' in n ? n.text : n.art)), meldung: zustand.meldung }
    },
    tun: async <T,>(arbeit: (_gespraech: Gespraech) => Promise<T>): Promise<T> => {
      let ergebnis: T | undefined
      await act(async () => { ergebnis = await arbeit(gespraech()) })
      await buehnenbild.ruhe()
      return ergebnis as T
    },
    /** The same page goes on with another course. */
    kursWechseln: async (courseUuid: string) => {
      await act(async () => kursWaehlen?.(courseUuid))
      await buehnenbild.ruhe()
    },
    takte: () => Array.from(uhr.values(), ({ ms }) => ms),
    takt: async () => {
      await act(async () => { Array.from(uhr.values()).forEach(({ arbeit }) => arbeit()) })
      await buehnenbild.ruhe()
    },
    fenster: async (sichtbar: boolean) => {
      Object.defineProperty(document, 'visibilityState', { configurable: true, value: sichtbar ? 'visible' : 'hidden' })
      await act(async () => { window.dispatchEvent(new window.Event('visibilitychange')) })
      await buehnenbild.ruhe()
    },
    /** What was asked since the last time. */
    gefragt: () => api.aufrufe.splice(0).map(({ weg }) => weg.replace(WEG, '…').replace(SEITE, 'kurs')),
    gesendet: (weg: string) => api.aufrufe.filter((aufruf) => aufruf.weg === weg).map(({ body }) => body as Record<string, unknown>),
  }
}

describe('Abfragen', () => {
  test('jede Sekunde nur, solange eine Runde läuft oder gleich beginnt, sonst alle 15 Sekunden', async () => {
    const { gefragt, stelle, takt, takte, zustand } = await seite()
    expect(gefragt()).toEqual(['GET …'])
    expect(zustand()).toEqual({ texte: ['Hallo'], meldung: null })
    expect(takte()).toEqual([15_000])

    const faelle: Array<[Partial<Verlauf>, number]> = [
      [{ runde: runde('wartet') }, 1000],
      [{ runde: runde('laeuft') }, 1000],
      [{ runde: runde('laeuft'), agent: pcAus }, 15_000],
      // Nothing can begin before the pause is over; that it is, the calm rhythm sees, too.
      [{ runde: runde('wartet'), agent: { zustand: 'tagesmenge', weiter_ab: null } }, 15_000],
      [{ runde: runde('wartet'), agent: { zustand: 'angehalten', weiter_ab: null } }, 15_000],
      [{ runde: runde('wartet') }, 1000],
      [{ runde: runde('laeuft'), agent: { zustand: 'angehalten', weiter_ab: null } }, 1000],
      [{ runde: runde('wartet'), agent: pcAus }, 15_000],
      [{ agent: pcAus }, 15_000],
      [{}, 15_000],
    ]
    for (const [stand, ms] of faelle) {
      stelle(`GET ${WEG}/lauf`, lauf(stand))
      await takt()
      expect(gefragt()).toEqual(['GET …/lauf'])
      expect(takte()).toEqual([ms])
    }
  })

  test('der Zwischenstand erscheint, ohne den Verlauf neu zu laden', async () => {
    const { gefragt, gespraech, stelle, takt } = await seite({ mitKurs: true })
    gefragt()
    stelle(`GET ${WEG}/lauf`, lauf({ runde: runde('laeuft', 'Ich sehe mir') }))
    await takt()
    const { zustand } = gespraech()
    expect(zustand.art === 'da' && zustand.verlauf.runde?.text).toBe('Ich sehe mir')
    expect(zustand.art === 'da' && zustand.verlauf.nachrichten.length).toBe(1)
    expect(gefragt()).toEqual(['GET …/lauf'])
  })

  test('eine neue version lädt Verlauf, Kurs und gewählte Aufgabe genau einmal, dieselbe nichts', async () => {
    const { gefragt, stelle, takt, zustand } = await seite({ mitKurs: true })
    expect(gefragt().sort()).toEqual([`GET kurs`, `GET kurs/aufgaben/${AUFGABE}`, 'GET …'].sort())
    await takt()
    expect(gefragt()).toEqual(['GET …/lauf'])

    stelle(`GET ${WEG}/lauf`, lauf({ version: 'v2' }))
    stelle(`GET ${WEG}`, verlauf('Neu', { version: 'v2' }))
    await takt()
    expect(gefragt().sort()).toEqual(['GET …/lauf', 'GET …', 'GET kurs', `GET kurs/aufgaben/${AUFGABE}`].sort())
    expect(zustand()).toEqual({ texte: ['Neu'], meldung: null })
    await takt()
    expect(gefragt()).toEqual(['GET …/lauf'])
  })

  test('kommt der neue Verlauf nicht an, wird er beim nächsten Mal wieder geholt', async () => {
    const { api, gefragt, stelle, takt, zustand } = await seite({ mitKurs: true })
    stelle(`GET ${WEG}/lauf`, lauf({ version: 'v2' }))
    api.statt(`GET ${WEG}`, ausfall)
    gefragt()
    await takt()
    expect(gefragt()).toEqual(['GET …/lauf', 'GET …'])
    expect(zustand()).toEqual({ texte: ['Hallo'], meldung: WERKSTATT_WEG })

    stelle(`GET ${WEG}`, verlauf('Neu', { version: 'v2' }))
    await takt()
    expect(gefragt()).toContain('GET kurs')
    expect(zustand()).toEqual({ texte: ['Neu'], meldung: null })
  })

  test('kommt nur der neue Verlauf nicht an, gilt der frische Stand der Runde trotzdem', async () => {
    const { api, gefragt, gespraech, stelle, takt, takte, tun, zustand } = await seite({ mitKurs: true })
    const offen = () => {
      const { zustand: jetzt } = gespraech()
      return jetzt.art === 'da' ? { runde: jetzt.verlauf.runde?.id, agent: jetzt.verlauf.agent.zustand } : null
    }
    api.statt(`GET ${WEG}`, ausfall)
    api.statt(`POST ${WEG}/runden/r2/stopp`, () => Response.json({}))
    stelle(`GET ${WEG}/lauf`, lauf({ version: 'v2', runde: runde('laeuft', '', 'r1') }))
    await takt()
    expect(offen()).toEqual({ runde: 'r1', agent: 'bereit' })
    expect(takte()).toEqual([2000])

    // It goes on while the history keeps failing.
    stelle(`GET ${WEG}/lauf`, lauf({ version: 'v3', runde: runde('laeuft', '', 'r2') }))
    await takt()
    expect(offen()).toEqual({ runde: 'r2', agent: 'bereit' })
    expect(takte()).toEqual([4000])
    expect(zustand()).toEqual({ texte: ['Hallo'], meldung: WERKSTATT_WEG })
    gefragt()
    await tun((g) => g.stoppen('r2'))
    expect(gefragt()).toEqual(['POST …/runden/r2/stopp', 'GET …/lauf', 'GET …'])

    stelle(`GET ${WEG}/lauf`, lauf({ version: 'v3', agent: pcAus }))
    await takt()
    expect(offen()).toEqual({ runde: undefined, agent: 'pc_aus' })
    stelle(`GET ${WEG}`, verlauf('Neu', { version: 'v3' }))
    gefragt()
    await takt()
    expect(gefragt()).toContain('GET kurs')
    expect(zustand()).toEqual({ texte: ['Neu'], meldung: null })
  })

  test('eine Abfrage, die beim Senden noch unterwegs ist, zählt nicht mehr', async () => {
    const { api, gefragt, stelle, takt, tun, zustand } = await seite({ mitKurs: true })
    let spaet: ((_antwort: Response) => void) | undefined
    stelle(`GET ${WEG}/lauf`, lauf({ version: 'v2' }))
    api.statt(`GET ${WEG}`, () => new Promise<Response>((fertig) => { spaet = fertig }), () => Response.json(verlauf('Neu', { version: 'v3' })))
    await takt()
    gefragt()
    stelle(`GET ${WEG}/lauf`, lauf({ version: 'v3' }))
    expect(await tun((g) => g.senden('Hallo', null, [], false))).toBe(true)
    await act(async () => spaet?.(Response.json(verlauf('Veraltet', { version: 'v2' }))))
    await tun(async () => undefined)
    expect(zustand()).toEqual({ texte: ['Neu'], meldung: null })
    expect(gefragt().filter((weg) => weg === 'GET kurs').length).toBe(1)
  })

  test('auch wer sendet, während der Verlauf zum ersten Mal lädt, wartet nicht auf die alte Antwort', async () => {
    const { tun, zustand } = await seite({
      vorbereiten: (api) => api.statt(`GET ${WEG}`, () => new Promise<Response>(() => undefined), () => Response.json(verlauf('Neu'))),
    })
    expect(zustand()).toEqual({ art: 'laedt' })
    expect(await tun((g) => g.senden('Hallo', null, [], false))).toBe(true)
    expect(zustand()).toEqual({ texte: ['Neu'], meldung: null })
  })

  test('ein verdecktes Fenster fragt nicht, beim Zurückkommen sofort', async () => {
    const { fenster, gefragt, stelle, takt } = await seite()
    stelle(`GET ${WEG}/lauf`, lauf({ runde: runde('laeuft') }))
    await takt()
    gefragt()
    await fenster(false)
    await takt()
    await takt()
    expect(gefragt()).toEqual([])
    await fenster(true)
    expect(gefragt()).toEqual(['GET …/lauf'])
  })

  test('nach Fehlern verdoppelt sich der Takt bis 15 Sekunden, eine Antwort setzt ihn zurück', async () => {
    const { api, stelle, takt, takte, zustand } = await seite()
    stelle(`GET ${WEG}/lauf`, lauf({ runde: runde('laeuft') }))
    await takt()
    expect(takte()).toEqual([1000])
    api.statt(`GET ${WEG}/lauf`, ausfall)
    for (const ms of [2000, 4000, 8000, 15_000, 15_000]) {
      await takt()
      expect(takte()).toEqual([ms])
      expect(zustand()).toEqual({ texte: ['Hallo'], meldung: WERKSTATT_WEG })
    }
    stelle(`GET ${WEG}/lauf`, lauf({ runde: runde('laeuft') }))
    await takt()
    expect(takte()).toEqual([1000])
    expect(zustand()).toEqual({ texte: ['Hallo'], meldung: null })
  })

  test('noch nie geladen: der Fehler steht da, bis der Verlauf kommt', async () => {
    const { stelle, takt, takte, zustand } = await seite({ vorbereiten: (api) => api.statt(`GET ${WEG}`, ausfall) })
    expect(zustand()).toEqual({ art: 'fehler', text: WERKSTATT_WEG })
    expect(takte()).toEqual([2000])
    stelle(`GET ${WEG}`, verlauf('Hallo'))
    await takt()
    expect(zustand()).toEqual({ texte: ['Hallo'], meldung: null })
  })

  test('ausgeschaltet fragt niemand', async () => {
    const { fenster, gefragt, takte, zustand } = await seite({ an: false })
    await fenster(true)
    expect(gefragt()).toEqual([])
    expect(takte()).toEqual([])
    expect(zustand()).toEqual({ art: 'laedt' })
  })
})

describe('Senden', () => {
  const NACHRICHTEN = `POST ${WEG}/nachrichten`

  test('von den Bildern gehen nur Beleg und Titel hinaus, danach wird sofort gefragt', async () => {
    const { api, gefragt, gesendet, tun } = await seite()
    gefragt()
    expect(await tun((g) => g.senden('Bitte einbauen', AUFGABE, [bild], true))).toBe(true)
    const [{ id, ...rest }] = gesendet(NACHRICHTEN)
    expect(id).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/)
    expect(rest).toEqual({ text: 'Bitte einbauen', task_id: AUFGABE, bilder: [{ beleg: 'beleg-1', titel: 'Kurve' }], rechte: true })
    expect(api.aufrufe.map(({ weg }) => weg)).toEqual([NACHRICHTEN, `GET ${WEG}/lauf`])
  })

  test('Leerraum ohne Bild wird nicht gesendet, ein Bild ohne Text schon', async () => {
    const { gefragt, gesendet, tun } = await seite()
    gefragt()
    expect(await tun((g) => g.senden(' \n ', null, [], false))).toBe(false)
    expect(gefragt()).toEqual([])
    expect(await tun((g) => g.senden('', null, [bild], true))).toBe(true)
    expect(gesendet(NACHRICHTEN).length).toBe(1)
  })

  test('ein zweiter Versuch trägt dieselbe Kennung, erst nach Erfolg gibt es eine neue', async () => {
    const { api, gesendet, tun, zustand } = await seite()
    api.statt(NACHRICHTEN, netzfehler, abgelehnt(409, 'zu_viele_wartend'), angenommen)
    expect(await tun((g) => g.senden('Hallo', null, [], false))).toBe(false)
    expect(zustand()).toEqual({ texte: ['Hallo'], meldung: WERKSTATT_WEG })
    expect(await tun((g) => g.senden('Hallo', null, [], false))).toBe(false)
    expect(zustand()).toEqual({ texte: ['Hallo'], meldung: 'Es warten schon fünf Nachrichten.' })
    expect(await tun((g) => g.senden('Hallo', null, [], false))).toBe(true)
    expect(zustand()).toEqual({ texte: ['Hallo'], meldung: null })
    expect(await tun((g) => g.senden('Hallo', null, [], false))).toBe(true)
    const [eins, zwei, drei, vier] = gesendet(NACHRICHTEN).map(({ id }) => id)
    expect([zwei, drei]).toEqual([eins, eins])
    expect(vier).not.toBe(eins)
  })

  /** The history with what was sent under this id. */
  const mitGesendetem = (id: unknown) => ({
    ...verlauf('Hallo', { version: 'v2' }),
    nachrichten: [{
      id, art: 'mensch', text: 'Ja', created_at: '2026-12-29T20:00:00Z', task_id: null, bilder: [],
      runde: { id: 'r1', state: 'wartet', fehler: null, weiter_ab: null, aenderungen: [] },
    }],
  })

  test('steht ein Fehlschlag doch im Verlauf, ist er erledigt: keine Meldung mehr, und dasselbe noch einmal ist eine neue Nachricht', async () => {
    for (const [weg, arbeit] of [
      [NACHRICHTEN, (g: Gespraech, doch?: () => void) => g.senden('Ja', null, [], false, doch)],
      [`POST ${WEG}/bildwahl`, (g: Gespraech) => g.bildWaehlen('a1', 2)],
    ] as const) {
      const { api, gesendet, stelle, takt, tun, zustand } = await seite()
      let doch = 0
      api.statt(weg, netzfehler, netzfehler, angenommen)
      await tun((g) => arbeit(g, () => { doch += 1 }))
      // Not seen there so far: it is the same message.
      await tun((g) => arbeit(g, () => { doch += 1 }))
      expect(zustand()).toEqual({ texte: ['Hallo'], meldung: WERKSTATT_WEG })
      const [eins, zwei] = gesendet(weg).map(({ id }) => id)
      expect(zwei).toBe(eins)
      expect(doch).toBe(0)

      stelle(`GET ${WEG}/lauf`, lauf({ version: 'v2' }))
      stelle(`GET ${WEG}`, mitGesendetem(eins))
      await takt()
      expect(zustand()).toEqual({ texte: ['Ja'], meldung: null })
      expect(doch).toBe(weg === NACHRICHTEN ? 1 : 0)
      await tun((g) => arbeit(g))
      expect(gesendet(weg)[2].id).not.toBe(eins)
      buehneAbbauen()
    }
  })

  test('zeigt der Verlauf die Nachricht schon, bevor ihre Antwort verloren geht, ist sie gesendet', async () => {
    const { api, gesendet, stelle, takt, tun, zustand } = await seite()
    let scheitern: (() => void) | undefined
    api.statt(NACHRICHTEN, () => new Promise<Response>((_ja, nein) => { scheitern = () => nein(new TypeError()) }), angenommen)
    let unterwegs: Promise<boolean> | undefined
    await tun(async (g) => { unterwegs = g.senden('Ja', null, [], false) })
    const [{ id }] = gesendet(NACHRICHTEN)
    stelle(`GET ${WEG}/lauf`, lauf({ version: 'v2' }))
    stelle(`GET ${WEG}`, mitGesendetem(id))
    await takt()
    scheitern?.()
    expect(await tun(async () => unterwegs)).toBe(true)
    expect(zustand()).toEqual({ texte: ['Ja'], meldung: null })
    await tun((g) => g.senden('Ja', null, [], false))
    expect(gesendet(NACHRICHTEN)[1].id).not.toBe(id)
  })

  test('ein geänderter Text ist eine andere Nachricht: der erste Versuch kann doch angekommen sein', async () => {
    const { api, gesendet, tun } = await seite()
    api.statt(NACHRICHTEN, netzfehler, angenommen)
    await tun((g) => g.senden('Lösche Aufgabe 3', null, [], false))
    await tun((g) => g.senden('Lösche Aufgabe 4', null, [], false))
    const [eins, zwei] = gesendet(NACHRICHTEN).map(({ id }) => id)
    expect(zwei).not.toBe(eins)
  })

  test('nach abgelaufener Anmeldung bleibt der Verlauf, mit dem Hinweis; ohne Zugang geht nichts hinaus', async () => {
    const { api, gefragt, tun, zeigen, zustand } = await seite()
    api.statt(NACHRICHTEN, () => Response.json({ detail: 'Not authenticated' }, { status: 401 }))
    expect(await tun((g) => g.senden('Hallo', null, [], false))).toBe(false)
    const abgelaufen = { texte: ['Hallo'], meldung: 'Ihre Anmeldung ist abgelaufen. Bitte melden Sie sich neu an.' }
    expect(zustand()).toEqual(abgelaufen)

    await zeigen(ABGEMELDET)
    gefragt()
    expect(await tun((g) => g.senden('Hallo', null, [], false))).toBe(false)
    expect(zustand()).toEqual(abgelaufen)
    expect(gefragt()).toEqual([])
  })

  test('meldet sich jemand anders an, ist der Verlauf weg', async () => {
    const { stelle, zeigen, zustand } = await seite()
    stelle(`GET ${WEG}`, verlauf('Für B'))
    await zeigen(B)
    expect(zustand()).toEqual({ texte: ['Für B'], meldung: null })
  })

  test('eine Bildwahl trägt beim zweiten Versuch dieselbe Kennung, eine andere Wahl eine andere', async () => {
    const { api, gesendet, tun, zustand } = await seite()
    api.statt(`POST ${WEG}/bildwahl`, netzfehler, netzfehler, abgelehnt(409, 'schon_gewaehlt'))
    await tun((g) => g.bildWaehlen('a1', 2))
    await tun((g) => g.bildWaehlen('a1', 2))
    await tun((g) => g.bildWaehlen('a1', 3))
    const [eins, zwei, drei] = gesendet(`POST ${WEG}/bildwahl`)
    expect(eins).toEqual({ id: expect.any(String), auswahl_id: 'a1', nummer: 2 })
    expect(zwei).toEqual(eins)
    expect(drei.id).not.toBe(eins.id)
    expect(zustand()).toEqual({ texte: ['Hallo'], meldung: 'Hier ist schon ein Bild gewählt.' })
  })

  test('Stoppen meint genau die genannte Runde, auch neben einer laufenden, und sagt, ob es ging', async () => {
    const { api, gefragt, stelle, takt, tun } = await seite()
    stelle(`GET ${WEG}/lauf`, lauf({ runde: runde('laeuft') }))
    api.statt(`POST ${WEG}/runden/r1/stopp`, () => Response.json({}))
    await takt()
    gefragt()
    expect(await tun((g) => g.stoppen('r1'))).toBe(true)
    expect(gefragt()).toEqual(['POST …/runden/r1/stopp', 'GET …/lauf'])
    api.statt(`POST ${WEG}/runden/r2/stopp`, () => Response.json({}), ausfall)
    expect(await tun((g) => g.stoppen('r2'))).toBe(true)
    expect(await tun((g) => g.stoppen('r2'))).toBe(false)
    expect(gefragt()).toEqual(['POST …/runden/r2/stopp', 'GET …/lauf', 'POST …/runden/r2/stopp', 'GET …/lauf'])
  })

  test('ein Doppelklick schickt nur eine Anfrage und hinterlässt keine Meldung', async () => {
    const { api, gesendet, tun, zustand } = await seite()
    api.statt(NACHRICHTEN, angenommen, abgelehnt(409, 'zu_viele_wartend'))
    api.statt(`POST ${WEG}/bildwahl`, angenommen, abgelehnt(409, 'schon_gewaehlt'))
    api.statt(`POST ${WEG}/runden/r1/nochmal`, angenommen, abgelehnt(409, 'runde_nicht_wiederholbar'))
    api.statt(`DELETE ${WEG}`, () => Response.json({}), abgelehnt(409, 'runde_offen'))
    const senden = (g: Gespraech) => g.senden('Hallo', null, [], false)
    expect(await tun((g) => Promise.all([senden(g), senden(g)]))).toEqual([true, false])
    await tun((g) => Promise.all([g.bildWaehlen('a1', 2), g.bildWaehlen('a1', 3)]))
    await tun((g) => Promise.all([g.nochmal('r1'), g.nochmal('r1')]))
    expect(await tun((g) => Promise.all([g.leeren(), g.leeren()]))).toEqual([true, false])
    for (const weg of [NACHRICHTEN, `POST ${WEG}/bildwahl`, `POST ${WEG}/runden/r1/nochmal`, `DELETE ${WEG}`]) {
      expect(gesendet(weg).length).toBe(1)
    }
    expect(zustand()).toEqual({ texte: ['Hallo'], meldung: null })
    // Free again after it.
    await tun(senden)
    expect(gesendet(NACHRICHTEN).length).toBe(2)
  })

  test('Stoppen geht auch, während etwas gesendet wird, und auch zweimal', async () => {
    const { api, gesendet, stelle, takt, tun } = await seite()
    let fertig: ((_antwort: Response) => void) | undefined
    api.statt(NACHRICHTEN, () => new Promise<Response>((antworten) => { fertig = antworten }))
    api.statt(`POST ${WEG}/runden/r1/stopp`, () => Response.json({}))
    stelle(`GET ${WEG}/lauf`, lauf({ runde: runde('laeuft') }))
    await takt()
    let gesendetWorden: Promise<boolean> | undefined
    await tun(async (g) => { gesendetWorden = g.senden('Hallo', null, [], false) })
    await tun((g) => Promise.all([g.stoppen('r1'), g.stoppen('r1')]))
    expect(gesendet(`POST ${WEG}/runden/r1/stopp`).length).toBe(2)
    fertig?.(angenommen())
    expect(await tun(async () => gesendetWorden)).toBe(true)
  })

  test('jeder Text behält seine Kennung, auch wenn dazwischen ein anderer gesendet wird', async () => {
    const { api, gesendet, tun } = await seite()
    api.statt(NACHRICHTEN, netzfehler, angenommen, netzfehler, angenommen)
    for (const text of ['A', 'B', 'A', 'A', 'A']) await tun((g) => g.senden(text, null, [], false))
    const [a, b, wiederA, durch, neu] = gesendet(NACHRICHTEN).map(({ id }) => id)
    expect([wiederA, durch]).toEqual([a, a])
    expect(b).not.toBe(a)
    expect(neu).not.toBe(a)
  })

  test('Meldung, Sperre und Kennung gehören zum Kurs, auch ohne neu aufgebaute Seite', async () => {
    const { api, gesendet, kursWechseln, stelle, tun, zustand } = await seite()
    const dort = `kurse/${ANDERER}/werkstatt/gespraech`
    stelle(`GET ${dort}`, verlauf('Dort'))
    stelle(`GET ${dort}/lauf`, lauf())
    let scheitern: (() => void) | undefined
    api.statt(NACHRICHTEN, abgelehnt(409, 'zu_viele_wartend'), () => new Promise<Response>((_fertig, ab) => { scheitern = () => ab(new TypeError()) }))
    api.statt(`POST ${dort}/nachrichten`, abgelehnt(409, 'runde_offen'))
    const senden = (g: Gespraech) => g.senden('Hallo', null, [], false)
    await tun(senden)
    expect(zustand()).toEqual({ texte: ['Hallo'], meldung: 'Es warten schon fünf Nachrichten.' })
    await kursWechseln(ANDERER)
    expect(zustand()).toEqual({ texte: ['Dort'], meldung: null })

    await kursWechseln(KURS)
    let unterwegs: Promise<boolean> | undefined
    await tun(async (g) => { unterwegs = senden(g) })
    await kursWechseln(ANDERER)
    await tun(senden)
    const hier = gesendet(NACHRICHTEN).map(({ id }) => id)
    expect(hier[1]).toBe(hier[0])
    expect(gesendet(`POST ${dort}/nachrichten`).map(({ id }) => id === hier[0])).toEqual([false])
    scheitern?.()
    expect(await tun(async () => unterwegs)).toBe(false)
    expect(zustand()).toEqual({ texte: ['Dort'], meldung: 'Der Agent arbeitet noch.' })
    await kursWechseln(KURS)
    expect(zustand()).toEqual({ texte: ['Hallo'], meldung: WERKSTATT_WEG })
  })

  test('Noch einmal und Leeren melden, was nicht ging', async () => {
    const { api, tun, zustand } = await seite()
    api.statt(`POST ${WEG}/runden/r1/nochmal`, abgelehnt(409, 'runde_nicht_wiederholbar'), angenommen)
    await tun((g) => g.nochmal('r1'))
    expect(zustand()).toEqual({ texte: ['Hallo'], meldung: 'Diese Nachricht ist schon erledigt.' })
    await tun((g) => g.nochmal('r1'))
    expect(zustand()).toEqual({ texte: ['Hallo'], meldung: null })

    api.statt(`DELETE ${WEG}`, abgelehnt(409, 'runde_offen'), () => Response.json({}))
    expect(await tun((g) => g.leeren())).toBe(false)
    expect(zustand()).toEqual({ texte: ['Hallo'], meldung: 'Der Agent arbeitet noch.' })
    expect(await tun((g) => g.leeren())).toBe(true)
  })

  test('Hochladen gibt das Bild zurück oder wirft den Fehler, ohne Meldung am Verlauf', async () => {
    const { api, tun, zeigen, zustand } = await seite()
    const datei = new File(['x'], 'Kurve.png', { type: 'image/png' })
    const { titel: _titel, ...antwort } = bild
    api.statt(`POST ${WEG}/bilder`, () => Response.json(antwort, { status: 201 }), abgelehnt(422, 'kein_bild'))
    expect(await tun((g) => g.hochladen(datei))).toEqual(bild)
    const scheitern = () => tun((g) => g.hochladen(datei).catch((grund: unknown) => grund))
    expect(await scheitern()).toMatchObject({ name: 'LernFehler', status: 422 })
    expect(zustand()).toEqual({ texte: ['Hallo'], meldung: null })
    await zeigen(ABGEMELDET)
    expect(await scheitern()).toMatchObject({ name: 'LernFehler', status: 401 })
  })
})

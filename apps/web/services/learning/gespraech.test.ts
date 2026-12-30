// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, test } from 'bun:test'

import { LernFehler, ZU_VIELE_VERSUCHE } from './verwaltung'
import { KURS_FEHLT, NICHT_IN_WERKSTATT, WERKSTATT_WEG } from './werkstatt'
import {
  ausformulierenText, bildHochladen, bildWaehlen, gespraechText, laufLaden, nachrichtSenden, rundenText, rundeStoppen,
  rundeWiederholen, verlaufLaden, verlaufLeeren, zeitText, type Runde,
} from './gespraech'

const KURS = 'course_11111111-1111-4111-8111-111111111111'
const WEG = `learning/verwaltung/kurse/${KURS}/werkstatt/gespraech`

const echtes = globalThis.fetch
afterEach(() => { globalThis.fetch = echtes })

interface Aufruf { weg: string; von: string | null; body: unknown }

function netz(antwort: () => Response): Aufruf[] {
  const aufrufe: Aufruf[] = []
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    aufrufe.push({
      weg: `${init?.method} ${url.slice(url.indexOf('learning/'))}`,
      von: new Headers(init?.headers).get('Authorization'),
      body: typeof init?.body === 'string' ? JSON.parse(init.body) : init?.body ?? undefined,
    })
    return antwort()
  }) as typeof fetch
  return aufrufe
}

/** The example of the contract between Learning, the API and this page, as it stands there. */
const beispiel = {
  agent: { zustand: 'bereit', weiter_ab: null },
  runde: { id: '…', state: 'laeuft', text: 'Ich sehe mir …', schritt: 'Liest den Kurs', stopp: false, wartende: 1 },
  version: '…', aeltere: false,
  nachrichten: [
    {
      id: '…', art: 'mensch', text: '…', created_at: '…', task_id: '…',
      bilder: [{ url: 'https://…/lernsequenz-medien/bild-….png', titel: '…' }],
      runde: {
        id: '…', state: 'fertig', fehler: null, weiter_ab: null,
        aenderungen: [{ art: 'fassung', task_id: '…', fassung: 4 }],
      },
    },
    { id: '…', art: 'agent', text: '…', created_at: '…' },
    { id: '…', art: 'ausformuliert', created_at: '…', task_id: '…', fassung: 1, fehler: null },
    {
      id: '…', art: 'bildauswahl', created_at: '…', task_id: '…', gewaehlt: null,
      treffer: [{
        nummer: 1, titel: '…', urheber: '…', lizenz: '…', seite: 'https://commons.wikimedia.org/…',
        vorschau_url: 'https://upload.wikimedia.org/…',
      }],
    },
  ],
}
const [mensch, agent, ausformuliert, bildauswahl] = beispiel.nachrichten
const lauf = { agent: beispiel.agent, runde: beispiel.runde, version: beispiel.version }

const mitCode = (status: number, code: string) => new LernFehler(status, 'Text aus der Antwort', { detail: { code } })
const runde = (mehr: Partial<Runde>): Runde => ({ id: 'r1', state: 'fertig', fehler: null, weiter_ab: null, aenderungen: [], ...mehr })

describe('Wege des Gesprächs', () => {
  test('jeder Aufruf geht an seinen Weg, mit dem Zugang der Person', async () => {
    const nachricht = { id: 'n1', text: 'Hallo', task_id: null, bilder: [{ beleg: 'b', titel: 'Kurve' }], rechte: true }
    const wahl = { id: 'n2', auswahl_id: 'a1', nummer: 2 }
    const neu = { runde_id: 'r2' }
    const faelle: Array<[() => Promise<unknown>, unknown, number, string, unknown, unknown]> = [
      [() => verlaufLaden(KURS, 'zugang'), beispiel, 200, `GET ${WEG}`, undefined, beispiel],
      [() => laufLaden(KURS, 'zugang'), lauf, 200, `GET ${WEG}/lauf`, undefined, lauf],
      [() => nachrichtSenden(KURS, nachricht, 'zugang'), neu, 201, `POST ${WEG}/nachrichten`, nachricht, undefined],
      [() => bildWaehlen(KURS, wahl, 'zugang'), neu, 201, `POST ${WEG}/bildwahl`, wahl, undefined],
      [() => rundeWiederholen(KURS, 'r1', 'zugang'), neu, 201, `POST ${WEG}/runden/r1/nochmal`, {}, undefined],
      [() => rundeStoppen(KURS, 'r1', 'zugang'), {}, 200, `POST ${WEG}/runden/r1/stopp`, {}, undefined],
      [() => verlaufLeeren(KURS, 'zugang'), {}, 200, `DELETE ${WEG}`, undefined, undefined],
    ]
    for (const [aufrufen, antwort, status, weg, body, ergebnis] of faelle) {
      const aufrufe = netz(() => Response.json(antwort, { status }))
      expect(await aufrufen()).toEqual(ergebnis)
      expect(aufrufe).toEqual([{ weg, von: 'Bearer zugang', body }])
    }
  })

  test('ein Bild geht als Bytes mit seiner Bildart hinaus; der Titel ist der Dateiname ohne Endung', async () => {
    const antwort = { url: 'https://lernen.example.invalid/b.png', width: 640, height: 480, beleg: 'beleg-1' }
    const anfragen: Request[] = []
    globalThis.fetch = (async (url: string, init?: RequestInit) => {
      anfragen.push(new Request(url, init))
      return Response.json({ ...antwort, neu: 1 }, { status: 201 })
    }) as typeof fetch
    const datei = new File([new Uint8Array([1, 2, 3])], 'Kurve 1.0 neu.png', { type: 'image/png' })
    expect(await bildHochladen(KURS, datei, 'zugang')).toEqual({ ...antwort, titel: 'Kurve 1.0 neu' })
    const [anfrage] = anfragen
    expect(`${anfrage.method} ${anfrage.url.slice(anfrage.url.indexOf('learning/'))}`).toBe(`POST ${WEG}/bilder`)
    expect(anfrage.headers.get('Authorization')).toBe('Bearer zugang')
    expect(anfrage.headers.get('Content-Type')).toBe('image/png')
    expect([...new Uint8Array(await anfrage.arrayBuffer())]).toEqual([1, 2, 3])

    const titelZu = async (name: string) => (await bildHochladen(KURS, new File(['x'], name, { type: 'image/png' }), 'zugang')).titel
    expect(await titelZu('ohne')).toBe('ohne')
    // 300 characters as the API counts them, and none cut in half.
    expect(await titelZu(`${'😀'.repeat(301)}.webp`)).toBe('😀'.repeat(300))
  })

  test('ein zu großes Bild wird nicht erst gesendet', async () => {
    const aufrufe = netz(() => Response.json({}))
    const grenze = 10 * 1024 * 1024
    const zuGross = new File([new Uint8Array(grenze + 1)], 'a.png', { type: 'image/png' })
    const fehler = await bildHochladen(KURS, zuGross, 'zugang').catch((grund: unknown) => grund)
    expect(fehler).toBeInstanceOf(LernFehler)
    expect(gespraechText(fehler)).toBe('Das Bild ist größer als 10 MB.')
    expect(aufrufe).toEqual([])

    netz(() => Response.json({ url: 'u', width: 1, height: 1, beleg: 'b' }, { status: 201 }))
    expect((await bildHochladen(KURS, new File([new Uint8Array(grenze)], 'a.png', { type: 'image/png' }), 'zugang')).beleg).toBe('b')
  })
})

describe('Prüfung der Antworten', () => {
  test('das Beispiel des Vertrags gilt, mit zusätzlichen Feldern und mit null, wo es stehen darf', async () => {
    const gueltig = [
      beispiel, { ...beispiel, neu: 1 }, { ...beispiel, runde: null, nachrichten: [] },
      { ...beispiel, runde: { ...beispiel.runde, schritt: null } },
      { ...beispiel, agent: { zustand: 'tagesmenge', weiter_ab: '2026-12-30T00:00:00+01:00' } },
      { ...beispiel, nachrichten: [
        { ...mensch, task_id: null, bilder: [], runde: runde({ state: 'fehler', fehler: 'etwas_neues', weiter_ab: '…' }) },
        { ...mensch, runde: runde({ aenderungen: [{ art: 'reihenfolge', task_id: null, fassung: null }] }) },
        { ...ausformuliert, task_id: null, fassung: null, fehler: 'konflikt' }, { ...bildauswahl, gewaehlt: 1 },
      ] },
    ]
    for (const antwort of gueltig) {
      netz(() => Response.json(antwort))
      expect(await verlaufLaden(KURS)).toEqual(antwort as never)
    }
    netz(() => Response.json({ ...lauf, runde: null }))
    expect((await laufLaden(KURS)).runde).toBeNull()
  })

  test('falsche oder fehlende Felder gelten nicht', async () => {
    const mitNachricht = (nachricht: object) => ({ ...beispiel, nachrichten: [nachricht] })
    const kaputt = [
      null, [], lauf, { ...beispiel, version: 1 }, { ...beispiel, aeltere: undefined }, { ...beispiel, runde: undefined },
      { ...beispiel, agent: { zustand: 'toString', weiter_ab: null } }, { ...beispiel, agent: { zustand: 'bereit' } },
      { ...beispiel, runde: { ...beispiel.runde, state: 'neu' } }, { ...beispiel, runde: { ...beispiel.runde, wartende: '1' } },
      mitNachricht({ ...agent, art: 'neu' }), mitNachricht({ ...agent, text: null }), mitNachricht({ ...agent, id: 1 }),
      mitNachricht({ ...mensch, runde: null }), mitNachricht({ ...mensch, bilder: [{ url: 'x' }] }),
      mitNachricht({ ...mensch, runde: runde({ aenderungen: [{ art: 'neu', task_id: null, fassung: null } as never] }) }),
      mitNachricht({ ...ausformuliert, fassung: 0 }), mitNachricht({ ...bildauswahl, treffer: [{ nummer: 1 }] }),
    ]
    for (const antwort of kaputt) {
      netz(() => Response.json(antwort))
      const fehler = await verlaufLaden(KURS).catch((grund: unknown) => grund)
      expect(fehler).toBeInstanceOf(LernFehler)
      expect(gespraechText(fehler)).toBe(WERKSTATT_WEG)
    }
    netz(() => Response.json({}, { status: 201 }))
    expect(await rundeWiederholen(KURS, 'r1').catch((grund: unknown) => grund)).toBeInstanceOf(LernFehler)
  })
})

describe('Texte', () => {
  test('jeder Fehler einer Runde hat seinen Satz', () => {
    const saetze: Array<[string, string]> = [
      ['anmeldung_fehlt', 'Der Agent ist am Rechner nicht angemeldet.'],
      ['abo_grenze', 'Das Kontingent des Agenten ist gerade aufgebraucht. Bitte später noch einmal.'],
      ['werkzeuge_fehlen', 'Das hat nicht geklappt.'],
      ['zeit_ueberschritten', 'Das hat zu lange gedauert. Bitte in kleineren Schritten.'],
      ['zu_viele_schritte', 'Das hat nicht geklappt.'],
      ['modell_fehler', 'Das hat nicht geklappt.'],
      ['tagesmenge', 'Die Tagesmenge ist erreicht.'],
      ['angehalten', 'Der Agent ist gerade angehalten.'],
      ['zu_alt', 'Die Nachricht hat zu lange gewartet und wurde nicht ausgeführt.'],
      ['bild_nicht_gesetzt', 'Das Bild ließ sich nicht einsetzen.'],
      ['etwas_neues', 'Das hat nicht geklappt.'],
      ['constructor', 'Das hat nicht geklappt.'],
    ]
    for (const [fehler, satz] of saetze) expect(rundenText(runde({ state: 'fehler', fehler }))).toBe(satz)
    expect(rundenText(runde({ state: 'fehler' }))).toBe('Das hat nicht geklappt.')
  })

  test('der Zustand einer Runde hat einen Satz, wenn sie ohne Ergebnis endete', () => {
    expect(rundenText(runde({ state: 'abgebrochen' }))).toBe('Die Verbindung zum Rechner ist abgebrochen. Was gespeichert ist, bleibt.')
    expect(rundenText(runde({ state: 'gestoppt' }))).toBe('Gestoppt.')
    for (const state of ['wartet', 'laeuft', 'fertig'] as const) expect(rundenText(runde({ state }))).toBeNull()
  })

  test('die Tagesmenge nennt, ab wann es weitergeht; an einem anderen Tag mit Datum', () => {
    const jetzt = new Date(2026, 11, 29, 22, 15)
    expect(zeitText(new Date(2026, 11, 29, 23, 5).toISOString(), jetzt)).toBe('23:05 Uhr')
    expect(zeitText(new Date(2026, 11, 30, 0, 0).toISOString(), jetzt)).toBe('30.12., 00:00 Uhr')
    expect(zeitText('unlesbar', jetzt)).toBeNull()

    const morgen = new Date(Date.now() + 86_400_000).toISOString()
    expect(rundenText(runde({ state: 'fehler', fehler: 'tagesmenge', weiter_ab: morgen })))
      .toBe(`Die Tagesmenge ist erreicht. Weiter geht es ab ${zeitText(morgen)}.`)
    expect(rundenText(runde({ state: 'fehler', fehler: 'tagesmenge', weiter_ab: 'unlesbar' }))).toBe('Die Tagesmenge ist erreicht.')
  })

  test('auch eine Pause nennt die Zeit, wenn es eine gibt; ein leeres Kontingent und eine fehlende Anmeldung nicht', () => {
    const morgen = new Date(Date.now() + 86_400_000).toISOString()
    const satz = (fehler: string, weiter_ab: string | null) => rundenText(runde({ state: 'fehler', fehler, weiter_ab }))
    const weiter = `Weiter geht es ab ${zeitText(morgen)}.`
    expect(satz('angehalten', morgen)).toBe(`Der Agent ist gerade angehalten. ${weiter}`)
    expect(satz('angehalten', null)).toBe('Der Agent ist gerade angehalten.')
    // There it is only when the agent tries again, not when it works.
    expect(satz('abo_grenze', morgen)).toBe('Das Kontingent des Agenten ist gerade aufgebraucht. Bitte später noch einmal.')
    expect(satz('anmeldung_fehlt', morgen)).toBe('Der Agent ist am Rechner nicht angemeldet.')
  })

  test('jeder Fehler beim Ausformulieren hat seinen Satz', () => {
    const saetze: Array<[string, string]> = [
      ['modell_nicht_erreichbar', 'Das Modell war nicht erreichbar.'],
      ['modell_ausgabe_ungueltig', 'Das Ergebnis war nicht brauchbar.'],
      ['konflikt', 'Die Aufgabe wurde inzwischen geändert.'],
      ['quellen_nicht_bereit', 'Die Quellen des Kurses sind nicht lesbar.'],
      ['abgebrochen', 'Der Vorgang wurde unterbrochen.'],
      ['interner_fehler', 'Der Vorgang wurde unterbrochen.'],
      ['aufgabe_unbekannt', 'Die Aufgabe gibt es nicht mehr.'],
      ['aufgabe_geloescht', 'Die Aufgabe gibt es nicht mehr.'],
      ['etwas_neues', 'Das hat nicht geklappt.'],
    ]
    for (const [fehler, satz] of saetze) expect(ausformulierenText(fehler)).toBe(satz)
  })

  test('jede Ablehnung eines Aufrufs hat ihren Satz', () => {
    const saetze: Array<[number, string, string]> = [
      [404, 'kurs_unbekannt', NICHT_IN_WERKSTATT],
      [404, 'aufgabe_unbekannt', 'Diese Aufgabe gibt es in diesem Kurs nicht.'],
      [404, 'runde_unbekannt', 'Das hat nicht geklappt.'],
      [404, 'auswahl_unbekannt', 'Das hat nicht geklappt.'],
      [409, 'zu_viele_wartend', 'Es warten schon fünf Nachrichten.'],
      [409, 'runde_offen', 'Der Agent arbeitet noch.'],
      [409, 'runde_nicht_wiederholbar', 'Diese Nachricht ist schon erledigt.'],
      [409, 'schon_gewaehlt', 'Hier ist schon ein Bild gewählt.'],
      [413, 'zu_gross', 'Das Bild ist größer als 10 MB.'],
      [422, 'rechte_fehlen', 'Bitte bestätigen Sie, dass Sie die Bilder verwenden dürfen.'],
      [422, 'bild_unbekannt', 'Bitte laden Sie das Bild noch einmal hoch.'],
      [422, 'kein_bild', 'Das ist kein PNG-, JPEG- oder WebP-Bild.'],
      [422, 'zu_viele_punkte', 'Das Bild hat zu viele Bildpunkte.'],
      [409, 'etwas_neues', 'Das hat nicht geklappt.'],
      [503, 'werkstatt_nicht_erreichbar', WERKSTATT_WEG],
      [502, 'werkstatt_antwort_ungueltig', WERKSTATT_WEG],
    ]
    for (const [status, code, satz] of saetze) expect(gespraechText(mitCode(status, code))).toBe(satz)
  })

  test('ohne Code entscheidet der Status, nie der Text der Antwort', () => {
    const ohneCode = (status: number, detail?: unknown) => gespraechText(new LernFehler(status, 'roh', { detail }))
    expect(ohneCode(401, 'Not authenticated')).toContain('Anmeldung ist abgelaufen')
    expect(ohneCode(403, 'roh')).toBe('Das dürfen Sie bei diesem Kurs nicht.')
    expect(ohneCode(404, 'Not Found')).toBe(KURS_FEHLT)
    expect(ohneCode(429)).toBe(ZU_VIELE_VERSUCHE)
    // A server in front of the API refuses a big body without a code.
    expect(ohneCode(413)).toBe('Das Bild ist größer als 10 MB.')
    expect(ohneCode(422, [{ msg: 'roh' }])).toBe('Das hat nicht geklappt.')
    expect(ohneCode(500)).toBe(WERKSTATT_WEG)
    expect(gespraechText(new LernFehler(0, 'roh'))).toBe(WERKSTATT_WEG)
    expect(gespraechText(new Error('intern'))).toBe(WERKSTATT_WEG)
  })
})

// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, test } from 'bun:test'
import { act, StrictMode, useEffect, useRef, useState } from 'react'

import '@/tests/navigation'
import { makeQueryClient } from '@lib/query/client'
import { dienst } from '@/tests/verwaltungsdienst'
import { A, ABGEMELDET, buehne, buehneAbbauen } from '@/tests/kontobuehne'
import { queryKeys } from '@lib/query/keys'
import { useKursseite } from '@/hooks/queries/useKursseite'
import type { GeaenderteAufgabe, Vergleich } from '@/services/learning/freigabe'
import type { AufgabenZeile, Kursstand } from '@/services/learning/werkstatt'
import Freigabe from './Freigabe'

const KURS = 'course_11111111-1111-4111-8111-111111111111'
const SEITE = `kurse/${KURS}/werkstatt`
const VERGLEICHEN = `POST ${SEITE}/freigabe`
const freigebenWeg = (kennung = 'f1') => `${VERGLEICHEN}/${kennung}/freigeben`
const NACHZIEHEN = `${VERGLEICHEN}/uebungen`

const JETZT = 'Jetzt freigeben'
const NEU = 'Neu vergleichen'
const UEBUNGEN = 'Übungen nachziehen'
const UNSICHER = 'Es ist nicht sicher, ob der Kurs freigegeben wurde. Drücken Sie noch einmal, doppelt freigegeben wird nichts.'
const UNGEPRUEFT = 'Eine Aufgabe ließ sich gerade nicht nachrechnen. Es wurde nichts veröffentlicht.'
const ERFOLG = 'Freigegeben. Lernende sehen jetzt den neuen Stand.'
const OHNE_VERGLEICH = 'Der Vergleich ist gerade nicht möglich.'
const GEAENDERT = 'Der Kurs wurde seit dem Vergleich geändert.'
const ALLE_MITGLIEDER = 'Kein Kunde zugeordnet: Alle Mitglieder des Anbieters können den Kurs lesen.'
const ABGELAUFEN = 'Der Vergleich ist abgelaufen.'
const DA = 'Der Vergleich ist da.'
const NOCH_OFFEN = 'Eine Aufgabe ließ sich gerade nicht nachrechnen. Ob der Kurs freigegeben wurde, ist noch offen. Drücken Sie noch einmal.'
const ZU_VIELE = 'Zu viele Versuche. Bitte versuchen Sie es in einigen Minuten erneut.'
const ZEIGT_DER_NEUE = 'Ob der Kurs freigegeben wurde, zeigt der neue Vergleich.'
const ABGELEHNT = 'LearnHouse hat die Freigabe abgelehnt.'
const LERNSTAND = 'Kommt zu einem Thema eine Aufgabe neu dazu oder wird eine geändert oder gelöscht, fängt der Lernstand zu diesem Thema neu an.'
const NICHT_NACHGEZOGEN = 'Die Übungen ließen sich nicht nachziehen.'

const id = (nummer: number) => `22222222-2222-4222-8222-${String(nummer).padStart(12, '0')}`
const zeile = (nummer: number, mehr: Partial<AufgabenZeile> = {}): AufgabenZeile => ({
  task_id: id(nummer), nummer, titel: `Titel ${nummer}`, art: 'quiz', zustand: 'geprueft', fassung: 1, ...mehr,
})
const stand: Kursstand = {
  course_id: 'k1', titel: 'Kurs A', fach: 'mathe', quellen_bereit: true, grobentwurf: null, geloescht: [],
  kapitel: [{ titel: 'Ableitungen', aufgaben: [zeile(1), zeile(2)] }, { titel: 'Kurven', aufgaben: [zeile(3)] }],
}
const mitZeile = (neu: AufgabenZeile): Kursstand => ({ ...stand, kapitel: [{ ...stand.kapitel[0], aufgaben: [neu, zeile(2)] }, stand.kapitel[1]] })
const geaendert = (nummer: number, mehr: Partial<GeaenderteAufgabe> = {}): GeaenderteAufgabe => ({
  art: 'geaendert', task_id: id(nummer), titel: `Titel ${nummer}`, nummer, kapitel: 'Ableitungen', fassung_alt: 1, fassung_neu: 4, ...mehr,
})
const sichtbar: Vergleich['sichtbar'] = {
  sichtbarkeit: 'bestimmte', kundengruppen: [], weitere_gruppen: [], ohne_anmeldung: false, veroeffentlicht: true,
}
const vergleich = (mehr: Partial<Vergleich> = {}): Vergleich => ({
  freigabe_id: 'f1', nummer: 7, gueltig_s: 600, letzte: '2026-12-20T10:00:00', freigebbar: true, blockiert: false,
  nichts_geaendert: false, uebungen_fehlen: false, titel: null, fach: null, reihenfolge: null, aufgaben: [geaendert(1)],
  unveraendert: 2, lektionen_weg: [], code_regeln: [], befunde: [], sichtbar, ...mehr,
})
const nichtsNeues = { freigebbar: false, nichts_geaendert: true, aufgaben: [] }

const als = (daten: unknown, status = 200) => () => Response.json(daten, { status })
const abgelehnt = (status: number, code: string) => als({ detail: { code, message: 'roher Text' } }, status)
const freigegeben = (uebungen_bereit = true) => als({ nummer: 7, uebungen_bereit })
const netzfehler = () => { throw new TypeError('Failed to fetch') }
/** An answer that comes when the test says so. */
function spaeter() {
  let fertig: (_antwort: Response) => void = () => undefined
  const antwort = new Promise<Response>((los) => { fertig = los })
  return { antwort: () => antwort, kommt: (daten: Response) => act(async () => fertig(daten)) }
}

const seitenAntwort = (neu: Kursstand) => ({ kurs: { course_uuid: KURS, titel: 'Kurs A', darf_aendern: true }, stand: neu })

const echt = { setTimeout: globalThis.setTimeout, clearTimeout: globalThis.clearTimeout }
/** Holds back the timers of a comparison (`gueltig_s`, here ten minutes) until the test lets them run out. */
function gestellteUhr() {
  const gestellt = new Map<object, () => void>()
  const stellen = (arbeit: () => void, ms?: number, ...mehr: unknown[]) => {
    if (ms !== 600_000) return echt.setTimeout(arbeit, ms, ...mehr)
    const marke = {}
    gestellt.set(marke, arbeit)
    return marke
  }
  const loeschen = (marke: never) => { if (!gestellt.delete(marke)) echt.clearTimeout(marke) }
  Object.assign(globalThis, { setTimeout: stellen, clearTimeout: loeschen })
  return { gestellt: () => gestellt.size, ablaufen: () => act(async () => { for (const arbeit of [...gestellt.values()]) arbeit() }) }
}

afterEach(() => {
  buehneAbbauen()
  Object.assign(globalThis, echt)
})

async function seite({ daten = vergleich(), streng = false, math = true, vorbereiten }: {
  daten?: Vergleich | (() => Response | Promise<Response>)
  streng?: boolean
  math?: boolean
  vorbereiten?: (_api: ReturnType<typeof dienst>) => void
} = {}) {
  const api = dienst()
  api.statt(VERGLEICHEN, typeof daten === 'function' ? daten : als(daten, 201))
  api.statt(freigebenWeg(), freigegeben())
  api.statt(`GET ${SEITE}`, als(seitenAntwort(stand)))
  const geoeffnet: Array<[string, number | null]> = []
  const gerufen: string[] = []
  let stelle: ((_offen: boolean) => void) | undefined
  function Probe() {
    // As on the page of the course, which asks for it and hands it on.
    const { zustand } = useKursseite(KURS)
    const [offen, setOffen] = useState(false)
    const kopf = useRef<HTMLHeadingElement>(null)
    useEffect(() => { stelle = setOffen }, [])
    return offen ? (
      <Freigabe
        courseUuid={KURS}
        kopf={kopf}
        math={math}
        onAufgabe={(taskId, fassung) => geoeffnet.push([taskId, fassung])}
        onFreigegeben={() => gerufen.push('freigegeben')}
        onZu={() => gerufen.push('zu')}
        stand={(zustand.art === 'bereit' && zustand.daten.stand) || stand}
      />
    ) : <p>Zu</p>
  }
  const bild = await buehne(streng ? <StrictMode><Probe /></StrictMode> : <Probe />, api.antworten)
  // What the app sets for all.
  const { queries } = makeQueryClient().getDefaultOptions()
  bild.client.setDefaultOptions({ queries: { ...queries, retryDelay: 0 } })
  const kursseite = queryKeys.learning.kursseiteFor(KURS, 1)
  await bild.zeigen(A)
  // The page is there before anybody opens the release.
  vorbereiten?.(api)
  const oeffnen = async (offen: boolean) => { await act(async () => stelle?.(offen)); await bild.ruhe() }
  await oeffnen(true)
  const gefragt = (weg: string) => api.aufrufe.filter((aufruf) => aufruf.weg === weg).length
  return {
    ...bild, api, geoeffnet, gerufen, gefragt, oeffnen,
    /** Changed, and the page has heard of it. */
    standSetzen: async (neu: Kursstand) => {
      api.statt(`GET ${SEITE}`, als(seitenAntwort(neu)))
      await act(async () => { bild.client.setQueryData(kursseite, seitenAntwort(neu)) })
      await bild.ruhe()
    },
    seiteNeuLaden: async () => { await act(async () => { await bild.client.invalidateQueries({ queryKey: kursseite }) }); await bild.ruhe() },
    ueberschrift: () => bild.seite.querySelector('h2'),
    /** Only for those who have the page read out. */
    nurVorgelesen: () => Array.from(bild.seite.querySelectorAll('.sr-only[role="status"]')).map((element) => element.textContent).filter(Boolean),
    meldungen: () => Array.from(bild.seite.querySelectorAll('[role="status"]')).map((element) => element.textContent).filter(Boolean),
    /** The one of the two buttons that is there. */
    hauptknopf: () => [JETZT, NEU, 'Wird freigegeben …'].filter((text) => bild.knopf(text)),
  }
}

describe('Vergleich holen', () => {
  test('beim Öffnen genau einmal, auch bei doppelten Effekten und beim Zurückkehren ins Fenster', async () => {
    const erste = spaeter()
    const { gefragt, hauptknopf, meldungen, nurVorgelesen, ruhe, text } = await seite({ streng: true, daten: erste.antwort })
    expect(meldungen()).toEqual(['Vergleich wird geholt …'])
    expect(hauptknopf()).toEqual([])
    await erste.kommt(Response.json(vergleich(), { status: 201 }))
    expect(text()).toContain('1 Änderung')
    expect(hauptknopf()).toEqual([JETZT])
    expect([meldungen(), nurVorgelesen()]).toEqual([[DA], [DA]])
    for (const art of ['visibilitychange', 'focus', 'online']) await act(async () => { window.dispatchEvent(new window.Event(art)) })
    await ruhe()
    expect(gefragt(VERGLEICHEN)).toBe(1)
  })

  test('nach dem Schließen und Öffnen ein neuer; eine späte Antwort auf den alten ändert nichts', async () => {
    const alt = spaeter()
    const { api, gefragt, gerufen, oeffnen, text } = await seite({ daten: alt.antwort })
    await oeffnen(false)
    api.statt(VERGLEICHEN, als(vergleich({ aufgaben: [geaendert(2)] }), 201))
    await oeffnen(true)
    expect(gefragt(VERGLEICHEN)).toBe(2)
    await alt.kommt(Response.json(vergleich({ aufgaben: [geaendert(1)] }), { status: 201 }))
    expect(text()).toContain('Aufgabe 2: Titel 2')
    expect(text()).not.toContain('Aufgabe 1: Titel 1')
    expect(gerufen).toEqual([])
  })

  test('vorher wird der Kurs neu geladen: Was jemand anderes geändert hat, macht den Vergleich nicht alt', async () => {
    const neu = mitZeile(zeile(1, { fassung: 2 }))
    const { api, hauptknopf, meldungen, seiteNeuLaden } = await seite({
      vorbereiten: (dort) => dort.statt(`GET ${SEITE}`, als(seitenAntwort(neu))),
    })
    const wege = api.aufrufe.map(({ weg }) => weg)
    expect(wege.lastIndexOf(`GET ${SEITE}`)).toBeLessThan(wege.indexOf(VERGLEICHEN))
    await seiteNeuLaden()
    expect([meldungen(), hauptknopf()]).toEqual([[DA], [JETZT]])
  })

  test('misslingt das Laden des Kurses, wird trotzdem verglichen, genau einmal', async () => {
    const { gefragt, hauptknopf } = await seite({
      streng: true, vorbereiten: (api) => api.statt(`GET ${SEITE}`, abgelehnt(503, 'werkstatt_nicht_erreichbar')),
    })
    expect(gefragt(VERGLEICHEN)).toBe(1)
    expect(hauptknopf()).toEqual([JETZT])
  })

  test('ist die Fläche zu, bevor der Kurs geladen ist, wird kein Vergleich mehr geholt', async () => {
    const kurs = spaeter()
    const { gefragt, oeffnen, ruhe } = await seite({ vorbereiten: (api) => api.statt(`GET ${SEITE}`, kurs.antwort) })
    expect(gefragt(VERGLEICHEN)).toBe(0)
    await oeffnen(false)
    await kurs.kommt(Response.json(seitenAntwort(stand)))
    await ruhe()
    expect(gefragt(VERGLEICHEN)).toBe(0)
  })

  test('misslingt er, bleiben der Satz und „Neu vergleichen“', async () => {
    for (const [antwort, satz] of [
      [abgelehnt(503, 'werkstatt_nicht_erreichbar'), OHNE_VERGLEICH], [netzfehler, OHNE_VERGLEICH],
      [als({ ...vergleich(), befunde: undefined }, 201), OHNE_VERGLEICH],
      [als({ detail: 'x' }, 403), `${OHNE_VERGLEICH} Das dürfen Sie bei diesem Kurs nicht.`],
      [abgelehnt(409, 'freigabe_gleichzeitig'), 'Gerade vergleicht noch jemand.'],
    ] as Array<[() => Response, string]>) {
      const { api, druecken, hauptknopf, meldungen, seite: dokument, text, ueberschrift } = await seite({ daten: antwort })
      expect(meldungen()).toEqual([satz])
      expect(hauptknopf()).toEqual([NEU])
      api.statt(VERGLEICHEN, als(vergleich(), 201))
      await druecken(NEU)
      expect(hauptknopf()).toEqual([JETZT])
      expect(text()).not.toContain(satz)
      expect(dokument.activeElement).toBe(ueberschrift())
      buehneAbbauen()
    }
  })

  test('ohne Anmeldung wird nichts gesendet', async () => {
    const { druecken, gefragt, meldungen, zeigen } = await seite()
    await zeigen(ABGEMELDET)
    await druecken(JETZT)
    expect(gefragt(freigebenWeg())).toBe(0)
    expect(meldungen()).toEqual(['Ihre Anmeldung ist abgelaufen. Bitte melden Sie sich neu an.'])
  })
})

describe('Was dasteht', () => {
  test('alles in seiner Reihenfolge, mit den Zusätzen', async () => {
    const { seite: dokument, text } = await seite({ daten: vergleich({
      freigebbar: false, blockiert: true,
      titel: { alt: 'Kurs alt', neu: 'Kurs neu' }, fach: { alt: 'terminal', neu: 'mathe' },
      reihenfolge: {
        vorher: [{ kapitel: 'Ableitungen', aufgaben: ['Eins', 'Zwei'] }], jetzt: [{ kapitel: 'Ableitungen', aufgaben: ['Zwei', 'Eins'] }],
      },
      aufgaben: [
        geaendert(9, { art: 'geloescht', nummer: null, fassung_neu: null }), geaendert(3, { art: 'textkorrektur' }), geaendert(2),
        geaendert(1, { art: 'neu', fassung_alt: null }),
      ],
      unveraendert: 1, code_regeln: [{ text: 'Netzzugriff', alt: 'mit Frage', neu: 'nie' }],
      lektionen_weg: [{ titel: 'Einführung', zusammengefuehrt: false }, { titel: 'Ausblick', zusammengefuehrt: true }],
      befunde: [{ text: 'Ein Rat.', blockiert: false, task_id: null }, { text: 'Falsch gerechnet.', blockiert: true, task_id: id(3) }],
    }) })
    const reihe = [
      'Freigabe', 'Sichtbar für: Nur bestimmte Personen', 'Letzte Freigabe: 20.12.2026, 10:00 Uhr', '10 Änderungen · 1 Aufgabe unverändert',
      'Blockierende Befunde', 'Blockiert die Freigabe', 'Aufgabe 3', 'Falsch gerechnet.', 'Änderungen', 'Neu (1)', 'Aufgabe 1: Titel 1',
      'Geändert (1), gilt für Lernende als neue Aufgabe', 'Aufgabe 2: Titel 2', 'Textkorrektur (1), Lösung unverändert',
      'Aufgabe 3: Titel 3', 'Gelöscht (1)', 'Titel 9', 'Titel', 'vorher: Kurs alt', 'jetzt: Kurs neu', 'Fach', 'vorher: Terminal', 'jetzt: Mathe',
      'Reihenfolge', 'vorher', 'EinsZwei', 'jetzt', 'ZweiEins', 'Regeln für Programmieraufgaben', 'Netzzugriff: vorher mit Frage, jetzt nie',
      'Lektionen, die wegfallen (2)', 'Einführung', 'Ausblick', 'Mit der ersten Lektion ihres Kapitels zusammengeführt', LERNSTAND,
      'Hinweise', 'Ein Rat.', 'Etwas blockiert die Freigabe.',
    ]
    let ab = 0
    for (const teil of reihe) {
      const stelle = text().indexOf(teil, ab)
      expect([teil, stelle >= ab]).toEqual([teil, true])
      ab = stelle + teil.length
    }
    expect(dokument.querySelector('details')?.open).toBe(false)
  })

  test('dass der Lernstand neu anfängt, steht nur da, wo es einen geben kann und eine Aufgabe ihn berührt', async () => {
    const korrektur = geaendert(3, { art: 'textkorrektur' })
    for (const [mehr, da] of [
      [{ aufgaben: [geaendert(1, { art: 'neu', fassung_alt: null }), korrektur] }, true],
      [{ aufgaben: [geaendert(1)] }, true],
      [{ aufgaben: [geaendert(9, { art: 'geloescht', nummer: null, fassung_neu: null })] }, true],
      [{ aufgaben: [korrektur] }, false],
      [{ aufgaben: [], titel: { alt: 'A', neu: 'B' } }, false],
      [{ aufgaben: [geaendert(1, { art: 'neu', fassung_alt: null })], letzte: null }, false],
    ] as Array<[Partial<Vergleich>, boolean]>) {
      const { text } = await seite({ daten: vergleich(mehr) })
      expect([mehr, text().includes(LERNSTAND)]).toEqual([mehr, da])
      expect(text()).not.toContain('Lernstand bleibt')
      buehneAbbauen()
    }
  })

  test('wer den Kurs sieht', async () => {
    const faelle: Array<[Partial<Vergleich['sichtbar']>, string[], string[]]> = [
      [{ kundengruppen: ['Gruppe A', 'Gruppe B'] }, ['Sichtbar für: Nur bestimmte Personen', 'Kundengruppen: Gruppe A, Gruppe B'],
        ['Anmeldung', 'wird der Kurs sichtbar', 'Weitere Gruppen', ALLE_MITGLIEDER]],
      [{ kundengruppen: ['Gruppe A'], weitere_gruppen: ['Dienstag', 'Montag'] },
        ['Kundengruppen: Gruppe A', 'Weitere Gruppen: Dienstag, Montag'], [ALLE_MITGLIEDER]],
      [{ weitere_gruppen: ['Montag'] }, ['Weitere Gruppen: Montag'], ['Kundengruppen', ALLE_MITGLIEDER]],
      [{}, ['Sichtbar für: Nur bestimmte Personen', ALLE_MITGLIEDER], ['Gruppen:']],
      [{ sichtbarkeit: 'alle' }, ['Sichtbar für: Alle in VibeMind'], ['Kundengruppen', ALLE_MITGLIEDER]],
      [{ sichtbarkeit: 'alle', weitere_gruppen: ['Montag'] }, ['Sichtbar für: Alle in VibeMind'], ['Weitere Gruppen']],
      [{ sichtbarkeit: null, ohne_anmeldung: true }, ['Sichtbar für: Wie bisher', 'Auch ohne Anmeldung lesbar.', ALLE_MITGLIEDER], []],
      [{ veroeffentlicht: false }, ['Mit dieser Freigabe wird der Kurs sichtbar.'], []],
    ]
    for (const [mehr, da, fehlt] of faelle) {
      const { text } = await seite({ daten: vergleich({ letzte: null, sichtbar: { ...sichtbar, ...mehr } }) })
      for (const satz of da) expect(text()).toContain(satz)
      for (const satz of [...fehlt, 'Letzte Freigabe']) expect(text()).not.toContain(satz)
      buehneAbbauen()
    }
  })

  test('eine Aufgabe und ein Befund mit Aufgabe öffnen die neue Fassung, eine gelöschte ist kein Knopf', async () => {
    const { druecken, geoeffnet, gerufen, seite: dokument } = await seite({ daten: vergleich({
      aufgaben: [geaendert(1), geaendert(9, { art: 'geloescht', nummer: null, fassung_neu: null })],
      befunde: [
        { text: 'Zur geänderten.', blockiert: false, task_id: id(1) }, { text: 'Zur unveränderten.', blockiert: false, task_id: id(3) },
        { text: 'Zur gelöschten.', blockiert: false, task_id: id(9) }, { text: 'Zum Kurs.', blockiert: false, task_id: null },
      ],
    }) })
    const mit = (text: string) => Array.from(dokument.querySelectorAll('button')).find((knopf) => knopf.textContent?.includes(text))
    for (const text of ['Titel 1', 'Zur geänderten.', 'Zur unveränderten.']) await druecken(mit(text))
    // null: the newest, for a task the comparison does not list.
    expect(geoeffnet).toEqual([[id(1), 4], [id(1), 4], [id(3), null]])
    for (const text of ['Titel 9', 'Zur gelöschten.', 'Zum Kurs.']) expect([text, mit(text) !== undefined]).toEqual([text, false])
    await druecken('Zurück zur Aufgabe')
    expect(gerufen).toEqual(['zu'])
  })

  test('Text bleibt Text, Formeln stehen nur in Mathe', async () => {
    const boese = '<script>window.boese = 1</script>'
    const daten = vergleich({ titel: { alt: boese, neu: 'B' }, aufgaben: [geaendert(1, { titel: `${boese} $x^2$` })] })
    const { seite: dokument, text } = await seite({ daten })
    expect(text().split(boese).length).toBe(3)
    expect(dokument.querySelector('script')).toBeNull()
    expect(dokument.querySelectorAll('.katex').length).toBe(1)
    buehneAbbauen()
    const ohne = await seite({ daten, math: false })
    expect(ohne.text()).toContain('$x^2$')
  })

  test('ohne „freigebbar“ steht der Grund statt des Knopfs', async () => {
    for (const [mehr, satz] of [
      [{ freigebbar: false, blockiert: true }, 'Etwas blockiert die Freigabe.'],
      [nichtsNeues, 'Seit der letzten Freigabe hat sich nichts geändert.'],
    ] as Array<[Partial<Vergleich>, string]>) {
      const { hauptknopf, meldungen } = await seite({ daten: vergleich(mehr) })
      expect(meldungen()).toEqual([satz])
      expect(hauptknopf()).toEqual([])
      buehneAbbauen()
    }
  })
})

describe('Freigeben', () => {
  test('gelungen: der Satz, der Weg zum Kurs, alles neu geladen; ein Doppelklick sendet einmal', async () => {
    const antwort = spaeter()
    const { api, client, gefragt, gerufen, hauptknopf, knopf, meldungen, ruhe, seite: dokument, text, ueberschrift } = await seite()
    const listen = [
      queryKeys.learning.werkstattAufgabeFor(KURS, id(1), null, 1),
      queryKeys.learning.kursuebersicht(1), queryKeys.courses.listFor('anbieter-a', 1), queryKeys.courses.metaFor('x', 1),
      queryKeys.learning.verwaltungFor(1, 'kurse', 1),
    ]
    for (const liste of listen) client.setQueryData(liste, {})
    const veraltet = () => listen.map((liste) => client.getQueryState(liste)?.isInvalidated)
    api.statt(freigebenWeg(), antwort.antwort)
    const los = knopf(JETZT)
    await act(async () => { los?.focus(); los?.click(); los?.click() })
    await ruhe()
    expect([hauptknopf(), knopf('Wird freigegeben …')?.disabled]).toEqual([['Wird freigegeben …'], true])
    expect(meldungen()).toEqual(['Wird freigegeben …'])
    expect(veraltet()).toEqual(listen.map(() => false))
    const geladen = gefragt(`GET ${SEITE}`)

    await antwort.kommt(Response.json({ nummer: 7, uebungen_bereit: true }))
    await ruhe()
    expect(api.geaendert().filter(({ weg }) => weg === freigebenWeg())).toEqual([{ weg: freigebenWeg(), body: {} }])
    expect(meldungen()).toEqual([ERFOLG])
    expect(hauptknopf()).toEqual([])
    expect(knopf(UEBUNGEN)).toBeUndefined()
    expect(text()).not.toContain('1 Änderung')
    expect(knopf('Zum Kurs')?.getAttribute('href')).toEndWith('/course/11111111-1111-4111-8111-111111111111')
    expect(veraltet()).toEqual(listen.map(() => true))
    expect(gefragt(`GET ${SEITE}`)).toBe(geladen + 1)
    expect(gerufen).toEqual(['freigegeben'])
    expect(dokument.activeElement).toBe(ueberschrift())
    expect(gefragt(VERGLEICHEN)).toBe(1)
  })

  test('überholt: nur noch „Neu vergleichen“, erst danach steht der Knopf wieder da', async () => {
    for (const [antwort, satz] of [
      [abgelehnt(409, 'freigabe_ueberholt'), 'Der Vergleich gilt nicht mehr.'], [abgelehnt(409, 'freigabe_abgelaufen'), ABGELAUFEN],
      [abgelehnt(404, 'freigabe_unbekannt'), 'Der Vergleich gilt nicht mehr.'],
    ] as Array<[() => Response, string]>) {
      const { api, druecken, gerufen, hauptknopf, knopf, meldungen, seite: dokument, ueberschrift } = await seite()
      api.statt(freigebenWeg(), antwort)
      await druecken(JETZT)
      expect(meldungen()).toEqual([satz])
      expect(hauptknopf()).toEqual([NEU])
      expect(knopf(JETZT)).toBeUndefined()
      expect(dokument.activeElement).toBe(ueberschrift())
      expect(gerufen).toEqual([])
      api.statt(VERGLEICHEN, als(vergleich({ freigabe_id: 'f2' }), 201))
      api.statt(freigebenWeg('f2'), freigegeben())
      await druecken(NEU)
      expect(hauptknopf()).toEqual([JETZT])
      await druecken(JETZT)
      expect(meldungen()).toEqual([ERFOLG])
      buehneAbbauen()
    }
  })

  test('lehnt LearnHouse ab, steht das da, und weiter geht es nur mit „Neu vergleichen“', async () => {
    const antwort = spaeter()
    const { api, client, druecken, gefragt, gerufen, hauptknopf, knopf, meldungen, ruhe, seite: dokument, standSetzen, ueberschrift } = await seite()
    client.setQueryData(['courses', 'x'], {})
    api.statt(freigebenWeg(), antwort.antwort)
    await act(async () => { knopf(JETZT)?.focus(); knopf(JETZT)?.click() })
    // Changed on the way: that it was refused says more.
    await standSetzen(mitZeile(zeile(1, { fassung: 2 })))
    await antwort.kommt(abgelehnt(422, 'learnhouse_abgelehnt')())
    await ruhe()
    expect([meldungen(), hauptknopf()]).toEqual([[`${ABGELEHNT} Es wurde nichts veröffentlicht.`], [NEU]])
    expect(dokument.activeElement).toBe(ueberschrift())
    expect([gerufen, client.getQueryState(['courses', 'x'])?.isInvalidated]).toEqual([[], false])
    await druecken(NEU)
    expect([meldungen(), hauptknopf(), gefragt(freigebenWeg())]).toEqual([[DA], [JETZT], 1])
  })

  test('auch nach einem offenen Ausgang; über den ersten Versuch sagt das nichts', async () => {
    const { api, druecken, hauptknopf, meldungen } = await seite()
    api.statt(freigebenWeg(), netzfehler, abgelehnt(422, 'learnhouse_abgelehnt'))
    await druecken(JETZT)
    await druecken(JETZT)
    expect([meldungen(), hauptknopf()]).toEqual([[`${ABGELEHNT}${ZEIGT_DER_NEUE}`], [NEU]])
  })

  test('ließ sich eine Aufgabe nicht nachrechnen, bleibt der Knopf', async () => {
    const { api, druecken, hauptknopf, knopf, meldungen, seite: dokument } = await seite()
    api.statt(freigebenWeg(), abgelehnt(503, 'pruefung_nicht_moeglich'), freigegeben())
    await druecken(JETZT)
    expect(meldungen()).toEqual([UNGEPRUEFT])
    expect(hauptknopf()).toEqual([JETZT])
    expect(dokument.activeElement).toBe(knopf(JETZT) ?? null)
    await druecken(JETZT)
    expect(meldungen()).toEqual([ERFOLG])
  })

  test('jede Antwort, die den Ausgang offen lässt: derselbe Knopf, dieselbe Freigabe', async () => {
    for (const antwort of [
      netzfehler, abgelehnt(503, 'werkstatt_nicht_erreichbar'), abgelehnt(502, 'werkstatt_antwort_ungueltig'), als({}, 500), als({ nummer: 7 }),
    ]) {
      const { api, druecken, gefragt, gerufen, hauptknopf, knopf, meldungen, seite: dokument } = await seite()
      api.statt(freigebenWeg(), antwort, freigegeben())
      await druecken(JETZT)
      expect(meldungen()).toEqual([UNSICHER])
      expect(hauptknopf()).toEqual([JETZT])
      expect(gerufen).toEqual([])
      expect(dokument.activeElement).toBe(knopf(JETZT) ?? null)
      await druecken(JETZT)
      expect(meldungen()).toEqual([ERFOLG])
      expect([gefragt(freigebenWeg()), gefragt(VERGLEICHEN)]).toEqual([2, 1])
      buehneAbbauen()
    }
  })

  test('ein offener Ausgang geht vor „Neu vergleichen“ und bleibt offen, was auch dazwischen kommt', async () => {
    const uhr = gestellteUhr()
    const { api, druecken, gefragt, hauptknopf, meldungen, standSetzen } = await seite()
    api.statt(
      freigebenWeg(), abgelehnt(503, 'werkstatt_nicht_erreichbar'), als({ detail: 'x' }, 401), abgelehnt(503, 'pruefung_nicht_moeglich'),
      als({ detail: 'x' }, 429), abgelehnt(503, 'pruefung_nicht_moeglich'), freigegeben(),
    )
    await druecken(JETZT)
    await standSetzen(mitZeile(zeile(1, { fassung: 2 })))
    await uhr.ablaufen()
    expect([meldungen(), hauptknopf()]).toEqual([[UNSICHER], [JETZT]])
    // Refused at the door, or before anything was written: about the attempt before, that says nothing.
    for (const satz of [
      `${UNSICHER} Ihre Anmeldung ist abgelaufen. Bitte melden Sie sich neu an.`, NOCH_OFFEN,
      `${UNSICHER} ${ZU_VIELE}`, NOCH_OFFEN,
    ]) {
      await druecken(JETZT)
      expect([meldungen(), hauptknopf()]).toEqual([[satz], [JETZT]])
    }
    await druecken(JETZT)
    expect(meldungen()).toEqual([ERFOLG])
    expect([gefragt(freigebenWeg()), gefragt(VERGLEICHEN)]).toEqual([6, 1])
  })

  test('überholt erst nach weiteren Versuchen: Der offene Ausgang ist nicht vergessen, auch wenn der Vergleich misslingt', async () => {
    for (const dazwischen of [abgelehnt(503, 'pruefung_nicht_moeglich'), als({ detail: 'x' }, 401), als({ detail: 'x' }, 429)]) {
      const { api, druecken, hauptknopf, meldungen } = await seite()
      api.statt(freigebenWeg(), netzfehler, dazwischen, abgelehnt(409, 'freigabe_ueberholt'))
      for (let versuch = 0; versuch < 3; versuch += 1) await druecken(JETZT)
      expect([meldungen(), hauptknopf()]).toEqual([[`Der Vergleich gilt nicht mehr.${ZEIGT_DER_NEUE}`], [NEU]])
      api.statt(VERGLEICHEN, netzfehler, als(vergleich({ freigabe_id: 'f2' }), 201))
      await druecken(NEU)
      expect([meldungen(), hauptknopf()]).toEqual([[`${OHNE_VERGLEICH}${ZEIGT_DER_NEUE}`], [NEU]])
      await druecken(NEU)
      expect([meldungen(), hauptknopf()]).toEqual([[DA], [JETZT]])
      // The new comparison has settled it.
      api.statt(freigebenWeg('f2'), abgelehnt(503, 'pruefung_nicht_moeglich'))
      await druecken(JETZT)
      expect(meldungen()).toEqual([UNGEPRUEFT])
      buehneAbbauen()
    }
  })

  test('bei offenem Ausgang gelten auch die Kurslisten und die Verwaltung als veraltet, sonst nicht', async () => {
    for (const [antwort, veraltet] of [[netzfehler, true], [abgelehnt(503, 'pruefung_nicht_moeglich'), false]] as const) {
      const { api, client, druecken } = await seite()
      const listen = [queryKeys.learning.kursuebersicht(1), queryKeys.courses.listFor('anbieter-a', 1), queryKeys.learning.verwaltungFor(1, 'kurse', 1)]
      for (const liste of listen) client.setQueryData(liste, {})
      api.statt(freigebenWeg(), antwort)
      await druecken(JETZT)
      expect(listen.map((liste) => client.getQueryState(liste)?.isInvalidated)).toEqual(listen.map(() => veraltet))
      buehneAbbauen()
    }
  })

  test('überholt nach einem offenen Ausgang: Erst der neue Vergleich sagt, ob es geklappt hat', async () => {
    for (const [code, satz] of [['freigabe_abgelaufen', ABGELAUFEN], ['freigabe_ueberholt', 'Der Vergleich gilt nicht mehr.']] as const) {
      const { api, druecken, hauptknopf, meldungen } = await seite()
      api.statt(freigebenWeg(), netzfehler, abgelehnt(409, code))
      await druecken(JETZT)
      expect(meldungen()).toEqual([UNSICHER])
      await druecken(JETZT)
      expect(meldungen()).toEqual([`${satz}${ZEIGT_DER_NEUE}`])
      expect(hauptknopf()).toEqual([NEU])
      api.statt(VERGLEICHEN, als(vergleich({ ...nichtsNeues, freigabe_id: 'f2' }), 201))
      await druecken(NEU)
      expect(meldungen()).toEqual(['Seit der letzten Freigabe hat sich nichts geändert.'])
      buehneAbbauen()
    }
  })

  test('eine Antwort nach dem Schließen meldet nichts, der Kurs wird trotzdem neu geladen', async () => {
    const antwort = spaeter()
    const { api, client, gerufen, knopf, oeffnen, ruhe, text } = await seite()
    client.setQueryData(['courses', 'x'], {})
    api.statt(freigebenWeg(), antwort.antwort)
    await act(async () => knopf(JETZT)?.click())
    await oeffnen(false)
    await antwort.kommt(Response.json({ nummer: 7, uebungen_bereit: true }))
    await ruhe()
    expect(gerufen).toEqual([])
    expect(text()).toBe('Zu')
    expect(client.getQueryState(['courses', 'x'])?.isInvalidated).toBe(true)
  })
})

describe('Ein Vergleich, der nicht mehr gilt', () => {
  test('nach Ablauf der Frist', async () => {
    const uhr = gestellteUhr()
    const { gefragt, hauptknopf, knopf, meldungen, seite: dokument } = await seite()
    expect(uhr.gestellt()).toBe(1)
    expect(hauptknopf()).toEqual([JETZT])
    await act(async () => knopf(JETZT)?.focus())
    await uhr.ablaufen()
    expect([meldungen(), hauptknopf()]).toEqual([[ABGELAUFEN], [NEU]])
    // Nobody pressed anything: the keyboard stays where it was.
    expect(dokument.activeElement).toBe(knopf(NEU) ?? null)
    expect(gefragt(VERGLEICHEN)).toBe(1)
  })

  test('sobald der Kurs ein anderer ist; Zustandszeichen allein zählen nicht', async () => {
    for (const neu of [
      { ...stand, titel: 'Kurs B' }, { ...stand, fach: 'terminal' as const }, mitZeile(zeile(1, { fassung: 2 })), mitZeile(zeile(5)),
      { ...stand, kapitel: [...stand.kapitel].reverse() }, { ...stand, kapitel: [{ ...stand.kapitel[0], titel: 'Anders' }, stand.kapitel[1]] },
    ]) {
      const { hauptknopf, meldungen, standSetzen } = await seite()
      await standSetzen({ ...mitZeile(zeile(1, { zustand: 'hinweis' })), quellen_bereit: false })
      expect([meldungen(), hauptknopf()]).toEqual([[DA], [JETZT]])
      await standSetzen(neu)
      expect([meldungen(), hauptknopf()]).toEqual([[GEAENDERT], [NEU]])
      // Back again: the button does not change under a hand that is about to press it.
      await standSetzen(stand)
      expect(hauptknopf()).toEqual([NEU])
      buehneAbbauen()
    }
  })

  test('auch, wenn er sich ändert, während der Vergleich unterwegs ist', async () => {
    const antwort = spaeter()
    const { hauptknopf, standSetzen } = await seite({ daten: antwort.antwort })
    await standSetzen(mitZeile(zeile(1, { fassung: 2 })))
    await antwort.kommt(Response.json(vergleich(), { status: 201 }))
    expect(hauptknopf()).toEqual([NEU])
  })

  test('auch ein blockierter lässt sich dann neu holen', async () => {
    const { api, druecken, hauptknopf, meldungen, standSetzen } = await seite({ daten: vergleich({ freigebbar: false, blockiert: true }) })
    await standSetzen(mitZeile(zeile(1, { fassung: 2 })))
    expect([meldungen(), hauptknopf()]).toEqual([[GEAENDERT], [NEU]])
    api.statt(VERGLEICHEN, als(vergleich({ freigabe_id: 'f2' }), 201))
    await druecken(NEU)
    expect([meldungen(), hauptknopf()]).toEqual([[DA], [JETZT]])
  })
})

describe('Übungen nachziehen', () => {
  test('nach der Freigabe: sie fehlen, das Nachziehen misslingt und gelingt dann', async () => {
    const { api, druecken, gefragt, knopf, meldungen, seite: dokument, ueberschrift } = await seite()
    api.statt(freigebenWeg(), freigegeben(false))
    api.statt(NACHZIEHEN, abgelehnt(503, 'werkstatt_nicht_erreichbar'), als({ uebungen_bereit: false }), als({ uebungen_bereit: true }))
    await druecken(JETZT)
    expect(meldungen()).toEqual([`${ERFOLG}Die Übungen dazu fehlen noch.`])
    for (let versuch = 0; versuch < 2; versuch += 1) {
      await druecken(UEBUNGEN)
      expect(meldungen()).toEqual([`${ERFOLG}${NICHT_NACHGEZOGEN} Der Kurs selbst ist freigegeben.`])
      expect(dokument.activeElement).toBe(knopf(UEBUNGEN) ?? null)
    }
    await druecken(UEBUNGEN)
    expect(meldungen()).toEqual([`${ERFOLG}Die Übungen sind jetzt da.`])
    expect(knopf(UEBUNGEN)).toBeUndefined()
    expect(knopf('Zum Kurs')).toBeDefined()
    expect(dokument.activeElement).toBe(ueberschrift())
    expect(gefragt(NACHZIEHEN)).toBe(3)
  })

  test('aus einer früheren Freigabe: Misslingt es, heißt der Kurs nicht freigegeben; vorgelesen wird immer am selben Ort', async () => {
    const antwort = spaeter()
    const { druecken, meldungen, nurVorgelesen, seite: dokument } = await seite({
      daten: antwort.antwort, vorbereiten: (api) => api.statt(NACHZIEHEN, abgelehnt(503, 'werkstatt_nicht_erreichbar')),
    })
    const orte = () => Array.from(dokument.querySelectorAll('[role="status"]'))
    const anfangs = orte()
    expect(anfangs).toHaveLength(2)
    await antwort.kommt(Response.json(vergleich({ uebungen_fehlen: true }), { status: 201 }))
    expect([meldungen(), nurVorgelesen()]).toEqual([['Die Übungen dazu fehlen noch.', DA], [DA]])
    await druecken(UEBUNGEN)
    expect(meldungen()).toEqual([NICHT_NACHGEZOGEN, DA])
    await druecken(JETZT)
    expect(meldungen()).toEqual([ERFOLG])
    expect(orte().every((ort, stelle) => ort === anfangs[stelle])).toBe(true)
  })

  test('auch später noch, wenn der Vergleich es sagt; ein Doppelklick sendet einmal', async () => {
    const antwort = spaeter()
    const { gefragt, knopf, meldungen, ruhe } = await seite({
      daten: vergleich({ ...nichtsNeues, uebungen_fehlen: true }), vorbereiten: (api) => api.statt(NACHZIEHEN, antwort.antwort),
    })
    const NICHTS = 'Seit der letzten Freigabe hat sich nichts geändert.'
    expect(meldungen()).toEqual(['Die Übungen dazu fehlen noch.', NICHTS])
    const los = knopf(UEBUNGEN)
    await act(async () => { los?.click(); los?.click() })
    expect(knopf('Übungen werden nachgezogen …')?.disabled).toBe(true)
    await antwort.kommt(Response.json({ uebungen_bereit: true }))
    await ruhe()
    expect(meldungen()).toEqual(['Die Übungen sind jetzt da.', NICHTS])
    expect(gefragt(NACHZIEHEN)).toBe(1)
  })
})

// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, test } from 'bun:test'
import { act, createRef, useState } from 'react'
import { environmentManager } from '@tanstack/react-query'

import '@/tests/navigation'
import { dienst } from '@/tests/verwaltungsdienst'
import { A, ABGEMELDET, B, buehne, buehneAbbauen } from '@/tests/kontobuehne'
import type { UseSessionReturn } from '@components/Contexts/AuthContext'
import type { Aenderung, Nachricht, Runde, Treffer, Verlauf } from '@/services/learning/gespraech'
import { WERKSTATT_WEG } from '@/services/learning/werkstatt'
import Gespraech, { type GespraechProps } from './Gespraech'

const KURS = 'course_11111111-1111-4111-8111-111111111111'
const ANDERER = 'course_33333333-3333-4333-8333-333333333333'
const WEG = `kurse/${KURS}/werkstatt/gespraech`
const SENDEN = `POST ${WEG}/nachrichten`
const T3 = '22222222-2222-4222-8222-000000000003'
const T4 = '22222222-2222-4222-8222-000000000004'
const FORT = '22222222-2222-4222-8222-000000000009'
const GEWAEHLT = { taskId: T3, nummer: 3, titel: 'Wendepunkt' }

const created_at = '2026-12-29T20:00:00Z'
const runde = (mehr: Partial<Runde> = {}): Runde => ({ id: 'r1', state: 'fertig', fehler: null, weiter_ab: null, aenderungen: [], ...mehr })
const mensch = (mehr: Partial<Extract<Nachricht, { art: 'mensch' }>> = {}): Nachricht =>
  ({ id: 'm1', art: 'mensch', text: 'Aufgabe 3 ist zu leicht', created_at, task_id: T3, bilder: [], runde: runde(), ...mehr })
const agent = (text: string, id = 'a1'): Nachricht => ({ id, art: 'agent', text, created_at })
const treffer = (nummer: number, mehr: Partial<Treffer> = {}): Treffer => ({
  nummer, titel: `Parabel ${nummer}`, urheber: 'Jemand', lizenz: 'CC BY-SA 4.0', seite: `https://commons.wikimedia.org/wiki/File:P${nummer}.png`,
  vorschau_url: `https://upload.wikimedia.org/p${nummer}.png`, ...mehr,
})
const auswahl = (mehr: Partial<Extract<Nachricht, { art: 'bildauswahl' }>> = {}): Nachricht =>
  ({ id: 'w1', art: 'bildauswahl', created_at, task_id: T3, gewaehlt: null, treffer: [treffer(1), treffer(2)], ...mehr })
const offen = (mehr: Partial<NonNullable<Verlauf['runde']>> = {}): NonNullable<Verlauf['runde']> =>
  ({ id: 'r1', state: 'laeuft', text: '', schritt: null, stopp: false, wartende: 0, ...mehr })

const angenommen = () => Response.json({ runde_id: 'r9' }, { status: 201 })
const abgelehnt = (status: number, code: string) => () => Response.json({ detail: { code } }, { status })
const netzfehler = () => { throw new TypeError('Failed to fetch') }
const hochgeladen = (nummer: number) => () => Response.json(
  { url: `https://lernen.example.invalid/lernsequenz-medien/bild-${nummer}.png`, width: 6, height: 4, beleg: `beleg-${nummer}` }, { status: 201 },
)

// Loaded before there is a page, the library takes this for a server and would never ask again by itself.
environmentManager.setIsServer(() => false)
const echt = { setInterval: globalThis.setInterval, clearInterval: globalThis.clearInterval }
const uhr = new Map<unknown, () => void>()

afterEach(() => {
  buehneAbbauen()
  Object.assign(globalThis, echt)
  uhr.clear()
})

async function seite({ nachrichten = [], stand = {}, angaben = {}, vorher, vorbereiten, sitzung = A }: {
  nachrichten?: Nachricht[]
  stand?: Partial<Verlauf>
  angaben?: Partial<GespraechProps>
  /** Runs when there is a window, but nothing on it yet. */
  vorher?: () => void
  vorbereiten?: (_api: ReturnType<typeof dienst>) => void
  sitzung?: UseSessionReturn
} = {}) {
  const api = dienst()
  let version = 0
  const stellen = (neue: Nachricht[], mehr: Partial<Verlauf> = {}) => {
    version += 1
    const lauf = { agent: { zustand: 'bereit', weiter_ab: null }, runde: null, version: `v${version}`, ...mehr }
    api.statt(`GET ${WEG}`, () => Response.json({ aeltere: false, ...lauf, nachrichten: neue }))
    api.statt(`GET ${WEG}/lauf`, () => Response.json(lauf))
  }
  stellen(nachrichten, stand)
  api.statt(SENDEN, angenommen)
  vorbereiten?.(api)

  globalThis.setInterval = ((arbeit: () => void) => {
    const nummer = echt.setInterval(() => undefined, 1_000_000)
    uhr.set(nummer, arbeit)
    return nummer
  }) as typeof setInterval
  globalThis.clearInterval = ((nummer: Parameters<typeof clearInterval>[0]) => {
    uhr.delete(nummer)
    echt.clearInterval(nummer)
  }) as typeof clearInterval

  const gerufen: Array<[string, number | null]> = []
  let kursWaehlen: ((_courseUuid: string) => void) | undefined
  let aufgabeWaehlen: ((_aufgabe: GespraechProps['gewaehlt']) => void) | undefined
  function Probe() {
    const [courseUuid, setCourseUuid] = useState(KURS)
    const [gewaehlt, setGewaehlt] = useState<GespraechProps['gewaehlt']>(GEWAEHLT)
    kursWaehlen = setCourseUuid
    aufgabeWaehlen = setGewaehlt
    return (
      <Gespraech
        courseUuid={courseUuid}
        gewaehlt={gewaehlt}
        kopf={createRef()}
        math={false}
        nummern={new Map([[T3, 3], [T4, 4]])}
        onNeues={() => undefined}
        onAufgabe={(taskId, fassung) => { gerufen.push([taskId, fassung]) }}
        {...angaben}
      />
    )
  }
  const b = await buehne(
    <Probe />,
    (url, von, init) => api.antworten(url, von, init),
  )
  vorher?.()
  await b.zeigen(sitzung)

  const dokument = b.seite
  const takt = async () => {
    await act(async () => { Array.from(uhr.values()).forEach((arbeit) => arbeit()) })
    await b.ruhe()
  }
  const ereignis = (ziel: Element | null | undefined, art: string, mehr: object) => act(async () => {
    const neu = new window.Event(art, { bubbles: true, cancelable: true })
    for (const [name, value] of Object.entries(mehr)) Object.defineProperty(neu, name, { value })
    ziel?.dispatchEvent(neu)
  })
  return {
    ...b, api, gerufen, takt, stellen,
    /** The same page goes on with another course. */
    kursWechseln: async (courseUuid: string) => { await act(async () => kursWaehlen?.(courseUuid)); await b.ruhe() },
    /** As by a click in the outline. */
    waehlen: async (aufgabe: GespraechProps['gewaehlt']) => { await act(async () => aufgabeWaehlen?.(aufgabe)); await b.ruhe() },
    /** What is on the page the next time it asks. */
    weiter: async (neue: Nachricht[], mehr?: Partial<Verlauf>) => { stellen(neue, mehr); await takt() },
    wert: () => b.feld()?.value,
    knoepfe: (name: string) => Array.from(dokument.querySelectorAll<HTMLButtonElement>('button')).filter((k) => k.textContent?.trim() === name),
    /** Two clicks before the page has had time for anything. */
    doppelt: async (knopf: HTMLElement | undefined) => {
      await act(async () => { knopf?.click(); knopf?.click() })
      await b.ruhe()
    },
    eingabetaste: async (mehr: object = {}) => {
      await ereignis(b.feld(), 'keydown', { key: 'Enter', ...mehr })
      await b.ruhe()
    },
    ereignis: async (ziel: Element | null | undefined, art: string, mehr: object) => { await ereignis(ziel, art, mehr); await b.ruhe() },
    dateien: async (...namen: string[]) => {
      const eingang = dokument.querySelector('input[type="file"]')
      if (eingang) Object.defineProperty(eingang, 'files', { configurable: true, value: namen.map((name) => new File(['x'], name, { type: 'image/png' })) })
      await ereignis(eingang, 'change', {})
      await b.ruhe()
    },
    haken: () => dokument.querySelector<HTMLInputElement>('input[type="checkbox"]'),
    gesendet: (weg = SENDEN) => api.aufrufe.filter((aufruf) => aufruf.weg === weg).map(({ body }) => body as Record<string, unknown>),
    ansage: () => dokument.querySelector('[data-testid="neues"]')?.textContent,
    gesendetAnsage: () => dokument.querySelector('[data-testid="gesendet"]')?.textContent,
    zustandAnsage: () => dokument.querySelector('[data-testid="zustand-ansage"]')?.textContent,
  }
}

/** An answer that comes when the test says so. */
function spaeter() {
  let antworten: ((_antwort: Response) => void) | undefined
  let scheitern: (() => void) | undefined
  const weg = () => new Promise<Response>((ja, nein) => { antworten = ja; scheitern = () => nein(new TypeError('Failed to fetch')) })
  return { weg, antworten: (antwort: Response) => act(async () => antworten?.(antwort)), scheitern: () => act(async () => scheitern?.()) }
}

/** The history with a height; like a browser it scrolls no further than to its end. */
function kastenMitHoehe(dokument: Document, hoehe: number) {
  const kasten = dokument.querySelector('[aria-label="Verlauf"]') as HTMLElement
  const mass = { hoehe, oben: 0 }
  Object.defineProperty(kasten, 'scrollHeight', { configurable: true, get: () => mass.hoehe })
  Object.defineProperty(kasten, 'clientHeight', { configurable: true, value: 300 })
  Object.defineProperty(kasten, 'scrollTop', {
    configurable: true, get: () => mass.oben, set: (neu: number) => { mass.oben = Math.max(0, Math.min(neu, mass.hoehe - 300)) },
  })
  return { kasten, mass }
}

describe('Statuszeile', () => {
  test('jeder Zustand hat seinen Text und sein Zeichen', async () => {
    const heute = new Date()
    heute.setHours(23, 58, 0, 0)
    const { seite: dokument, weiter } = await seite()
    const faelle: Array<[Partial<Verlauf>, string]> = [
      [{}, 'Bereit'],
      [{ runde: offen({ schritt: 'Liest den Kurs' }) }, 'Arbeitet: Liest den Kurs'],
      [{ runde: offen() }, 'Arbeitet'],
      [{ runde: offen({ schritt: 'Liest den Kurs', stopp: true }) }, 'Wird gestoppt …'],
      [{ runde: offen({ state: 'wartet' }) }, 'Wartet'],
      [{ agent: { zustand: 'pc_aus', weiter_ab: null }, runde: offen() }, 'PC nicht erreichbar – Kurs ansehen geht weiter'],
      [{ agent: { zustand: 'tagesmenge', weiter_ab: heute.toISOString() }, runde: offen({ state: 'wartet' }) }, 'Tagesmenge erreicht, weiter ab 23:58 Uhr'],
      [{ agent: { zustand: 'tagesmenge', weiter_ab: null } }, 'Tagesmenge erreicht'],
      [{ agent: { zustand: 'angehalten', weiter_ab: null } }, 'Der Agent ist gerade angehalten'],
      [{ agent: { zustand: 'angehalten', weiter_ab: heute.toISOString() }, runde: offen({ state: 'wartet' }) }, 'Der Agent ist gerade angehalten, nächster Versuch ab 23:58 Uhr'],
      [{ agent: { zustand: 'angehalten', weiter_ab: 'unlesbar' } }, 'Der Agent ist gerade angehalten'],
    ]
    for (const [stand, satz] of faelle) {
      await weiter([], stand)
      const zeile = dokument.querySelector('[data-testid="agent-zustand"]')
      expect(zeile?.textContent).toBe(satz)
      expect(zeile?.querySelector('svg')?.getAttribute('aria-hidden')).toBe('true')
    }
  })

  test('„Stoppen“ gibt es, solange gearbeitet und nicht schon gestoppt wird', async () => {
    const { api, druecken, gesendet, knopf, seite: dokument, stellen, text, weiter } = await seite()
    api.statt(`POST ${WEG}/runden/r1/stopp`, () => Response.json({}))
    expect(knopf('Stoppen')).toBeUndefined()
    await weiter([], { runde: offen({ schritt: 'Liest den Kurs' }) })
    stellen([], { runde: offen({ stopp: true }) })
    await druecken('Stoppen')
    expect(gesendet(`POST ${WEG}/runden/r1/stopp`).length).toBe(1)
    expect(text()).toContain('Wird gestoppt …')
    expect(knopf('Stoppen')).toBeUndefined()
    // Its button is gone, and the keyboard goes on at the heading.
    expect(dokument.activeElement?.id).toBe('kursseite-gespraech')
  })

  test('der Zustand mit „Stoppen“ steht zwischen Verlauf und Feld, im Bild wie für die Tastatur', async () => {
    const reihenfolge = (dokument: Document, wahl: string) => Array.from(dokument.querySelectorAll(wahl))
      .map((teil) => teil.getAttribute('data-testid') ?? teil.getAttribute('aria-label') ?? teil.textContent?.trim())
    const { seite: dokument } = await seite({ stand: { runde: offen({ schritt: 'Liest den Kurs' }) } })
    expect(reihenfolge(dokument, '[role="region"], [data-testid="agent-zustand"], textarea'))
      .toEqual(['Verlauf', 'agent-zustand', 'Nachricht an den Kurs-Agenten'])
    expect(reihenfolge(dokument, '[role="region"], button, textarea')).toEqual([
      'Verlauf leeren', 'Verlauf', 'Stoppen', 'Zum ganzen Kurs', 'Nachricht an den Kurs-Agenten', 'Bild anhängen', 'Senden',
    ])
    expect(dokument.querySelector('section > header')?.contains(dokument.querySelector('[data-testid="agent-zustand"]'))).toBe(false)
  })

  test('die Spalte endet beim Laden in jeder Anordnung über dem Abzeichen am unteren Rand', async () => {
    const { seite: dokument } = await seite()
    const klassen = Array.from(dokument.querySelector('section')?.classList ?? [])
    const rem = (muster: RegExp) => Number(klassen.map((klasse) => muster.exec(klasse)?.[1]).find(Boolean)) * 16
    const mindestens = rem(/^min-h-\[([\d.]+)rem\]$/)
    // Where the column begins, as measured in the browser; the badge takes the last 68 px.
    for (const { fenster, oben, abzug } of [
      { fenster: 900, oben: 223, abzug: rem(/^xl:h-\[calc\(100dvh-([\d.]+)rem\)\]$/) },
      { fenster: 800, oben: 291, abzug: rem(/^lg:h-\[calc\(100dvh-([\d.]+)rem\)\]$/) },
      { fenster: 844, oben: 323, abzug: rem(/^h-\[calc\(100dvh-([\d.]+)rem\)\]$/) },
    ]) expect(oben + Math.max(fenster - abzug, mindestens)).toBeLessThanOrEqual(fenster - 68)
  })

  test('auch mit Bildern und einem Fehler rollt nur, was dazugehört; Zustand, Häkchen, Feld und „Senden“ bleiben stehen', async () => {
    const { api, dateien, druecken, haken, knopf, seite: dokument, tippen } = await seite()
    api.statt(`POST ${WEG}/bilder`, hochgeladen(1), hochgeladen(2), hochgeladen(3))
    api.statt(SENDEN, abgelehnt(409, 'zu_viele_wartend'))
    await dateien('a.png', 'b.png', 'c.png')
    await tippen('Bitte einbauen')
    await act(async () => haken()?.click())
    await druecken('Senden')
    const rollt = (teil: Element | null | undefined) => (teil ? teil.closest('form .overflow-y-auto:not(textarea)') !== null : undefined)
    expect(dokument.querySelectorAll('form li').length).toBe(3)
    expect(Array.from(dokument.querySelectorAll('form li, form [role="alert"]')).map(rollt)).toEqual([true, true, true, true])
    expect([dokument.querySelector('[data-testid="agent-zustand"]'), haken(), knopf('Senden')].map(rollt)).toEqual([false, false, false])
    // The history is what gives way first, all of it if need be.
    expect(dokument.querySelector('[role="region"]')?.classList.contains('min-h-0')).toBe(true)
  })

  test('der PC ist weg und es wird gestoppt: beides wird einmal angesagt, Schritte nicht', async () => {
    const { seite: dokument, weiter, zustandAnsage } = await seite({ stand: { runde: offen({ schritt: 'Liest den Kurs' }) } })
    expect(zustandAnsage()).toBe('')
    await weiter([], { runde: offen({ schritt: 'Prüft den Code' }) })
    expect(zustandAnsage()).toBe('')
    await weiter([], { runde: offen({ stopp: true }) })
    expect(zustandAnsage()).toBe('Wird gestoppt …')
    const stelle = dokument.querySelector('[data-testid="zustand-ansage"]')
    let aenderungen = 0
    const beobachter = new MutationObserver((neue) => { aenderungen += neue.length })
    beobachter.observe(stelle as Element, { childList: true, characterData: true, subtree: true })
    const weg = { agent: { zustand: 'pc_aus' as const, weiter_ab: null } }
    await weiter([], weg)
    expect(zustandAnsage()).toBe('PC nicht erreichbar – Kurs ansehen geht weiter')
    const nachDerAnsage = aenderungen
    expect(nachDerAnsage).toBeGreaterThan(0)
    await weiter([agent('Neu')], weg)
    expect(aenderungen).toBe(nachDerAnsage)
    beobachter.disconnect()
    await weiter([])
    expect(zustandAnsage()).toBe('')
  })

  test('senden geht in jedem Zustand', async () => {
    const { druecken, gesendet, tippen, weiter } = await seite()
    for (const zustand of ['pc_aus', 'tagesmenge', 'angehalten', 'bereit'] as const) {
      await weiter([], { agent: { zustand, weiter_ab: null }, runde: offen() })
      await tippen(`Bitte ${zustand}`)
      await druecken('Senden')
    }
    expect(gesendet().map((nachricht) => nachricht.text)).toEqual(['Bitte pc_aus', 'Bitte tagesmenge', 'Bitte angehalten', 'Bitte bereit'])
  })
})

describe('Verlauf', () => {
  test('Text bleibt Text, auch Umbrüche: kein HTML, kein Markdown, keine Adresse zum Anklicken', async () => {
    const roh = '<script>alert(1)</script> [x](http://boese.example.invalid)\n**fett** https://boese.example.invalid'
    for (const math of [false, true]) {
      const { seite: dokument } = await seite({ nachrichten: [mensch({ text: roh }), agent(roh)], angaben: { math }, stand: { runde: offen({ text: roh }) } })
      const stellen = Array.from(dokument.querySelectorAll('.whitespace-pre-wrap')).filter((stelle) => stelle.textContent === roh)
      expect(stellen.length).toBe(3)
      expect(dokument.querySelector('script, li a, strong')).toBeNull()
      buehneAbbauen()
    }
  })

  test('Formeln nur in Mathe-Kursen, und auch sie lassen weder HTML noch Verweise durch', async () => {
    const boese = 'Sei $x^2$. $\\href{https://boese.example.invalid}{x}$ $\\text{<img src=x>}$ $\\includegraphics{https://boese.example.invalid/x.png}$ $\\url{https://boese.example.invalid}$'
    const mathe = await seite({ nachrichten: [agent(boese)], angaben: { math: true } })
    expect(mathe.seite.querySelector('.katex')).not.toBeNull()
    expect(mathe.seite.querySelector('li a, li img, li script, li [href], li [src]')).toBeNull()
    buehneAbbauen()
    const andere = await seite({ nachrichten: [agent(boese)] })
    expect(andere.seite.querySelector('.katex')).toBeNull()
    expect(andere.text()).toContain(boese)
  })

  test('eine Formel wird nicht beliebig groß, und was übersteht, wird abgeschnitten', async () => {
    const { seite: dokument, text } = await seite({ nachrichten: [agent('$\\rule{500em}{500em}$ $\\frac{1}{2}$ $\\frac{1}{$')], angaben: { math: true } })
    expect(dokument.querySelector('li .katex-rule')?.getAttribute('style')).toContain('10em')
    expect(dokument.querySelector('li')?.innerHTML.replace(/<annotation.*?<\/annotation>/g, '').replace(/<span class="sr-only">.*?<\/span>/g, '')).not.toContain('500em')
    expect(dokument.querySelector('li .whitespace-pre-wrap')?.classList.contains('overflow-clip')).toBe(true)
    expect(text()).toContain('$\\frac{1}{$')
    // The title of the task above the field as well.
    expect(dokument.querySelector('form p[dir="auto"]')?.classList.contains('overflow-clip')).toBe(true)
  })

  test('„Noch einmal“ genau nach Stopp, Abbruch und Fehler, mit dem Satz dazu', async () => {
    const { knoepfe, text, weiter } = await seite()
    const faelle: Array<[Partial<Runde>, string | null]> = [
      [{ state: 'wartet' }, null], [{ state: 'laeuft' }, null], [{ state: 'fertig' }, null],
      [{ state: 'gestoppt' }, 'Gestoppt.'],
      [{ state: 'abgebrochen' }, 'Die Verbindung zum Rechner ist abgebrochen. Was gespeichert ist, bleibt.'],
      [{ state: 'fehler', fehler: 'zu_alt' }, 'Die Nachricht hat zu lange gewartet und wurde nicht ausgeführt.'],
    ]
    for (const [stand, satz] of faelle) {
      await weiter([mensch({ runde: runde(stand) })])
      expect(knoepfe('Noch einmal').length).toBe(satz ? 1 : 0)
      if (satz) expect(text()).toContain(satz)
    }
  })

  test('„Noch einmal“ geht einmal hinaus, auch bei zwei Klicks; nach einem Fehlschlag geht es wieder', async () => {
    const nochmal = `POST ${WEG}/runden/r1/nochmal`
    const { api, doppelt, gesendet, knoepfe, text, weiter } = await seite({ nachrichten: [mensch({ runde: runde({ state: 'gestoppt' }) })] })
    api.statt(nochmal, netzfehler, angenommen)
    await doppelt(knoepfe('Noch einmal')[0])
    expect(gesendet(nochmal).length).toBe(1)
    expect(text()).toContain(WERKSTATT_WEG)
    expect(knoepfe('Noch einmal')[0].disabled).toBe(false)

    await doppelt(knoepfe('Noch einmal')[0])
    // Accepted, but the page has not heard of the new round: the next click would be one too many.
    await doppelt(knoepfe('Noch einmal')[0])
    expect(gesendet(nochmal).length).toBe(2)

    await weiter([mensch({ runde: runde({ id: 'r2', state: 'fehler' }) })])
    expect(knoepfe('Noch einmal')[0].disabled).toBe(false)
  })

  test('„Zurücknehmen“ beendet genau die wartende Nachricht, „Stoppen“ weiter die laufende', async () => {
    const stopp = (id: string) => `POST ${WEG}/runden/${id}/stopp`
    const laufende = mensch({ runde: runde({ state: 'laeuft' }) })
    const zweite = (state: Runde['state']) => mensch({ id: 'm2', text: 'Lösche Aufgabe 3', runde: runde({ id: 'r2', state }) })
    const stand = { runde: offen({ schritt: 'Liest den Kurs', wartende: 1 }) }
    const { api, doppelt, druecken, gesendet, knoepfe, seite: dokument, stellen, text } = await seite({ nachrichten: [laufende, zweite('wartet')], stand })
    for (const id of ['r1', 'r2']) api.statt(stopp(id), () => Response.json({}))
    expect(knoepfe('Zurücknehmen').length).toBe(1)

    stellen([laufende, zweite('gestoppt')], stand)
    await doppelt(knoepfe('Zurücknehmen')[0])
    expect(gesendet(stopp('r2')).length).toBe(1)
    expect(gesendet(stopp('r1')).length).toBe(0)
    expect(dokument.querySelector('[data-testid="agent-zustand"]')?.textContent).toBe('Arbeitet: Liest den Kurs')
    expect(text()).toContain('Gestoppt.')
    expect(knoepfe('Zurücknehmen').length).toBe(0)
    expect(knoepfe('Noch einmal').map((knopf) => knopf.disabled)).toEqual([false])

    await druecken('Stoppen')
    expect([gesendet(stopp('r1')).length, gesendet(stopp('r2')).length]).toEqual([1, 1])
  })

  test('Zurücknehmen geht auch, wenn der PC aus ist, und nach einem Fehlschlag noch einmal', async () => {
    const { api, druecken, knoepfe, text } = await seite({
      nachrichten: [mensch({ runde: runde({ state: 'wartet' }) })],
      stand: { agent: { zustand: 'pc_aus', weiter_ab: null }, runde: offen({ state: 'wartet' }) },
    })
    api.statt(`POST ${WEG}/runden/r1/stopp`, netzfehler)
    await druecken('Zurücknehmen')
    expect(text()).toContain(WERKSTATT_WEG)
    expect(knoepfe('Zurücknehmen')[0].disabled).toBe(false)
  })

  test('gespeicherte Änderungen: mit Aufgabe ein Knopf, die Nummer von heute, ohne sie keine', async () => {
    const zeilen: Array<[Aenderung, string]> = [
      [{ art: 'fassung', task_id: T4, fassung: 4 }, 'Aufgabe 4 · Fassung 4'],
      [{ art: 'fassung', task_id: FORT, fassung: 2 }, 'Aufgabe · Fassung 2'],
      [{ art: 'geloescht', task_id: FORT, fassung: null }, 'Aufgabe gelöscht'],
      [{ art: 'geloescht', task_id: T3, fassung: null }, 'Aufgabe 3 gelöscht'],
      [{ art: 'angelegt', task_id: T4, fassung: null }, 'Neue Aufgabe 4'],
      [{ art: 'angelegt', task_id: FORT, fassung: null }, 'Neue Aufgabe'],
      [{ art: 'zurueckgeholt', task_id: T3, fassung: null }, 'Aufgabe 3 zurückgeholt'],
      [{ art: 'reihenfolge', task_id: null, fassung: null }, 'Reihenfolge geändert'],
      [{ art: 'titel', task_id: null, fassung: null }, 'Titel geändert'],
    ]
    const { druecken, gerufen, seite: dokument } = await seite({
      nachrichten: [mensch({ runde: runde({ state: 'abgebrochen', aenderungen: zeilen.map(([aenderung]) => aenderung) }) })],
    })
    const liste = Array.from(dokument.querySelectorAll('[aria-label="Gespeicherte Änderungen"] > li'))
    expect(liste.map((zeile) => zeile.textContent)).toEqual(zeilen.map(([, satz]) => satz))
    expect(liste.map((zeile) => zeile.querySelector('button') !== null)).toEqual(zeilen.map(([{ task_id }]) => task_id !== null))
    await druecken('Aufgabe 4 · Fassung 4')
    await druecken('Neue Aufgabe 4')
    expect(gerufen).toEqual([[T4, 4], [T4, null]])
  })

  test('eine Nachricht nennt ihre Aufgabe mit der Nummer von heute; ohne sie keine, und ohne Aufgabe nichts', async () => {
    const { seite: dokument } = await seite({ nachrichten: [
      mensch({ id: 'm1', task_id: T4 }), mensch({ id: 'm2', task_id: FORT }), mensch({ id: 'm3', task_id: null }),
    ] })
    const zeilen = Array.from(dokument.querySelectorAll('[aria-label="Verlauf"] ol > li')).map((zeile) => /Zu (einer )?Aufgabe( \d+)?/.exec(zeile.textContent ?? '')?.[0])
    expect(zeilen).toEqual(['Zu Aufgabe 4', 'Zu einer Aufgabe', undefined])
  })

  test('eine ausformulierte Aufgabe ist ein Knopf, eine gescheiterte ein Satz mit Grund', async () => {
    const fertig = (id: string, task_id: string | null, fassung: number | null, fehler: string | null): Nachricht =>
      ({ id, art: 'ausformuliert', created_at, task_id, fassung, fehler })
    const { druecken, gerufen, knopf, text } = await seite({
      nachrichten: [fertig('f1', T4, 1, null), fertig('f2', T3, null, 'konflikt'), fertig('f3', FORT, null, 'aufgabe_geloescht')],
    })
    await druecken('Aufgabe 4 ist ausformuliert')
    expect(gerufen).toEqual([[T4, 1]])
    expect(text()).toContain('Aufgabe 3 ließ sich nicht ausformulieren')
    expect(text()).toContain('Die Aufgabe wurde inzwischen geändert.')
    expect(text()).toContain('Eine Aufgabe ließ sich nicht ausformulieren')
    expect(knopf('Aufgabe 3 ließ sich nicht ausformulieren')).toBeUndefined()
  })

  test('Bilder einer Nachricht kommen nur aus der Ablage der Lernbilder, ohne Herkunft der Seite', async () => {
    const ablage = 'https://lernen.example.invalid/lernsequenz-medien/bild-1.png'
    const { seite: dokument, text } = await seite({
      nachrichten: [mensch({ text: '', bilder: [
        { url: ablage, titel: 'Skizze' }, { url: 'https://boese.example.invalid/zaehler.png', titel: 'Fremd' }, { url: 'javascript:alert(1)', titel: 'Kein Bild' },
      ] })],
    })
    const bilder = Array.from(dokument.querySelectorAll('li img'))
    expect(bilder.map((bild) => bild.getAttribute('src'))).toEqual([ablage])
    expect(bilder[0].getAttribute('referrerpolicy')).toBe('no-referrer')
    for (const titel of ['Skizze', 'Fremd', 'Kein Bild']) expect(text()).toContain(titel)
  })

  test('rollt nur mit, wenn man unten ist, und nach dem eigenen Senden', async () => {
    const { druecken, ereignis, seite: dokument, stellen, tippen, weiter } = await seite({ nachrichten: [agent('Eins')] })
    const { kasten, mass } = kastenMitHoehe(dokument, 1000)
    await weiter([agent('Eins')], { runde: offen({ text: 'Ich sehe' }) })
    expect(kasten.scrollTop).toBe(700)

    // The slightest move up is enough.
    kasten.scrollTop = 695
    await ereignis(kasten, 'scroll', {})
    mass.hoehe = 1200
    await weiter([agent('Eins')], { runde: offen({ text: 'Ich sehe mir' }) })
    expect(kasten.scrollTop).toBe(695)

    // On the way down, close to the end counts.
    kasten.scrollTop = 870
    await ereignis(kasten, 'scroll', {})
    await weiter([agent('Eins')], { runde: offen({ text: 'Ich sehe mir den' }) })
    expect(kasten.scrollTop).toBe(900)
    kasten.scrollTop = 0
    await ereignis(kasten, 'scroll', {})

    await tippen('Danke')
    stellen([agent('Eins'), mensch({ text: 'Danke' })])
    await druecken('Senden')
    expect(kasten.scrollTop).toBe(900)
  })

  test('wo man im Verlauf ist, gehört zum Kurs, auch wenn ein Senden erst nach dem Wechsel ankommt', async () => {
    const senden = spaeter()
    const { api, druecken, ereignis, kursWechseln, ruhe, seite: dokument, takt, tippen } = await seite({ nachrichten: [agent('Eins')] })
    const dort = `kurse/${ANDERER}/werkstatt/gespraech`
    const lauf = { agent: { zustand: 'bereit', weiter_ab: null }, runde: null, version: 'x' }
    api.statt(`GET ${dort}`, () => Response.json({ ...lauf, aeltere: false, nachrichten: [agent('Dort')] }))
    api.statt(`GET ${dort}/lauf`, () => Response.json({ ...lauf, runde: offen({ text: 'Neu' }) }))
    api.statt(SENDEN, senden.weg)
    const hier = kastenMitHoehe(dokument, 1000)
    hier.kasten.scrollTop = 100
    await ereignis(hier.kasten, 'scroll', {})
    await tippen('Hallo')
    await druecken('Senden')

    await kursWechseln(ANDERER)
    const anderer = kastenMitHoehe(dokument, 1000)
    await takt()
    expect(anderer.kasten.scrollTop).toBe(700)
    anderer.kasten.scrollTop = 200
    await ereignis(anderer.kasten, 'scroll', {})
    await senden.antworten(angenommen())
    await ruhe()
    api.statt(`GET ${dort}/lauf`, () => Response.json({ ...lauf, runde: offen({ text: 'Neues Stück' }) }))
    await takt()
    expect(dokument.querySelector('[aria-label="Verlauf"]')?.textContent).toContain('Neues Stück')
    expect(anderer.kasten.scrollTop).toBe(200)
  })

  test('eine neue Antwort wird einmal angesagt, Zwischenstände und Altes nie', async () => {
    const { ansage, weiter } = await seite({ nachrichten: [agent('Alt')], angaben: { math: true } })
    expect(ansage()).toBe('')
    await weiter([agent('Alt')], { runde: offen({ text: 'Ich sehe mir' }) })
    expect(ansage()).toBe('')
    await weiter([agent('Alt'), agent('Jetzt mit $\\frac{1}{2}$.', 'a2')])
    expect(ansage()).toBe('Jetzt mit 1/2.')
    await weiter([agent('Alt'), agent('Jetzt mit $\\frac{1}{2}$.', 'a2'), mensch({ runde: runde({ state: 'wartet' }) })])
    expect(ansage()).toBe('Jetzt mit 1/2.')
    await weiter([agent('Alt'), mensch({ runde: runde({ state: 'gestoppt' }) })])
    expect(ansage()).toBe('Gestoppt.')
  })

  test('eine Runde, die ohne Antwort etwas geändert hat, wird einmal angesagt; mit Antwort nur diese', async () => {
    const neues: string[] = []
    const mitRunde = (id: string, state: Runde['state'], ...aenderungen: Aenderung[]) => mensch({ id: `m-${id}`, runde: runde({ id, state, aenderungen }) })
    const fassung: Aenderung = { art: 'fassung', task_id: T3, fassung: 5 }
    const alt = mitRunde('r0', 'fertig', fassung)
    const { ansage, weiter } = await seite({ nachrichten: [alt, mitRunde('r1', 'laeuft', fassung)], angaben: { onNeues: (art) => { neues.push(art) } } })
    expect(ansage()).toBe('')
    await weiter([alt, mitRunde('r1', 'fertig', fassung)])
    expect(ansage()).toBe('Gespeichert: Aufgabe 3 · Fassung 5.')
    expect(neues).toEqual(['antwort'])

    // Without a change there is nothing to say; with an answer it says what there is.
    await weiter([alt, mitRunde('r1', 'fertig', fassung), mitRunde('r2', 'fertig')])
    expect(neues).toEqual(['antwort'])
    await weiter([alt, mitRunde('r1', 'fertig', fassung), mitRunde('r3', 'fertig', fassung), agent('Ist gemacht.')])
    expect(ansage()).toBe('Ist gemacht.')
    await weiter([alt, mitRunde('r1', 'fertig', fassung), mitRunde('r3', 'fertig', fassung), agent('Ist gemacht.'), mitRunde('r4', 'wartet')])
    expect(ansage()).toBe('Ist gemacht.')
    expect(neues).toEqual(['antwort', 'antwort'])
  })

  test('„Verlauf leeren“ fragt vorher und ist aus, solange etwas läuft oder nichts da ist', async () => {
    const { api, druecken, gesendet, knopf, seite: dokument, stellen, text, weiter } = await seite()
    api.statt(`DELETE ${WEG}`, () => Response.json({}))
    expect(knopf('Verlauf leeren')?.disabled).toBe(true)
    await weiter([agent('Hallo')], { runde: offen({ state: 'wartet' }) })
    expect(knopf('Verlauf leeren')?.disabled).toBe(true)
    await weiter([agent('Hallo')])

    await druecken('Verlauf leeren')
    expect(text()).toContain('Der Kurs bleibt, wie er ist.')
    await druecken('Abbrechen')
    expect(gesendet(`DELETE ${WEG}`).length).toBe(0)
    await druecken('Verlauf leeren')
    stellen([])
    await druecken(knopf('Leeren', dokument.querySelector('[role="dialog"]')))
    expect(gesendet(`DELETE ${WEG}`).length).toBe(1)
    expect(text()).not.toContain('Hallo')
  })
})

describe('Bildauswahl', () => {
  const WAHL = `POST ${WEG}/bildwahl`

  test('Bild, Angaben und Dateiseite; Bilder und Seiten fremder Rechner bleiben draußen', async () => {
    const { seite: dokument, text } = await seite({ nachrichten: [auswahl({ treffer: [
      treffer(1), treffer(2, { vorschau_url: 'https://thumb.wikimedia.org/p2.png' }),
      treffer(3, { vorschau_url: 'https://upload.wikimedia.org.boese.example.invalid/p.png', seite: 'javascript:alert(1)' }),
      treffer(4, { vorschau_url: 'http://upload.wikimedia.org/p.png', seite: 'https://boese.example.invalid/commons.wikimedia.org/' }),
    ] })] })
    const bilder = Array.from(dokument.querySelectorAll('img'))
    expect(bilder.map((bild) => bild.getAttribute('src'))).toEqual(['https://upload.wikimedia.org/p1.png', 'https://thumb.wikimedia.org/p2.png'])
    expect(bilder.every((bild) => bild.getAttribute('referrerpolicy') === 'no-referrer')).toBe(true)
    const verweise = Array.from(dokument.querySelectorAll('a'))
    expect(verweise.map((verweis) => verweis.getAttribute('href'))).toEqual([1, 2].map((n) => `https://commons.wikimedia.org/wiki/File:P${n}.png`))
    expect(verweise[0].getAttribute('target')).toBe('_blank')
    expect(verweise[0].getAttribute('rel')).toBe('noopener noreferrer')
    for (const angabe of ['Parabel 3', 'Jemand', 'CC BY-SA 4.0']) expect(text()).toContain(angabe)
  })

  test('„Dieses Bild nehmen“ geht einmal hinaus, danach sind alle gesperrt', async () => {
    const { api, doppelt, gesendet, knoepfe, text, weiter } = await seite({ nachrichten: [auswahl()] })
    api.statt(WAHL, netzfehler, angenommen)
    await doppelt(knoepfe('Dieses Bild nehmen')[1])
    expect(gesendet(WAHL).length).toBe(1)
    expect(knoepfe('Dieses Bild nehmen').map((knopf) => knopf.disabled)).toEqual([false, false])

    await doppelt(knoepfe('Dieses Bild nehmen')[1])
    await doppelt(knoepfe('Dieses Bild nehmen')[0])
    expect(gesendet(WAHL).map(({ auswahl_id, nummer }) => [auswahl_id, nummer])).toEqual([['w1', 2], ['w1', 2]])

    await weiter([auswahl({ gewaehlt: 2 })])
    expect(knoepfe('Dieses Bild nehmen').map((knopf) => knopf.disabled)).toEqual([true])
    expect(text()).toContain('Gewählt')
  })
})

describe('Eingabe', () => {
  test('bezieht sich auf die gewählte Aufgabe, abwählbar', async () => {
    const { druecken, gesendet, knopf, text, tippen } = await seite()
    expect(text()).toContain('Zu Aufgabe 3 · Wendepunkt')
    await tippen('Schwerer')
    await druecken('Senden')
    await druecken('Zum ganzen Kurs')
    expect(text()).not.toContain('Zu Aufgabe 3 · Wendepunkt')
    await tippen('Mehr Aufgaben')
    await druecken('Senden')
    await druecken('Zu Aufgabe 3')
    expect(text()).toContain('Zu Aufgabe 3 · Wendepunkt')
    expect(knopf('Zum ganzen Kurs')).toBeDefined()
    expect(gesendet().map(({ text: gesagt, task_id }) => [gesagt, task_id])).toEqual([['Schwerer', T3], ['Mehr Aufgaben', null]])
  })

  test('ohne gewählte Aufgabe zum ganzen Kurs', async () => {
    const { druecken, gesendet, knopf, text, tippen } = await seite({ angaben: { gewaehlt: null } })
    expect(text()).toContain('Zum ganzen Kurs')
    expect(knopf('Zum ganzen Kurs')).toBeUndefined()
    await tippen('Baue einen Kurs')
    await druecken('Senden')
    expect(gesendet()[0].task_id).toBeNull()
  })

  test('die Eingabetaste sendet; mit Umschalt, beim Zusammensetzen und am Touchgerät nicht', async () => {
    const { eingabetaste, gesendet, tippen, wert } = await seite()
    const grob = (ja: boolean) => { window.matchMedia = ((frage: string) => ({ matches: ja && frage === '(pointer: coarse)' })) as typeof window.matchMedia }
    grob(false)
    await tippen('Hallo')
    await eingabetaste({ shiftKey: true })
    await eingabetaste({ isComposing: true })
    // Safari ends the composition before the key arrives.
    await eingabetaste({ keyCode: 229 })
    grob(true)
    await eingabetaste()
    expect(gesendet()).toEqual([])
    expect(wert()).toBe('Hallo')
    grob(false)
    await eingabetaste()
    expect(gesendet().map(({ text }) => text)).toEqual(['Hallo'])
    expect(wert()).toBe('')
    await eingabetaste()
    expect(gesendet().length).toBe(1)
  })

  test('der Text bleibt nach 401 und nach einem Netzfehler, mit dem Grund daneben', async () => {
    const { api, druecken, text, tippen, wert, zeigen } = await seite({ nachrichten: [agent('Hallo')] })
    api.statt(SENDEN, netzfehler, () => Response.json({ detail: 'Not authenticated' }, { status: 401 }))
    await tippen('Mühsam getippt')
    await druecken('Senden')
    expect(wert()).toBe('Mühsam getippt')
    expect(text()).toContain(WERKSTATT_WEG)
    await druecken('Senden')
    expect(text()).toContain('Ihre Anmeldung ist abgelaufen')
    await zeigen(ABGEMELDET)
    expect(wert()).toBe('Mühsam getippt')
  })

  test('zu lang wird gesagt und nicht gesendet, statt etwas abzuschneiden', async () => {
    const { eingabetaste, gesendet, knopf, text, tippen, wert } = await seite()
    await tippen('ä'.repeat(4001))
    await eingabetaste()
    expect(gesendet()).toEqual([])
    expect(knopf('Senden')?.disabled).toBe(true)
    expect(text()).toContain('höchstens 4.000 Zeichen')
    expect(wert()?.length).toBe(4001)
    await tippen('🙂'.repeat(4000))
    expect(knopf('Senden')?.disabled).toBe(false)
  })

  const gemerkt = () => Array.from({ length: window.sessionStorage.length }, (_, stelle) => window.sessionStorage.getItem(window.sessionStorage.key(stelle) ?? ''))

  test('weiterschreiben während des Sendens: kommt es an, verschwindet nur das Gesendete', async () => {
    const senden = spaeter()
    const { api, druecken, feld, gesendet, knopf, ruhe, tippen, wert } = await seite()
    api.statt(SENDEN, senden.weg, angenommen)
    await tippen('Eins')
    await druecken('Senden')
    expect(feld()?.readOnly).toBe(false)
    expect(knopf('Wird gesendet …')?.disabled).toBe(true)
    // Not through yet, so a page that goes now takes nothing with it.
    expect(gemerkt()).toEqual(['Eins'])
    await tippen('Zwei')
    expect(gemerkt()).toEqual(['Eins\nZwei'])
    await senden.antworten(angenommen())
    await ruhe()
    expect(wert()).toBe('Zwei')
    expect(gemerkt()).toEqual(['Zwei'])
    await druecken('Senden')
    expect(gesendet().map(({ text }) => text)).toEqual(['Eins', 'Zwei'])
    expect(gemerkt()).toEqual([])
  })

  test('weiterschreiben während des Sendens: kommt es nicht an, steht beides da', async () => {
    const senden = spaeter()
    const { api, druecken, ruhe, text, tippen, wert } = await seite()
    api.statt(SENDEN, senden.weg)
    await tippen('Eins')
    await druecken('Senden')
    await tippen('Zwei')
    await senden.scheitern()
    await ruhe()
    expect(wert()).toBe('Eins\nZwei')
    expect(gemerkt()).toEqual(['Eins\nZwei'])
    expect(text()).toContain(WERKSTATT_WEG)
  })

  test('kommt das Ergebnis erst nach einem Wechsel, lebt kein aufgeräumter Entwurf wieder auf', async () => {
    for (const klappt of [true, false]) {
      const senden = spaeter()
      const { api, druecken, kursWechseln, ruhe, tippen } = await seite()
      const lauf = { agent: { zustand: 'bereit', weiter_ab: null }, runde: null, version: 'x' }
      api.statt(`GET kurse/${ANDERER}/werkstatt/gespraech`, () => Response.json({ ...lauf, aeltere: false, nachrichten: [] }))
      api.statt(SENDEN, senden.weg)
      await tippen('Eins')
      await druecken('Senden')
      await kursWechseln(ANDERER)
      expect(gemerkt()).toEqual(['Eins'])
      // As when somebody else has opened a conversation meanwhile.
      if (!klappt) window.sessionStorage.clear()
      await (klappt ? senden.antworten(angenommen()) : senden.scheitern())
      await ruhe()
      expect(gemerkt()).toEqual([])
      buehneAbbauen()
    }
  })

  /** What was sent last, as the history shows it. */
  const angekommen = (gesendetes: Record<string, unknown>[]) =>
    mensch({ id: String(gesendetes.at(-1)?.id), text: 'Ja', runde: runde({ state: 'wartet' }) })

  test('ein Fehlschlag, der doch im Verlauf steht, verschwindet samt Bild und Meldung aus der Eingabe', async () => {
    const { api, dateien, druecken, gesendet, gesendetAnsage, haken, seite: dokument, takt, text, tippen, weiter, wert } = await seite()
    api.statt(`POST ${WEG}/bilder`, hochgeladen(1), hochgeladen(2))
    api.statt(SENDEN, netzfehler, angenommen)
    await tippen('Ja')
    await dateien('eins.png')
    await druecken(haken())
    await druecken('Senden')
    await takt()
    // As long as the history does not show it, it may not have got through.
    expect(wert()).toBe('Ja')
    expect(text()).toContain(WERKSTATT_WEG)
    // Chosen since then, so it was not part of it.
    await dateien('zwei.png')

    await weiter([angekommen(gesendet())])
    expect(wert()).toBe('')
    expect(gemerkt()).toEqual([])
    expect(text()).not.toContain(WERKSTATT_WEG)
    expect(Array.from(dokument.querySelectorAll<HTMLInputElement>('form input[type="text"]')).map(({ value }) => value)).toEqual(['zwei'])
    expect(gesendetAnsage()).toBe('Nachricht gesendet.')
  })

  test('kommt ein früherer Versuch zu einer anderen Aufgabe doch an, bleibt der letzte im Feld, samt Meldung', async () => {
    const andere = { taskId: T4, nummer: 4, titel: 'Tangente' }
    // Also when somebody has gone back to the task of the earlier one.
    for (const zurueck of [false, true]) {
      const { api, druecken, gesendet, gesendetAnsage, text, tippen, waehlen, weiter, wert } = await seite()
      api.statt(SENDEN, netzfehler, netzfehler)
      await tippen('Kürze das')
      await druecken('Senden')
      await waehlen(andere)
      await druecken('Senden')
      expect(gesendet().map(({ task_id }) => task_id)).toEqual([T3, T4])
      if (zurueck) await waehlen(GEWAEHLT)

      await weiter([angekommen(gesendet().slice(0, 1))])
      expect(wert()).toBe('Kürze das')
      expect(gemerkt()).toEqual(['Kürze das'])
      expect(text()).toContain(WERKSTATT_WEG)
      expect(gesendetAnsage()).toBe('')
      buehneAbbauen()
    }
  })

  test('ist inzwischen eine andere Aufgabe gewählt, bleibt der Text für sie stehen', async () => {
    const { api, druecken, gesendet, gesendetAnsage, tippen, waehlen, weiter, wert } = await seite()
    api.statt(SENDEN, netzfehler)
    await tippen('Kürze das')
    await druecken('Senden')
    await waehlen({ taskId: T4, nummer: 4, titel: 'Tangente' })
    await weiter([angekommen(gesendet())])
    expect(wert()).toBe('Kürze das')
    expect(gesendetAnsage()).toBe('')
  })

  test('hat jemand nach dem Fehlschlag weitergeschrieben, bleibt alles stehen, nur die Meldung geht', async () => {
    const { api, druecken, gesendet, text, tippen, weiter, wert } = await seite()
    api.statt(SENDEN, netzfehler)
    await tippen('Ja')
    await druecken('Senden')
    await tippen('Ja, aber kürzer')
    await weiter([angekommen(gesendet())])
    expect(wert()).toBe('Ja, aber kürzer')
    expect(gemerkt()).toEqual(['Ja, aber kürzer'])
    expect(text()).not.toContain(WERKSTATT_WEG)
  })

  test('ein geglücktes Senden wird angesagt, jedes für sich, ein Fehlschlag nicht', async () => {
    const senden = spaeter()
    const { ansage, api, druecken, gesendetAnsage, ruhe, tippen } = await seite()
    api.statt(SENDEN, angenommen, senden.weg, netzfehler)
    expect(gesendetAnsage()).toBe('')
    await tippen('Eins')
    await druecken('Senden')
    expect(gesendetAnsage()).toBe('Nachricht gesendet.')
    expect(ansage()).toBe('')
    await tippen('Zwei')
    await druecken('Senden')
    expect(gesendetAnsage()).toBe('')
    await senden.antworten(angenommen())
    await ruhe()
    expect(gesendetAnsage()).toBe('Nachricht gesendet.')
    await tippen('Drei')
    await druecken('Senden')
    expect(gesendetAnsage()).toBe('')
  })

  test('zwei Klicks senden einmal', async () => {
    const { doppelt, gesendet, knopf, tippen, wert } = await seite()
    await tippen('Hallo')
    await doppelt(knopf('Senden'))
    expect(gesendet().length).toBe(1)
    expect(wert()).toBe('')
  })
})

describe('Der Entwurf im Browser', () => {
  const eintraege = () => Object.fromEntries(Array.from({ length: window.sessionStorage.length }, (_, stelle) => {
    const schluessel = window.sessionStorage.key(stelle) ?? ''
    return [schluessel, window.sessionStorage.getItem(schluessel)]
  }))

  test('überlebt eine neu geladene Seite und geht mit dem Senden', async () => {
    const eins = await seite()
    await eins.tippen('Halb fertig')
    const gemerkt = eintraege()
    expect(Object.values(gemerkt)).toEqual(['Halb fertig'])
    expect(Object.keys(gemerkt)[0]).toContain(KURS)
    buehneAbbauen()

    const vorher = () => Object.entries(gemerkt).forEach(([schluessel, wert]) => window.sessionStorage.setItem(schluessel, wert ?? ''))
    const zwei = await seite({ vorher })
    expect(zwei.wert()).toBe('Halb fertig')
    zwei.api.statt(SENDEN, netzfehler, angenommen)
    await zwei.druecken('Senden')
    expect(eintraege()).toEqual(gemerkt)
    await zwei.druecken('Senden')
    expect(eintraege()).toEqual({})
  })

  test('wer danach kommt, bekommt ihn nicht, und er wird entfernt; anderes bleibt', async () => {
    const eins = await seite()
    await eins.tippen('Von Person 1')
    const gemerkt = eintraege()
    buehneAbbauen()
    const zwei = await seite({ sitzung: B, vorher: () => {
      Object.entries(gemerkt).forEach(([schluessel, wert]) => window.sessionStorage.setItem(schluessel, wert ?? ''))
      window.sessionStorage.setItem('TasksReminderShown', 'true')
    } })
    expect(zwei.wert()).toBe('')
    expect(eintraege()).toEqual({ TasksReminderShown: 'true' })
  })

  test('ein gesperrter Speicher stört weder Tippen noch Senden', async () => {
    const { druecken, gesendet, tippen, wert } = await seite({ vorher: () => {
      Object.defineProperty(window, 'sessionStorage', { configurable: true, get: () => { throw new Error('SecurityError') } })
    } })
    await tippen('Hallo')
    expect(wert()).toBe('Hallo')
    await druecken('Senden')
    expect(gesendet().length).toBe(1)
    expect(wert()).toBe('')
  })
})

describe('Bilder anhängen', () => {
  const BILDER = `POST ${WEG}/bilder`

  test('erst mit Häkchen geht es hinaus, mit dem eigenen Titel; danach ist alles leer', async () => {
    const { api, dateien, druecken, eingabetaste, eingeben, gesendet, haken, knopf, seite: dokument, tippen } = await seite()
    api.statt(BILDER, hochgeladen(1))
    await tippen('Nimm das Bild')
    expect(haken()).toBeNull()
    await dateien('kurve.png')
    expect(dokument.querySelector('form img')?.getAttribute('src')).toBe('https://lernen.example.invalid/lernsequenz-medien/bild-1.png')
    const titel = dokument.querySelector<HTMLInputElement>('form input[type="text"]')
    expect(titel?.value).toBe('kurve')

    expect(knopf('Senden')?.disabled).toBe(true)
    await eingabetaste()
    expect(gesendet()).toEqual([])
    expect(dokument.activeElement === haken()).toBe(true)

    await eingeben(titel, 'Die Kurve')
    await druecken(haken())
    await druecken('Senden')
    expect(gesendet()).toEqual([
      { id: expect.any(String), text: 'Nimm das Bild', task_id: T3, bilder: [{ beleg: 'beleg-1', titel: 'Die Kurve' }], rechte: true },
    ])
    expect(haken()).toBeNull()
  })

  test('ein Bild ohne Text genügt; ein weiteres Bild braucht ein neues Häkchen', async () => {
    const { api, dateien, druecken, gesendet, haken, knopf } = await seite()
    api.statt(BILDER, hochgeladen(1), hochgeladen(2))
    await dateien('eins.png')
    await druecken(haken())
    expect(knopf('Senden')?.disabled).toBe(false)
    await dateien('zwei.png')
    expect(haken()?.checked).toBe(false)
    expect(knopf('Senden')?.disabled).toBe(true)
    await druecken(haken())
    await druecken('Senden')
    expect(gesendet()[0].bilder).toEqual([{ beleg: 'beleg-1', titel: 'eins' }, { beleg: 'beleg-2', titel: 'zwei' }])
  })

  test('höchstens drei, „Entfernen“ macht Platz, ein abgelehntes nennt seinen Grund', async () => {
    const { api, dateien, druecken, gesendet, knopf, seite: dokument, text } = await seite()
    api.statt(BILDER, hochgeladen(1), hochgeladen(2), hochgeladen(3), abgelehnt(422, 'kein_bild'))
    await dateien('a.png', 'b.png', 'c.png', 'd.png')
    expect(gesendet(BILDER).length).toBe(3)
    expect(text()).toContain('d.png: An eine Nachricht passen höchstens drei Bilder.')
    expect(knopf('Bild anhängen')?.disabled).toBe(true)
    const entfernen = Array.from(dokument.querySelectorAll<HTMLButtonElement>('form li button'))
    expect(entfernen.map((einer) => einer.textContent)).toEqual(['Entfernen: a', 'Entfernen: b', 'Entfernen: c', 'Entfernen: d.png'])
    await druecken(entfernen[1])
    await dateien('text.png')
    expect(text()).toContain('text.png: Das ist kein PNG-, JPEG- oder WebP-Bild.')
    expect(text()).toContain('d.png: An eine Nachricht')
    expect(dokument.querySelectorAll('form li img').length).toBe(2)
  })

  test('jedes gescheiterte Bild bleibt mit Name und Grund stehen, bis man es entfernt; senden geht ohne es', async () => {
    const { api, dateien, druecken, gesendet, haken, seite: dokument, text, tippen } = await seite()
    api.statt(BILDER, abgelehnt(422, 'kein_bild'), abgelehnt(413, 'zu_gross'))
    await dateien('eins.png', 'zwei.png')
    const beide = ['eins.png: Das ist kein PNG-, JPEG- oder WebP-Bild.', 'zwei.png: Das Bild ist größer als 10 MB.']
    for (const satz of beide) expect(text()).toContain(satz)
    expect(haken()).toBeNull()
    await tippen('Ohne Bild')
    await druecken('Senden')
    expect(gesendet()[0].bilder).toEqual([])
    for (const satz of beide) expect(text()).toContain(satz)
    await druecken(dokument.querySelector('form li button'))
    expect(text()).not.toContain(beide[0])
    expect(text()).toContain(beide[1])
  })

  test('anhängen während des Sendens: bei Erfolg bleibt nur das neue Bild, bei Fehlschlag bleiben beide', async () => {
    for (const klappt of [true, false]) {
      const senden = spaeter()
      const { api, dateien, druecken, gesendet, haken, ruhe, seite: dokument } = await seite()
      api.statt(BILDER, hochgeladen(1), hochgeladen(2))
      api.statt(SENDEN, senden.weg, angenommen)
      await dateien('eins.png')
      await druecken(haken())
      await druecken('Senden')
      await dateien('zwei.png')
      expect(haken()?.checked).toBe(false)
      await (klappt ? senden.antworten(angenommen()) : senden.scheitern())
      await ruhe()
      const titel = Array.from(dokument.querySelectorAll<HTMLInputElement>('form input[type="text"]')).map(({ value }) => value)
      expect(titel).toEqual(klappt ? ['zwei'] : ['eins', 'zwei'])
      expect(haken()?.checked).toBe(false)
      await druecken(haken())
      await druecken('Senden')
      expect((gesendet()[1].bilder as unknown[]).length).toBe(klappt ? 1 : 2)
      buehneAbbauen()
    }
  })

  test('nach einem Fehlschlag gilt das Häkchen für dieselben Bilder weiter', async () => {
    const { api, dateien, druecken, haken, knopf } = await seite()
    api.statt(BILDER, hochgeladen(1))
    api.statt(SENDEN, netzfehler)
    await dateien('eins.png')
    await druecken(haken())
    await druecken('Senden')
    expect(haken()?.checked).toBe(true)
    expect(knopf('Senden')?.disabled).toBe(false)
  })

  test('solange ein Bild hochlädt, wird nicht gesendet', async () => {
    const { api, dateien, eingabetaste, gesendet, knopf, ruhe, seite: dokument, tippen } = await seite()
    let fertig: (() => void) | undefined
    api.statt(BILDER, () => new Promise<Response>((antworten) => { fertig = () => antworten(hochgeladen(1)()) }))
    await tippen('Hallo')
    await dateien('a.png')
    expect(dokument.querySelector('form')?.textContent).toContain('Wird hochgeladen …')
    expect(knopf('Senden')?.disabled).toBe(true)
    await eingabetaste()
    expect(gesendet()).toEqual([])
    await act(async () => fertig?.())
    await ruhe()
    expect(dokument.querySelectorAll('form li img').length).toBe(1)
  })

  test('Ziehen und Einfügen hängen an; eingefügter Text bleibt Text', async () => {
    const { api, ereignis, feld, gesendet, seite: dokument } = await seite()
    api.statt(BILDER, hochgeladen(1), hochgeladen(2))
    const files = [new File(['x'], 'bild.png', { type: 'image/png' })]
    // Anywhere on the conversation, not only where one writes.
    await ereignis(dokument.querySelector('[aria-label="Verlauf"]'), 'drop', { dataTransfer: { files, types: ['Files'] } })
    await ereignis(feld(), 'paste', { clipboardData: { files, types: ['Files'] } })
    // Word puts a picture of the text next to it.
    await ereignis(feld(), 'paste', { clipboardData: { files, types: ['text/plain', 'Files'] } })
    expect(gesendet(BILDER).length).toBe(2)
  })
})

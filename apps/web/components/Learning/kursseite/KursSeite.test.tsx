// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, test } from 'bun:test'
import { act, useEffect, useMemo, useState, useSyncExternalStore, type ReactNode } from 'react'
import { environmentManager } from '@tanstack/react-query'
import { Element as Baustein } from 'happy-dom'
import { SearchParamsContext } from 'next/dist/shared/lib/hooks-client-context.shared-runtime'

import '@/tests/navigation'
import { dienst } from '@/tests/verwaltungsdienst'
import { A, ABGEMELDET, B, buehne, buehneAbbauen } from '@/tests/kontobuehne'
import { queryKeys } from '@lib/query/keys'
import type { UseSessionReturn } from '@components/Contexts/AuthContext'
import type { Aenderung, Nachricht, Runde, Verlauf } from '@/services/learning/gespraech'
import type { Vergleich } from '@/services/learning/freigabe'
import type { AufgabeDetail, AufgabenZeile, Kursseite, Kursstand, Zustand } from '@/services/learning/werkstatt'
import KursSeite from './KursSeite'

const KURS = '11111111-1111-4111-8111-111111111111'
const WEG = `GET kurse/course_${KURS}/werkstatt`
const GESPRAECH = `${WEG}/gespraech`
const id = (nummer: number) => `22222222-2222-4222-8222-${String(nummer).padStart(12, '0')}`
const wegZu = (nummer: number, fassung?: number) => `${WEG}/aufgaben/${id(nummer)}${fassung ? `?fassung=${fassung}` : ''}`
const link = (nummer: number, fassung: number, ablauf = 1) => `https://lernen.example.invalid/ansicht/${nummer}-${fassung}-${ablauf}`

const zeile = (nummer: number, mehr: Partial<AufgabenZeile> = {}): AufgabenZeile => ({
  task_id: id(nummer), nummer, titel: `Titel ${nummer}`, art: 'quiz', zustand: 'geprueft', fassung: 1, ...mehr,
})
const kurs = (aufgaben: AufgabenZeile[], mehr: Partial<Kursstand> = {}): Kursseite => ({
  kurs: { course_uuid: `course_${KURS}`, titel: 'Kurs A', darf_aendern: true },
  stand: {
    course_id: KURS, titel: 'Kurvendiskussion', fach: 'mathe', quellen_bereit: true, grobentwurf: null,
    kapitel: aufgaben.length ? [{ titel: 'Ableitungen', aufgaben }] : [], geloescht: [], ...mehr,
  },
})
const detail = (nummer: number, mehr: Partial<AufgabeDetail> = {}): AufgabeDetail => {
  const fassung = mehr.fassung === undefined ? 1 : mehr.fassung
  return {
    task_id: id(nummer), titel: `Titel ${nummer}`, nummer, geloescht: false, neueste: fassung, fassung, art: 'quiz',
    ansicht_url: fassung === null ? null : link(nummer, fassung), loesung: `Lösung ${nummer}`, lektion: null, befunde: [],
    fassungen: [], ...mehr,
  }
}
const ohneRechte = (daten: Kursseite): Kursseite => ({ ...daten, kurs: { ...daten.kurs, darf_aendern: false } })
const ausfall = () => Response.json({ detail: { code: 'werkstatt_nicht_erreichbar' } }, { status: 503 })

/** The address the way Next hands it on: what is pushed onto the history arrives in `useSearchParams`. */
const adresse = { hoerer: new Set<() => void>(), geschoben: [] as string[] }
function MitAdresse({ children }: { children: ReactNode }) {
  const suche = useSyncExternalStore(
    (hoerer) => { adresse.hoerer.add(hoerer); return () => { adresse.hoerer.delete(hoerer) } }, () => window.location.search,
  )
  return <SearchParamsContext.Provider value={useMemo(() => new URLSearchParams(suche), [suche])}>{children}</SearchParamsContext.Provider>
}

// Loaded before there is a page, the library takes this for a server and would never ask again by itself.
environmentManager.setIsServer(() => false)
/** The timers of ten seconds, run by hand. */
const echt = { setInterval: globalThis.setInterval, clearInterval: globalThis.clearInterval }
let takte = new Map<unknown, () => void>()

afterEach(() => {
  buehneAbbauen()
  Object.assign(globalThis, echt)
  adresse.hoerer.clear()
  adresse.geschoben = []
})

async function seite({ kurse = kurs([zeile(1), zeile(2)]), suche = '', kennung = KURS, sitzung = A, breite = 800, gespraech = [], vorbereiten, antworten }: {
  kurse?: Kursseite
  suche?: string
  kennung?: string
  sitzung?: UseSessionReturn
  /** Of the window, in pixels. */
  breite?: number
  gespraech?: Nachricht[]
  vorbereiten?: (_api: ReturnType<typeof dienst>) => void
  antworten?: (_url: string, _von: string) => Response | undefined
} = {}) {
  const api = dienst()
  const stelle = (daten: Kursseite) => api.statt(WEG, () => Response.json(daten))
  const stelleAufgabe = (nummer: number, mehr?: Partial<AufgabeDetail>) => api.statt(wegZu(nummer), () => Response.json(detail(nummer, mehr)))
  let version = 0
  const stelleGespraech = (nachrichten: Nachricht[]) => {
    version += 1
    const verlauf: Verlauf = { agent: { zustand: 'bereit', weiter_ab: null }, runde: null, version: `v${version}`, aeltere: false, nachrichten }
    api.statt(GESPRAECH, () => Response.json(verlauf))
    api.statt(`${GESPRAECH}/lauf`, () => Response.json({ agent: verlauf.agent, runde: null, version: verlauf.version }))
  }
  stelle(kurse)
  stelleGespraech(gespraech)
  for (let nummer = 1; nummer <= 6; nummer += 1) stelleAufgabe(nummer)
  vorbereiten?.(api)

  const alle = new Map<unknown, () => void>()
  takte = alle
  globalThis.setInterval = ((arbeit: () => void, ms?: number) => {
    if (ms !== 10_000) return echt.setInterval(arbeit, ms)
    const nummer = echt.setInterval(() => undefined, 1_000_000)
    alle.set(nummer, arbeit)
    return nummer
  }) as typeof setInterval
  globalThis.clearInterval = ((nummer: Parameters<typeof clearInterval>[0]) => {
    alle.delete(nummer)
    echt.clearInterval(nummer)
  }) as typeof clearInterval

  let kursWechseln: (_kennung: string) => void = () => undefined
  function Seite() {
    const [kennungJetzt, setKennung] = useState(kennung)
    useEffect(() => { kursWechseln = setKennung }, [])
    return <KursSeite courseuuid={kennungJetzt} orgslug="anbieter-a" />
  }
  const buehnenbild = await buehne(
    <MitAdresse><Seite /></MitAdresse>,
    (url, von, init) => antworten?.(url, von) ?? api.antworten(url, von, init),
  )
  const gehen = (ziel: string) => {
    window.history.replaceState(null, '', `/verwaltung/kurse/${kennung}${ziel}`)
    adresse.hoerer.forEach((hoerer) => hoerer())
  }
  gehen(suche)
  const fensterBreite = (width: number) =>
    (window as unknown as { happyDOM: { setViewport: (_groesse: { width: number }) => void } }).happyDOM.setViewport({ width })
  fensterBreite(breite)
  window.history.pushState = (_daten, _titel, url) => {
    adresse.geschoben.push(String(url))
    gehen(String(url))
  }
  await buehnenbild.zeigen(sitzung)

  const dokument = buehnenbild.seite
  const rahmen = () => dokument.querySelector('iframe')
  const reiter = (name: string) => Array.from(dokument.querySelectorAll<HTMLElement>('[role="tab"]')).find((tab) => tab.textContent === name)
  return {
    ...buehnenbild, api, rahmen, reiter, stelle, stelleAufgabe, stelleGespraech,
    breite: async (width: number) => {
      await act(async () => fensterBreite(width))
      await buehnenbild.ruhe()
    },
    /** Goes on with another course whose answer is there already, so that nothing is taken away in between. */
    kursWechseln: async (naechster: string, daten: Kursseite) => {
      api.statt(`GET kurse/course_${naechster}/werkstatt`, () => Response.json(daten))
      buehnenbild.client.setQueryData(queryKeys.learning.kursseiteFor(`course_${naechster}`, 1), daten)
      await act(async () => kursWechseln(naechster))
      await buehnenbild.ruhe()
    },
    /** What the page does by itself every few seconds. */
    nachfragen: async () => {
      await act(async () => { void buehnenbild.client.invalidateQueries({ queryKey: queryKeys.learning.gespraechFor(`course_${KURS}`, 1) }) })
      await buehnenbild.ruhe()
    },
    zurueck: async (ziel: string) => {
      await act(async () => gehen(ziel))
      await buehnenbild.ruhe()
    },
    dialog: () => dokument.querySelector('[role="dialog"]'),
    aufgabe: (nummer: number) => Array.from(dokument.querySelectorAll<HTMLButtonElement>('li > button'))
      .find((knopf) => knopf.textContent?.includes(`Titel ${nummer}`)),
    tafel: () => dokument.querySelector('[aria-labelledby="kursseite-aufgabe"]')?.textContent ?? '',
    melden: (daten: unknown, von: unknown) => act(async () => {
      const ereignis = new window.Event('message')
      Object.assign(ereignis, { data: daten, source: von })
      window.dispatchEvent(ereignis)
    }),
    takt: async () => {
      await act(async () => { alle.forEach((arbeit) => arbeit()) })
      await buehnenbild.ruhe()
    },
    /** One failure is asked again after a second before it shows. */
    nachFehler: async () => {
      await act(async () => { await new Promise((fertig) => setTimeout(fertig, 1100)) })
      await buehnenbild.ruhe()
    },
    gefragt: (weg: string) => api.aufrufe.filter((aufruf) => aufruf.weg === weg).length,
  }
}

const hoehe = (wert: unknown) => ({ typ: 'werkstatt-ansicht-hoehe', hoehe: wert })

describe('Aufbau', () => {
  test('Kapitel und Nummern, jede Aufgabe mit Art und Zustand als Text und Zeichen', async () => {
    const zustaende: Array<[Zustand, string]> = [
      ['geprueft', 'Geprüft'], ['hinweis', 'Hinweis'], ['blockiert', 'Blockiert die Freigabe'], ['in_arbeit', 'Wird gebaut'], ['idee', 'Noch Idee'],
    ]
    const zeilen = zustaende.map(([zustand], stelle) =>
      zeile(stelle + 1, { zustand, ...(zustand === 'idee' ? { art: null, fassung: null } : { art: 'cloze' as const }) }))
    const { aufgabe, seite: dokument, text } = await seite({ kurse: kurs([], {
      kapitel: [{ titel: 'Ableitungen', aufgaben: zeilen.slice(0, 2) }, { titel: 'Kurven', aufgaben: zeilen.slice(2) }],
    }) })

    expect(dokument.querySelector('h1')?.textContent).toBe('Kurvendiskussion')
    expect(text()).toContain('5 Aufgaben')
    expect(Array.from(dokument.querySelectorAll('h3')).slice(0, 2).map((h) => h.textContent)).toEqual(['1. Ableitungen', '2. Kurven'])
    zustaende.forEach(([zustand, wort], stelle) => {
      const knopf = aufgabe(stelle + 1)
      const art = zustand === 'idee' ? '' : 'Lückentext'
      expect(knopf?.textContent?.replace(/\s+/g, ' ')).toBe(`${stelle + 1} Titel ${stelle + 1} ${art}${art ? ' ' : ''}${wort}`)
      expect(knopf?.querySelector('svg')?.getAttribute('aria-hidden')).toBe('true')
    })
  })

  test('ohne Angabe die erste Aufgabe; eine Auswahl ändert Adresse, Rahmen und aria-current', async () => {
    const { aufgabe, druecken, gefragt, rahmen, tafel } = await seite({ suche: '?chrome=none' })
    expect(aufgabe(1)?.getAttribute('aria-current')).toBe('true')
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 1))
    expect(adresse.geschoben).toEqual([])

    await druecken(aufgabe(2))
    expect(adresse.geschoben).toEqual([`?chrome=none&aufgabe=${id(2)}`])
    expect(rahmen()?.getAttribute('src')).toBe(link(2, 1))
    expect(aufgabe(1)?.hasAttribute('aria-current')).toBe(false)
    expect(aufgabe(2)?.getAttribute('aria-current')).toBe('true')
    expect(tafel()).toContain('Aufgabe 2: Titel 2')

    await druecken(aufgabe(2))
    expect(adresse.geschoben.length).toBe(1)
    expect(gefragt(wegZu(2))).toBe(1)
  })

  test('die Adresse bestimmt Aufgabe und Fassung, auch beim Zurückgehen; Unlesbares darin zählt nicht', async () => {
    const { api, aufgabe, druecken, rahmen, tafel, zurueck } = await seite({
      suche: `?aufgabe=${id(2)}&fassung=3`,
      vorbereiten: (dienste) => dienste.statt(wegZu(2, 3), () => Response.json(detail(2, { fassung: 3, neueste: 5 }))),
    })
    expect(rahmen()?.getAttribute('src')).toBe(link(2, 3))
    expect(tafel()).toContain('Fassung 3')

    // The chosen task again: its newest version.
    await druecken(aufgabe(2))
    expect(adresse.geschoben).toEqual([`?aufgabe=${id(2)}`])
    expect(rahmen()?.getAttribute('src')).toBe(link(2, 1))

    await zurueck('')
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 1))

    api.aufrufe.length = 0
    await zurueck('?aufgabe=../../fach&fassung=1e3')
    expect(tafel()).toContain('Aufgabe 1: Titel 1')
    expect(api.aufrufe).toEqual([])
  })

  test('die ausgewählte Zeile rollt in den sichtbaren Teil der Liste, die Seite bleibt stehen', async () => {
    // A list of 400 pixels, 100 below the top of the page, with rows of 100 each.
    const echtes = Baustein.prototype.getBoundingClientRect
    const gerollt: unknown[] = []
    const { scrollIntoView } = Baustein.prototype
    Baustein.prototype.scrollIntoView = (...was) => { gerollt.push(was) }
    Baustein.prototype.getBoundingClientRect = function messen() {
      const liste = this.closest('[aria-labelledby="kursseite-aufbau"]')
      const nummer = Number(/Titel (\d+)/.exec(this.textContent)?.[1])
      const oben = this === liste ? 100 : 100 * nummer - (liste?.scrollTop ?? 0)
      return { top: oben, bottom: oben + (this === liste ? 400 : 100) } as ReturnType<typeof echtes>
    }
    try {
      const { aufgabe, druecken, seite: dokument, zurueck } = await seite({
        kurse: kurs([1, 2, 3, 4, 5, 6].map((nummer) => zeile(nummer))), suche: `?aufgabe=${id(6)}`,
      })
      const stand = () => dokument.querySelector('[aria-labelledby="kursseite-aufbau"]')?.scrollTop ?? 0
      const sichtbar = (nummer: number) => 100 * nummer - stand() >= 100 && 100 * nummer + 100 - stand() <= 500
      expect(sichtbar(6)).toBe(true)
      const vorher = stand()
      expect(sichtbar(5)).toBe(true)
      await druecken(aufgabe(5))
      expect(stand()).toBe(vorher)
      await zurueck(`?aufgabe=${id(1)}`)
      expect(sichtbar(1)).toBe(true)
      // What stays at the lower edge of the list covers no row either.
      const leiste = Array.from(dokument.querySelectorAll('button')).find((knopf) => knopf.textContent === 'Freigabe zeigen')?.parentElement
      Object.defineProperty(leiste, 'offsetHeight', { value: 60 })
      await druecken(aufgabe(5))
      expect(100 * 5 + 100 - stand()).toBeLessThanOrEqual(440)
      expect([dokument.documentElement.scrollTop, gerollt.length]).toEqual([0, 0])
    } finally {
      Baustein.prototype.getBoundingClientRect = echtes
      Baustein.prototype.scrollIntoView = scrollIntoView
    }
  })

  test('Grobentwurf wartet, ist gescheitert, Quellen fehlen, noch leer', async () => {
    for (const [mehr, satz] of [
      [{ grobentwurf: 'queued' }, 'Der Aufbau wird gerade geplant.'],
      [{ grobentwurf: 'running' }, 'Der Aufbau wird gerade geplant.'],
      [{ grobentwurf: 'fehler' }, 'Der Aufbau ließ sich nicht planen.'],
      [{ quellen_bereit: false }, 'Die Quellen dieses Kurses sind gerade nicht lesbar. Einige Prüfungen fehlen deshalb.'],
      [{}, 'Dieser Kurs hat noch keine Aufgaben.'],
    ] as Array<[Partial<Kursstand>, string]>) {
      for (const admin of [false, true]) {
        const daten = kurs([], mehr)
        const { api, feld, text, seite: dokument } = await seite({ kurse: admin ? daten : ohneRechte(daten) })
        expect(text()).toContain(satz)
        expect(text().includes('noch keine Aufgaben')).toBe(!mehr.grobentwurf)
        // Whoever may change the course can talk about it in any of these states.
        expect([feld() !== null, dokument.querySelector('[role="tablist"]') !== null]).toEqual([admin, admin])
        expect(api.aufrufe.map(({ weg }) => weg).sort()).toEqual(admin ? [WEG, GESPRAECH] : [WEG])
        buehneAbbauen()
      }
    }
  })
})

describe('Vorschau', () => {
  test('der Rahmen ist abgeschottet und verrät seine Adresse nicht', async () => {
    const { rahmen } = await seite()
    expect(rahmen()?.getAttribute('title')).toBe('Vorschau der Aufgabe')
    expect(rahmen()?.getAttribute('sandbox')).toBe('allow-scripts allow-popups allow-popups-to-escape-sandbox')
    expect(rahmen()?.getAttribute('referrerpolicy')).toBe('no-referrer')
  })

  test('die Höhe kommt nur vom Fenster des Rahmens, in Grenzen; ohne Meldung gilt die Mindesthöhe', async () => {
    const { aufgabe, druecken, melden, rahmen } = await seite()
    const eigenes = () => rahmen()?.contentWindow
    expect(eigenes()).toBeTruthy()
    expect(rahmen()?.style.height).toBe('240px')

    await melden(hoehe(900), window)
    await melden(hoehe(900), null)
    await melden(hoehe(900), {})
    expect(rahmen()?.style.height).toBe('240px')

    await melden(hoehe(900), eigenes())
    expect(rahmen()?.style.height).toBe('900px')
    for (const falsch of [null, 'x', { hoehe: 500 }, { typ: 'anderes', hoehe: 500 }, hoehe('500'), hoehe(Number.NaN), hoehe(Infinity)]) {
      await melden(falsch, eigenes())
    }
    expect(rahmen()?.style.height).toBe('900px')
    await melden(hoehe(50_000), eigenes())
    expect(rahmen()?.style.height).toBe('4000px')
    await melden(hoehe(-5), eigenes())
    expect(rahmen()?.style.height).toBe('240px')

    // The next task starts anew, and the frame that is gone has no say in it.
    const altes = eigenes()
    await druecken(aufgabe(2))
    await melden(hoehe(900), altes)
    expect(rahmen()?.style.height).toBe('240px')
  })

  test('bis zur ersten Meldung oder bis er geladen ist, steht über dem Rahmen, dass er lädt', async () => {
    const LAEDT = 'Vorschau wird geladen …'
    // This page calls a frame loaded at once; here it takes its time.
    const senden = Baustein.prototype.dispatchEvent
    Baustein.prototype.dispatchEvent = function langsam(ereignis) {
      return this.tagName === 'IFRAME' && ereignis.type === 'load' ? true : senden.call(this, ereignis)
    }
    try {
      const { aufgabe, druecken, melden, rahmen, seite: dokument, tafel } = await seite()
      expect(tafel()).toContain(LAEDT)
      // In the place of the frame, not above it: nothing moves when it goes.
      expect(rahmen()?.parentElement?.querySelector('[role="status"]')?.className).toContain('absolute')
      await melden(hoehe(500), window)
      expect(tafel()).toContain(LAEDT)
      await melden(hoehe(500), rahmen()?.contentWindow)
      expect(tafel()).not.toContain(LAEDT)

      await druecken(aufgabe(2))
      expect(tafel()).toContain(LAEDT)
      Baustein.prototype.dispatchEvent = senden
      await act(async () => { rahmen()?.dispatchEvent(new (dokument.defaultView as Window & typeof globalThis).Event('load')) })
      expect(tafel()).not.toContain(LAEDT)
    } finally {
      Baustein.prototype.dispatchEvent = senden
    }
  })

  test('ohne Vorschau steht ein Satz statt des Rahmens', async () => {
    const faelle: Array<[Partial<AufgabenZeile>, Partial<AufgabeDetail>, string]> = [
      [{ zustand: 'idee', fassung: null }, { fassung: null, loesung: null }, 'Diese Aufgabe ist noch eine Idee und hat keinen Inhalt.'],
      [{ zustand: 'in_arbeit', fassung: null }, { fassung: null, loesung: null }, 'Diese Aufgabe wird gerade gebaut.'],
      [{}, { geloescht: true, nummer: null, ansicht_url: null }, 'Diese Aufgabe ist gelöscht.'],
      [{ zustand: 'blockiert' }, { ansicht_url: null, loesung: null }, 'Der Inhalt dieser Aufgabe ist nicht lesbar.'],
      [{}, { ansicht_url: 'javascript:alert(1)' }, 'lässt sich hier nicht anzeigen'],
      [{}, { ansicht_url: '/verwaltung' }, 'lässt sich hier nicht anzeigen'],
    ]
    for (const [mehrZeile, mehr, satz] of faelle) {
      const { rahmen, tafel, seite: dokument } = await seite({
        kurse: kurs([zeile(1, mehrZeile)]),
        vorbereiten: (api) => api.statt(wegZu(1), () => Response.json(detail(1, mehr))),
      })
      expect(rahmen()).toBeNull()
      expect(tafel()).toContain(satz)
      expect(dokument.querySelector('details') === null).toBe(mehr.fassung === null)
      buehneAbbauen()
    }
  })
})

test('Lösung und Befunde sind eingeklappt, die Zahl der Hinweise steht im Titel', async () => {
  const befunde = [{ text: 'Zwei Antworten passen.', blockiert: true }, { text: 'Recht kurz.', blockiert: false }]
  for (const [mehr, titel] of [
    [{ befunde }, 'Lösung und Prüfung (2 Hinweise)'],
    [{ befunde: befunde.slice(1) }, 'Lösung und Prüfung (1 Hinweis)'],
    [{}, 'Lösung und Prüfung (keine Hinweise)'],
  ] as Array<[Partial<AufgabeDetail>, string]>) {
    const { seite: dokument } = await seite({
      vorbereiten: (api) => api.statt(wegZu(1), () => Response.json(detail(1, { lektion: 'Lektionstext', ...mehr }))),
    })
    const klappe = dokument.querySelector('details')
    expect(klappe?.hasAttribute('open')).toBe(false)
    expect(klappe?.querySelector('summary')?.textContent).toBe(titel)
    expect(klappe?.textContent).toContain('Lösung 1')
    expect(klappe?.textContent).toContain('Lektionstext')
    if (mehr.befunde?.length === 2) {
      expect(Array.from(klappe?.querySelectorAll('li') ?? []).map((li) => li.textContent))
        .toEqual(['Blockiert die FreigabeZwei Antworten passen.', 'HinweisRecht kurz.'])
    }
    buehneAbbauen()
  }
})

describe('Formeln', () => {
  const PROZENT = 'Wie viel sind $15$ % von $200$ €?'
  /** What is read out: without the parts that are only for the eye. */
  const vorgelesen = (element: Element | null | undefined) => {
    const kopie = element?.cloneNode(true) as Element | undefined
    kopie?.querySelectorAll('[aria-hidden="true"]').forEach((teil) => teil.remove())
    return kopie?.textContent?.replace(/\s+/g, ' ').trim()
  }
  const mitTexten = (text: string, mehr: Partial<Kursstand>) => seite({
    kurse: kurs([zeile(1, { titel: text })], { geloescht: [{ task_id: id(5), titel: text, fassung: 1 }], ...mehr }),
    vorbereiten: (api) => api.statt(wegZu(1), () => Response.json(detail(1, {
      titel: text, loesung: text, befunde: [{ text, blockiert: false }],
      fassungen: [{ number: 1, art: 'neu', reason: text, created_at: '2026-12-12T09:30:00Z' }],
    }))),
  })
  const orte = (dokument: Document) => ({
    zeile: dokument.querySelector('li > button[aria-current]'),
    kopf: dokument.querySelector('#kursseite-aufgabe'),
    geloescht: dokument.querySelector(`[id$="${id(5)}"]`),
    fassung: Array.from(dokument.querySelectorAll('li > button')).find((knopf) => knopf.textContent?.startsWith('Fassung 1')),
    ...Object.fromEntries(Array.from(dokument.querySelectorAll('details li > div[dir="auto"], details h3 + div')).map((ort, stelle) => [`text ${stelle}`, ort])),
  })

  test('in Mathe sind sie überall gesetzt, und Knöpfe und Überschrift lesen sich einmal und verständlich', async () => {
    const { seite: dokument } = await mitTexten(PROZENT, { kapitel: [{ titel: 'Zu $\\frac{1}{2}$', aufgaben: [zeile(1, { titel: PROZENT })] }] })
    const alle = Object.entries(orte(dokument))
    expect(alle.length).toBe(6)
    for (const [name, ort] of alle) {
      expect([name, ort?.querySelectorAll('.katex').length]).toEqual([name, 2])
      expect(ort?.textContent).not.toContain('$')
    }
    const { zeile: eine, kopf, geloescht, fassung } = orte(dokument)
    expect(vorgelesen(eine)).toBe('1 Wie viel sind 15 % von 200 €? Auswahl Geprüft')
    expect(vorgelesen(kopf)).toBe('Aufgabe 1: Wie viel sind 15 % von 200 €?')
    expect(vorgelesen(geloescht)).toBe('Wie viel sind 15 % von 200 €?')
    expect(vorgelesen(fassung)).toBe('Fassung 1 · 12.12.2026 · Wie viel sind 15 % von 200 €?')
    expect(vorgelesen(dokument.querySelector('[aria-labelledby="kursseite-aufbau"] h3'))).toBe('1. Zu 1/2')
  })

  test('in Terminal und Consulting ist das Zeichen keins für Formeln', async () => {
    for (const fach of ['terminal', 'consulting'] as const) {
      for (const text of ['Eigene Dokumente über $env: anzeigen', 'Was ergibt $a + $b und $c$?']) {
        const { seite: dokument } = await mitTexten(text, { fach })
        expect(dokument.querySelector('.katex')).toBeNull()
        for (const [name, ort] of Object.entries(orte(dokument))) expect([name, ort?.textContent?.includes(text)]).toEqual([name, true])
        buehneAbbauen()
      }
    }
  })

  test('eine abgesetzte Formel steht in keinem Absatz, dort dürfte sie nicht stehen', async () => {
    const { seite: dokument } = await mitTexten('Es gilt $$x^2$$ immer.', {})
    expect(dokument.querySelectorAll('.katex-display').length).toBe(2)
    expect(dokument.querySelectorAll('p div').length).toBe(0)
  })

  test('eine kaputte Formel bleibt Text, die Seite steht', async () => {
    const kaputt = 'Wie groß ist $\\frac{1}{$ und $x$?'
    const { rahmen, seite: dokument } = await mitTexten(kaputt, {})
    expect(rahmen()).not.toBeNull()
    for (const [name, ort] of Object.entries(orte(dokument))) {
      expect([name, ort?.textContent?.includes('$\\frac{1}{$'), ort?.querySelectorAll('.katex').length]).toEqual([name, true, 1])
    }
  })
})

describe('Wenn etwas fehlt', () => {
  test('kein solcher Kurs, auch bei einer Adresse, die keine Kennung ist: dann ohne Anfrage', async () => {
    const satz = 'Diesen Kurs gibt es hier nicht.'
    const fremd = await seite({ vorbereiten: (api) => api.statt(WEG, () => Response.json({ detail: 'Not Found' }, { status: 404 })) })
    expect(fremd.text()).toContain(satz)
    expect(fremd.gefragt(WEG)).toBe(1)
    expect(fremd.knopf('Zur Verwaltung')?.getAttribute('href')).toMatch(/\/verwaltung$/)
    expect(fremd.knopf('Erneut versuchen')).toBeUndefined()
    buehneAbbauen()

    for (const kennung of ['k1', `course_${KURS}`, `${KURS}x`]) {
      const { api, text } = await seite({ kennung })
      expect(text()).toContain(satz)
      expect(api.aufrufe).toEqual([])
      buehneAbbauen()
    }
  })

  test('nicht erreichbar: Satz und „Erneut versuchen“, danach steht der Kurs da', async () => {
    const { druecken, nachFehler, rahmen, stelle, text } = await seite({ vorbereiten: (api) => api.statt(WEG, ausfall) })
    await nachFehler()
    expect(text()).toContain('Die Werkstatt ist gerade nicht erreichbar. Bitte versuchen Sie es gleich noch einmal.')
    stelle(kurs([zeile(1)]))
    await druecken('Erneut versuchen')
    expect(text()).not.toContain('nicht erreichbar')
    expect(rahmen()).not.toBeNull()
  })

  test('fällt nur die Aufgabe aus, bleibt der Aufbau', async () => {
    const { aufgabe, druecken, nachFehler, stelleAufgabe, rahmen, tafel } = await seite({ vorbereiten: (api) => api.statt(wegZu(1), ausfall) })
    await nachFehler()
    expect(tafel()).toContain('nicht erreichbar')
    expect(aufgabe(2)).toBeDefined()
    stelleAufgabe(1)
    await druecken('Erneut versuchen')
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 1))
  })

  test('eine Aufgabe, die es im Kurs nicht gibt, und ein Kurs außerhalb der Werkstatt', async () => {
    const fremd = await seite({
      suche: `?aufgabe=${id(9)}`,
      vorbereiten: (api) => api.statt(wegZu(9), () => Response.json({ detail: { code: 'aufgabe_unbekannt' } }, { status: 404 })),
    })
    expect(fremd.tafel()).toContain('Diese Aufgabe gibt es in diesem Kurs nicht.')
    expect(fremd.aufgabe(1)).toBeDefined()
    buehneAbbauen()

    const { api, text } = await seite({ kurse: ohneRechte({ ...kurs([]), stand: null }) })
    expect(text()).toBe('Dieser Kurs liegt noch nicht in der Werkstatt.')
    expect(api.aufrufe.length).toBe(1)
  })
})

describe('Solange gebaut wird', () => {
  const imBau = (mehr: Partial<AufgabenZeile> = {}) => kurs([zeile(1, { zustand: 'in_arbeit', fassung: null, art: null, ...mehr }), zeile(2)])

  test('gefragt wird alle zehn Sekunden, sonst nicht', async () => {
    for (const [daten, laeuft] of [
      [imBau(), true], [kurs([zeile(1)], { grobentwurf: 'queued' }), true], [kurs([], { grobentwurf: 'running' }), true],
      [kurs([zeile(1), zeile(2, { zustand: 'idee', fassung: null })]), false], [kurs([], { grobentwurf: 'fehler' }), false],
    ] as Array<[Kursseite, boolean]>) {
      await seite({ kurse: daten })
      expect(takte.size).toBe(laeuft ? 1 : 0)
      buehneAbbauen()
      expect(takte.size).toBe(0)
    }
  })

  test('die fertige Aufgabe erscheint von selbst, danach ruht der Takt', async () => {
    const { gefragt, rahmen, stelle, stelleAufgabe, tafel, takt } = await seite({
      kurse: imBau(), vorbereiten: (api) => api.statt(wegZu(1), () => Response.json(detail(1, { fassung: null, art: null, loesung: null }))),
    })
    expect(tafel()).toContain('wird gerade gebaut')
    await takt()
    expect([gefragt(WEG), gefragt(wegZu(1))]).toEqual([2, 1])

    stelle(kurs([zeile(1), zeile(2)]))
    stelleAufgabe(1)
    await takt()
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 1))
    expect(tafel()).not.toContain('wird gerade gebaut')
    expect(takte.size).toBe(0)
  })

  test('eine Antwort von vor der Änderung zählt nicht', async () => {
    let alteAntwort: (_antwort: Response) => void = () => undefined
    const { rahmen, stelle, stelleAufgabe, takt, ruhe } = await seite({
      kurse: imBau(),
      vorbereiten: (api) => api.statt(wegZu(1), () => new Promise<Response>((fertig) => { alteAntwort = fertig })),
    })
    stelle(kurs([zeile(1), zeile(2)]))
    stelleAufgabe(1)
    await takt()
    await act(async () => alteAntwort(Response.json(detail(1, { fassung: null, loesung: null }))))
    await ruhe()
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 1))
  })

  test('während des Neuladens und nach einem Ausfall bleibt der alte Stand stehen', async () => {
    let weiter: (_antwort: Response) => void = () => undefined
    const { api, aufgabe, nachFehler, rahmen, stelle, tafel, takt, text } = await seite({ kurse: imBau({ fassung: 1 }) })
    const vorher = rahmen()

    api.statt(wegZu(1), () => new Promise<Response>((fertig) => { weiter = fertig }))
    stelle(kurs([zeile(1, { fassung: 2 }), zeile(2, { zustand: 'in_arbeit' })]))
    await takt()
    expect(rahmen()).toBe(vorher)
    expect(text()).not.toContain('geladen')
    await act(async () => weiter(Response.json(detail(1, { fassung: 2 }))))
    await nachFehler()
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 2))

    api.statt(WEG, ausfall)
    await takt()
    await nachFehler()
    expect(text()).toContain('nicht erreichbar')
    expect(aufgabe(2)).toBeDefined()
    expect(tafel()).toContain('Fassung 2')
  })

  test('ein bloßer neuer Link lädt den Rahmen nicht neu, eine neue Fassung und ein neues Fach schon', async () => {
    const { rahmen, stelle, stelleAufgabe, takt } = await seite({ kurse: imBau({ fassung: 1 }) })
    const erster = rahmen()

    stelle(kurs([zeile(1, { zustand: 'hinweis' }), zeile(2, { zustand: 'in_arbeit' })]))
    stelleAufgabe(1, { ansicht_url: link(1, 1, 2), befunde: [{ text: 'Neu geprüft', blockiert: false }] })
    await takt()
    expect(document.body.textContent).toContain('Neu geprüft')
    expect(rahmen()).toBe(erster)
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 1))

    stelle(kurs([zeile(1, { zustand: 'hinweis' }), zeile(2, { zustand: 'in_arbeit' })], { fach: 'terminal' }))
    await takt()
    const zweiter = rahmen()
    expect(zweiter).not.toBe(erster)
    expect(zweiter?.getAttribute('src')).toBe(link(1, 1, 2))

    stelle(kurs([zeile(1, { fassung: 2 }), zeile(2, { zustand: 'in_arbeit' })], { fach: 'terminal' }))
    stelleAufgabe(1, { fassung: 2 })
    await takt()
    expect(rahmen()).not.toBe(zweiter)
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 2))
  })

  test('nach einem Fachwechsel gilt der Link der neuen Antwort, bis dahin bleibt der alte Rahmen', async () => {
    const { druecken, nachFehler, rahmen, stelle, stelleAufgabe, tafel, takt, api } = await seite({ kurse: imBau({ fassung: 1 }) })
    const erster = rahmen()
    const terminal = kurs([zeile(1), zeile(2, { zustand: 'in_arbeit' })], { fach: 'terminal' })

    stelle(terminal)
    api.statt(wegZu(1), ausfall)
    await takt()
    await nachFehler()
    expect(tafel()).toContain('nicht erreichbar')
    expect(rahmen()).toBe(erster)

    stelleAufgabe(1, { ansicht_url: link(1, 1, 2) })
    await druecken('Erneut versuchen')
    expect(tafel()).not.toContain('nicht erreichbar')
    expect(rahmen()).not.toBe(erster)
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 1, 2))

    stelle({ ...terminal, stand: { ...terminal.stand!, fach: 'consulting' } })
    stelleAufgabe(1, { ansicht_url: link(1, 1, 3) })
    await takt()
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 1, 3))
  })

  test('scheitert die erste Anfrage nach dem Wiederöffnen, gilt der Link der nächsten Antwort', async () => {
    const { api, aufgabe, druecken, nachFehler, rahmen, stelle, stelleAufgabe, tafel, takt } = await seite({
      kurse: kurs([zeile(1), zeile(2, { zustand: 'in_arbeit' })]),
    })
    await druecken(aufgabe(2))
    api.statt(wegZu(1), ausfall)
    await druecken(aufgabe(1))
    await nachFehler()
    expect(tafel()).toContain('nicht erreichbar')
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 1))

    stelleAufgabe(1, { ansicht_url: link(1, 1, 2) })
    await druecken('Erneut versuchen')
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 1, 2))

    // From then on it stays.
    const danach = rahmen()
    stelle(kurs([zeile(1, { zustand: 'hinweis' }), zeile(2, { zustand: 'in_arbeit' })]))
    stelleAufgabe(1, { ansicht_url: link(1, 1, 3), befunde: [{ text: 'Neu geprüft', blockiert: false }] })
    await takt()
    expect(tafel()).toContain('Neu geprüft')
    expect(rahmen()).toBe(danach)
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 1, 2))
  })

  test('ein neuer Link bekommt einen neuen Rahmen in der alten Höhe; meldet er nichts, gilt die Mindesthöhe', async () => {
    for (const meldet of [true, false]) {
      let weiter: (_antwort: Response) => void = () => undefined
      const { api, aufgabe, druecken, melden, nachFehler, rahmen, ruhe } = await seite()
      await druecken(aufgabe(2))
      api.statt(wegZu(1), () => new Promise<Response>((fertig) => { weiter = fertig }))
      await druecken(aufgabe(1))
      const alter = rahmen()
      await melden(hoehe(700), alter?.contentWindow)

      await act(async () => weiter(Response.json(detail(1, { ansicht_url: link(1, 1, 2) }))))
      await ruhe()
      expect(rahmen()).not.toBe(alter)
      expect(rahmen()?.getAttribute('src')).toBe(link(1, 1, 2))
      expect(rahmen()?.style.height).toBe('700px')

      if (meldet) await melden(hoehe(500), rahmen()?.contentWindow)
      await act(async () => { rahmen()?.dispatchEvent(new window.Event('load')) })
      await nachFehler()
      expect(rahmen()?.style.height).toBe(meldet ? '500px' : '240px')
      buehneAbbauen()
    }
  })

  test('nach einer Ablehnung ruht der Takt, nach einem Ausfall nicht', async () => {
    for (const [status, detailText, laeuft] of [
      [401, 'Not authenticated', false], [403, { code: 'MFA_REQUIRED_BY_ORG' }, false], [404, 'Not Found', false],
      [503, { code: 'werkstatt_nicht_erreichbar' }, true],
    ] as Array<[number, unknown, boolean]>) {
      const { api, gefragt, nachFehler, takt } = await seite({ kurse: imBau() })
      api.statt(WEG, () => Response.json({ detail: detailText }, { status }))
      await takt()
      if (laeuft) await nachFehler()
      expect(takte.size).toBe(laeuft ? 1 : 0)
      const bisher = gefragt(WEG)
      await takt()
      expect(gefragt(WEG) > bisher).toBe(laeuft)
      buehneAbbauen()
    }
  })

  test('wieder geöffnet gilt der neue Link, der alte kann abgelaufen sein', async () => {
    const { aufgabe, druecken, rahmen, stelleAufgabe } = await seite()
    await druecken(aufgabe(2))
    stelleAufgabe(1, { ansicht_url: link(1, 1, 2) })
    await druecken(aufgabe(1))
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 1, 2))
  })
})

describe('Wer angemeldet ist', () => {
  test('ein Personenwechsel zeigt nichts von der vorigen Person', async () => {
    const { anfragen, seite: dokument, stocken, text, zeigen } = await seite()
    expect(text()).toContain('Kurvendiskussion')
    stocken()
    await zeigen(B)
    expect(text()).not.toContain('Kurvendiskussion')
    expect(text()).not.toContain('Lösung')
    expect(dokument.querySelector('iframe')).toBeNull()
    expect(anfragen.at(-1)).toStartWith('2 ')
  })

  test('die zweite Person ohne Zugang bekommt den Satz, nicht den Kurs der ersten', async () => {
    const { text, zeigen } = await seite({
      antworten: (_url, von) => (von === '2' ? Response.json({ detail: 'Not Found' }, { status: 404 }) : undefined),
    })
    await zeigen(B)
    expect(text()).toContain('Diesen Kurs gibt es hier nicht.')
    expect(text()).not.toContain('Titel 1')
  })

  test('abgemeldet steht der Weg zur Anmeldung da, ohne Lösung und ohne Anfrage', async () => {
    const { anfragen, knopf, text, zeigen } = await seite()
    const bisher = anfragen.length
    await zeigen(ABGEMELDET)
    expect(knopf('Zur Anmeldung')?.getAttribute('href')).toBe(`/login?next=${encodeURIComponent(`/verwaltung/kurse/${KURS}`)}`)
    expect(text()).not.toContain('Lösung')
    expect(anfragen.length).toBe(bisher)
  })

  test('der Weg zur Anmeldung behält Aufgabe und Fassung', async () => {
    const { knopf } = await seite({ sitzung: ABGEMELDET, suche: `?aufgabe=${id(2)}&fassung=3&fremd=1` })
    const ziel = new URL(knopf('Zur Anmeldung')?.getAttribute('href') ?? '', 'http://127.0.0.1').searchParams.get('next')
    expect(ziel).toBe(`/verwaltung/kurse/${KURS}?aufgabe=${id(2)}&fassung=3`)
  })

  test('kam nur das Profil nicht an, steht statt endlosem Laden der Weg zur Anmeldung da; Gezeigtes bleibt', async () => {
    const ohneProfil: UseSessionReturn = { ...A, status: 'unauthenticated' }
    const neu = await seite({ sitzung: ohneProfil })
    expect(neu.knopf('Zur Anmeldung')).toBeDefined()
    expect(neu.api.aufrufe).toEqual([])
    buehneAbbauen()

    const offen = await seite()
    await offen.zeigen(ohneProfil)
    expect(offen.rahmen()).not.toBeNull()
  })
})

describe('Tastatur und schmale Seite', () => {
  const gewaehlt = (tab: HTMLElement | undefined) => tab?.getAttribute('aria-selected')

  test('zwei echte Reiter, mit den Pfeiltasten zu wechseln', async () => {
    const { reiter, seite: dokument, taste } = await seite({ kurse: ohneRechte(kurs([zeile(1), zeile(2)])) })
    expect(Array.from(dokument.querySelectorAll('[role="tab"]')).map((tab) => tab.textContent)).toEqual(['Aufbau', 'Aufgabe'])
    expect(gewaehlt(reiter('Aufbau'))).toBe('true')
    await act(async () => reiter('Aufbau')?.focus())
    await taste('ArrowRight')
    expect(gewaehlt(reiter('Aufgabe'))).toBe('true')
    expect(dokument.activeElement).toBe(reiter('Aufgabe') ?? null)
    const offen = Array.from(dokument.querySelectorAll('[role="tabpanel"]')).filter((tafel) => tafel.getAttribute('data-state') === 'active')
    expect(offen.map((tafel) => tafel.getAttribute('aria-labelledby'))).toEqual([reiter('Aufgabe')?.id ?? null])
    await taste('ArrowLeft')
    expect(gewaehlt(reiter('Aufbau'))).toBe('true')
  })

  test('eine Auswahl wechselt zur Aufgabe und nimmt die Tastatur mit, Zurück führt zum Aufbau', async () => {
    const { aufgabe, druecken, reiter, seite: dokument, taste, zurueck } = await seite()
    await druecken(aufgabe(2))
    expect(gewaehlt(reiter('Aufgabe'))).toBe('true')
    expect(dokument.activeElement).toBe(reiter('Aufgabe') ?? null)
    // The same one again, with nothing to change in the address.
    await taste('ArrowLeft')
    expect(gewaehlt(reiter('Aufbau'))).toBe('true')
    await druecken(aufgabe(2))
    expect(gewaehlt(reiter('Aufgabe'))).toBe('true')
    await zurueck('')
    expect(gewaehlt(reiter('Aufbau'))).toBe('true')
  })

  test('auf der breiten Seite, ohne Reiter, bleibt die Tastatur in der Liste', async () => {
    const { aufgabe, druecken, seite: dokument } = await seite({ breite: 1440 })
    await druecken(aufgabe(2))
    expect(dokument.activeElement).toBe(aufgabe(2) ?? null)
  })

  test('die Flächen selbst sind keine Haltepunkte der Tastatur', async () => {
    const { seite: dokument } = await seite()
    const flaechen = Array.from(dokument.querySelectorAll('[role="tabpanel"]'))
    expect(flaechen.map((tafel) => tafel.getAttribute('tabindex'))).toEqual([null, null, null])
  })

  test('mit einer Aufgabe in der Adresse beginnt die Seite bei ihr', async () => {
    const { reiter } = await seite({ suche: `?aufgabe=${id(2)}` })
    expect(gewaehlt(reiter('Aufgabe'))).toBe('true')
  })
})

const abgelehnt = (status: number, code: string, mehr: object = {}) =>
  () => Response.json({ detail: { code, message: 'roher Text', ...mehr } }, { status })
const NICHT_ERREICHBAR = 'Die Werkstatt ist gerade nicht erreichbar.'
const angesagt = (dokument: Document) => Array.from(dokument.querySelectorAll('[role="status"]')).map((zeile) => zeile.textContent)

describe('Fassungen', () => {
  const fassungen = (neueste: number) => Array.from({ length: neueste }, (_, stelle) => neueste - stelle)
    .map((number) => ({ number, art: 'geaendert', reason: `Grund ${number}`, created_at: '2026-12-12T09:30:00Z' }))
  const HOLEN = `POST ${WEG.slice(4)}/aufgaben/${id(1)}/zurueckholen`
  const ZURUECK = 'Zu dieser Fassung zurück'

  /** Task 1 with four versions; `bei` says what the service shows from then on. */
  async function mitFassungen({ kurse = kurs([zeile(1, { fassung: 4 }), zeile(2)]), suche = '' } = {}) {
    const stellen = (api: ReturnType<typeof dienst>, neueste: number) => {
      const stand = { neueste, fassungen: fassungen(neueste) }
      api.statt(wegZu(1), () => Response.json(detail(1, { fassung: neueste, ...stand })))
      api.statt(wegZu(1, 2), () => Response.json(detail(1, { fassung: 2, ...stand })))
    }
    const bild = await seite({ kurse, suche, vorbereiten: (api) => stellen(api, 4) })
    return {
      ...bild,
      bei: (neueste: number, mehr: Partial<AufgabenZeile> = {}) => {
        stellen(bild.api, neueste)
        bild.stelle(kurs([zeile(1, { fassung: neueste }), zeile(2, mehr)]))
      },
      liste: () => Array.from(bild.seite.querySelectorAll('details')).find((klappe) => klappe.textContent?.startsWith('Fassungen')),
      kopf: () => bild.seite.querySelector('#kursseite-aufgabe'),
    }
  }

  test('eingeklappt mit Datum und Grund; ein Klick zeigt eine ältere, „Aktuelle zeigen“ führt zurück', async () => {
    const { druecken, knopf, kopf, liste, rahmen, seite: dokument, tafel } = await mitFassungen()
    expect(liste()?.hasAttribute('open')).toBe(false)
    expect(Array.from(liste()?.querySelectorAll('button') ?? []).map((eine) => eine.textContent)).toEqual([
      'Fassung 4 · 12.12.2026 · Grund 4', 'Fassung 3 · 12.12.2026 · Grund 3',
      'Fassung 2 · 12.12.2026 · Grund 2', 'Fassung 1 · 12.12.2026 · Grund 1',
    ])
    expect(tafel()).not.toContain('Sie sehen Fassung')
    expect(knopf(ZURUECK)).toBeUndefined()

    const zweite = knopf('Fassung 2 · 12.12.2026 · Grund 2')
    await druecken(zweite)
    expect(adresse.geschoben).toEqual([`?aufgabe=${id(1)}&fassung=2`])
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 2))
    expect(tafel()).toContain('Sie sehen Fassung 2. Aktuell ist Fassung 4.')
    expect(zweite?.getAttribute('aria-current')).toBe('true')
    expect(dokument.activeElement).toBe(zweite ?? null)

    await druecken('Aktuelle zeigen')
    expect(adresse.geschoben.at(-1)).toBe(`?aufgabe=${id(1)}`)
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 4))
    expect(tafel()).not.toContain('Sie sehen Fassung')
    expect(dokument.activeElement).toBe(kopf())

    // The newest from the list is no older one either.
    await druecken(zweite)
    await druecken('Fassung 4 · 12.12.2026 · Grund 4')
    expect(adresse.geschoben.at(-1)).toBe(`?aufgabe=${id(1)}`)
  })

  test('bis eine Fassung da ist, bleibt die vorige stehen, ohne sich als die neue auszugeben', async () => {
    let weiter: (_antwort: Response) => void = () => undefined
    const { api, druecken, knopf, liste, rahmen, ruhe, tafel } = await mitFassungen()
    const vorher = rahmen()
    api.statt(wegZu(1, 2), () => new Promise<Response>((fertig) => { weiter = fertig }))
    await druecken('Fassung 2 · 12.12.2026 · Grund 2')
    expect(rahmen()).toBe(vorher)
    expect(liste()).toBeDefined()
    expect(tafel()).toContain('Fassung 2 wird geladen …')
    expect(knopf(ZURUECK)).toBeUndefined()

    await act(async () => weiter(Response.json(detail(1, { fassung: 2, neueste: 4, fassungen: fassungen(4) }))))
    await ruhe()
    expect(tafel()).not.toContain('wird geladen')
    expect(knopf(ZURUECK)).toBeDefined()
  })

  test('der Zustand im Kopf gehört zur gezeigten Fassung', async () => {
    const kopfzeile = (tafel: string) => tafel.slice(0, tafel.indexOf('Sie sehen'))
    for (const [befunde, wort] of [
      [[], 'Geprüft'], [[{ text: 'x', blockiert: false }], 'Hinweis'], [[{ text: 'x', blockiert: true }], 'Blockiert die Freigabe'],
    ] as Array<[AufgabeDetail['befunde'], string]>) {
      const { tafel } = await seite({
        kurse: kurs([zeile(1, { fassung: 4, zustand: 'in_arbeit' })]), suche: `?aufgabe=${id(1)}&fassung=2`,
        vorbereiten: (api) => api.statt(wegZu(1, 2), () => Response.json(detail(1, { fassung: 2, neueste: 4, befunde }))),
      })
      expect(kopfzeile(tafel())).toEndWith(wort)
      buehneAbbauen()
    }
  })

  test('auch, solange noch die vorige dasteht; und wo keine zu sehen ist, steht kein Zustand', async () => {
    const { api, druecken, kopf, tafel } = await mitFassungen({
      kurse: kurs([zeile(1, { fassung: 4, zustand: 'hinweis' })]), suche: `?aufgabe=${id(1)}&fassung=2`,
    })
    const kopfzeile = () => kopf()?.nextElementSibling?.textContent
    expect(kopfzeile()).toEndWith('Fassung 2Geprüft')
    api.statt(wegZu(1), () => new Promise<Response>(() => undefined))
    await druecken('Aktuelle zeigen')
    expect(tafel()).toContain('Die aktuelle Fassung wird geladen …')
    expect(kopfzeile()).toEndWith('Fassung 2Geprüft')

    api.statt(wegZu(1, 3), abgelehnt(404, 'fassung_unbekannt'))
    await druecken('Fassung 3 · 12.12.2026 · Grund 3')
    expect(tafel()).toContain('Diese Fassung gibt es nicht.')
    expect(kopfzeile()).toBe('Auswahl')
  })

  test('fällt eine Fassung aus, geht die Tastatur mit ihrer Liste nicht verloren, auch nicht beim erneuten Versuch', async () => {
    const { api, druecken, kopf, rahmen, seite: dokument, tafel } = await mitFassungen()
    api.statt(wegZu(1, 3), abgelehnt(403, 'nein'), () => Response.json(detail(1, { fassung: 3, neueste: 4, fassungen: fassungen(4) })))
    await druecken('Fassung 3 · 12.12.2026 · Grund 3')
    expect(tafel()).toContain('Erneut versuchen')
    expect(dokument.activeElement).toBe(kopf())
    await druecken('Erneut versuchen')
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 3))
    expect(dokument.activeElement).toBe(kopf())
  })

  test('Zurückholen fragt vorher; danach steht die neue Fassung in Vorschau und Aufbau', async () => {
    const { api, bei, dialog, druecken, gefragt, knopf, kopf, rahmen, seite: dokument, tafel } = await mitFassungen({ suche: `?aufgabe=${id(1)}&fassung=2` })
    const ausloeser = knopf(ZURUECK)
    await druecken(ausloeser)
    expect(dialog()?.textContent).toContain('Fassung 2 wird als neue Fassung 5 gespeichert. Am veröffentlichten Kurs ändert sich nichts.')
    await druecken(knopf('Abbrechen', dialog()))
    expect(dialog()).toBeNull()
    expect(dokument.activeElement).toBe(ausloeser ?? null)
    expect(api.geaendert()).toEqual([])

    api.statt(HOLEN, () => { bei(5); return Response.json({ fassung: 5 }) })
    await druecken(ausloeser)
    const vorher = gefragt(WEG)
    await druecken(knopf('Zurückholen', dialog()))
    expect(api.geaendert()).toEqual([{ weg: HOLEN, body: { number: 2, based_on: 4, geloescht: false } }])
    expect(gefragt(WEG)).toBe(vorher + 1)
    expect(adresse.geschoben).toEqual([`?aufgabe=${id(1)}`])
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 5))
    expect(tafel()).toContain('Fassung 5 · 12.12.2026')
    expect(tafel()).not.toContain('Sie sehen Fassung')
    expect(kopf()?.parentElement?.parentElement?.querySelector('[role="status"]')?.textContent).toBe('Fassung 2 ist jetzt die neue Fassung 5.')
    expect(dokument.activeElement).toBe(kopf())
  })

  test('danach blitzt die bisher neueste Fassung nicht noch einmal auf', async () => {
    const { api, dialog, druecken, knopf, rahmen, tafel } = await mitFassungen()
    await druecken('Fassung 2 · 12.12.2026 · Grund 2')
    api.statt(HOLEN, () => {
      api.statt(wegZu(1), () => new Promise<Response>(() => undefined))
      return Response.json({ fassung: 5 })
    })
    await druecken(ZURUECK)
    await druecken(knopf('Zurückholen', dialog()))
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 2))
    expect(tafel()).toContain('Die aktuelle Fassung wird geladen …')
  })

  test('solange geprüft wird, ist der Knopf gesperrt, und ein Doppelklick sendet einmal', async () => {
    let weiter: (_antwort: Response) => void = () => undefined
    const { api, bei, dialog, druecken, knopf, kopf, ruhe, seite: dokument } = await mitFassungen({ suche: `?aufgabe=${id(1)}&fassung=2` })
    api.statt(HOLEN, () => new Promise<Response>((fertig) => { weiter = fertig }))
    await druecken(ZURUECK)
    const ja = knopf('Zurückholen', dialog())
    await act(async () => { ja?.click(); ja?.click() })
    await ruhe()
    expect(api.geaendert().length).toBe(1)
    expect(knopf('Wird geprüft …')?.disabled).toBe(true)
    // The locked button cannot hold the keyboard, the heading above it can.
    expect(dokument.activeElement).toBe(kopf())
    expect(angesagt(dokument)).toContain('Wird geprüft …')
    await druecken('Wird geprüft …')
    expect(dialog()).toBeNull()

    bei(5)
    await act(async () => weiter(Response.json({ fassung: 5 })))
    await ruhe()
    expect(knopf('Wird geprüft …')).toBeUndefined()
    expect(angesagt(dokument)).not.toContain('Wird geprüft …')
    expect(api.geaendert().length).toBe(1)
  })

  test('es gilt die Fassung, die beim Öffnen die neueste war; ein Konflikt zeigt den neuesten Stand und wiederholt nichts', async () => {
    for (const schonGefragt of [false, true]) {
      const { api, bei, dialog, druecken, knopf, rahmen, tafel, takt, zurueck } = await mitFassungen({
        kurse: kurs([zeile(1, { fassung: 4 }), zeile(2, { zustand: 'in_arbeit' })]), suche: `?aufgabe=${id(1)}&fassung=2`,
      })
      if (schonGefragt) await druecken(ZURUECK)
      bei(5, { zustand: 'in_arbeit' })
      await takt()
      expect(tafel()).toContain('Aktuell ist Fassung 5.')
      if (!schonGefragt) await druecken(ZURUECK)
      expect(dialog()?.textContent).toContain('Fassung 2 wird als neue Fassung 5 gespeichert.')

      api.statt(HOLEN, abgelehnt(409, 'konflikt', { neueste: 5 }))
      await druecken(knopf('Zurückholen', dialog()))
      expect(api.geaendert()).toEqual([{ weg: HOLEN, body: { number: 2, based_on: 4, geloescht: false } }])
      expect(tafel()).toContain('Die Aufgabe wurde inzwischen geändert. Sie sehen jetzt den neuesten Stand.')
      expect(knopf('Erneut versuchen')).toBeUndefined()
      expect(rahmen()?.getAttribute('src')).toBe(link(1, 5))
      expect(adresse.geschoben).toEqual([`?aufgabe=${id(1)}`])

      // Going back leads to the older version, and that is not the newest.
      await zurueck(`?aufgabe=${id(1)}&fassung=2`)
      expect(tafel()).toContain('Die Aufgabe wurde inzwischen geändert. Es wurde nichts zurückgeholt.')
      expect(tafel()).not.toContain('neuesten Stand')
      await zurueck(`?aufgabe=${id(1)}`)

      // Opened again, what is the newest by now counts.
      await druecken('Fassung 2 · 12.12.2026 · Grund 2')
      await druecken(ZURUECK)
      expect(dialog()?.textContent).toContain('Fassung 2 wird als neue Fassung 6 gespeichert.')
      await druecken(knopf('Abbrechen', dialog()))
      buehneAbbauen()
      adresse.geschoben = []
    }
  })

  test('wieder geöffnet geht es erst mit der frischen Antwort zurück, die gemerkte kennt die neueste nicht', async () => {
    let weiter: (_antwort: Response) => void = () => undefined
    const { api, dialog, druecken, knopf, rahmen, ruhe } = await mitFassungen()
    await druecken('Fassung 2 · 12.12.2026 · Grund 2')
    expect(knopf(ZURUECK)?.disabled).toBe(false)
    await druecken('Aktuelle zeigen')
    api.statt(wegZu(1, 2), () => new Promise<Response>((fertig) => { weiter = fertig }))
    await druecken('Fassung 2 · 12.12.2026 · Grund 2')
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 2))
    expect(knopf(ZURUECK)?.disabled).toBe(true)

    await act(async () => weiter(Response.json(detail(1, { fassung: 2, neueste: 5, fassungen: fassungen(5) }))))
    await ruhe()
    expect(knopf(ZURUECK)?.disabled).toBe(false)
    await druecken(ZURUECK)
    expect(dialog()?.textContent).toContain('Fassung 2 wird als neue Fassung 6 gespeichert.')
  })

  test('eine gelöschte Aufgabe lässt sich ansehen, aber nicht über eine Fassung zurückholen', async () => {
    const { druecken, knopf, tafel } = await seite({
      kurse: kurs([zeile(2)], { geloescht: [{ task_id: id(1), titel: 'Titel 1', fassung: 4 }] }), suche: `?aufgabe=${id(1)}&fassung=2`,
      vorbereiten: (api) => {
        const geloescht = { geloescht: true, nummer: null, ansicht_url: null, neueste: 4, fassungen: fassungen(4) }
        api.statt(wegZu(1), () => Response.json(detail(1, { ...geloescht, fassung: 4 })))
        api.statt(wegZu(1, 2), () => Response.json(detail(1, { ...geloescht, fassung: 2 })))
      },
    })
    expect(tafel()).toContain('Sie sehen Fassung 2. Aktuell ist Fassung 4.')
    expect(tafel()).toContain('Diese Aufgabe ist gelöscht.')
    expect(knopf(ZURUECK)).toBeUndefined()
    // This one says what it does.
    expect(knopf('Zurückholen')).toBeDefined()
    await druecken('Aktuelle zeigen')
    expect(tafel()).not.toContain('Sie sehen Fassung')
  })

  test('wird die Aufgabe gelöscht, während die Rückfrage steht oder ein Versuch gescheitert ist, geht es hier nicht weiter', async () => {
    const danach = kurs([zeile(2, { zustand: 'in_arbeit' })], { geloescht: [{ task_id: id(1), titel: 'Titel 1', fassung: 4 }] })
    for (const gescheitert of [false, true]) {
      const { api, dialog, druecken, knopf, kopf, ruhe, seite: dokument, stelle, takt, text } = await mitFassungen({
        kurse: kurs([zeile(1, { fassung: 4 }), zeile(2, { zustand: 'in_arbeit' })]), suche: `?aufgabe=${id(1)}&fassung=2`,
      })
      await druecken(ZURUECK)
      const ja = knopf('Zurückholen', dialog())
      // The outline knows first; the task itself is still being asked again.
      const loeschen = () => { stelle(danach); api.statt(wegZu(1, 2), () => new Promise<Response>(() => undefined)) }
      if (gescheitert) {
        api.statt(HOLEN, () => { loeschen(); return Response.json({}, { status: 503 }) })
        await druecken(ja)
      } else {
        loeschen()
        await takt()
        await act(async () => ja?.click())
      }
      await ruhe()
      expect(text()).toContain('Gelöschte Aufgaben (1)')
      expect(dialog()).toBeNull()
      expect(knopf(ZURUECK)).toBeUndefined()
      expect(knopf('Erneut versuchen')).toBeUndefined()
      expect(api.geaendert().length).toBe(gescheitert ? 1 : 0)
      expect(dokument.activeElement).toBe(kopf())
      buehneAbbauen()
    }
  })

  test('ein Konflikt ohne neueste Fassung', async () => {
    const { api, dialog, druecken, knopf, tafel } = await mitFassungen({ suche: `?aufgabe=${id(1)}&fassung=2` })
    api.statt(HOLEN, abgelehnt(409, 'konflikt', { neueste: null }))
    await druecken(ZURUECK)
    await druecken(knopf('Zurückholen', dialog()))
    expect(tafel()).toContain('Die Aufgabe wurde inzwischen geändert.')
    expect(tafel()).not.toContain('null')
  })

  test('wer beim Konflikt schon eine andere Fassung ansieht, liest nicht, das sei der neueste Stand', async () => {
    let weiter: (_antwort: Response) => void = () => undefined
    const { api, dialog, druecken, knopf, rahmen, ruhe, tafel } = await mitFassungen({ suche: `?aufgabe=${id(1)}&fassung=2` })
    api.statt(wegZu(1, 3), () => Response.json(detail(1, { fassung: 3, neueste: 4, fassungen: fassungen(4) })))
    api.statt(HOLEN, () => new Promise<Response>((fertig) => { weiter = fertig }))
    await druecken(ZURUECK)
    await druecken(knopf('Zurückholen', dialog()))
    await druecken('Fassung 3 · 12.12.2026 · Grund 3')
    await act(async () => weiter(abgelehnt(409, 'konflikt', { neueste: 5 })()))
    await ruhe()
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 3))
    expect(tafel()).toContain('Die Aufgabe wurde inzwischen geändert. Es wurde nichts zurückgeholt.')
    expect(tafel()).not.toContain('neuesten Stand')
  })

  test('wird gerade gebaut, gibt es nicht: ein Satz und der neue Kursstand, kein „Erneut versuchen“', async () => {
    for (const [status, code, satz] of [
      [409, 'wird_gebaut', 'Diese Aufgabe wird gerade gebaut. Bitte warten Sie, bis sie fertig ist.'],
      [404, 'fassung_unbekannt', 'Diese Fassung gibt es nicht.'],
      [404, 'aufgabe_unbekannt', 'Diese Aufgabe gibt es in diesem Kurs nicht.'],
    ] as const) {
      const { api, aufgabe, dialog, druecken, gefragt, knopf, seite: dokument, tafel } = await mitFassungen({ suche: `?aufgabe=${id(1)}&fassung=2` })
      api.statt(HOLEN, abgelehnt(status, code))
      await druecken(ZURUECK)
      await druecken(knopf('Zurückholen', dialog()))
      expect(dokument.querySelector('[role="alert"]')?.textContent).toBe(satz)
      expect(tafel()).not.toContain('roher Text')
      expect(knopf('Erneut versuchen')).toBeUndefined()
      expect(gefragt(WEG)).toBe(2)
      expect(api.geaendert().length).toBe(1)

      await druecken(aufgabe(2))
      expect(dokument.querySelector('[role="alert"]')).toBeNull()
      buehneAbbauen()
    }
  })

  test('nicht erreichbar: „Erneut versuchen“ schickt dasselbe noch einmal', async () => {
    const { api, bei, dialog, druecken, knopf, kopf, rahmen, seite: dokument, tafel } = await mitFassungen({ suche: `?aufgabe=${id(1)}&fassung=2` })
    api.statt(HOLEN, () => Response.json({ detail: 'roher Text' }, { status: 500 }))
    await druecken(ZURUECK)
    await druecken(knopf('Zurückholen', dialog()))
    expect(tafel()).toContain(NICHT_ERREICHBAR)
    expect(tafel()).not.toContain('roher Text')
    expect(tafel()).toContain('Sie sehen Fassung 2.')
    expect(knopf(ZURUECK)?.disabled).toBe(false)

    api.statt(HOLEN, () => { bei(5); return Response.json({ fassung: 5 }) })
    await druecken('Erneut versuchen')
    expect(api.geaendert().map(({ body }) => body)).toEqual(Array.from({ length: 2 }, () => ({ number: 2, based_on: 4, geloescht: false })))
    expect(tafel()).not.toContain(NICHT_ERREICHBAR)
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 5))
    expect(dokument.activeElement).toBe(kopf())
  })

  test('wer inzwischen eine andere Aufgabe gewählt hat, bleibt bei ihr', async () => {
    let weiter: (_antwort: Response) => void = () => undefined
    const { api, aufgabe, bei, dialog, druecken, knopf, rahmen, ruhe, tafel } = await mitFassungen({ suche: `?aufgabe=${id(1)}&fassung=2` })
    api.statt(HOLEN, () => new Promise<Response>((fertig) => { weiter = fertig }))
    await druecken(ZURUECK)
    await druecken(knopf('Zurückholen', dialog()))
    await druecken(aufgabe(2))
    bei(5)
    await act(async () => weiter(Response.json({ fassung: 5 })))
    await ruhe()
    expect(rahmen()?.getAttribute('src')).toBe(link(2, 1))
    expect(tafel()).not.toContain('neue Fassung')
    // What came of it waits at the task, until it has been seen.
    await druecken(aufgabe(1))
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 5))
    expect(tafel()).toContain('Fassung 2 ist jetzt die neue Fassung 5.')
    await druecken(aufgabe(2))
    await druecken(aufgabe(1))
    expect(tafel()).not.toContain('neue Fassung')
  })

  test('eine Fassung in der Adresse, die es nicht gibt, lässt den Weg zur aktuellen', async () => {
    const { druecken, rahmen, seite: dokument, kopf, tafel } = await (async () => {
      const bild = await seite({
        suche: `?aufgabe=${id(1)}&fassung=9`, vorbereiten: (api) => api.statt(wegZu(1, 9), abgelehnt(404, 'fassung_unbekannt')),
      })
      return { ...bild, kopf: () => bild.seite.querySelector('#kursseite-aufgabe') }
    })()
    expect(tafel()).toContain('Diese Fassung gibt es nicht.')
    await druecken('Aktuelle zeigen')
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 1))
    expect(dokument.activeElement).toBe(kopf())
  })

  test('ohne Rechte lässt sich alles ansehen, aber nichts ändern', async () => {
    const { druecken, knopf, rahmen, seite: dokument, tafel, text } = await mitFassungen({ kurse: ohneRechte(kurs(
      [zeile(1, { fassung: 4 })], { geloescht: [{ task_id: id(5), titel: 'Alte Aufgabe', fassung: 1 }] },
    )) })
    await druecken('Fassung 2 · 12.12.2026 · Grund 2')
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 2))
    expect(tafel()).toContain('Sie sehen Fassung 2. Aktuell ist Fassung 4.')
    expect(knopf('Aktuelle zeigen')).toBeDefined()
    expect(knopf(ZURUECK)).toBeUndefined()
    expect(text()).toContain('Alte Aufgabe')
    expect(knopf('Zurückholen')).toBeUndefined()
    expect(dokument.querySelector('select')).toBeNull()
    expect(text()).toContain('Mathe · 1 Aufgabe')
  })

  test('ein Personenwechsel oder Abmelden bei offener Rückfrage sendet nichts', async () => {
    for (const danach of [B, ABGEMELDET]) {
      const { api, dialog, druecken, knopf, zeigen } = await mitFassungen({ suche: `?aufgabe=${id(1)}&fassung=2` })
      await druecken(ZURUECK)
      const ja = knopf('Zurückholen', dialog())
      await zeigen(danach)
      expect(dialog()).toBeNull()
      await act(async () => ja?.click())
      if (danach === B) expect(knopf(ZURUECK)).toBeDefined()
      expect(api.geaendert()).toEqual([])
      buehneAbbauen()
    }
  })

  test('was die vorige Person noch angestoßen hat, ändert bei der nächsten nichts mehr', async () => {
    let weiter: (_antwort: Response) => void = () => undefined
    const { api, dialog, druecken, knopf, ruhe, tafel, zeigen } = await mitFassungen({ suche: `?aufgabe=${id(1)}&fassung=2` })
    api.statt(HOLEN, () => new Promise<Response>((fertig) => { weiter = fertig }))
    await druecken(ZURUECK)
    await druecken(knopf('Zurückholen', dialog()))
    await zeigen(B)
    await act(async () => weiter(Response.json({ fassung: 5 })))
    await ruhe()
    expect(adresse.geschoben).toEqual([])
    expect(tafel()).not.toContain('neue Fassung')
    expect(knopf(ZURUECK)?.disabled).toBe(false)
  })
})

describe('Gelöschte Aufgaben', () => {
  const holen = (nummer: number) => `POST ${WEG.slice(4)}/aufgaben/${id(nummer)}/zurueckholen`
  const weg = [{ task_id: id(5), titel: 'Titel 5', fassung: 3 }, { task_id: id(6), titel: 'Titel 6', fassung: null }]
  const reihe = (dokument: Document, titel: string) =>
    Array.from(dokument.querySelectorAll('details li')).find((li) => li.textContent?.includes(titel))

  test('stehen eingeklappt unten im Aufbau; ohne welche fehlt der Abschnitt', async () => {
    const { seite: dokument } = await seite({ kurse: kurs([zeile(1)], { geloescht: weg }) })
    const klappe = dokument.querySelector('[aria-labelledby="kursseite-aufbau"] details')
    expect(klappe?.querySelector('summary')?.textContent).toBe('Gelöschte Aufgaben (2)')
    expect(klappe?.hasAttribute('open')).toBe(false)
    buehneAbbauen()
    expect((await seite()).text()).not.toContain('Gelöschte Aufgaben')
  })

  test('zurückgeholt wird die letzte Fassung, auch eine bloße Idee; danach ist die Aufgabe ausgewählt', async () => {
    for (const [nummer, body, zurueckgegeben] of [
      [5, { number: 3, based_on: 3, geloescht: true }, 4], [6, { number: null, based_on: null, geloescht: true }, null],
    ] as const) {
      const { api, aufgabe, dialog, druecken, knopf, reiter, seite: dokument, stelle, stelleAufgabe, tafel } =
        await seite({ kurse: kurs([zeile(1)], { geloescht: weg }) })
      api.statt(holen(nummer), () => {
        const neu = zurueckgegeben === null ? { fassung: null, art: null } : { fassung: zurueckgegeben }
        stelle(kurs([zeile(1), zeile(nummer, { ...neu, ...(zurueckgegeben === null ? { zustand: 'idee' as const } : {}) })],
          { geloescht: weg.filter(({ task_id }) => task_id !== id(nummer)) }))
        stelleAufgabe(nummer, neu)
        return Response.json({ fassung: zurueckgegeben })
      })
      const ausloeser = knopf('Zurückholen', reihe(dokument, `Titel ${nummer}`))
      expect(dokument.getElementById(ausloeser?.getAttribute('aria-describedby') ?? '')?.textContent).toBe(`Titel ${nummer}`)
      await druecken(ausloeser)
      expect(dialog()).toBeNull()
      expect(api.geaendert()).toEqual([{ weg: holen(nummer), body }])
      expect(adresse.geschoben.at(-1)).toBe(`?aufgabe=${id(nummer)}`)
      expect(aufgabe(nummer)?.getAttribute('aria-current')).toBe('true')
      expect(tafel()).toContain('Die Aufgabe ist wieder da.')
      expect(reiter('Aufgabe')?.getAttribute('aria-selected')).toBe('true')
      expect(dokument.activeElement?.id).toBe('kursseite-aufgabe')
      expect(dokument.querySelector('details summary')?.textContent).toBe('Gelöschte Aufgaben (1)')
      buehneAbbauen()
    }
  })

  test('auch, wenn der Kurs sonst keine Aufgabe hat', async () => {
    const { api, druecken, rahmen, seite: dokument, stelle } = await seite({ kurse: kurs([], { geloescht: weg.slice(0, 1) }) })
    api.statt(holen(5), () => { stelle(kurs([zeile(5)])); return Response.json({ fassung: 4 }) })
    await druecken('Zurückholen')
    expect(rahmen()?.getAttribute('src')).toBe(link(5, 1))
    expect(adresse.geschoben).toEqual([`?aufgabe=${id(5)}`])
    expect(dokument.activeElement?.id).toBe('kursseite-aufgabe')
  })

  test('steht die gelöschte Aufgabe schon in der Adresse, geht nur der Reiter auf', async () => {
    const { api, druecken, reiter, rahmen, seite: dokument, stelle, stelleAufgabe, tafel } = await seite({
      kurse: kurs([zeile(1)], { geloescht: weg }), suche: `?aufgabe=${id(5)}`,
      vorbereiten: (dienste) => dienste.statt(wegZu(5), () => Response.json(detail(5, { geloescht: true, nummer: null, ansicht_url: null }))),
    })
    expect(tafel()).toContain('Diese Aufgabe ist gelöscht.')
    await druecken(reiter('Aufbau'))
    api.statt(holen(5), () => {
      stelle(kurs([zeile(1), zeile(5, { fassung: 4 })]))
      stelleAufgabe(5, { fassung: 4 })
      return Response.json({ fassung: 4 })
    })
    await druecken('Zurückholen')
    expect(adresse.geschoben).toEqual([])
    expect(reiter('Aufgabe')?.getAttribute('aria-selected')).toBe('true')
    expect(rahmen()?.getAttribute('src')).toBe(link(5, 4))
    expect(dokument.activeElement?.id).toBe('kursseite-aufgabe')
  })

  test('hat sie schon jemand anderes geholt, steht sie im Aufbau, und die Tastatur geht zur Überschrift des Kurses', async () => {
    const { api, aufgabe, druecken, knopf, seite: dokument, stelle, text } = await seite({ kurse: kurs([zeile(1)], { geloescht: weg }) })
    api.statt(holen(5), () => {
      stelle(kurs([zeile(1), zeile(5, { fassung: 4 })], { geloescht: weg.slice(1) }))
      return abgelehnt(409, 'konflikt', { neueste: 4 })()
    })
    await druecken(knopf('Zurückholen', reihe(dokument, 'Titel 5')))
    expect(text()).toContain('Die Aufgabe wurde inzwischen geändert.')
    expect(aufgabe(5)).toBeDefined()
    expect(knopf('Erneut versuchen')).toBeUndefined()
    expect(adresse.geschoben).toEqual([])
    expect(dokument.activeElement?.tagName).toBe('H1')
  })

  test('nur eine zur Zeit, ein Doppelklick sendet einmal; nach einem Fehler geht die Tastatur zurück zum Knopf', async () => {
    let weiter: (_antwort: Response) => void = () => undefined
    const { api, druecken, gefragt, knopf, ruhe, seite: dokument, text } = await seite({ kurse: kurs([zeile(1)], { geloescht: weg }) })
    api.statt(holen(5), () => new Promise<Response>((fertig) => { weiter = fertig }))
    const erster = knopf('Zurückholen', reihe(dokument, 'Titel 5'))
    await act(async () => { erster?.focus(); erster?.click(); erster?.click() })
    await ruhe()
    expect(erster?.textContent).toBe('Wird geprüft …')
    expect([erster?.disabled, knopf('Zurückholen', reihe(dokument, 'Titel 6'))?.disabled]).toEqual([true, true])
    expect(api.geaendert().length).toBe(1)

    await act(async () => weiter(abgelehnt(409, 'wird_gebaut')()))
    await ruhe()
    expect(dokument.querySelector('[aria-labelledby="kursseite-aufbau"] [role="alert"]')?.textContent)
      .toBe('Diese Aufgabe wird gerade gebaut. Bitte warten Sie, bis sie fertig ist.')
    expect(gefragt(WEG)).toBe(2)
    expect(erster?.disabled).toBe(false)
    expect(dokument.activeElement).toBe(erster ?? null)

    api.statt(holen(5), () => Response.json({}, { status: 503 }))
    await druecken(erster)
    expect(text()).toContain(NICHT_ERREICHBAR)
    api.statt(holen(5), () => new Promise<Response>((fertig) => { weiter = fertig }))
    await druecken('Erneut versuchen')
    expect(dokument.activeElement?.tagName).toBe('H1')
    await act(async () => weiter(Response.json({ fassung: 4 })))
    await ruhe()
    expect(dokument.activeElement?.id).toBe('kursseite-aufgabe')
    expect(api.geaendert().map(({ body }) => body)).toEqual(Array.from({ length: 3 }, () => ({ number: 3, based_on: 3, geloescht: true })))
  })
})

/** Narrow, one at a time; the outline next to one of the other two; all three. */
const [SCHMAL, MITTEL, BREIT] = [390, 1100, 1440]

const created_at = '2026-12-29T20:00:00Z'
const agent = (id_: string, text = 'Fertig.'): Nachricht => ({ id: id_, art: 'agent', text, created_at })
const mensch = (...aenderungen: Aenderung[]): Nachricht => ({
  id: 'm1', art: 'mensch', text: 'Bitte ändern', created_at, task_id: null, bilder: [],
  runde: { id: 'r1', state: 'fertig', fehler: null, weiter_ab: null, aenderungen },
})
const fassungGeaendert = (nummer: number, fassung: number): Aenderung => ({ art: 'fassung', task_id: id(nummer), fassung })
const flaechen = (dokument: Document) => Object.fromEntries(Array.from(dokument.querySelectorAll('[role="tabpanel"]')).map((tafel) => [
  document.getElementById(tafel.getAttribute('aria-labelledby') ?? '')?.textContent, !tafel.classList.contains('hidden'),
]))
/** The tabs there are to choose from, the open one in brackets. */
const leiste = (dokument: Document) => {
  const liste = dokument.querySelector('[role="tablist"]')
  if (!liste || liste.classList.contains('hidden')) return []
  return Array.from(liste.querySelectorAll('[role="tab"]')).filter((tab) => !tab.classList.contains('hidden'))
    .map((tab) => (tab.getAttribute('aria-selected') === 'true' ? `[${tab.textContent}]` : tab.textContent))
}
const NEU = 'Gespräch Neue Antwort'
/** What a message is about, as it says above the field. */
const bezug = (dokument: Document) => dokument.querySelector('form p[dir="auto"]')?.textContent

describe('Gespräch auf der Kursseite', () => {
  test('je nach Breite stehen eine, zwei oder alle drei Flächen da; das Gespräch gibt es genau einmal', async () => {
    const { breite, druecken, reiter, seite: dokument } = await seite({ breite: SCHMAL })
    expect(leiste(dokument)).toEqual(['[Aufbau]', 'Aufgabe', 'Gespräch'])
    expect(flaechen(dokument)).toEqual({ Aufbau: true, Aufgabe: false, Gespräch: false })
    await druecken(reiter('Gespräch'))
    expect(flaechen(dokument)).toEqual({ Aufbau: false, Aufgabe: false, Gespräch: true })
    const feld = dokument.querySelector('textarea')

    await breite(MITTEL)
    expect(leiste(dokument)).toEqual(['Aufgabe', '[Gespräch]'])
    expect(flaechen(dokument)).toEqual({ Aufbau: true, Aufgabe: false, Gespräch: true })
    await druecken(reiter('Aufgabe'))
    expect(flaechen(dokument)).toEqual({ Aufbau: true, Aufgabe: true, Gespräch: false })

    await breite(BREIT)
    expect(leiste(dokument)).toEqual([])
    expect(flaechen(dokument)).toEqual({ Aufbau: true, Aufgabe: true, Gespräch: true })
    expect([dokument.querySelectorAll('textarea').length, dokument.querySelector('textarea') === feld]).toEqual([1, true])
  })

  test('ohne gewählten Reiter steht neben dem Aufbau die Aufgabe', async () => {
    const { seite: dokument } = await seite({ breite: MITTEL })
    expect(leiste(dokument)).toEqual(['[Aufgabe]', 'Gespräch'])
    expect(flaechen(dokument)).toEqual({ Aufbau: true, Aufgabe: true, Gespräch: false })
  })

  test('die Pfeiltasten gehen nur durch die Reiter, die es gerade gibt', async () => {
    const { reiter, seite: dokument, taste } = await seite({ breite: MITTEL })
    await act(async () => reiter('Aufgabe')?.focus())
    await taste('ArrowLeft')
    expect(leiste(dokument)).toEqual(['Aufgabe', '[Gespräch]'])
    await taste('ArrowRight')
    expect(leiste(dokument)).toEqual(['[Aufgabe]', 'Gespräch'])
  })

  test('Text und angehängtes Bild überstehen jeden Wechsel von Reiter und Breite', async () => {
    const { api, breite, druecken, feld, reiter, ruhe, seite: dokument, tippen } = await seite({ breite: SCHMAL })
    api.statt(`POST ${GESPRAECH.slice(4)}/bilder`, () => Response.json(
      { url: 'https://lernen.example.invalid/lernsequenz-medien/bild-1.png', width: 6, height: 4, beleg: 'beleg-1' }, { status: 201 },
    ))
    await druecken(reiter('Gespräch'))
    await tippen('Ein halber Satz')
    const eingang = dokument.querySelector('input[type="file"]')
    Object.defineProperty(eingang, 'files', { configurable: true, value: [new File(['x'], 'skizze.png', { type: 'image/png' })] })
    await act(async () => { eingang?.dispatchEvent(new window.Event('change', { bubbles: true })) })
    await ruhe()
    const titel = () => Array.from(dokument.querySelectorAll('input')).filter((eines) => eines.value.startsWith('skizze')).length
    expect(titel()).toBe(1)

    const vorher = feld()
    for (const schritt of [
      () => druecken(reiter('Aufbau')), () => druecken(reiter('Aufgabe')), () => breite(MITTEL), () => druecken(reiter('Gespräch')),
      () => breite(BREIT), () => breite(SCHMAL),
    ]) {
      await schritt()
      expect(feld() === vorher).toBe(true)
      expect([feld()?.value, titel()]).toEqual(['Ein halber Satz', 1])
    }
  })

  test('ein leerer Kurs hat Aufbau und Gespräch; die erste Aufgabe kommt dazu, und im Feld bleibt alles stehen', async () => {
    const { api, breite, druecken, feld, nachfragen, rahmen, reiter, seite: dokument, stelle, stelleGespraech, text, tippen } =
      await seite({ kurse: kurs([]), breite: SCHMAL })
    expect(text()).toContain('Dieser Kurs hat noch keine Aufgaben.')
    expect(leiste(dokument)).toEqual(['[Aufbau]', 'Gespräch'])
    expect(api.aufrufe.map(({ weg }) => weg).sort()).toEqual([WEG, GESPRAECH])
    for (const pixel of [MITTEL, BREIT]) {
      await breite(pixel)
      expect(leiste(dokument)).toEqual([])
      expect(flaechen(dokument)).toEqual({ Aufbau: true, Gespräch: true })
    }

    await breite(SCHMAL)
    await druecken(reiter('Gespräch'))
    expect(text()).toContain('Zum ganzen Kurs')
    await tippen('Und dann noch')
    const vorher = feld()
    stelle(kurs([zeile(1)]))
    stelleGespraech([mensch({ art: 'angelegt', task_id: id(1), fassung: 1 }), agent('a1')])
    await nachfragen()
    expect(leiste(dokument)).toEqual(['Aufbau', 'Aufgabe', '[Gespräch]'])
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 1))
    expect(feld() === vorher).toBe(true)
    expect(feld()?.value).toBe('Und dann noch')
  })

  test('steht das Gespräch im leeren Kurs neben dem Aufbau, bleibt es dort, wenn die erste Aufgabe kommt', async () => {
    const { feld, nachfragen, seite: dokument, stelle, stelleGespraech, tippen } = await seite({ kurse: kurs([]), breite: MITTEL })
    await tippen('Und dann noch')
    await act(async () => feld()?.focus())
    stelle(kurs([zeile(1)]))
    stelleGespraech([agent('a1')])
    await nachfragen()
    expect(leiste(dokument)).toEqual(['Aufgabe', '[Gespräch]'])
    expect(dokument.activeElement === feld()).toBe(true)
  })

  test('dort öffnet Zurückholen die Aufgabe, wenn niemand im Gespräch schreibt', async () => {
    const { api, druecken, seite: dokument, stelle } = await seite({
      kurse: kurs([], { geloescht: [{ task_id: id(5), titel: 'Titel 5', fassung: 3 }] }), breite: MITTEL,
    })
    api.statt(`POST ${WEG.slice(4)}/aufgaben/${id(5)}/zurueckholen`, () => { stelle(kurs([zeile(5)])); return Response.json({ fassung: 4 }) })
    await druecken('Zurückholen')
    expect(leiste(dokument)).toEqual(['[Aufgabe]', 'Gespräch'])
    expect(dokument.activeElement?.id).toBe('kursseite-aufgabe')
  })

  test('die Kursleitung hat weder Spalte noch Reiter, und gefragt wird nicht danach', async () => {
    for (const daten of [kurs([zeile(1)]), kurs([])]) {
      for (const pixel of [SCHMAL, MITTEL, BREIT]) {
        const { api, feld, seite: dokument, text } = await seite({ kurse: ohneRechte(daten), breite: pixel })
        expect(feld() === null).toBe(true)
        expect(text()).not.toContain('Gespräch')
        expect(leiste(dokument)).toEqual(pixel === SCHMAL && daten.stand?.kapitel.length ? ['[Aufbau]', 'Aufgabe'] : [])
        expect(api.aufrufe.filter(({ weg }) => weg.includes('gespraech'))).toEqual([])
        buehneAbbauen()
      }
    }
  })

  test('ein Klick auf eine Änderung wählt Aufgabe und Fassung; wo sie das Gespräch ablöst, geht die Tastatur mit', async () => {
    for (const pixel of [SCHMAL, MITTEL, BREIT]) {
      const { druecken, knopf, rahmen, reiter, seite: dokument } = await seite({
        kurse: kurs([zeile(1), zeile(2, { fassung: 4 })]), breite: pixel,
        gespraech: [mensch(fassungGeaendert(2, 3), fassungGeaendert(2, 4), fassungGeaendert(1, 1))],
        vorbereiten: (api) => {
          api.statt(wegZu(2), () => Response.json(detail(2, { fassung: 4 })))
          api.statt(wegZu(2, 3), () => Response.json(detail(2, { fassung: 3, neueste: 4 })))
        },
      })
      const imGespraech = async (name: string) => {
        if (pixel !== BREIT) await druecken(reiter('Gespräch'))
        const ziel = knopf(name)
        await druecken(ziel)
        expect(flaechen(dokument).Aufgabe).toBe(true)
        expect(dokument.activeElement === (pixel === BREIT ? ziel : reiter('Aufgabe'))).toBe(true)
      }
      await imGespraech('Aufgabe 2 · Fassung 3')
      expect(adresse.geschoben.at(-1)).toBe(`?aufgabe=${id(2)}&fassung=3`)
      expect(rahmen()?.getAttribute('src')).toBe(link(2, 3))
      // The same again changes nothing in the address, but the task opens.
      await imGespraech('Aufgabe 2 · Fassung 3')
      expect(adresse.geschoben.length).toBe(1)
      // The newest is the one without a number, as in the list of versions.
      await imGespraech('Aufgabe 2 · Fassung 4')
      expect(adresse.geschoben.at(-1)).toBe(`?aufgabe=${id(2)}`)
      buehneAbbauen()
      adresse.geschoben = []
    }
  })

  test('auch, wenn der Kurs gerade keine Aufgabe zeigt', async () => {
    const { druecken, reiter, seite: dokument, tafel } = await seite({
      kurse: kurs([], { geloescht: [{ task_id: id(1), titel: 'Titel 1', fassung: 1 }] }), breite: SCHMAL,
      gespraech: [mensch({ art: 'geloescht', task_id: id(1), fassung: null })],
      vorbereiten: (api) => api.statt(wegZu(1), () => Response.json(detail(1, { geloescht: true, nummer: null, ansicht_url: null }))),
    })
    await druecken(reiter('Gespräch'))
    await druecken('Aufgabe gelöscht')
    expect(adresse.geschoben).toEqual([`?aufgabe=${id(1)}`])
    expect(leiste(dokument)).toEqual(['Aufbau', '[Aufgabe]', 'Gespräch'])
    expect(dokument.activeElement === reiter('Aufgabe')).toBe(true)
    expect(tafel()).toContain('Diese Aufgabe ist gelöscht.')
  })

  test('eine Aufgabe, die nicht im Aufbau steht, ist im Gespräch nicht gemeint', async () => {
    const { aufgabe, druecken, text } = await seite({
      kurse: kurs([zeile(2)], { geloescht: [{ task_id: id(1), titel: 'Titel 1', fassung: 1 }] }), suche: `?aufgabe=${id(1)}`, breite: BREIT,
      vorbereiten: (api) => api.statt(wegZu(1), () => Response.json(detail(1, { geloescht: true, nummer: null, ansicht_url: null }))),
    })
    expect(text()).toContain('Zum ganzen Kurs')
    expect(text()).not.toContain('Zu Aufgabe')
    await druecken(aufgabe(2))
    expect(text()).toContain('Zu Aufgabe 2 · Titel 2')
  })

  test('kommt über das Gespräch eine neuere Fassung, bleibt die ältere gewählt und sagt es', async () => {
    const { nachfragen, rahmen, stelle, stelleGespraech, tafel, api } = await seite({
      kurse: kurs([zeile(1, { fassung: 4 })]), suche: `?aufgabe=${id(1)}&fassung=2`, breite: BREIT,
      vorbereiten: (dienste) => dienste.statt(wegZu(1, 2), () => Response.json(detail(1, { fassung: 2, neueste: 4 }))),
    })
    expect(tafel()).toContain('Sie sehen Fassung 2. Aktuell ist Fassung 4.')
    stelle(kurs([zeile(1, { fassung: 5 })]))
    api.statt(wegZu(1, 2), () => Response.json(detail(1, { fassung: 2, neueste: 5 })))
    stelleGespraech([mensch(fassungGeaendert(1, 5)), agent('a1')])
    await nachfragen()
    expect(tafel()).toContain('Sie sehen Fassung 2. Aktuell ist Fassung 5.')
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 2))
    expect(adresse.geschoben).toEqual([])
  })

  test('am Reiter steht mit Zeichen und Text, dass eine neue Antwort da ist, bis er aufgeht', async () => {
    const { druecken, nachfragen, reiter, seite: dokument, stelleGespraech } = await seite({ breite: SCHMAL, gespraech: [mensch(), agent('a1')] })
    const ANGESAGT = 'Neue Antwort im Gespräch.'
    expect(reiter('Gespräch')).toBeDefined()

    // A message of somebody else is no answer.
    stelleGespraech([mensch(), agent('a1'), { ...mensch(), id: 'm2' }])
    await nachfragen()
    expect(reiter('Gespräch')).toBeDefined()

    stelleGespraech([mensch(), agent('a1'), agent('a2')])
    await nachfragen()
    expect(reiter(NEU)?.querySelector('svg')?.getAttribute('aria-hidden')).toBe('true')
    expect(angesagt(dokument)).toContain(ANGESAGT)
    await druecken(reiter('Aufgabe'))
    expect(reiter(NEU)).toBeDefined()

    await druecken(reiter(NEU))
    expect(reiter('Gespräch')).toBeDefined()
    expect(angesagt(dokument)).not.toContain(ANGESAGT)
    // What comes in while it is open has been seen.
    stelleGespraech([agent('a2'), agent('a3')])
    await nachfragen()
    await druecken(reiter('Aufbau'))
    expect(reiter('Gespräch')).toBeDefined()
  })

  test('auf der breiten Seite ist nichts neu, auch nicht, wenn sie danach schmal wird', async () => {
    const { breite, nachfragen, reiter, stelleGespraech } = await seite({ breite: SCHMAL })
    await breite(BREIT)
    stelleGespraech([agent('a1')])
    await nachfragen()
    await breite(SCHMAL)
    expect(reiter('Gespräch')).toBeDefined()

    stelleGespraech([agent('a1'), agent('a2')])
    await nachfragen()
    expect(reiter(NEU)).toBeDefined()
    await breite(BREIT)
    await breite(SCHMAL)
    expect(reiter('Gespräch')).toBeDefined()
  })

  test('eine Auswahl im Aufbau löst daneben das Gespräch ab, die Tastatur bleibt in der Liste', async () => {
    const { aufgabe, druecken, reiter, seite: dokument } = await seite({ breite: MITTEL })
    // The second time it is the task that is chosen already.
    for (let mal = 0; mal < 2; mal += 1) {
      await druecken(reiter('Gespräch'))
      await druecken(aufgabe(2))
      expect(leiste(dokument)).toEqual(['[Aufgabe]', 'Gespräch'])
      expect(dokument.activeElement === aufgabe(2)).toBe(true)
    }
  })

  test('hat der Agent die Aufgabe inzwischen gelöscht, holt eine alte Fassung sie nicht still zurück: der Konflikt steht da', async () => {
    const holen = `POST ${WEG.slice(4)}/aufgaben/${id(1)}/zurueckholen`
    const { api, dialog, druecken, knopf, stelle, tafel, text } = await seite({
      kurse: kurs([zeile(1, { fassung: 4 }), zeile(2)]), suche: `?aufgabe=${id(1)}&fassung=2`, breite: BREIT,
      vorbereiten: (dienste) => dienste.statt(wegZu(1, 2), () => Response.json(detail(1, { fassung: 2, neueste: 4 }))),
    })
    api.statt(holen, () => {
      stelle(kurs([zeile(2)], { geloescht: [{ task_id: id(1), titel: 'Titel 1', fassung: 4 }] }))
      api.statt(wegZu(1), () => Response.json(detail(1, { geloescht: true, nummer: null, ansicht_url: null, fassung: 4 })))
      return Response.json({ detail: { code: 'konflikt', neueste: 4 } }, { status: 409 })
    })
    await druecken('Zu dieser Fassung zurück')
    await druecken(knopf('Zurückholen', dialog()))
    expect(api.geaendert()).toEqual([{ weg: holen, body: { number: 2, based_on: 4, geloescht: false } }])
    expect(tafel()).toContain('Die Aufgabe wurde inzwischen geändert. Sie sehen jetzt den neuesten Stand.')
    expect(tafel()).toContain('Diese Aufgabe ist gelöscht.')
    expect(knopf('Erneut versuchen')).toBeUndefined()
    expect(text()).toContain('Gelöschte Aufgaben (1)')
  })

  test('wer während des Zurückholens im Gespräch schreibt, bleibt dort, und die Nachricht bleibt bei ihrer Aufgabe', async () => {
    const weg = [{ task_id: id(5), titel: 'Titel 5', fassung: 3 }]
    for (const [pixel, zeilen, vorherOffen] of [
      [SCHMAL, [zeile(1)], false], [MITTEL, [zeile(1)], true], [BREIT, [zeile(1)], null], [MITTEL, [], null], [BREIT, [], null],
    ] as const) {
      let weiter: (_antwort: Response) => void = () => undefined
      const { api, druecken, feld, reiter, ruhe, seite: dokument, stelle, text, tippen } =
        await seite({ kurse: kurs([...zeilen], { geloescht: weg }), breite: pixel })
      api.statt(`POST ${WEG.slice(4)}/aufgaben/${id(5)}/zurueckholen`, () => new Promise<Response>((fertig) => { weiter = fertig }))
      if (vorherOffen) await druecken(reiter('Gespräch'))
      await druecken('Zurückholen')
      if (vorherOffen === false) await druecken(reiter('Gespräch'))
      await tippen('Ein halber Satz')
      await act(async () => feld()?.focus())
      stelle(kurs([...zeilen, zeile(5, { nummer: zeilen.length + 1, fassung: 4 })]))
      await act(async () => weiter(Response.json({ fassung: 4 })))
      await ruhe()
      expect(flaechen(dokument).Gespräch).toBe(true)
      expect(dokument.activeElement === feld()).toBe(true)
      expect(adresse.geschoben).toEqual([])
      expect(bezug(dokument)).toBe(zeilen.length ? 'Zu Aufgabe 1 · Titel 1' : 'Zum ganzen Kurs')
      expect(text()).toContain('Titel 5')
      buehneAbbauen()
    }
  })

  test('ohne Aufgabe in der Adresse bleibt die gezeigte gewählt, auch wenn der Agent davor eine anlegt', async () => {
    const { aufgabe, nachfragen, rahmen, seite: dokument, stelle, stelleGespraech, tippen, zurueck } = await seite({ breite: BREIT })
    await tippen('Ein halber Satz')
    stelle(kurs([zeile(3, { nummer: 1 }), zeile(1, { nummer: 2 }), zeile(2, { nummer: 3 })]))
    stelleGespraech([agent('a1')])
    await nachfragen()
    expect(aufgabe(1)?.getAttribute('aria-current')).toBe('true')
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 1))
    expect(bezug(dokument)).toBe('Zu Aufgabe 2 · Titel 1')
    expect(adresse.geschoben).toEqual([])
    // Going back to an address without a task leads to the same one.
    await zurueck(`?aufgabe=${id(2)}`)
    expect(bezug(dokument)).toBe('Zu Aufgabe 3 · Titel 2')
    await zurueck('')
    expect(rahmen()?.getAttribute('src')).toBe(link(1, 1))
    expect(bezug(dokument)).toBe('Zu Aufgabe 2 · Titel 1')
  })

  test('gibt es sie nicht mehr, steht die erste da, aber eine Nachricht meint sie erst, wenn jemand sie wählt', async () => {
    const { aufgabe, druecken, nachfragen, rahmen, seite: dokument, stelle, stelleGespraech } = await seite({ breite: BREIT })
    expect(bezug(dokument)).toBe('Zu Aufgabe 1 · Titel 1')
    stelle(kurs([zeile(2, { nummer: 1 })], { geloescht: [{ task_id: id(1), titel: 'Titel 1', fassung: 1 }] }))
    stelleGespraech([agent('a1')])
    await nachfragen()
    expect(rahmen()?.getAttribute('src')).toBe(link(2, 1))
    expect(bezug(dokument)).toBe('Zum ganzen Kurs')
    await druecken(aufgabe(2))
    expect(bezug(dokument)).toBe('Zu Aufgabe 1 · Titel 2')
  })

  test('die erste Aufgabe eines leeren Kurses übernimmt die angefangene Nachricht nicht', async () => {
    const { api, aufgabe, druecken, nachfragen, seite: dokument, stelle, stelleGespraech, tippen } = await seite({ kurse: kurs([]), breite: BREIT })
    const senden = `POST ${GESPRAECH.slice(4)}/nachrichten`
    api.statt(senden, () => Response.json({ runde_id: 'r2' }, { status: 201 }))
    await tippen('Und dann noch zwei')
    stelle(kurs([zeile(1)]))
    stelleGespraech([agent('a1')])
    await nachfragen()
    expect(aufgabe(1)?.getAttribute('aria-current')).toBe('true')
    expect(bezug(dokument)).toBe('Zum ganzen Kurs')
    await druecken('Senden')
    // The one that is shown already can be chosen as well.
    await druecken(aufgabe(1))
    expect(bezug(dokument)).toBe('Zu Aufgabe 1 · Titel 1')
    await tippen('Diese leichter')
    await druecken('Senden')
    expect(api.geaendert().map(({ body }) => (body as { task_id: string | null }).task_id)).toEqual([null, id(1)])
  })

  test('am Reiter steht „Fehler“, wenn eine Runde so endet; eine Bildauswahl zählt wie eine Antwort', async () => {
    const mitRunde = (state: Runde['state'], runde = 'r1'): Nachricht => ({
      id: `m-${runde}`, art: 'mensch', text: 'Bitte', created_at, task_id: null, bilder: [],
      runde: { id: runde, state, fehler: state === 'fehler' ? 'modell_fehler' : null, weiter_ab: null, aenderungen: [] },
    })
    const auswahl: Nachricht = { id: 'w1', art: 'bildauswahl', created_at, task_id: id(1), gewaehlt: null, treffer: [] }
    const FEHLER = 'Gespräch Fehler'
    for (const [vorher, nachher, name, ansage] of [
      [[mitRunde('laeuft')], [mitRunde('fehler')], FEHLER, 'Fehler im Gespräch.'],
      [[mitRunde('laeuft')], [mitRunde('abgebrochen')], FEHLER, 'Fehler im Gespräch.'],
      // The error is what somebody has to see, whatever else has come.
      [[mitRunde('laeuft')], [mitRunde('fehler'), agent('a1')], FEHLER, 'Fehler im Gespräch.'],
      [[], [auswahl], NEU, 'Neue Antwort im Gespräch.'],
      // Stopped by hand, or finished: no news.
      [[mitRunde('laeuft')], [mitRunde('gestoppt')], 'Gespräch', null],
      [[mitRunde('laeuft')], [mitRunde('fertig')], 'Gespräch', null],
      // Known since the page was opened.
      [[mitRunde('fehler')], [mitRunde('fehler'), mitRunde('wartet', 'r2')], 'Gespräch', null],
    ] as Array<[Nachricht[], Nachricht[], string, string | null]>) {
      const { druecken, nachfragen, reiter, seite: dokument, stelleGespraech } = await seite({ breite: SCHMAL, gespraech: vorher })
      expect(reiter('Gespräch')).toBeDefined()
      stelleGespraech(nachher)
      await nachfragen()
      expect(reiter(name)).toBeDefined()
      const angesagtes = angesagt(dokument).filter((satz) => satz?.endsWith('im Gespräch.'))
      expect(angesagtes).toEqual(ansage === null ? [] : [ansage])
      if (ansage !== null) expect(reiter(name)?.querySelector('svg')?.getAttribute('aria-hidden')).toBe('true')

      // An answer after it does not cover the error up; once seen, it is gone, also when the history goes on without news.
      stelleGespraech([...nachher, agent('a9')])
      await nachfragen()
      expect(reiter(name === FEHLER ? FEHLER : NEU)).toBeDefined()
      await druecken(reiter(name === FEHLER ? FEHLER : NEU))
      await druecken(reiter('Aufbau'))
      stelleGespraech([...nachher, agent('a9'), mitRunde('wartet', 'r9')])
      await nachfragen()
      expect(reiter('Gespräch')).toBeDefined()
      buehneAbbauen()
    }
  })

  test('ein anderer Kurs beginnt von vorn: Reiter, Bezug und Meldung des vorigen gelten nicht mehr', async () => {
    const { druecken, kursWechseln, reiter, seite: dokument, text } = await seite({ breite: SCHMAL })
    await druecken(reiter('Gespräch'))
    expect(leiste(dokument)).toEqual(['Aufbau', 'Aufgabe', '[Gespräch]'])
    await kursWechseln('33333333-3333-4333-8333-333333333333', kurs([zeile(3, { nummer: 1 })], { titel: 'Statistik' }))
    expect(text()).toContain('Statistik')
    expect(leiste(dokument)).toEqual(['[Aufbau]', 'Aufgabe', 'Gespräch'])
    expect(bezug(dokument)).toBe('Zu Aufgabe 1 · Titel 3')
  })

  test('wer im Gespräch schreibt, bleibt dort, wenn die Seite schmaler wird', async () => {
    for (const pixel of [MITTEL, SCHMAL]) {
      const { breite, feld, seite: dokument } = await seite({ breite: SCHMAL })
      await breite(BREIT)
      await act(async () => feld()?.focus())
      await breite(pixel)
      expect(flaechen(dokument).Gespräch).toBe(true)
      expect(leiste(dokument)).toContain('[Gespräch]')
      expect(dokument.activeElement === feld()).toBe(true)
      buehneAbbauen()
    }
  })
})

describe('Fach', () => {
  const FACH = `PUT ${WEG.slice(4)}/fach`
  const wahl = (dokument: Document) => dokument.querySelector('select')

  test('ein Wechsel fragt vorher; die Antwort ist gleich der neue Stand', async () => {
    const { api, dialog, druecken, eingeben, gefragt, knopf, seite: dokument, text } = await seite()
    expect(Array.from(wahl(dokument)?.options ?? []).map((option) => option.textContent)).toEqual(['Terminal', 'Mathe', 'Consulting'])
    expect(wahl(dokument)?.value).toBe('mathe')
    expect(knopf('Fach wechseln')).toBeUndefined()

    await eingeben(wahl(dokument), 'consulting')
    expect(dialog()).toBeNull()
    await druecken('Fach wechseln')
    expect(dialog()?.textContent).toContain('Alle Aufgaben werden nach den Regeln für Consulting neu geprüft.')
    await druecken(knopf('Abbrechen', dialog()))
    expect([wahl(dokument)?.value, api.geaendert().length]).toEqual(['mathe', 0])
    expect(dokument.activeElement).toBe(wahl(dokument))

    api.statt(FACH, () => Response.json(kurs([zeile(1, { zustand: 'blockiert' }), zeile(2)], { fach: 'terminal' }).stand))
    await eingeben(wahl(dokument), 'terminal')
    await druecken('Fach wechseln')
    const vorher = [gefragt(WEG), gefragt(wegZu(1))]
    await druecken(knopf('Fach wechseln', dialog()))
    expect(api.geaendert()).toEqual([{ weg: FACH, body: { fach: 'terminal' } }])
    expect(wahl(dokument)?.value).toBe('terminal')
    expect(text()).toContain('Blockiert die Freigabe')
    expect(text()).toContain('Das Fach ist jetzt Terminal.')
    expect([gefragt(WEG), gefragt(wegZu(1))]).toEqual([vorher[0], vorher[1] + 1])
    expect(knopf('Fach wechseln')).toBeUndefined()
    expect(dokument.activeElement).toBe(wahl(dokument))
  })

  test('während des Wechsels gesperrt, gesendet wird einmal, die Tastatur kommt zurück', async () => {
    let weiter: (_antwort: Response) => void = () => undefined
    const { api, dialog, druecken, eingeben, knopf, ruhe, seite: dokument } = await seite()
    api.statt(FACH, () => new Promise<Response>((fertig) => { weiter = fertig }))
    await eingeben(wahl(dokument), 'terminal')
    await druecken('Fach wechseln')
    const ja = knopf('Fach wechseln', dialog())
    await act(async () => { ja?.click(); ja?.click() })
    await ruhe()
    expect(api.geaendert().length).toBe(1)
    expect([wahl(dokument)?.disabled, knopf('Wird geprüft …')?.disabled]).toEqual([true, true])
    expect(angesagt(dokument)).toContain('Wird geprüft …')
    expect(dokument.activeElement).toBe(dokument.querySelector('h1'))
    await act(async () => weiter(Response.json(kurs([zeile(1), zeile(2)], { fach: 'terminal' }).stand)))
    await ruhe()
    expect(wahl(dokument)?.disabled).toBe(false)
    expect(dokument.activeElement).toBe(wahl(dokument))
  })

  test('nach einem Fehler wird der Kursstand neu geladen; ist das Fach dort schon gewechselt, war es keiner', async () => {
    for (const gewechselt of [false, true]) {
      const { api, dialog, druecken, eingeben, gefragt, knopf, ruhe, seite: dokument, stelle, text } = await seite()
      api.statt(FACH, () => {
        if (gewechselt) stelle(kurs([zeile(1)], { fach: 'terminal' }))
        return ausfall()
      })
      await eingeben(wahl(dokument), 'terminal')
      await druecken('Fach wechseln')
      await druecken(knopf('Fach wechseln', dialog()))
      expect(gefragt(WEG)).toBe(2)
      expect(wahl(dokument)?.value).toBe('terminal')
      expect(text().includes(NICHT_ERREICHBAR)).toBe(!gewechselt)
      expect(knopf('Erneut versuchen') === undefined).toBe(gewechselt)
      if (!gewechselt) {
        let weiter: (_antwort: Response) => void = () => undefined
        api.statt(FACH, () => new Promise<Response>((fertig) => { weiter = fertig }))
        await druecken('Erneut versuchen')
        expect(dokument.activeElement).toBe(dokument.querySelector('h1'))
        await act(async () => weiter(Response.json(kurs([zeile(1)], { fach: 'terminal' }).stand)))
        await ruhe()
        expect(api.geaendert().length).toBe(2)
        expect(text()).not.toContain(NICHT_ERREICHBAR)
        expect(dokument.activeElement).toBe(wahl(dokument))
      }
      buehneAbbauen()
    }
  })

  test('eine Antwort auf eine ältere Frage nach dem Stand überschreibt das neue Fach nicht', async () => {
    let alte: (_antwort: Response) => void = () => undefined
    const daten = kurs([zeile(1), zeile(2, { zustand: 'in_arbeit' })])
    const { api, dialog, druecken, eingeben, knopf, ruhe, seite: dokument, takt } = await seite({ kurse: daten })
    api.statt(FACH, () => Response.json({ ...daten.stand, fach: 'terminal' }))
    await eingeben(wahl(dokument), 'terminal')
    await druecken('Fach wechseln')
    api.statt(WEG, () => new Promise<Response>((fertig) => { alte = fertig }))
    await takt()
    await druecken(knopf('Fach wechseln', dialog()))
    await act(async () => alte(Response.json(daten)))
    await ruhe()
    expect(wahl(dokument)?.value).toBe('terminal')
  })
})

describe('Freigabe auf der Kursseite', () => {
  const ZEIGEN = 'Freigabe zeigen'
  const ZURUECK = 'Zurück zur Aufgabe'
  const FREIGABE = `POST ${WEG.slice(4)}/freigabe`
  const vergleich: Vergleich = {
    freigabe_id: 'f1', nummer: 7, gueltig_s: 600, letzte: null, freigebbar: true, blockiert: false, nichts_geaendert: false,
    uebungen_fehlen: false, titel: null, fach: null, reihenfolge: null,
    aufgaben: [{ art: 'geaendert', task_id: id(2), titel: 'Titel 2', nummer: 2, kapitel: 'Ableitungen', fassung_alt: 1, fassung_neu: 3 }],
    unveraendert: 1, lektionen_weg: [], code_regeln: [],
    befunde: [{ text: 'Ein Rat.', blockiert: false, task_id: id(1) }],
    sichtbar: { sichtbarkeit: 'alle', kundengruppen: [], weitere_gruppen: [], ohne_anmeldung: false, veroeffentlicht: true },
  }
  async function mitFreigabe({ vorbereiten, ...mehr }: Parameters<typeof seite>[0] = {}) {
    const bild = await seite({
      kurse: kurs([zeile(1), zeile(2, { fassung: 3 })]), breite: BREIT, ...mehr,
      vorbereiten: (api) => {
        api.statt(FREIGABE, () => Response.json(vergleich, { status: 201 }))
        api.statt(wegZu(2), () => Response.json(detail(2, { fassung: 3 })))
        vorbereiten?.(api)
      },
    })
    const flaeche = () => bild.seite.querySelector('[aria-labelledby="kursseite-freigabe"]')
    return {
      ...bild, flaeche,
      offen: () => flaeche() !== null,
      aufgabeZuSehen: () => bild.seite.querySelector('[aria-labelledby="kursseite-aufgabe"]')?.closest('.hidden') === null,
      inFreigabe: (text: string) => Array.from(flaeche()?.querySelectorAll('button') ?? []).find((knopf) => knopf.textContent?.includes(text)),
      verglichen: () => bild.gefragt(FREIGABE),
    }
  }
  const [LEISTE_AUFGABE, LEISTE_FREIGABE] = ['Aufgabe', 'Freigabe'].map((name) => ({
    [SCHMAL]: ['Aufbau', `[${name}]`, 'Gespräch'], [MITTEL]: [`[${name}]`, 'Gespräch'], [BREIT]: [],
  }))

  test('den Knopf gibt es nur, wo jemand ändern darf und eine Aufgabe da ist; gefragt wird erst beim Öffnen', async () => {
    const leer = kurs([], { geloescht: [{ task_id: id(5), titel: 'Titel 5', fassung: 1 }] })
    for (const [daten, da] of [[kurs([zeile(1)]), true], [ohneRechte(kurs([zeile(1)])), false], [leer, false], [ohneRechte(leer), false]] as const) {
      const { knopf, verglichen } = await mitFreigabe({ kurse: daten })
      expect([knopf(ZEIGEN) !== undefined, verglichen()]).toEqual([da, 0])
      buehneAbbauen()
    }
  })

  test('worauf der Fokus geht, hält Abstand zur Kopfleiste; mit dem Knopf ist der Aufbau niedriger, damit er zu sehen ist', async () => {
    const hoehe_ = (dokument: Document) => /lg:max-h-\S+/.exec(dokument.querySelector('[aria-labelledby="kursseite-aufbau"]')?.className ?? '')?.[0]
    const { druecken, reiter, seite: dokument } = await mitFreigabe({ breite: SCHMAL })
    expect(hoehe_(dokument)).toBe('lg:max-h-[max(20rem,calc(100dvh-16rem))]')
    await druecken(ZEIGEN)
    for (const ziel of [dokument.getElementById('kursseite-freigabe'), dokument.getElementById('kursseite-aufgabe'), reiter('Freigabe')]) {
      expect(ziel?.classList.contains('scroll-mt-24')).toBe(true)
    }
    buehneAbbauen()
    const leitung = await mitFreigabe({ kurse: ohneRechte(kurs([zeile(1)])) })
    expect(hoehe_(leitung.seite)).toBe('lg:max-h-[calc(100dvh-6rem)]')
  })

  test('geöffnet nimmt sie den Platz der Aufgabe, die dahinter bleibt; Feld, Bezug und Adresse ändern sich nicht', async () => {
    for (const pixel of [SCHMAL, MITTEL, BREIT] as const) {
      const {
        aufgabeZuSehen, druecken, feld, flaeche, knopf, offen, rahmen, seite: dokument, text, tippen, verglichen,
      } = await mitFreigabe({ breite: pixel })
      await tippen('Ein halber Satz')
      const [vorher, bezogen, vorschau] = [feld(), bezug(dokument), rahmen()]
      expect([bezogen, vorschau !== null]).toEqual(['Zu Aufgabe 1 · Titel 1', true])

      await druecken(ZEIGEN)
      expect([offen(), aufgabeZuSehen(), verglichen()]).toEqual([true, false, 1])
      expect(leiste(dokument)).toEqual(LEISTE_FREIGABE[pixel])
      expect(flaeche()?.closest('.hidden') === null).toBe(true)
      expect(dokument.activeElement?.id).toBe('kursseite-freigabe')
      expect(text()).toContain('1 Änderung')

      await druecken(ZURUECK)
      expect([offen(), aufgabeZuSehen()]).toEqual([false, true])
      expect(leiste(dokument)).toEqual(LEISTE_AUFGABE[pixel])
      // On a narrow page the outline with the button is out of sight.
      expect(dokument.activeElement?.textContent).toBe(pixel === SCHMAL ? 'Aufgabe' : ZEIGEN)
      expect([rahmen() === vorschau, feld() === vorher, feld()?.value, bezug(dokument)]).toEqual([true, true, 'Ein halber Satz', bezogen])
      expect(adresse.geschoben).toEqual([])

      // Each time a new comparison; the button while it is open leads there without one.
      await druecken(knopf(ZEIGEN))
      expect(verglichen()).toBe(2)
      await druecken(knopf(ZEIGEN))
      expect([offen(), verglichen(), dokument.activeElement?.id]).toEqual([true, 2, 'kursseite-freigabe'])
      buehneAbbauen()
    }
  })

  test('ein Klick auf eine Änderung zeigt Aufgabe und Fassung, einer auf einen Befund die Aufgabe', async () => {
    for (const pixel of [SCHMAL, MITTEL, BREIT] as const) {
      const { aufgabeZuSehen, druecken, inFreigabe, offen, rahmen, reiter, seite: dokument, stelle, ruhe } = await mitFreigabe({
        breite: pixel, vorbereiten: (api) => api.statt(wegZu(2, 3), () => Response.json(detail(2, { fassung: 3, neueste: 4 }))),
      })
      const ziel = () => (pixel === BREIT ? dokument.getElementById('kursseite-aufgabe') : reiter('Aufgabe'))
      await druecken(ZEIGEN)
      await druecken(inFreigabe('Titel 2'))
      // The newest is the one without a number.
      expect(adresse.geschoben).toEqual([`?aufgabe=${id(2)}`])
      expect([offen(), aufgabeZuSehen(), rahmen()?.getAttribute('src')]).toEqual([false, true, link(2, 3)])
      expect(leiste(dokument)).toEqual(LEISTE_AUFGABE[pixel])
      expect(dokument.activeElement === ziel()).toBe(true)

      await druecken(ZEIGEN)
      await druecken(inFreigabe('Ein Rat.'))
      expect([adresse.geschoben.at(-1), offen(), dokument.activeElement === ziel()]).toEqual([`?aufgabe=${id(1)}`, false, true])

      // Compared was version 3, and there is a newer one by now.
      stelle(kurs([zeile(1), zeile(2, { fassung: 4 })]))
      await druecken(ZEIGEN)
      await ruhe()
      await druecken(inFreigabe('Titel 2'))
      expect([adresse.geschoben.at(-1), rahmen()?.getAttribute('src')]).toEqual([`?aufgabe=${id(2)}&fassung=3`, link(2, 3)])
      buehneAbbauen()
      adresse.geschoben = []
    }
  })

  test('eine Auswahl im Aufbau schließt sie, auch die der schon gewählten Aufgabe', async () => {
    for (const pixel of [SCHMAL, MITTEL, BREIT] as const) {
      const { aufgabe, aufgabeZuSehen, druecken, offen, reiter, seite: dokument } = await mitFreigabe({ breite: pixel, suche: `?aufgabe=${id(1)}` })
      for (const [nummer, geschoben] of [[1, 0], [2, 1]] as const) {
        await druecken(ZEIGEN)
        expect(offen()).toBe(true)
        if (pixel === SCHMAL) await druecken(reiter('Aufbau'))
        await druecken(aufgabe(nummer))
        expect([offen(), aufgabeZuSehen(), adresse.geschoben.length]).toEqual([false, true, geschoben])
        expect(leiste(dokument)).toEqual(LEISTE_AUFGABE[pixel])
        expect(dokument.activeElement === (pixel === SCHMAL ? reiter('Aufgabe') : aufgabe(nummer))).toBe(true)
      }
      buehneAbbauen()
      adresse.geschoben = []
    }
  })

  test('eine Auswahl im Gespräch schließt sie, der Text im Feld bleibt', async () => {
    for (const pixel of [SCHMAL, MITTEL, BREIT] as const) {
      const { aufgabeZuSehen, druecken, feld, knopf, offen, reiter, seite: dokument, tippen } = await mitFreigabe({
        breite: pixel, suche: `?aufgabe=${id(2)}`, gespraech: [mensch(fassungGeaendert(2, 3))],
      })
      await druecken(ZEIGEN)
      if (pixel !== BREIT) await druecken(reiter('Gespräch'))
      await tippen('Ein halber Satz')
      const aenderung = knopf('Aufgabe 2 · Fassung 3')
      await druecken(aenderung)
      expect([offen(), aufgabeZuSehen(), feld()?.value]).toEqual([false, true, 'Ein halber Satz'])
      expect(leiste(dokument)).toEqual(LEISTE_AUFGABE[pixel])
      expect(dokument.activeElement === (pixel === BREIT ? aenderung : reiter('Aufgabe'))).toBe(true)
      buehneAbbauen()
    }
  })

  test('„Zurück“ im Browser schließt sie, und die Tastatur geht nicht verloren', async () => {
    for (const pixel of [SCHMAL, MITTEL, BREIT] as const) {
      const { aufgabe, druecken, knopf, offen, reiter, seite: dokument, tafel, zurueck } = await mitFreigabe({ breite: pixel, suche: `?aufgabe=${id(1)}` })
      await druecken(aufgabe(2))
      await druecken(ZEIGEN)
      await zurueck(`?aufgabe=${id(1)}`)
      expect([offen(), tafel().includes('Aufgabe 1: Titel 1')]).toEqual([false, true])
      expect(dokument.activeElement === (pixel === BREIT ? dokument.getElementById('kursseite-aufgabe') : reiter('Aufgabe'))).toBe(true)

      // Without a task in the address a narrow page goes back to the outline.
      await druecken(ZEIGEN)
      await zurueck('')
      expect(offen()).toBe(false)
      if (pixel === SCHMAL) {
        expect(leiste(dokument)).toEqual(['[Aufbau]', 'Aufgabe', 'Gespräch'])
        expect(dokument.activeElement === knopf(ZEIGEN)).toBe(true)
      }
      buehneAbbauen()
    }
  })

  test('Reiter und Breite zu wechseln schließt sie nicht und holt keinen neuen Vergleich', async () => {
    const { breite, druecken, feld, flaeche, reiter, seite: dokument, tippen, verglichen } = await mitFreigabe({ breite: SCHMAL })
    await druecken(ZEIGEN)
    const vorher = flaeche()
    await druecken(reiter('Gespräch'))
    expect(flaechen(dokument)).toEqual({ Aufbau: false, Freigabe: false, Gespräch: true })
    await tippen('Ein halber Satz')
    await druecken(reiter('Freigabe'))
    expect(flaechen(dokument)).toEqual({ Aufbau: false, Freigabe: true, Gespräch: false })
    await breite(MITTEL)
    expect(leiste(dokument)).toEqual(LEISTE_FREIGABE[MITTEL])
    await breite(BREIT)
    expect([flaeche() === vorher, verglichen(), feld()?.value]).toEqual([true, 1, 'Ein halber Satz'])
  })

  test('ändert der Agent währenddessen etwas, heißt es „Neu vergleichen“, auch wenn danach keine Aufgabe mehr da ist', async () => {
    for (const pixel of [SCHMAL, MITTEL, BREIT] as const) {
      const { druecken, inFreigabe, knopf, nachfragen, offen, seite: dokument, stelle, stelleGespraech, text } = await mitFreigabe({ breite: pixel })
      await druecken(ZEIGEN)
      expect(inFreigabe('Jetzt freigeben')).toBeDefined()
      stelle(kurs([zeile(1, { fassung: 2 }), zeile(2, { fassung: 3 })]))
      stelleGespraech([mensch(fassungGeaendert(1, 2)), agent('a1')])
      await nachfragen()
      expect([inFreigabe('Jetzt freigeben'), inFreigabe('Neu vergleichen') !== undefined]).toEqual([undefined, true])

      stelle(kurs([]))
      stelleGespraech([mensch(fassungGeaendert(1, 2)), agent('a1'), agent('a2')])
      await nachfragen()
      expect([offen(), knopf(ZEIGEN)]).toEqual([true, undefined])
      expect(leiste(dokument)).toEqual(LEISTE_FREIGABE[pixel].map((name) => (name === 'Gespräch' ? NEU : name)))
      await druecken(ZURUECK)
      expect([offen(), text().includes('Dieser Kurs hat noch keine Aufgaben.')]).toEqual([false, true])
      expect(dokument.activeElement?.tagName).toBe('H1')
      buehneAbbauen()
    }
  })

  test('mit dem Recht zu ändern geht auch sie, und kommt nicht von selbst wieder', async () => {
    const { aufgabeZuSehen, client, druecken, offen, ruhe, stelle } = await mitFreigabe()
    const laden = async (daten: Kursseite) => {
      stelle(daten)
      await act(async () => { await client.invalidateQueries({ queryKey: queryKeys.learning.kursseiteFor(`course_${KURS}`, 1) }) })
      await ruhe()
    }
    await druecken(ZEIGEN)
    await laden(ohneRechte(kurs([zeile(1)])))
    expect([offen(), aufgabeZuSehen()]).toEqual([false, true])
    await laden(kurs([zeile(1)]))
    expect(offen()).toBe(false)
  })

  describe('kommt währenddessen eine zurückgeholte Aufgabe an', () => {
    async function mitGeloeschter() {
      let antworten: () => void = () => undefined
      const bild = await mitFreigabe({
        kurse: kurs([zeile(1)], { geloescht: [{ task_id: id(2), titel: 'Titel 2', fassung: 2 }] }), suche: `?aufgabe=${id(2)}`,
      })
      bild.api.statt(`POST ${WEG.slice(4)}/aufgaben/${id(2)}/zurueckholen`, () => new Promise((fertig) => {
        antworten = () => { bild.stelle(kurs([zeile(1), zeile(2, { fassung: 3 })])); fertig(Response.json({ fassung: 3 })) }
      }))
      return { ...bild, zurueckgeholt: async () => { await act(async () => antworten()); await bild.ruhe() } }
    }

    test('bleibt die Fläche offen, gleich wann sie geöffnet wurde; ist sie zu, steht die Aufgabe da', async () => {
      for (const [schritte, bleibt, fokus] of [
        [[ZEIGEN, 'Zurückholen'], true, null],
        [['Zurückholen', ZEIGEN], true, 'kursseite-freigabe'],
        [[ZEIGEN, 'Zurückholen', ZURUECK, ZEIGEN], true, 'kursseite-freigabe'],
        [[ZEIGEN, 'Zurückholen', ZURUECK], false, null],
        [['Zurückholen'], false, 'kursseite-aufgabe'],
      ] as Array<[string[], boolean, string | null]>) {
        const { aufgabe, aufgabeZuSehen, druecken, flaeche, offen, seite: dokument, verglichen, zurueckgeholt } = await mitGeloeschter()
        for (const schritt of schritte) await druecken(schritt)
        const [vorher, geholt] = [flaeche(), verglichen()]
        await zurueckgeholt()
        expect(aufgabe(2)).toBeDefined()
        expect([schritte, offen(), aufgabeZuSehen()]).toEqual([schritte, bleibt, !bleibt])
        expect([flaeche() === vorher, verglichen()]).toEqual([true, geholt])
        if (fokus) expect(dokument.activeElement?.id).toBe(fokus)
        buehneAbbauen()
      }
    })

    test('steht das Ergebnis eines laufenden Freigebens danach noch da', async () => {
      for (const [antwort, satz] of [
        [() => Response.json({ nummer: 7, uebungen_bereit: true }), 'Freigegeben. Lernende sehen jetzt den neuen Stand.'],
        [ausfall, 'Es ist nicht sicher, ob der Kurs freigegeben wurde.'],
      ] as Array<[() => Response, string]>) {
        const { api, druecken, flaeche, inFreigabe, ruhe, zurueckgeholt } = await mitGeloeschter()
        let freigegeben: () => void = () => undefined
        api.statt(`${FREIGABE}/f1/freigeben`, () => new Promise((fertig) => { freigegeben = () => fertig(antwort()) }))
        await druecken(ZEIGEN)
        await druecken('Zurückholen')
        await druecken('Jetzt freigeben')
        await zurueckgeholt()
        expect(inFreigabe('Wird freigegeben …')).toBeDefined()
        await act(async () => freigegeben())
        await ruhe()
        expect(flaeche()?.textContent).toContain(satz)
        buehneAbbauen()
      }
    })

    test('nimmt es die Tastatur nur dem „Zurückholen“ ab, das es nicht mehr gibt', async () => {
      const { api, druecken, ruhe, seite: dokument, zurueckgeholt } = await mitGeloeschter()
      let freigegeben: () => void = () => undefined
      api.statt(`${FREIGABE}/f1/freigeben`, () => new Promise((fertig) => {
        freigegeben = () => fertig(Response.json({ nummer: 7, uebungen_bereit: true }))
      }))
      await druecken(ZEIGEN)
      await druecken('Zurückholen')
      await druecken('Jetzt freigeben')
      const dort = dokument.activeElement
      expect([dort?.textContent, dort?.matches(':disabled')]).toEqual(['Wird freigegeben …', true])
      await zurueckgeholt()
      expect(dokument.activeElement === dort).toBe(true)
      await act(async () => freigegeben())
      await ruhe()
      expect(dokument.activeElement?.id).toBe('kursseite-freigabe')
      buehneAbbauen()

      const ohne = await mitGeloeschter()
      await ohne.druecken(ZEIGEN)
      await ohne.druecken('Zurückholen')
      await ohne.zurueckgeholt()
      expect(ohne.seite.activeElement?.tagName).toBe('H1')
    })

    test('steht danach an der Aufgabe, dass sie wieder da ist, bis es jemand gesehen hat', async () => {
      const WIEDER_DA = 'Die Aufgabe ist wieder da.'
      const { aufgabe, druecken, tafel, zurueckgeholt } = await mitGeloeschter()
      await druecken(ZEIGEN)
      await druecken('Zurückholen')
      await zurueckgeholt()
      await druecken(aufgabe(1))
      expect(tafel()).not.toContain(WIEDER_DA)
      await druecken(ZEIGEN)
      await druecken(aufgabe(2))
      expect(tafel()).toContain(WIEDER_DA)
      // Seen by now, also if the release is opened in between.
      await druecken(ZEIGEN)
      await druecken(aufgabe(2))
      expect(tafel()).not.toContain(WIEDER_DA)
      buehneAbbauen()

      const gleich = await mitGeloeschter()
      await gleich.druecken(ZEIGEN)
      await gleich.druecken('Zurückholen')
      await gleich.zurueckgeholt()
      await gleich.druecken(gleich.aufgabe(2))
      expect([gleich.offen(), gleich.tafel().includes(WIEDER_DA)]).toEqual([false, true])
    })
  })

  test('wählt jemand während des Freigebens eine Aufgabe, kommt keine Meldung mehr, neu geladen wird trotzdem', async () => {
    const { api, aufgabe, client, druecken, gefragt, offen, ruhe, text } = await mitFreigabe()
    const listen = [
      queryKeys.learning.kursuebersicht(1), queryKeys.courses.listFor('anbieter-a', 1), queryKeys.learning.verwaltungFor(1, 'kurse', 1),
    ]
    for (const liste of listen) client.setQueryData(liste, {})
    let freigegeben: () => void = () => undefined
    api.statt(`${FREIGABE}/f1/freigeben`, () => new Promise((fertig) => {
      freigegeben = () => fertig(Response.json({ nummer: 7, uebungen_bereit: true }))
    }))
    await druecken(ZEIGEN)
    await druecken('Jetzt freigeben')
    await druecken(aufgabe(2))
    expect(offen()).toBe(false)
    const geladen = gefragt(WEG)
    await act(async () => freigegeben())
    await ruhe()
    expect([offen(), text().includes('Freigegeben')]).toEqual([false, false])
    expect(gefragt(WEG)).toBe(geladen + 1)
    expect(listen.map((liste) => client.getQueryState(liste)?.isInvalidated)).toEqual(listen.map(() => true))
  })

  test('nach dem Freigeben steht der Erfolg da, bis jemand die Fläche schließt', async () => {
    const { api, druecken, offen, text } = await mitFreigabe()
    api.statt(`${FREIGABE}/f1/freigeben`, () => Response.json({ nummer: 7, uebungen_bereit: true }))
    await druecken(ZEIGEN)
    await druecken('Jetzt freigeben')
    expect([offen(), text().includes('Freigegeben. Lernende sehen jetzt den neuen Stand.'), adresse.geschoben]).toEqual([true, true, []])
    await druecken(ZURUECK)
    expect(offen()).toBe(false)
  })
})

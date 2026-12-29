// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, test } from 'bun:test'

import { AUTH_EXPIRED_EVENT } from '@/lib/auth/events'
import { kursuebersichtLaden, LernFehler, UEBERSICHT_WEG, type Kursuebersicht } from '@/services/learning/verwaltung'
import { zustandAus } from './useKursuebersicht'

const daten: Kursuebersicht = { kurse: [], rollen: [], darf_verwalten: false }
const angemeldet = { status: 'authenticated', data: undefined, isFetching: false } as const
const fehler = (status: number) => new LernFehler(status, 'Text')

describe('Zustand der Übersicht', () => {
  test('401 heißt abgemeldet, 404 ausgeschaltet, alles andere ein Fehler', () => {
    expect(zustandAus({ ...angemeldet, error: fehler(401) })).toEqual({ art: 'abgemeldet' })
    expect(zustandAus({ ...angemeldet, error: fehler(404) })).toEqual({ art: 'aus' })
    expect(zustandAus({ ...angemeldet, error: fehler(500) })).toEqual({ art: 'fehler', text: UEBERSICHT_WEG })
    expect(zustandAus({ ...angemeldet, error: new Error('Netz') })).toEqual({ art: 'fehler', text: UEBERSICHT_WEG })
  })

  test('alte Daten bleiben bei einer Störung stehen, nicht nach abgelaufener Anmeldung', () => {
    expect(zustandAus({ ...angemeldet, data: daten, error: fehler(500) })).toEqual({ art: 'bereit', daten })
    expect(zustandAus({ ...angemeldet, data: daten, error: fehler(401) })).toEqual({ art: 'abgemeldet' })
    expect(zustandAus({ ...angemeldet, data: daten, error: fehler(404) })).toEqual({ art: 'aus' })
  })

  test('ohne Antwort wird geladen, ohne Anmeldung nicht gefragt', () => {
    expect(zustandAus({ ...angemeldet, error: null, isFetching: true })).toEqual({ art: 'laden' })
    expect(zustandAus({ ...angemeldet, error: fehler(500), isFetching: true })).toEqual({ art: 'laden' })
    expect(zustandAus({ ...angemeldet, status: 'loading', error: null })).toEqual({ art: 'laden' })
    expect(zustandAus({ ...angemeldet, status: 'unauthenticated', data: daten, error: null })).toEqual({ art: 'abgemeldet' })
  })
})

describe('Abgelaufene Anmeldung', () => {
  const vorher = {
    fetch: globalThis.fetch,
    window: Object.getOwnPropertyDescriptor(globalThis, 'window'),
    document: Object.getOwnPropertyDescriptor(globalThis, 'document'),
  }
  afterEach(() => {
    globalThis.fetch = vorher.fetch
    for (const name of ['window', 'document'] as const) {
      const alt = vorher[name]
      if (alt) Object.defineProperty(globalThis, name, alt)
      else Reflect.deleteProperty(globalThis, name)
    }
  })

  async function gemeldet(status: number, cookie: string): Promise<unknown[]> {
    const fenster = Object.assign(new EventTarget(), { location: { pathname: '/courses', origin: 'http://127.0.0.1' } })
    const meldungen: unknown[] = []
    fenster.addEventListener(AUTH_EXPIRED_EVENT, (event) => meldungen.push((event as CustomEvent<unknown>).detail))
    Object.defineProperty(globalThis, 'window', { configurable: true, value: fenster })
    Object.defineProperty(globalThis, 'document', { configurable: true, value: { cookie } })
    globalThis.fetch = (async () => new Response('{}', { status })) as unknown as typeof fetch
    await expect(kursuebersichtLaden('zugang')).rejects.toMatchObject({ status })
    return meldungen
  }

  test('nur ein 401 mit Sitzung meldet sie, mit dem Weg zur Anmeldung', async () => {
    expect(await gemeldet(401, '')).toEqual([])
    expect(await gemeldet(404, 'LH_session=1')).toEqual([])
    expect(await gemeldet(500, 'LH_session=1')).toEqual([])
    expect(await gemeldet(401, 'LH_session=1')).toMatchObject([{ callbackUrl: '/login' }])
  })
})

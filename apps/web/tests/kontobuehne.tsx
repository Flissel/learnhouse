// Loaded before it is replaced below: loading it later would undo that.
import '@radix-ui/react-use-layout-effect'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { Window } from 'happy-dom'
import { act, useLayoutEffect, type ReactNode } from 'react'
// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { mock } from 'bun:test'

import type { UseSessionReturn } from '@components/Contexts/AuthContext'
import KontoWechsel from '@components/Contexts/KontoWechsel'
import { SessionContext } from '@components/Contexts/LHSessionContext'

/** A stage for tests in a page: with somebody signed in, who may also change without a reload. */

const sitzung = (status: UseSessionReturn['status'], id?: number): UseSessionReturn => ({
  status,
  data: id === undefined ? null : { user: { id }, tokens: { access_token: `zugang-${id}` } },
  update: async () => undefined,
})
export const LAEDT = sitzung('loading')
export const ABGEMELDET = sitzung('unauthenticated')
export const A = sitzung('authenticated', 1)
export const B = sitzung('authenticated', 2)

// Radix decides on loading whether there is a page; here the page comes later, and dialogs would stay away.
mock.module('@radix-ui/react-use-layout-effect', () => ({ useLayoutEffect }))

// What Radix reaches for without `window`; the rest is the page itself.
const VOM_FENSTER = [
  'HTMLElement', 'HTMLFormElement', 'HTMLInputElement', 'HTMLSelectElement', 'Element', 'Node', 'NodeFilter', 'CustomEvent',
  'DocumentFragment', 'MutationObserver', 'ResizeObserver', 'getComputedStyle',
  'requestAnimationFrame', 'cancelAnimationFrame',
] as const
const NAMEN = ['window', 'document', 'fetch', 'IS_REACT_ACT_ENVIRONMENT', ...VOM_FENSTER] as const
const vorher = NAMEN.map((name) => [name, Object.getOwnPropertyDescriptor(globalThis, name)] as const)
const setzen = (name: string, value: unknown) =>
  Object.defineProperty(globalThis, name, { configurable: true, writable: true, value })

let abraeumen: (() => void) | undefined

export function buehneLeeren(): void {
  abraeumen?.()
  abraeumen = undefined
}

export function buehneAbbauen(): void {
  // Before the page goes: an answer or a timer coming later would look for it.
  buehneLeeren()
  for (const [name, alt] of vorher) {
    if (alt) Object.defineProperty(globalThis, name, alt)
    else Reflect.deleteProperty(globalThis, name)
  }
}

/** `antworten` gets the address, whose access token came with it ('anon' without one) and the request. */
export async function buehne(
  inhalt: ReactNode, antworten: (_url: string, _von: string, _init?: RequestInit) => Response | Promise<Response>,
) {
  // A frame gets its window, but nothing is fetched for it.
  const fenster = new Window({ url: 'http://127.0.0.1/', settings: { navigation: { disableChildFrameNavigation: true } } })
  setzen('window', fenster)
  setzen('document', fenster.document)
  setzen('IS_REACT_ACT_ENVIRONMENT', true)
  for (const name of VOM_FENSTER) {
    const wert: unknown = Reflect.get(fenster, name)
    setzen(name, /^[a-z]/.test(name) && typeof wert === 'function' ? wert.bind(fenster) : wert)
  }
  const anfragen: string[] = []
  let offen = true
  setzen('fetch', async (url: string, init?: RequestInit) => {
    const von = /zugang-(\d)/.exec(new Headers(init?.headers).get('Authorization') ?? '')?.[1] ?? 'anon'
    anfragen.push(`${von} ${url}`)
    if (!offen) await new Promise(() => undefined)
    return antworten(url, von, init)
  })
  const { createRoot } = await import('react-dom/client')
  const wurzel = createRoot(fenster.document.body as unknown as HTMLElement)
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: 60_000, retry: false } } })
  abraeumen = () => {
    act(() => wurzel.unmount())
    client.clear()
  }

  const ruhe = () => act(async () => {
    const warten = () => new Promise((fertig) => setTimeout(fertig, 10))
    for (let runde = 0; runde < 20 && (runde < 2 || client.isFetching()); runde += 1) await warten()
    await warten()
  })
  const zeigen = async (session: UseSessionReturn) => {
    // act paints when it ends, so waiting for the answers takes a second one.
    await act(async () => wurzel.render(
      <QueryClientProvider client={client}>
        <SessionContext.Provider value={session}><KontoWechsel>{inhalt}</KontoWechsel></SessionContext.Provider>
      </QueryClientProvider>,
    ))
    await ruhe()
  }
  const feld = () => fenster.document.querySelector('textarea') as unknown as HTMLTextAreaElement | null
  const eingeben = (eingabe: Element | null | undefined, text: string) => act(async () => {
    if (!eingabe) throw new Error('Kein Eingabefeld')
    // Past React's own setter, the way a browser does it.
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(eingabe), 'value')?.set?.call(eingabe, text)
    for (const art of ['input', 'change']) {
      eingabe.dispatchEvent(new fenster.Event(art, { bubbles: true }) as unknown as Event)
    }
  })
  const tippen = (text: string) => eingeben(feld(), text)
  const seite = fenster.document as unknown as Document
  /** The first visible button or link with exactly this text, below `in_` if given. */
  const knopf = (text: string, in_: Document | Element | null = seite): HTMLButtonElement | undefined =>
    Array.from(in_?.querySelectorAll<HTMLButtonElement>('button, a, [role="tab"]') ?? [])
      .find((element) => element.textContent?.trim() === text && !element.closest('[hidden]'))
  const druecken = async (ziel: string | Element | null | undefined) => {
    const element = typeof ziel === 'string' ? knopf(ziel) : ziel
    if (!element) throw new Error(`Kein Knopf: ${String(ziel)}`)
    await act(async () => {
      ;(element as HTMLElement).focus()
      element.dispatchEvent(new fenster.MouseEvent('mousedown', { bubbles: true, cancelable: true }) as unknown as Event)
      ;(element as HTMLElement).click()
    })
    await ruhe()
  }
  const taste = (key: string) => act(async () => {
    seite.activeElement?.dispatchEvent(new fenster.KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }) as unknown as Event)
    await new Promise((fertig) => setTimeout(fertig, 10))
  })
  return {
    anfragen, client, druecken, eingeben, feld, knopf, ruhe, seite, taste, tippen, zeigen,
    stocken: () => { offen = false },
    text: () => fenster.document.body.textContent ?? '',
  }
}

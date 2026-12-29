import type { ReactNode } from 'react'

import { SessionProvider } from '@components/Contexts/AuthContext'
import AuthFetchInterceptor from '@components/Contexts/AuthFetchInterceptor'
import KontoWechsel from '@components/Contexts/KontoWechsel'
import LHSessionProvider from '@components/Contexts/LHSessionContext'
import { buehne, buehneAbbauen, buehneLeeren, LAEDT } from './kontobuehne'

/** The stage with the real session handling, nested as in components/Providers. */

export const zugangVon = (person: number, ausgabe?: number) =>
  `e30.${btoa(JSON.stringify({ sub: `person${person}@example.invalid` }))}.zugang-${person}${ausgabe === undefined ? '' : `-${ausgabe}`}`

/** Everybody manages the provider `org_a`. */
const ROLLEN = [{ org: { id: 1, org_uuid: 'org_a' }, role: { id: 1, rights: { dashboard: { action_access: true } } } }]

// Beyond what the stage brings: the editor and the forms ask for the page's classes by name.
let vomFenster: string[] = []
let andererTab: BroadcastChannel | undefined

export async function anmeldungAbbauen(): Promise<void> {
  buehneLeeren()
  // The editor lets go of the page some moments after it was closed.
  for (let runde = 0; runde < 5; runde += 1) await new Promise((fertig) => setTimeout(fertig, 10))
  buehneAbbauen()
  andererTab?.close()
  andererTab = undefined
  for (const name of vomFenster) Reflect.deleteProperty(globalThis, name)
  vomFenster = []
}

/**
 * `antworten` gets whose request it is the way the API sees it: by the access token, without one
 * by the browser's cookie. Starts with person 1 signed in, and every refresh issues a new token.
 * `profilDa`: whether the API gets around to saying whose token it is.
 */
export async function buehneMitAnmeldung(
  inhalt: ReactNode, antworten: (_url: string, _von: string, _init?: RequestInit) => Response | Promise<Response>,
  profilDa: (_von: string) => boolean = () => true,
) {
  let cookie: number | null = 1
  let ausgabe = 0
  let lesbar = true
  const erneuern = () => {
    if (cookie === null) {
      merker(false)
      return Response.json({}, { status: 401 })
    }
    ausgabe += 1
    const access_token = lesbar ? zugangVon(cookie, ausgabe) : `unlesbar.zugang-${cookie}`
    return Response.json({ access_token, expiry: Date.now() + 3_600_000 })
  }
  const seite = await buehne(
    <SessionProvider refetchInterval={600000}>
      <AuthFetchInterceptor />
      <LHSessionProvider><KontoWechsel>{inhalt}</KontoWechsel></LHSessionProvider>
    </SessionProvider>,
    (url, von, init) => {
      if (url === '/api/auth/refresh') return erneuern()
      if (url.endsWith('users/session') && !profilDa(von)) return Response.json({}, { status: 503 })
      if (url.endsWith('users/session')) return Response.json({ user: { id: Number(von) }, roles: ROLLEN })
      return antworten(url, von === 'anon' && cookie !== null ? String(cookie) : von, init)
    },
  )
  const merker = (da: boolean) => {
    document.cookie = `LH_session=${da ? '1' : ''}; path=/${da ? '' : '; expires=Thu, 01 Jan 1970 00:00:00 GMT'}`
  }
  const anmelden = (wer: number) => { cookie = wer; merker(true) }

  // In a browser both are the same; here the interceptor replaces one and the services call the other.
  Object.defineProperty(window, 'fetch', {
    configurable: true, get: () => globalThis.fetch, set: (neu: typeof fetch) => { globalThis.fetch = neu },
  })
  Object.defineProperty(window, 'BroadcastChannel', { configurable: true, value: BroadcastChannel })
  vomFenster = Object.getOwnPropertyNames(window)
    .filter((name) => (/^[A-Z]/.test(name) || ['localStorage', 'sessionStorage', 'matchMedia', 'getSelection'].includes(name)) && !(name in globalThis))
  for (const name of vomFenster) {
    const wert: unknown = Reflect.get(window, name)
    Object.defineProperty(globalThis, name, { configurable: true, value: /^[a-z]/.test(name) && typeof wert === 'function' ? wert.bind(window) : wert })
  }
  andererTab = new BroadcastChannel('learnhouse_auth_sync')
  const melden = async (type: 'LOGIN' | 'LOGOUT') => {
    andererTab?.postMessage({ type })
    await seite.ruhe()
  }

  anmelden(1)
  await seite.zeigen(LAEDT)
  seite.anfragen.length = 0
  return {
    ...seite,
    /** What other tabs do; this one hears of it as in the browser. */
    abgemeldetImAnderenTab: () => { cookie = null; merker(false); return melden('LOGOUT') },
    angemeldetImAnderenTab: (wer: number) => { anmelden(wer); return melden('LOGIN') },
    /** The same some seconds later, when this tab looks after its session again; `zugangLesbar`: whether the new token says whose it is. */
    spaeterAngemeldet: (wer: number, zugangLesbar = true) => {
      lesbar = zugangLesbar
      window.localStorage.removeItem('lh_xtab_refresh_at')
      anmelden(wer)
      return melden('LOGIN')
    },
  }
}

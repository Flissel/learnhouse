'use client'

import { Fragment, startTransition, useEffect, useLayoutEffect, useState, type ReactNode } from 'react'
import { usePathname, useRouter } from 'next/navigation'
import { useQueryClient, type Query } from '@tanstack/react-query'
import PageLoading from '@components/Objects/Loaders/PageLoading'
import { usePerson } from './LHSessionContext'

/** Pages that sign somebody in with a link or code that works once: opened anew, they would use it again. */
const LOEST_ANMELDUNG_EIN = /^\/auth\/(magic|sso|callback)(\/|$)/

/** How long the new pages may take before the browser loads everything afresh. */
const NEU_LADEN_NACH_MS = 10_000

/**
 * Keeps one person's data from the next one when the session changes without a reload (another
 * tab, an expired session).
 *
 * Signed out, whatever is open stays as it is: it may hold unsaved text, and the same person may
 * come back. Only what nobody looks at leaves the query cache, the rest once its view closes.
 * When ANOTHER person signs in, the pages are built anew on an empty cache: forms and other local
 * state belong to the first person as well, and so does what the server sent along.
 */
export default function KontoWechsel({ children }: { children: ReactNode }) {
  const person = usePerson()
  const client = useQueryClient()
  const router = useRouter()
  const [inhaber, setInhaber] = useState<{ person?: number; folge: number }>({ folge: 0 })
  const uebernimmt = typeof person === 'number' && inhaber.person !== undefined && person !== inhaber.person
  const bleibtOffen = LOEST_ANMELDUNG_EIN.test(usePathname() ?? '')
  const wartet = uebernimmt && !bleibtOffen
  const verlassen = person === 'anon' && inhaber.person !== undefined

  useLayoutEffect(() => {
    if (typeof person !== 'number' || person === inhaber.person) return
    if (!uebernimmt) {
      setInhaber(({ folge }) => ({ person, folge }))
      return
    }
    client.clear()
    // In one transition: the new pages open together with what the server sends for this person.
    startTransition(() => {
      router.refresh()
      setInhaber(({ folge }) => ({ person, folge: bleibtOffen ? folge : folge + 1 }))
    })
  }, [bleibtOffen, client, inhaber.person, person, router, uebernimmt])

  // The refresh may fail or never answer, and until it does there is nothing on the page.
  useEffect(() => {
    if (!wartet) return
    const zeitgeber = setTimeout(() => window.location.reload(), NEU_LADEN_NACH_MS)
    return () => clearTimeout(zeitgeber)
  }, [wartet])

  useEffect(() => {
    if (!verlassen) return
    const cache = client.getQueryCache()
    const vonVorher = new Set<Query>(cache.getAll())
    const aufraeumen = (query: Query) => { if (query.getObserversCount() === 0) cache.remove(query) }
    vonVorher.forEach(aufraeumen)
    return cache.subscribe((ereignis) => {
      if (ereignis.type === 'observerRemoved' && vonVorher.has(ereignis.query)) aufraeumen(ereignis.query)
    })
  }, [client, verlassen])

  // The old pages close before the cache is emptied and the new ones open.
  return wartet ? <PageLoading /> : <Fragment key={inhaber.folge}>{children}</Fragment>
}

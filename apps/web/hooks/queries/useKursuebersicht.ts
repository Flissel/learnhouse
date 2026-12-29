'use client'

import { useCallback, useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useLHSession, usePerson, usePersonDerAnsicht } from '@components/Contexts/LHSessionContext'
import type { SessionStatus } from '@components/Contexts/AuthContext'
import { queryKeys } from '@lib/query/keys'
import { kursuebersichtLaden, LernFehler, UEBERSICHT_WEG, type Kursuebersicht } from '@/services/learning/verwaltung'

export type UebersichtZustand =
  /** `erneut`: after a failure, so whatever stood in for the overview can stay. */
  | { art: 'laden'; erneut?: true }
  | { art: 'abgemeldet' }
  /** This installation runs without the learning mode; its routes answer 404. */
  | { art: 'aus' }
  | { art: 'fehler'; text: string }
  | { art: 'bereit'; daten: Kursuebersicht }

const abgelehntMit = (status: number, fehler: unknown): boolean => fehler instanceof LernFehler && fehler.status === status
/** Answers that asking again does not change. */
const endgueltig = (fehler: unknown): boolean => abgelehntMit(401, fehler) || abgelehntMit(404, fehler)

/** Earlier data outlasts a failure of the network or the server, but not an expired session. */
export function zustandAus({ status, data, error, errorUpdatedAt = 0, isFetching }: {
  status: SessionStatus
  data: Kursuebersicht | undefined
  error: unknown
  errorUpdatedAt?: number
  isFetching: boolean
}): UebersichtZustand {
  if (status === 'unauthenticated' || abgelehntMit(401, error)) return { art: 'abgemeldet' }
  if (abgelehntMit(404, error)) return { art: 'aus' }
  if (data) return { art: 'bereit', daten: data }
  if (error && !isFetching) return { art: 'fehler', text: UEBERSICHT_WEG }
  return errorUpdatedAt ? { art: 'laden', erneut: true } : { art: 'laden' }
}

/**
 * The one course list of the signed-in person, shared by the menu and every page that shows
 * courses. Always stale: opening a page asks again, so a course begun on the learning surface
 * shows up, while the last answer stays visible.
 *
 * `halten` is for pages with input fields: signed out, they keep what they show.
 */
export function useKursuebersicht({ halten = false }: { halten?: boolean } = {}): { zustand: UebersichtZustand; neuLaden: () => void } {
  const session = useLHSession()
  const accessToken = session?.data?.tokens?.access_token
  const status = session?.status ?? 'loading'

  const jetzt = usePerson()
  const derAnsicht = usePersonDerAnsicht()
  const person = halten ? derAnsicht : jetzt

  const { data, error, errorUpdatedAt, isFetching, refetch } = useQuery({
    queryKey: queryKeys.learning.kursuebersicht(typeof person === 'number' ? person : undefined),
    queryFn: () => kursuebersichtLaden(accessToken),
    enabled: status === 'authenticated',
    staleTime: 0,
    retry: (versuche, fehler) => versuche < 1 && !endgueltig(fehler),
  })
  const angemeldet = status === 'authenticated'
  const neuLaden = useCallback(() => { if (angemeldet) void refetch() }, [angemeldet, refetch])
  const zustand = useMemo((): UebersichtZustand => {
    const frisch = zustandAus({ status, data, error, errorUpdatedAt, isFetching })
    return halten && data && frisch.art === 'abgemeldet' ? { art: 'bereit', daten: data } : frisch
  }, [halten, status, data, error, errorUpdatedAt, isFetching])

  return { zustand, neuLaden }
}

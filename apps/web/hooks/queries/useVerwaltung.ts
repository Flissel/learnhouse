'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useLHSession, usePersonDerAnsicht } from '@components/Contexts/LHSessionContext'
import { queryKeys } from '@lib/query/keys'
import {
  aktiveLinks, meldungAus, personenLaden, verwaltungskurseLaden,
  type AktiverLink, type Person, type VerwaltungsKurs,
} from '@/services/learning/verwaltung'

interface Listen {
  personen: Person[]
  kurse: VerwaltungsKurs[]
  links: AktiverLink[]
}
type Teil = keyof Listen

const LADEN: { [T in Teil]: (_orgId: number, _accessToken?: string) => Promise<Listen[T]> } = {
  personen: personenLaden,
  kurse: verwaltungskurseLaden,
  links: aktiveLinks,
}

export const ANMELDUNG_ABGELAUFEN = 'Ihre Anmeldung ist abgelaufen. Bitte melden Sie sich neu an.'

/**
 * One list of a provider's administration, shared by the areas that show it. The last answer stays
 * while it is asked again, after a failure and when signed out: next to it there may be typed text.
 */
export function useVerwaltungsliste<T extends Teil>(teil: T, orgId: number) {
  const session = useLHSession()
  const accessToken = session?.data?.tokens?.access_token
  const person = usePersonDerAnsicht()
  const angemeldet = session?.status === 'authenticated'

  const { data, error, isFetching, refetch } = useQuery<Listen[T]>({
    queryKey: queryKeys.learning.verwaltungFor(orgId, teil, person),
    queryFn: () => LADEN[teil](orgId, accessToken),
    enabled: angemeldet,
    staleTime: 0,
  })

  return {
    liste: data ?? null,
    fehler: error && !isFetching ? meldungAus(error) : null,
    neuLaden: () => { if (angemeldet) void refetch() },
  }
}

/**
 * Changes from the administration: which are running (each locks its own button only), what went
 * wrong where, and fresh lists before the button is free again.
 */
export function useAenderungen(orgId: number) {
  const accessToken = useLHSession()?.data?.tokens?.access_token
  const client = useQueryClient()
  const laufende = useRef(new Set<string>())
  const [laufend, setLaufend] = useState<readonly string[]>([])
  const [fehler, setFehler] = useState<Readonly<Record<string, string | undefined>>>({})

  /** `arbeit` may return false: nothing has changed. The result says whether something did. */
  const aendern = useCallback(async (
    schluessel: string, veraltet: readonly Teil[], arbeit: (_accessToken: string) => Promise<boolean | void>,
  ): Promise<boolean> => {
    if (laufende.current.has(schluessel)) return false
    if (!accessToken) {
      setFehler((alt) => ({ ...alt, [schluessel]: ANMELDUNG_ABGELAUFEN }))
      return false
    }
    laufende.current.add(schluessel)
    setLaufend([...laufende.current])
    setFehler((alt) => ({ ...alt, [schluessel]: undefined }))
    try {
      if (await arbeit(accessToken) === false) return false
      // The course lists and pages belong to other views; nobody here waits for them.
      if (veraltet.includes('kurse')) {
        void client.invalidateQueries({ queryKey: ['courses'] })
        void client.invalidateQueries({ queryKey: ['course'] })
      }
      await Promise.all(veraltet.map((teil) => client.invalidateQueries({ queryKey: queryKeys.learning.verwaltung(orgId, teil) })))
      return true
    } catch (grund) {
      setFehler((alt) => ({ ...alt, [schluessel]: meldungAus(grund) }))
      return false
    } finally {
      laufende.current.delete(schluessel)
      setLaufend([...laufende.current])
    }
  }, [accessToken, client, orgId])

  /** Notes at once what a course has become: if its list cannot be asked again, it must not show the old state. */
  const kursEintragen = useCallback((courseUuid: string, neu: Partial<VerwaltungsKurs>) => {
    client.setQueriesData<VerwaltungsKurs[]>({ queryKey: queryKeys.learning.verwaltung(orgId, 'kurse') }, (kurse) =>
      kurse?.map((kurs) => (kurs.course_uuid === courseUuid ? { ...kurs, ...neu } : kurs)))
  }, [client, orgId])

  return { aendern, kursEintragen, laeuft: (schluessel: string) => laufend.includes(schluessel), fehler }
}

/**
 * After a change that took the used button away: the keyboard goes on at `ziel`, unless it is already elsewhere.
 * `benutzt`: a control that is still there but about to go.
 */
export function fokusRetten(ziel: HTMLElement | null | undefined, benutzt?: HTMLElement): void {
  const jetzt = document.activeElement
  if (!jetzt || jetzt === document.body || jetzt === benutzt || jetzt.matches(':disabled')) ziel?.focus()
}

/**
 * The same once the change is on the page: a target that was locked during the change takes no focus before.
 * `ziel` is looked up then, again and again until it is there.
 */
export function useFokusRetter(): (_ziel: () => HTMLElement | null, _benutzt?: HTMLElement) => void {
  const [auftrag, setAuftrag] = useState<{ ziel: () => HTMLElement | null; benutzt?: HTMLElement } | null>(null)
  const erledigt = useRef(auftrag)
  useEffect(() => {
    if (!auftrag || erledigt.current === auftrag) return
    const ziel = auftrag.ziel()
    if (!ziel) return
    erledigt.current = auftrag
    fokusRetten(ziel, auftrag.benutzt)
  })
  return useCallback((ziel, benutzt) => setAuftrag({ ziel, benutzt }), [])
}

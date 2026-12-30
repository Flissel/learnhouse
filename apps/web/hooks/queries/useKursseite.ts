'use client'

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { useLHSession, usePerson, type Person } from '@components/Contexts/LHSessionContext'
import { queryKeys } from '@lib/query/keys'
import { LernFehler } from '@/services/learning/verwaltung'
import {
  aufgabeLaden, fehlerCode, kursseiteLaden, uebernahmeLaden, werkstattText,
  type AufgabeDetail, type Fach, type Kursseite, type Kursstand,
} from '@/services/learning/werkstatt'

const TAKT_MS = 10_000

const statusVon = (fehler: unknown): number | null => (fehler instanceof LernFehler ? fehler.status : null)
/** Refusals of this person or this course: asking again does not help, and older data no longer holds. */
const abgelehnt = (fehler: unknown): boolean => [401, 403, 404].includes(statusVon(fehler) ?? 0)
const nochmal = (versuche: number, fehler: unknown): boolean => versuche < 1 && !abgelehnt(fehler)

/** Something is being built, so the course changes without anybody here doing anything. */
export function wirdGebaut(stand: Kursstand | null | undefined): boolean {
  if (!stand) return false
  return stand.grobentwurf === 'queued' || stand.grobentwurf === 'running'
    || stand.kapitel.some((kapitel) => kapitel.aufgaben.some((aufgabe) => aufgabe.zustand === 'in_arbeit'))
}

/** Who asks; nobody until it is settled whose data it would be. */
export function useAnfragende() {
  const session = useLHSession()
  const person = usePerson()
  return {
    person,
    accessToken: session?.data?.tokens?.access_token,
    status: session?.status,
    darfFragen: session?.status === 'authenticated' && typeof person === 'number',
  }
}

/** After a change made elsewhere: asks for the course and the task that is open again, if they are on the page. */
export function kursAuffrischen(client: QueryClient, courseUuid: string, person: Person | undefined): void {
  void client.invalidateQueries({ queryKey: queryKeys.learning.kursseiteFor(courseUuid, person), exact: true })
  void client.invalidateQueries({ queryKey: queryKeys.learning.werkstattAufgaben(courseUuid) })
}

export type KursseiteZustand =
  | { art: 'laden' }
  | { art: 'abgemeldet' }
  /** No such course, or not for this person. */
  | { art: 'unbekannt' }
  | { art: 'fehler'; text: string }
  /** `fehler`: asking again failed, this is the last answer. */
  | { art: 'bereit'; daten: Kursseite; fehler: string | null }

/** The course and its outline, asked again every ten seconds while something is being built. */
export function useKursseite(courseUuid: string): { zustand: KursseiteZustand; laedt: boolean; neuLaden: () => void } {
  const { person, accessToken, status, darfFragen } = useAnfragende()

  const { data, error, isFetching, refetch } = useQuery({
    queryKey: queryKeys.learning.kursseiteFor(courseUuid, person),
    queryFn: () => kursseiteLaden(courseUuid, accessToken),
    enabled: darfFragen,
    staleTime: 0,
    retry: nochmal,
    refetchInterval: (query) => (wirdGebaut(query.state.data?.stand) && !abgelehnt(query.state.error) ? TAKT_MS : false),
  })

  const zustand = useMemo((): KursseiteZustand => {
    if (person === 'anon' || statusVon(error) === 401) return { art: 'abgemeldet' }
    if (statusVon(error) === 404) return { art: 'unbekannt' }
    if (data && !abgelehnt(error)) return { art: 'bereit', daten: data, fehler: error ? werkstattText(error) : null }
    if (error) return { art: 'fehler', text: werkstattText(error) }
    // Her token is there but her profile did not arrive: nobody asks, as on the pages next to this one.
    return status === 'unauthenticated' ? { art: 'abgemeldet' } : { art: 'laden' }
  }, [person, status, data, error])
  const neuLaden = useCallback(() => { if (darfFragen) void refetch() }, [darfFragen, refetch])

  return { zustand, laedt: isFetching, neuLaden }
}

export type AufgabeZustand =
  | { art: 'laden' }
  | { art: 'fehler'; text: string }
  /**
   * `fach` is the one the answer was given under. `frisch`: the answer came after the task was opened here;
   * until then, also when asking fails, it is an older one whose link may have expired. `andere`: this is still
   * the version shown before, the chosen one is on its way.
   */
  | { art: 'bereit'; aufgabe: AufgabeDetail; fach: Fach | null; frisch: boolean; andere: boolean; fehler: string | null }

/**
 * One version of a task, the newest for `fassung` null. `fach` and `stand` are what the outline says about the
 * task: when that changes, the task is asked again, and its last answer stays until the new one is there.
 */
export function useAufgabe(
  courseUuid: string, taskId: string | null, fassung: number | null, fach: Fach | null = null, stand = '',
): { zustand: AufgabeZustand; neuLaden: () => void } {
  const { person, accessToken, darfFragen } = useAnfragende()
  const client = useQueryClient()
  const queryKey = useMemo(
    () => queryKeys.learning.werkstattAufgabeFor(courseUuid, taskId, fassung, person), [courseUuid, taskId, fassung, person],
  )
  const kannFragen = darfFragen && taskId !== null

  const { data, dataUpdatedAt, error, isPlaceholderData, refetch } = useQuery({
    queryKey,
    queryFn: async () => {
      if (taskId === null) throw new Error('no task chosen')
      return { aufgabe: await aufgabeLaden(courseUuid, taskId, fassung, accessToken), fach }
    },
    enabled: kannFragen,
    staleTime: 0,
    retry: nochmal,
    placeholderData: (vorige, frage) => {
      const [, kurs, , aufgabe, , wer] = frage?.queryKey ?? []
      return kurs === courseUuid && aufgabe === taskId && wer === person ? vorige : undefined
    },
  })

  // The answer that was already there on opening. A failure does not make it any fresher.
  const [vorgefunden, setVorgefunden] = useState({ queryKey, von: dataUpdatedAt })
  if (vorgefunden.queryKey !== queryKey) setVorgefunden({ queryKey, von: dataUpdatedAt })
  const frisch = vorgefunden.queryKey === queryKey && vorgefunden.von !== dataUpdatedAt

  const zuletzt = useRef({ queryKey, fach, stand })
  useEffect(() => {
    const vorher = zuletzt.current
    zuletzt.current = { queryKey, fach, stand }
    if (!kannFragen || vorher.queryKey !== queryKey || (vorher.fach === fach && vorher.stand === stand)) return
    // An answer on its way may be older than the change, and asking again would only wait for it.
    void client.cancelQueries({ queryKey, exact: true }).then(() => refetch())
  }, [client, fach, kannFragen, queryKey, refetch, stand])

  const zustand = useMemo((): AufgabeZustand => {
    if (data && !abgelehnt(error)) {
      return { art: 'bereit', ...data, frisch, andere: isPlaceholderData, fehler: error ? werkstattText(error) : null }
    }
    return error ? { art: 'fehler', text: werkstattText(error) } : { art: 'laden' }
  }, [data, error, frisch, isPlaceholderData])
  const neuLaden = useCallback(() => { if (kannFragen) void refetch() }, [kannFragen, refetch])

  return { zustand, neuLaden }
}

/** What taking the course over would bring along. Whether it can be taken over at all is in `grund`. */
export function useUebernahme(courseUuid: string) {
  const { person, accessToken, darfFragen } = useAnfragende()
  const { data, error, refetch } = useQuery({
    queryKey: queryKeys.learning.uebernahmeFor(courseUuid, person),
    queryFn: () => uebernahmeLaden(courseUuid, accessToken),
    enabled: darfFragen,
    staleTime: 0,
    retry: (versuche, fehler) => nochmal(versuche, fehler)
      && !['schon_uebernommen', 'entwurf_nicht_lesbar'].includes(fehlerCode(fehler) ?? ''),
  })
  return { vorschau: data ?? null, grund: error, neuLaden: () => { if (darfFragen) void refetch() } }
}

/**
 * Changes to the course, one at a time; `T` says which. After a failure the course is asked again before
 * the next may start: the change may have got through all the same.
 */
export function useKursAenderung<T>(courseUuid: string) {
  const { person, accessToken } = useAnfragende()
  const client = useQueryClient()
  const beschaeftigt = useRef(false)
  const offen = useRef(false)
  const [laeuft, setLaeuft] = useState<T | null>(null)
  const [fehler, setFehler] = useState<{ was: T; grund: unknown } | null>(null)
  const queryKey = queryKeys.learning.kursseiteFor(courseUuid, person)

  useEffect(() => {
    offen.current = true
    return () => { offen.current = false }
  }, [])

  const standLaden = () => client.invalidateQueries({ queryKey, exact: true })
  /** The last answer, which the page may still be about to show. */
  const standJetzt = () => client.getQueryData<Kursseite>(queryKey)?.stand
  /** Puts an answer in place; an older one on its way must not replace it. */
  async function standEintragen(stand: Kursstand) {
    await client.cancelQueries({ queryKey, exact: true })
    client.setQueryData<Kursseite>(queryKey, (alt) => alt && { ...alt, stand })
  }
  /** The other versions of a task that were opened: they name a newest one that is none any more. */
  const fassungenVergessen = (taskId: string) =>
    client.removeQueries({ queryKey: queryKeys.learning.werkstattAufgabe(courseUuid, taskId), type: 'inactive' })

  /** null: nothing was sent, or the page has been left since. */
  async function aendern<R>(was: T, arbeit: (_accessToken: string) => Promise<R>): Promise<{ wert: R } | { grund: unknown } | null> {
    if (beschaeftigt.current) return null
    beschaeftigt.current = true
    setLaeuft(was)
    setFehler(null)
    try {
      // Without a token the API would go by the browser's cookie, and that may be somebody else's by now.
      if (!accessToken) throw new LernFehler(401, '')
      const wert = await arbeit(accessToken)
      return offen.current ? { wert } : null
    } catch (grund) {
      if (offen.current) await standLaden()
      setFehler({ was, grund })
      return offen.current ? { grund } : null
    } finally {
      beschaeftigt.current = false
      setLaeuft(null)
    }
  }

  return { aendern, laeuft, fehler, fehlerLeeren: () => setFehler(null), standLaden, standJetzt, standEintragen, fassungenVergessen }
}

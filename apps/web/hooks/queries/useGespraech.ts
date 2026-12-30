'use client'

import { useEffect, useMemo, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { v4 as neueKennung } from 'uuid'
import { usePersonDerAnsicht } from '@components/Contexts/LHSessionContext'
import { queryKeys } from '@lib/query/keys'
import {
  bildHochladen, bildWaehlen, gespraechText, laufLaden, nachrichtSenden, rundeStoppen, rundeWiederholen, verlaufLaden, verlaufLeeren,
  type Anhang, type Lauf, type Verlauf,
} from '@/services/learning/gespraech'
import { LernFehler } from '@/services/learning/verwaltung'
import { kursAuffrischen, useAnfragende } from './useKursseite'

const TAKT_OFFEN_MS = 1000
const TAKT_RUHE_MS = 15_000

/** The last answer and, if asking has failed since, why and how often in a row. */
interface Geladen {
  verlauf: Verlauf | null
  fehler: string | null
  fehlschlaege: number
}

/** Whether the next second may bring something: a round is running, or one waits that the agent can begin. */
function bewegtSich({ agent, runde }: Lauf): boolean {
  if (runde === null || agent.zustand === 'pc_aus') return false
  return runde.state === 'laeuft' || agent.zustand === 'bereit'
}

/** Often while something moves or nothing has been loaded; less often with every failure. */
function taktMs({ verlauf, fehlschlaege }: Geladen = { verlauf: null, fehler: null, fehlschlaege: 0 }): number {
  const ruht = verlauf !== null && !bewegtSich(verlauf)
  return Math.min((ruht ? TAKT_RUHE_MS : TAKT_OFFEN_MS) * 2 ** fehlschlaege, TAKT_RUHE_MS)
}

/** Why a call failed; `id` is that of the message it was to send. */
interface Meldung { text: string; id: string | null }
/** A message that may have got through, and who wants to know if it turns out that it has. */
interface Versuch { id: string; doch?: () => void }

export type GespraechZustand =
  | { art: 'laedt' }
  /** Never loaded so far. */
  | { art: 'fehler'; text: string }
  /** `meldung`: what failed last, sending or asking again. */
  | { art: 'da'; verlauf: Verlauf; meldung: string | null }

/**
 * The conversation about a course. It is asked again and again while `an`; when there is something new, the course
 * and the task that is open are asked again, too. Signed out, it stays as it is: next to it there may be typed text.
 */
export function useGespraech(courseUuid: string, an: boolean) {
  const { accessToken, darfFragen } = useAnfragende()
  const person = usePersonDerAnsicht()
  const client = useQueryClient()
  const queryKey = useMemo(() => queryKeys.learning.gespraechFor(courseUuid, person), [courseUuid, person])

  const { data } = useQuery({
    queryKey,
    // Never fails: a failure is part of the answer, so that it stays on the page while the next one is on its way.
    queryFn: async ({ signal }): Promise<Geladen> => {
      const alt = client.getQueryData<Geladen>(queryKey)
      const bisher = alt?.verlauf ?? null
      let lauf: Lauf | null = null
      try {
        if (bisher) lauf = await laufLaden(courseUuid, accessToken)
        if (bisher && lauf?.version === bisher.version) return { verlauf: { ...bisher, ...lauf }, fehler: null, fehlschlaege: 0 }
        const verlauf = await verlaufLaden(courseUuid, accessToken)
        // Also after a first attempt that failed: the course on the page is from before it.
        if (alt && !signal.aborted) kursAuffrischen(client, courseUuid, person)
        return { verlauf, fehler: null, fehlschlaege: 0 }
      } catch (grund) {
        // How the round is doing counts even without the new history. The old version stays, so that it is fetched next time.
        const verlauf = bisher && { ...bisher, ...lauf, version: bisher.version }
        return { verlauf, fehler: gespraechText(grund), fehlschlaege: (alt?.fehlschlaege ?? 0) + 1 }
      }
    },
    enabled: an && darfFragen,
    staleTime: 0,
    // In a hidden window it does not ask; coming back it does at once.
    refetchInterval: (query) => taktMs(query.state.data),
    refetchOnWindowFocus: true,
  })

  // All by course: the page may go on with another one while a call is on its way.
  const [meldungen, setMeldungen] = useState<Readonly<Record<string, Meldung | null>>>({})
  const meldung = meldungen[courseUuid] ?? null
  const beschaeftigt = useRef(new Set<string>())
  const kennungen = useRef(new Map<string, Versuch>())

  // What the history shows has got through, whatever its call has said: the same content again is another message.
  const nachrichten = data?.verlauf?.nachrichten
  useEffect(() => {
    const gezeigt = new Set(nachrichten?.map(({ id }) => id))
    for (const [schluessel, { id, doch }] of Array.from(kennungen.current)) {
      if (!gezeigt.has(id)) continue
      kennungen.current.delete(schluessel)
      doch?.()
    }
  }, [nachrichten])

  function zugang(): string {
    // Without a token the API would go by the browser's cookie, and that may be somebody else's by now.
    if (!accessToken) throw new LernFehler(401, '')
    return accessToken
  }

  /** Whether it worked. Either way the conversation is asked at once: a failed call may have got through. */
  async function ausfuehren(arbeit: (_accessToken: string) => Promise<void>, id: string | null = null): Promise<boolean> {
    const melden = (neue: Meldung | null) => setMeldungen((alt) => ({ ...alt, [courseUuid]: neue }))
    melden(null)
    try {
      await arbeit(zugang())
      return true
    } catch (grund) {
      melden({ text: gespraechText(grund), id })
      return false
    } finally {
      // An answer on its way may be older than this, and asking again would only wait for it.
      void client.cancelQueries({ queryKey, exact: true }).then(() => client.invalidateQueries({ queryKey, exact: true }))
    }
  }

  /** One call of a kind at a time: the second click of a double one does nothing, and says nothing. */
  async function einzeln(art: string, arbeit: (_accessToken: string) => Promise<void>, id: string | null = null): Promise<boolean> {
    const schluessel = `${art} ${courseUuid}`
    if (beschaeftigt.current.has(schluessel)) return false
    beschaeftigt.current.add(schluessel)
    try {
      return await ausfuehren(arbeit, id)
    } finally {
      beschaeftigt.current.delete(schluessel)
    }
  }

  /**
   * Sends `inhalt` with an id that stays until exactly this has been sent or the history shows it: a failed attempt
   * may have got through, and Learning takes the same id for the same message, whatever it says by then. So another
   * content gets its own.
   */
  function mitKennung<T>(
    art: string, inhalt: T, arbeit: (_inhalt: T & { id: string }, _accessToken: string) => Promise<void>, doch?: () => void,
  ) {
    const schluessel = JSON.stringify([art, courseUuid, inhalt])
    const id = kennungen.current.get(schluessel)?.id ?? neueKennung()
    return einzeln(art, async (token) => {
      kennungen.current.set(schluessel, { id, doch })
      try {
        await arbeit({ ...inhalt, id }, token)
      } catch (grund) {
        // Gone while the call was on its way: the history has shown it.
        if (kennungen.current.has(schluessel)) throw grund
      }
      kennungen.current.delete(schluessel)
    }, id)
  }

  const zustand = useMemo((): GespraechZustand => {
    if (data?.verlauf) {
      const erledigt = data.verlauf.nachrichten.some(({ id }) => id === meldung?.id)
      return { art: 'da', verlauf: data.verlauf, meldung: (erledigt ? null : meldung?.text) ?? data.fehler }
    }
    const text = meldung?.text ?? data?.fehler
    return text ? { art: 'fehler', text } : { art: 'laedt' }
  }, [data, meldung])

  return {
    zustand,
    /** Throws a `LernFehler`; `gespraechText` has its sentence. */
    hochladen: async (datei: File): Promise<Anhang> => bildHochladen(courseUuid, datei, zugang()),
    /** false: not sent as far as anybody knows, the text stays where it was typed; `doch` if it has got through after all. */
    senden: async (text: string, taskId: string | null, bilder: Anhang[], rechte: boolean, doch?: () => void): Promise<boolean> => {
      if (!text.trim() && bilder.length === 0) return false
      const inhalt = { text, task_id: taskId, bilder: bilder.map(({ beleg, titel }) => ({ beleg, titel })) }
      return mitKennung('nachricht', inhalt, (nachricht, token) => nachrichtSenden(courseUuid, { ...nachricht, rechte }, token), doch)
    },
    /** Whether it was taken; the history says so only when it has been loaded again. The same goes for `stoppen` and `nochmal`. */
    bildWaehlen: (auswahlId: string, nummer: number): Promise<boolean> => (
      mitKennung('bildwahl', { auswahl_id: auswahlId, nummer }, (wahl, token) => bildWaehlen(courseUuid, wahl, token))
    ),
    /** This round and no other, running or waiting. Goes at any time, whatever else is being sent. */
    stoppen: (rundeId: string): Promise<boolean> => ausfuehren((token) => rundeStoppen(courseUuid, rundeId, token)),
    nochmal: (rundeId: string): Promise<boolean> => einzeln('nochmal', (token) => rundeWiederholen(courseUuid, rundeId, token)),
    /** Whether the history is gone; the course stays as it is. */
    leeren: (): Promise<boolean> => einzeln('leeren', (token) => verlaufLeeren(courseUuid, token)),
  }
}

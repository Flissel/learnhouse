'use client'

import { useEffect, useState } from 'react'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { aufDerFlaecheLernen, meldungAus } from '@/services/learning/verwaltung'

export interface KartenZustand {
  beschaeftigt?: boolean
  fehler?: string
}

/**
 * After a successful hand-over the page stays as it was; coming back with the back button
 * restores it from the bfcache with every card still "busy". `pageshow` with `persisted`
 * marks exactly that return, so the cards are released there. Returns the unsubscribe.
 */
export function beiRueckkehr(
  fenster: Pick<Window, 'addEventListener' | 'removeEventListener'>,
  zuruecksetzen: () => void,
): () => void {
  const handler = (event: PageTransitionEvent) => {
    if (event.persisted) zuruecksetzen()
  }
  fenster.addEventListener('pageshow', handler)
  return () => fenster.removeEventListener('pageshow', handler)
}

/** Opens courses on the learning surface and keeps, per Learning id, what its card shows meanwhile. */
export function useFlaecheOeffnen(neuLaden: () => void) {
  const accessToken = useLHSession()?.data?.tokens?.access_token
  const [karten, setKarten] = useState<Record<string, KartenZustand>>({})

  // Back from the learning surface: release the cards, and the course now counts as begun.
  useEffect(() => beiRueckkehr(window, () => { setKarten({}); neuLaden() }), [neuLaden])

  function oeffnen(courseId: string, gruppeId?: number) {
    setKarten((alt) => ({ ...alt, [courseId]: { beschaeftigt: true } }))
    aufDerFlaecheLernen(courseId, accessToken, undefined, gruppeId).catch((fehler: unknown) => {
      setKarten((alt) => ({ ...alt, [courseId]: { fehler: meldungAus(fehler) } }))
    })
  }

  return { karten, oeffnen }
}

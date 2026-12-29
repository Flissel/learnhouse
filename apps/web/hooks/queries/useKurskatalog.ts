'use client'

import { useCallback, useMemo } from 'react'
import { useOrg } from '@components/Contexts/OrgContext'
import { ausAnbieterliste, giltAlterKatalog, mitAnbieterliste, type Anbieterliste } from '@/lib/learning/kursliste'
import { useCourses } from './useCourses'
import { useKursuebersicht, type UebersichtZustand } from './useKursuebersicht'

export interface Kurskatalog {
  zustand: UebersichtZustand
  /** How far the opened provider's list is; until it is there, courses may be missing. */
  liste: Anbieterliste['art']
  /** The courses come from that list alone, which knows nothing about practising. */
  uebenFehlt: boolean
  neuLaden: () => void
}

/** Everything a signed-in person may open, for "Kurse" and the start page. */
export function useKurskatalog(orgslug: string): Kurskatalog {
  const { zustand: uebersicht, neuLaden: uebersichtNeuLaden } = useKursuebersicht()
  const org = useOrg() as { org_uuid?: string } | null
  const orgUuid = org?.org_uuid ?? ''
  const { data, isError, isFetching, refetch } = useCourses(orgslug, { enabled: !giltAlterKatalog(uebersicht) })

  const liste = useMemo((): Anbieterliste => {
    if (data !== undefined) return { art: 'bereit', kurse: ausAnbieterliste(data, orgUuid) }
    return { art: isError && !isFetching ? 'fehler' : 'laden' }
  }, [data, isError, isFetching, orgUuid])
  const zustand = useMemo(() => mitAnbieterliste(uebersicht, liste), [uebersicht, liste])
  const neuLaden = useCallback(() => { uebersichtNeuLaden(); void refetch() }, [uebersichtNeuLaden, refetch])

  return { zustand, liste: liste.art, uebenFehlt: uebersicht.art !== 'bereit' && zustand.art === 'bereit', neuLaden }
}

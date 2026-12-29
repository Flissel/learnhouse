'use client'

import Link from 'next/link'
import { useMemo } from 'react'
import { BookOpenCheck } from 'lucide-react'
import GeneralWrapperStyled from '@components/Objects/StyledElements/Wrappers/GeneralWrapper'
import { getUriWithOrg } from '@services/config/config'
import { useKursuebersicht, type UebersichtZustand } from '@/hooks/queries/useKursuebersicht'
import { useFlaecheOeffnen, type KartenZustand } from '@/hooks/useFlaecheOeffnen'
import { begonneneKurse } from '@/lib/learning/kursliste'
import { LERNBEREICH_AUS } from '@/services/learning/verwaltung'

import KursKarte from './KursKarte'
import { hauptKnopf, KurseLaden, kursGitter, LadeFehler, Leer } from './KursZustaende'

export interface KursuebersichtAnsichtProps {
  orgslug: string
  zustand: UebersichtZustand
  oeffnen: Record<string, KartenZustand>
  onOeffnen: (courseId: string, gruppeId?: number) => void
  onNeuLaden: () => void
}

/** The page "Lernen" without network: what the person has begun, the latest used first. */
export function KursuebersichtAnsicht({ orgslug, zustand, oeffnen, onOeffnen, onNeuLaden }: KursuebersichtAnsichtProps) {
  const kurse = useMemo(
    () => (zustand.art === 'bereit' ? begonneneKurse(zustand.daten.kurse) : []),
    [zustand],
  )

  return (
    <GeneralWrapperStyled>
      <div className="flex flex-wrap items-center justify-between gap-x-3">
        <div className="my-4 flex items-center gap-2.5">
          <div className="nice-shadow flex h-8 w-8 items-center justify-center rounded-lg bg-white">
            <BookOpenCheck aria-hidden="true" className="h-4 w-4 text-black" />
          </div>
          <h1 className="text-xl font-bold tracking-tight text-gray-900">Lernen</h1>
        </div>
        <a
          className="inline-flex min-h-11 items-center rounded-lg text-sm font-semibold text-[#0E6B5C] hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0E6B5C]"
          href={getUriWithOrg(orgslug, '/learning?bereich=browser')}
        >
          Im Browser üben
        </a>
      </div>

      {zustand.art === 'laden' ? <KurseLaden /> : null}
      {zustand.art === 'abgemeldet' ? (
        <Leer titel="Bitte melden Sie sich an, um Ihre Kurse zu sehen.">
          <a className={hauptKnopf} href={`/login?next=${encodeURIComponent('/learning')}`}>Zur Anmeldung</a>
        </Leer>
      ) : null}
      {zustand.art === 'aus' ? <Leer titel={LERNBEREICH_AUS} /> : null}
      {zustand.art === 'fehler' ? <LadeFehler onNeuLaden={onNeuLaden} text={zustand.text} /> : null}
      {zustand.art === 'bereit' && kurse.length === 0 ? (
        <Leer text="Unter „Kurse“ finden Sie alles, was es für Sie gibt." titel="Sie haben noch keinen Kurs begonnen">
          <Link className={hauptKnopf} href={getUriWithOrg(orgslug, '/courses')}>Kurse ansehen</Link>
        </Leer>
      ) : null}
      {kurse.length ? (
        <div className={kursGitter}>
          {kurse.map((kurs) => (
            <KursKarte
              ansicht="lernen"
              key={kurs.course_uuid}
              kurs={kurs}
              onOeffnen={onOeffnen}
              orgslug={orgslug}
              zustand={kurs.course_id === null ? undefined : oeffnen[kurs.course_id]}
            />
          ))}
        </div>
      ) : null}
    </GeneralWrapperStyled>
  )
}

/** Entry of the learning area. */
export default function Kursuebersicht({ orgslug }: { orgslug: string }) {
  const { zustand, neuLaden } = useKursuebersicht()
  const { karten, oeffnen } = useFlaecheOeffnen(neuLaden)

  return (
    <KursuebersichtAnsicht oeffnen={karten} onNeuLaden={neuLaden} onOeffnen={oeffnen} orgslug={orgslug} zustand={zustand} />
  )
}

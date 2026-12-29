'use client'

import Link from 'next/link'
import GeneralWrapperStyled from '@components/Objects/StyledElements/Wrappers/GeneralWrapper'
import { getUriWithOrg } from '@services/config/config'
import { useKursuebersicht, type UebersichtZustand } from '@/hooks/queries/useKursuebersicht'
import { LERNBEREICH_AUS } from '@/services/learning/verwaltung'

import { hauptKnopf, LadeFehler, Leer } from './KursZustaende'
import Verwaltung from './Verwaltung'

interface VerwaltungAnsichtProps {
  orgslug: string
  zustand: UebersichtZustand
  onNeuLaden: () => void
}

/** The page "Verwaltung" without network. */
export function VerwaltungAnsicht({ orgslug, zustand, onNeuLaden }: VerwaltungAnsichtProps) {
  const daten = zustand.art === 'bereit' ? zustand.daten : null

  return (
    <GeneralWrapperStyled>
      {zustand.art === 'laden' ? <p className="py-4 text-sm text-gray-600" role="status">Verwaltung wird geladen …</p> : null}
      {zustand.art === 'abgemeldet' ? (
        <Leer titel="Bitte melden Sie sich an, um die Verwaltung zu öffnen.">
          <a className={hauptKnopf} href={`/login?next=${encodeURIComponent('/verwaltung')}`}>Zur Anmeldung</a>
        </Leer>
      ) : null}
      {zustand.art === 'aus' ? <Leer titel={LERNBEREICH_AUS} /> : null}
      {zustand.art === 'fehler' ? <LadeFehler onNeuLaden={onNeuLaden} text={zustand.text} /> : null}
      {daten && !daten.darf_verwalten ? (
        <Leer titel="Sie dürfen hier nichts verwalten">
          <Link className={hauptKnopf} href={getUriWithOrg(orgslug, '/courses')}>Kurse ansehen</Link>
        </Leer>
      ) : null}
      {daten?.darf_verwalten ? (
        <Verwaltung
          kurse={daten.kurse}
          rollen={daten.rollen}
          verwaltbareKurse={daten.verwaltbare_kurse}
        />
      ) : null}
    </GeneralWrapperStyled>
  )
}

export default function VerwaltungSeite({ orgslug }: { orgslug: string }) {
  const { zustand, neuLaden } = useKursuebersicht({ halten: true })

  return <VerwaltungAnsicht onNeuLaden={neuLaden} orgslug={orgslug} zustand={zustand} />
}

'use client'

import { useState, type ReactNode } from 'react'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@components/ui/tabs'
import {
  darfVerwalten, verwaltbareAnbieter, type AnbieterRolle, type Kurs, type VerwaltbarerKurs,
} from '@/services/learning/verwaltung'

import { beschriftung, feld } from './verwaltung/bausteine'
import GruppenBereich from './verwaltung/GruppenBereich'
import KurseBereich from './verwaltung/KurseBereich'
import PersonenBereich from './verwaltung/PersonenBereich'

interface VerwaltungProps {
  kurse: Kurs[]
  /** Choice for "Gruppe anlegen"; without it (older API) the person's own courses. */
  verwaltbareKurse?: VerwaltbarerKurs[]
  rollen: AnbieterRolle[]
}

const REITER = { personen: 'Personen', kurse: 'Kurse', gruppen: 'Gruppen und Einladungen' } as const
type Reiter = keyof typeof REITER
const REITER_NAMEN = Object.keys(REITER) as Reiter[]

/** Management for admins, course leaders and root: people, courses, groups with invitations. */
export default function Verwaltung(props: VerwaltungProps) {
  // The component carries the role lock itself: participants get nothing, whoever renders it.
  if (!darfVerwalten(props.rollen)) return null
  return <VerwaltungInhalt {...props} />
}

function VerwaltungInhalt({ kurse, verwaltbareKurse = kurse, rollen }: VerwaltungProps) {
  const anbieter = verwaltbareAnbieter(rollen)
  const [orgWahl, setOrgWahl] = useState<number | null>(null)
  const { org_id: orgId, org_name: orgName, slug, demo, rolle } = anbieter.find((eintrag) => eintrag.org_id === orgWahl) ?? anbieter[0]
  const [reiter, setReiter] = useState<Reiter>('personen')
  // A link that is shown only once would come back to an area that is gone.
  const [erzeugt, setErzeugt] = useState(false)

  const bereiche: Record<Reiter, ReactNode> = {
    personen: <PersonenBereich key={orgId} orgId={orgId} rolle={rolle} />,
    kurse: <KurseBereich demo={demo} key={orgId} orgId={orgId} orgslug={slug} />,
    gruppen: <GruppenBereich key={orgId} kurse={verwaltbareKurse} onErzeugen={setErzeugt} orgId={orgId} rolle={rolle} />,
  }

  return (
    <div className="flex flex-col gap-4" data-testid="verwaltung">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-extrabold tracking-tight">Verwaltung</h1>
          <p className="text-sm text-gray-600">Personen, Kurse, Gruppen und Einladungen Ihres Anbieters.</p>
        </div>
        {anbieter.length > 1 ? (
          <label className={beschriftung}>
            Anbieter
            <select className={`${feld} mt-1`} disabled={erzeugt} onChange={(event) => setOrgWahl(Number(event.target.value))} value={orgId}>
              {anbieter.map((eintrag) => (
                <option key={eintrag.org_id} value={eintrag.org_id}>{eintrag.org_name}</option>
              ))}
            </select>
          </label>
        ) : <div className="text-sm font-semibold text-gray-700">{orgName}</div>}
      </header>

      <Tabs onValueChange={(wert) => setReiter(REITER_NAMEN.find((name) => name === wert) ?? 'personen')} value={reiter}>
        <TabsList aria-label="Bereiche der Verwaltung" className="flex h-auto w-full items-stretch justify-start bg-gray-100 sm:w-fit">
          {REITER_NAMEN.map((name) => (
            <TabsTrigger
              className="min-h-11 whitespace-normal px-3 text-gray-600 focus-visible:ring-[#0E6B5C] data-[state=active]:bg-white data-[state=active]:text-gray-900 sm:px-4"
              key={name}
              value={name}
            >
              {REITER[name]}
            </TabsTrigger>
          ))}
        </TabsList>
        {/* All stay mounted: typed text and a link that is shown only once outlast looking elsewhere. */}
        {REITER_NAMEN.map((name) => (
          <TabsContent className="mt-4 rounded-xl focus-visible:ring-[#0E6B5C]" forceMount hidden={name !== reiter} key={name} value={name}>
            {bereiche[name]}
          </TabsContent>
        ))}
      </Tabs>
    </div>
  )
}

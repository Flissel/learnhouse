import type { ReactNode, RefObject } from 'react'
import { CircleX, MessageCircle, type LucideIcon } from 'lucide-react'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@components/ui/tabs'

import type { NeuesArt } from './gespraech/Ansage'
import { TEILE, type Teil, type useReiter } from './reiter'

const NAME: Record<Teil, string> = { aufbau: 'Aufbau', aufgabe: 'Aufgabe', gespraech: 'Gespräch' }
const NEUES: Record<NeuesArt, { Bild: LucideIcon; farbe: string; text: string }> = {
  antwort: { Bild: MessageCircle, farbe: 'text-[#0E6B5C]', text: 'Neue Antwort' },
  fehler: { Bild: CircleX, farbe: 'text-red-700', text: 'Fehler' },
}
const reiterKnopf =
  'min-h-11 scroll-mt-24 min-w-0 flex-1 flex-col px-1 text-gray-600 focus-visible:ring-[#0E6B5C] data-[state=active]:bg-white data-[state=active]:text-gray-900 sm:px-3'
const zweiSpalten = 'lg:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]'
/** What stays in view next to a long task. */
const haftet = 'lg:sticky lg:top-20'

/**
 * The parts of the course page, next to each other or one at a time. A part that has no room is hidden and never
 * taken out: with it would go what somebody has typed, attached or tried out there.
 */
export default function Flaechen({ teile, ansicht, aufgabeReiter, freigabeOffen, gespraechFlaeche, neues }: {
  /** null: this course has no such part, or not for this person. */
  teile: Record<Teil, ReactNode>
  ansicht: ReturnType<typeof useReiter>
  aufgabeReiter: RefObject<HTMLButtonElement | null>
  /** The release has the place of the task. */
  freigabeOffen: boolean
  gespraechFlaeche: RefObject<HTMLDivElement | null>
  /** What has come in the conversation since somebody last looked. */
  neues: NeuesArt | null
}) {
  const { reiter, offen, sichtbar, oeffnen } = ansicht
  const da = TEILE.filter((teil) => teile[teil] !== null)
  if (da.length === 1) return teile[da[0]]

  return (
    <Tabs
      onValueChange={(wert) => {
        const teil = da.find((eines) => eines === wert)
        if (teil) oeffnen(teil)
      }}
      value={offen ?? ''}
    >
      {/* Also without tabs: the parts take their names from here. */}
      <TabsList aria-label="Teile der Kursseite" className={reiter.length ? 'mb-4 flex h-auto w-full items-stretch bg-gray-100' : 'hidden'}>
        {da.map((teil) => (
          <TabsTrigger
            className={reiter.includes(teil) ? reiterKnopf : 'hidden'}
            disabled={!reiter.includes(teil)}
            key={teil}
            ref={teil === 'aufgabe' ? aufgabeReiter : undefined}
            value={teil}
          >
            {teil === 'aufgabe' && freigabeOffen ? 'Freigabe' : NAME[teil]}
            {teil === 'gespraech' && neues ? <>{' '}<NeuesZeichen art={neues} /></> : null}
          </TabsTrigger>
        ))}
      </TabsList>
      <p className="sr-only" role="status">{neues ? `${NEUES[neues].text} im Gespräch.` : ''}</p>
      <div className={`grid grid-cols-1 items-start gap-4 ${zweiSpalten} ${da.length === 3 ? 'xl:grid-cols-[20rem_minmax(0,1fr)_24rem]' : ''}`}>
        {da.map((teil) => (
          <TabsContent
            className={`mt-0 min-w-0 ${teil === 'aufgabe' ? '' : haftet} ${sichtbar(teil) ? '' : 'hidden'}`}
            forceMount
            key={teil}
            // Whoever is writing there stays with it when the page gets narrower.
            onFocus={teil === 'gespraech' ? () => oeffnen('gespraech') : undefined}
            ref={teil === 'gespraech' ? gespraechFlaeche : undefined}
            // Without the tab stop Radix gives each panel: next to each other they would be empty ones.
            tabIndex={undefined}
            value={teil}
          >
            {teile[teil]}
          </TabsContent>
        ))}
      </div>
    </Tabs>
  )
}

function NeuesZeichen({ art }: { art: NeuesArt }) {
  const { Bild, farbe, text } = NEUES[art]
  return (
    <span className={`inline-flex items-center gap-1 text-xs ${farbe}`}>
      <Bild aria-hidden="true" className="size-3 shrink-0" />
      {text}
    </span>
  )
}

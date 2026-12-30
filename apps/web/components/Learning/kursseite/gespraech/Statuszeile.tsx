import { CircleCheck, CirclePause, Clock, LoaderCircle, WifiOff, type LucideIcon } from 'lucide-react'
import { zeitText, type Lauf } from '@/services/learning/gespraech'

import { nebenKnopf } from '../../KursZustaende'

interface Stand { Bild: LucideIcon; text: string; arbeitet?: boolean }

/** What a round is doing comes before a pause that only holds back the next one; without the PC nothing goes on. */
function standAus({ agent, runde }: Lauf): Stand {
  if (agent.zustand === 'pc_aus') return { Bild: WifiOff, text: 'PC nicht erreichbar – Kurs ansehen geht weiter' }
  if (runde?.state === 'laeuft') {
    if (runde.stopp) return { Bild: LoaderCircle, text: 'Wird gestoppt …' }
    return { Bild: LoaderCircle, text: runde.schritt ? `Arbeitet: ${runde.schritt}` : 'Arbeitet', arbeitet: true }
  }
  const zeit = agent.weiter_ab === null ? null : zeitText(agent.weiter_ab)
  if (agent.zustand === 'tagesmenge') return { Bild: Clock, text: zeit === null ? 'Tagesmenge erreicht' : `Tagesmenge erreicht, weiter ab ${zeit}` }
  if (agent.zustand === 'angehalten') {
    // Not when it goes on: only when it looks again.
    return { Bild: CirclePause, text: `Der Agent ist gerade angehalten${zeit === null ? '' : `, nächster Versuch ab ${zeit}`}` }
  }
  return runde ? { Bild: Clock, text: 'Wartet' } : { Bild: CircleCheck, text: 'Bereit' }
}

/** What of it is worth saying aloud: no steps, but that a stop was heard, and that nothing goes on without the PC. */
export function zustandAnsage(lauf: Lauf): string {
  return lauf.agent.zustand === 'pc_aus' || lauf.runde?.stopp ? standAus(lauf).text : ''
}

/** How the agent is doing, with the way to stop it. */
export default function Statuszeile({ lauf, onStoppen }: { lauf: Lauf; onStoppen: () => void }) {
  const { Bild, text, arbeitet } = standAus(lauf)
  return (
    <div className="flex min-h-11 flex-wrap items-center justify-between gap-x-3 gap-y-1">
      <p className="flex min-w-0 flex-1 items-center gap-2 text-sm text-gray-600" data-testid="agent-zustand">
        <Bild aria-hidden="true" className={`size-4 shrink-0 text-[#0E6B5C] ${Bild === LoaderCircle ? 'motion-safe:animate-spin' : ''}`} />
        <span className="min-w-0">{text}</span>
      </p>
      {arbeitet ? <button className={nebenKnopf} onClick={onStoppen} type="button">Stoppen</button> : null}
    </div>
  )
}

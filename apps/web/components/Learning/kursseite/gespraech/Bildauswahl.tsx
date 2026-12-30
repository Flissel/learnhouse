import { useId } from 'react'
import { Check, ExternalLink } from 'lucide-react'
import type { Nachricht, Treffer } from '@/services/learning/gespraech'

import { nebenKnopf } from '../../KursZustaende'
import { useEinmal } from './einmal'

const BILDRECHNER = ['upload.wikimedia.org', 'thumb.wikimedia.org']
const DATEISEITEN = ['commons.wikimedia.org']

/** Whether the address leads to one of these hosts and nowhere else. */
function fuehrtZu(url: string, rechner: readonly string[]): boolean {
  try {
    const { protocol, host } = new URL(url)
    return protocol === 'https:' && rechner.includes(host)
  } catch {
    return false
  }
}

/** Pictures the agent has found, of which one can be taken. */
export default function Bildauswahl({ nachricht: { id, gewaehlt, treffer }, onWaehlen }: {
  nachricht: Extract<Nachricht, { art: 'bildauswahl' }>
  /** Whether the choice was taken. */
  onWaehlen: (_auswahlId: string, _nummer: number) => Promise<boolean>
}) {
  const { gesperrt, einmal } = useEinmal()
  return (
    <ul aria-label="Bilder zur Auswahl" className="grid grid-cols-[repeat(auto-fill,minmax(9rem,1fr))] gap-2">
      {treffer.map((eines) => (
        <Kachel
          gesperrt={gesperrt || gewaehlt !== null}
          gewaehlt={eines.nummer === gewaehlt}
          key={eines.nummer}
          onNehmen={() => { void einmal(() => onWaehlen(id, eines.nummer)) }}
          treffer={eines}
        />
      ))}
    </ul>
  )
}

function Kachel({ treffer: { titel, urheber, lizenz, seite, vorschau_url }, gewaehlt, gesperrt, onNehmen }: {
  treffer: Treffer
  gewaehlt: boolean
  gesperrt: boolean
  onNehmen: () => void
}) {
  const titelId = useId()
  return (
    <li className={`flex min-w-0 flex-col gap-1 rounded-lg border p-2 text-xs text-gray-600 [overflow-wrap:anywhere] ${gewaehlt ? 'border-[#0E6B5C] bg-[#E8F2EF]' : 'border-gray-200'}`}>
      {fuehrtZu(vorschau_url, BILDRECHNER) ? (
        <img alt="" className="h-28 w-full rounded bg-white object-contain" loading="lazy" referrerPolicy="no-referrer" src={vorschau_url} />
      ) : <p className="flex h-28 items-center justify-center text-center">Ohne Vorschau</p>}
      <p className="text-sm font-medium text-gray-900" dir="auto" id={titelId}>{titel}</p>
      <p dir="auto">{urheber}</p>
      <p>{lizenz}</p>
      {fuehrtZu(seite, DATEISEITEN) ? (
        <a
          aria-describedby={titelId}
          className="inline-flex min-h-11 items-center gap-1 rounded font-medium text-[#0E6B5C] underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0E6B5C]"
          href={seite}
          rel="noopener noreferrer"
          target="_blank"
        >
          Dateiseite <ExternalLink aria-hidden="true" className="size-3.5 shrink-0" />
          <span className="sr-only">(neues Fenster)</span>
        </a>
      ) : null}
      {gewaehlt ? (
        <p className="mt-auto flex min-h-11 items-center justify-center gap-2 text-sm font-semibold text-[#0E6B5C]">
          <Check aria-hidden="true" className="size-4 shrink-0" />
          Gewählt
        </p>
      ) : (
        <button aria-describedby={titelId} className={`${nebenKnopf} mt-auto px-2`} disabled={gesperrt} onClick={onNehmen} type="button">
          Dieses Bild nehmen
        </button>
      )}
    </li>
  )
}

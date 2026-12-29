import { useEffect, useRef, useState, type RefObject } from 'react'
import type { AufgabeDetail } from '@/services/learning/werkstatt'

import { nebenKnopf } from '../KursZustaende'
import MathTitle from '../MathTitle'
import { datum, Rueckfrage } from '../verwaltung/bausteine'

export const klappTitel =
  'cursor-pointer rounded-lg py-2.5 text-sm font-semibold text-gray-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0E6B5C]'

/** A formula too wide for its place scrolls there, with the hidden text it brings along. Not for a `p`: `$$…$$` is a block. */
export const mitFormeln = 'relative overflow-x-auto py-1 [overflow-wrap:anywhere]'

/** Every version of the task, the newest first, folded away. */
export default function Fassungen({ fassungen, gewaehlt, math, onZeigen }: {
  fassungen: AufgabeDetail['fassungen']
  gewaehlt: number | null
  /** `$…$` is a formula here. */
  math: boolean
  onZeigen: (_nummer: number) => void
}) {
  return (
    <details className="min-w-0 border-t border-gray-100 pt-2">
      <summary className={klappTitel}>Fassungen ({fassungen.length})</summary>
      <ul className="flex flex-col gap-1 pt-1">
        {fassungen.map(({ number, reason, created_at }) => (
          <li key={number}>
            <button
              aria-current={number === gewaehlt ? 'true' : undefined}
              className={`relative min-h-11 w-full min-w-0 overflow-x-clip rounded-lg px-2 py-2 text-start text-sm text-gray-900 transition-colors [overflow-wrap:anywhere] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[#0E6B5C] ${number === gewaehlt ? 'bg-[#E8F2EF] font-semibold' : 'hover:bg-gray-100'}`}
              onClick={() => onZeigen(number)}
              type="button"
            >
              <MathTitle math={math} text={[`Fassung ${number}`, datum(created_at), reason.trim()].filter(Boolean).join(' · ')} />
            </button>
          </li>
        ))}
      </ul>
    </details>
  )
}

/** Above the preview of an earlier version. `onZurueck` null: here one may only look. */
export function AlteFassung({ fassung, neueste, frisch, laeuft, gesperrt, kopf, onAktuelle, onZurueck }: {
  fassung: number
  neueste: number
  /** false: the answer is one from before this was opened, and `neueste` may be none any more. */
  frisch: boolean
  laeuft: boolean
  gesperrt: boolean
  /** The heading above: it takes the keyboard while the button is locked, and when all this goes. */
  kopf: RefObject<HTMLElement | null>
  onAktuelle: () => void
  onZurueck: ((_nummer: number, _neueste: number) => void) | null
}) {
  const knopf = useRef<HTMLButtonElement>(null)
  const danach = useRef<HTMLElement>(null)
  const [fragt, setFragt] = useState(false)
  // The newest version on opening this one: a later one has not been seen, so going back past it is a conflict.
  const [gesehen, setGesehen] = useState(frisch ? neueste : null)
  if (gesehen === null && frisch) setGesehen(neueste)
  // The way back may go while the question stands, as when the task is deleted.
  if (fragt && !onZurueck) setFragt(false)
  useEffect(() => { if (!onZurueck) danach.current = kopf.current }, [kopf, onZurueck])

  function schliessen(ziel: HTMLElement | null) {
    danach.current = ziel
    setFragt(false)
  }

  return (
    <div className="flex min-w-0 flex-col gap-3 rounded-lg border border-gray-200 bg-gray-50 px-4 py-3">
      <p className="text-sm text-gray-900">Sie sehen Fassung {fassung}. Aktuell ist Fassung {neueste}.</p>
      <div className="flex flex-wrap gap-2">
        {onZurueck ? (
          <button className={nebenKnopf} disabled={gesperrt || gesehen === null} onClick={() => setFragt(true)} ref={knopf} type="button">
            {laeuft ? 'Wird geprüft …' : 'Zu dieser Fassung zurück'}
          </button>
        ) : null}
        <button className={nebenKnopf} onClick={onAktuelle} type="button">Aktuelle zeigen</button>
      </div>
      <Rueckfrage
        danach={danach}
        ja="Zurückholen"
        offen={fragt && onZurueck !== null}
        onAbbrechen={() => schliessen(knopf.current)}
        onJa={() => {
          schliessen(kopf.current)
          if (gesehen !== null) onZurueck?.(fassung, gesehen)
        }}
        text={`Fassung ${fassung} wird als neue Fassung ${(gesehen ?? neueste) + 1} gespeichert. Am veröffentlichten Kurs ändert sich nichts.`}
        titel={`Zu Fassung ${fassung} zurück?`}
      />
    </div>
  )
}

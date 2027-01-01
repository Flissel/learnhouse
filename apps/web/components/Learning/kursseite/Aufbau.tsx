import { useEffect, useRef, type RefObject } from 'react'
import { Check, CircleX, Hammer, Lightbulb, TriangleAlert, type LucideIcon } from 'lucide-react'
import { ART_TEXT, ZUSTAND_TEXT, type AufgabenZeile, type Kursstand, type Zustand } from '@/services/learning/werkstatt'

import { nebenKnopf } from '../KursZustaende'
import MathTitle from '../MathTitle'
import { Hinweis, karte } from '../verwaltung/bausteine'
import Geloeschte, { type GeloeschteProps } from './Geloeschte'

const ZEICHEN: Record<Zustand, { Bild: LucideIcon; farbe: string }> = {
  geprueft: { Bild: Check, farbe: 'text-[#0E6B5C]' },
  hinweis: { Bild: TriangleAlert, farbe: 'text-amber-800' },
  blockiert: { Bild: CircleX, farbe: 'text-red-700' },
  in_arbeit: { Bild: Hammer, farbe: 'text-gray-600' },
  idee: { Bild: Lightbulb, farbe: 'text-gray-600' },
}

/** The state of a task or a finding: always a sign and its text. */
export function ZustandsZeichen({ zustand }: { zustand: Zustand }) {
  const { Bild, farbe } = ZEICHEN[zustand]
  return (
    <span className={`inline-flex items-center gap-1 font-medium ${farbe}`}>
      <Bild aria-hidden="true" className="size-4 shrink-0" />
      {ZUSTAND_TEXT[zustand]}
    </span>
  )
}

/**
 * With the button at the lower edge of the list: low enough for it to be on the page before anybody scrolls, and what
 * the keyboard goes to comes into view above it.
 */
const mitLeiste =
  'lg:max-h-[max(20rem,calc(100dvh-16rem))] [&_li_button]:scroll-mb-20 [&_[role=alert]_button]:scroll-mb-20 [&_summary]:scroll-mb-20'

interface AufbauProps {
  stand: Kursstand
  gewaehlt: string | null
  onWaehlen: (_taskId: string) => void
  geloeschte: Omit<GeloeschteProps, 'aufgaben' | 'math'>
  /** null: nothing to release, or not for this person. */
  onFreigabe: (() => void) | null
  freigabeKnopf: RefObject<HTMLButtonElement | null>
}

/** The outline of the course: its chapters and tasks, each with its state. */
export default function Aufbau({ stand, gewaehlt, onWaehlen, geloeschte, onFreigabe, freigabeKnopf }: AufbauProps) {
  const wirdGeplant = stand.grobentwurf === 'queued' || stand.grobentwurf === 'running'

  const math = stand.fach === 'mathe'

  const liste = useRef<HTMLElement>(null)
  const leiste = useRef<HTMLDivElement>(null)
  const gerolltZu = useRef<string | null>(null)
  // On a wide page the list scrolls by itself. `scrollIntoView` would move the page as well.
  useEffect(() => {
    const kasten = liste.current
    const zeile = kasten?.querySelector('[aria-current="true"]')
    if (!kasten || !zeile || gerolltZu.current === gewaehlt) return
    gerolltZu.current = gewaehlt
    const { top, bottom } = zeile.getBoundingClientRect()
    const rand = kasten.getBoundingClientRect()
    const oben = Math.max(rand.top, 0)
    const unten = Math.min(rand.bottom, window.innerHeight) - (leiste.current?.offsetHeight ?? 0)
    if (top < oben) kasten.scrollTop -= oben - top
    else if (bottom > unten) kasten.scrollTop += bottom - unten
  })

  // `relative` keeps the hidden texts, which are positioned, inside what scrolls.
  return (
    <section aria-labelledby="kursseite-aufbau" ref={liste} className={`${karte} relative flex flex-col gap-4 lg:overflow-y-auto ${onFreigabe ? mitLeiste : 'lg:max-h-[calc(100dvh-6rem)]'}`}>
      <h2 className="text-lg font-bold tracking-tight" id="kursseite-aufbau">Aufbau</h2>
      {wirdGeplant ? <p className="text-sm text-gray-600" role="status">Der Aufbau wird gerade geplant.</p> : null}
      {stand.grobentwurf === 'fehler' ? <Hinweis text="Der Aufbau ließ sich nicht planen." /> : null}
      {stand.kapitel.length === 0 && stand.grobentwurf === null ? (
        <p className="text-sm text-gray-600">Dieser Kurs hat noch keine Aufgaben.</p>
      ) : null}
      {/* Chapters have no id, and two may carry the same title. */}
      {stand.kapitel.map((kapitel, stelle) => (
        <div className="min-w-0" key={stelle}>
          <h3 className="overflow-x-clip px-2 text-sm font-semibold text-gray-900 [overflow-wrap:anywhere]" dir="auto">
            {stelle + 1}. <MathTitle math={math} text={kapitel.titel} />
          </h3>
          <ul className="mt-1 flex flex-col gap-1">
            {kapitel.aufgaben.map((aufgabe) => (
              <li key={aufgabe.task_id}>
                <Zeile aufgabe={aufgabe} gewaehlt={aufgabe.task_id === gewaehlt} math={math} onWaehlen={onWaehlen} />
              </li>
            ))}
          </ul>
        </div>
      ))}
      <Geloeschte aufgaben={stand.geloescht} math={math} {...geloeschte} />
      {/* Stays at the lower edge of a long list, over the padding of the card as well. */}
      {onFreigabe ? (
        <div
          className="sticky bottom-0 -mx-4 -mb-4 rounded-b-xl border-t border-gray-100 bg-white px-4 pb-4 pt-3 sm:-mx-5 sm:-mb-5 sm:px-5 sm:pb-5 lg:-bottom-5"
          ref={leiste}
        >
          <button className={nebenKnopf} onClick={onFreigabe} ref={freigabeKnopf} type="button">Freigabe zeigen</button>
        </div>
      ) : null}
    </section>
  )
}

function Zeile({ aufgabe, gewaehlt, math, onWaehlen }: {
  aufgabe: AufgabenZeile
  gewaehlt: boolean
  math: boolean
  onWaehlen: (_taskId: string) => void
}) {
  return (
    <button
      aria-current={gewaehlt ? 'true' : undefined}
      className={`flex min-h-11 w-full min-w-0 gap-2 rounded-lg px-2 py-2 text-start transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[#0E6B5C] ${gewaehlt ? 'bg-[#E8F2EF]' : 'hover:bg-gray-100'}`}
      onClick={() => onWaehlen(aufgabe.task_id)}
      type="button"
    >
      <span className="min-w-6 shrink-0 text-end text-sm tabular-nums text-gray-600">{aufgabe.nummer}</span>{' '}
      <span className="flex min-w-0 flex-col gap-0.5">
        <span className={`overflow-x-clip text-sm text-gray-900 [overflow-wrap:anywhere] ${gewaehlt ? 'font-semibold' : ''}`} dir="auto">
          <MathTitle math={math} text={aufgabe.titel} />
        </span>{' '}
        <span className="flex flex-wrap items-center gap-x-2 text-xs text-gray-600">
          {aufgabe.art ? <span>{ART_TEXT[aufgabe.art]}</span> : null}{' '}
          <ZustandsZeichen zustand={aufgabe.zustand} />
        </span>
      </span>
    </button>
  )
}

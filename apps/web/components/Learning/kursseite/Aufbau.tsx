import { useEffect, useRef } from 'react'
import { Check, CircleX, Hammer, Lightbulb, TriangleAlert, type LucideIcon } from 'lucide-react'
import { ART_TEXT, ZUSTAND_TEXT, type AufgabenZeile, type Kursstand, type Zustand } from '@/services/learning/werkstatt'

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

interface AufbauProps {
  stand: Kursstand
  gewaehlt: string | null
  onWaehlen: (_taskId: string) => void
  geloeschte: Omit<GeloeschteProps, 'aufgaben' | 'math'>
}

/** The outline of the course: its chapters and tasks, each with its state. */
export default function Aufbau({ stand, gewaehlt, onWaehlen, geloeschte }: AufbauProps) {
  const wirdGeplant = stand.grobentwurf === 'queued' || stand.grobentwurf === 'running'

  const math = stand.fach === 'mathe'

  const liste = useRef<HTMLElement>(null)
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
    const unten = Math.min(rand.bottom, window.innerHeight)
    if (top < oben) kasten.scrollTop -= oben - top
    else if (bottom > unten) kasten.scrollTop += bottom - unten
  })

  // `relative` keeps the hidden texts, which are positioned, inside what scrolls.
  return (
    <section aria-labelledby="kursseite-aufbau" ref={liste} className={`${karte} relative flex flex-col gap-4 lg:max-h-[calc(100dvh-6rem)] lg:overflow-y-auto`}>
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

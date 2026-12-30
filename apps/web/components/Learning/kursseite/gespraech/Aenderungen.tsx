import { ChevronRight } from 'lucide-react'
import { ausformulierenText, type Aenderung, type Nachricht } from '@/services/learning/gespraech'

export interface AufgabenBezug {
  /** The numbers of the tasks as the course stands today; a task that is gone has none. */
  nummern: ReadonlyMap<string, number>
  onAufgabe: (_taskId: string, _fassung: number | null) => void
}

const zeile = 'flex min-h-11 w-full min-w-0 items-center gap-2 text-start text-sm'

export function aenderungText({ art, fassung }: Aenderung, nummer: number | undefined): string {
  const aufgabe = nummer === undefined ? 'Aufgabe' : `Aufgabe ${nummer}`
  switch (art) {
    case 'fassung': return fassung === null ? `${aufgabe} geändert` : `${aufgabe} · Fassung ${fassung}`
    case 'angelegt': return `Neue ${aufgabe}`
    case 'geloescht': return `${aufgabe} gelöscht`
    case 'zurueckgeholt': return `${aufgabe} zurückgeholt`
    case 'reihenfolge': return 'Reihenfolge geändert'
    case 'titel': return 'Titel geändert'
  }
}

/** One saved change; with a task the way to it. */
function Zeile({ text, taskId, fassung, onAufgabe }: Pick<AufgabenBezug, 'onAufgabe'> & {
  text: string
  taskId: string | null
  fassung: number | null
}) {
  if (taskId === null) return <p className={`${zeile} px-2 text-gray-700`}>{text}</p>
  return (
    <button
      className={`${zeile} rounded-lg px-2 font-medium text-[#0E6B5C] transition-colors hover:bg-[#E8F2EF] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[#0E6B5C]`}
      onClick={() => onAufgabe(taskId, fassung)}
      type="button"
    >
      <span className="min-w-0 flex-1">{text}</span>
      <ChevronRight aria-hidden="true" className="size-4 shrink-0 rtl:rotate-180" />
    </button>
  )
}

/** What a round has changed, as Learning recorded it; never what the agent says it did. */
export default function Aenderungen({ aenderungen, nummern, onAufgabe }: AufgabenBezug & { aenderungen: Aenderung[] }) {
  if (aenderungen.length === 0) return null
  return (
    <ul aria-label="Gespeicherte Änderungen" className="flex min-w-0 flex-col divide-y divide-gray-100 border-s-2 border-[#0E6B5C]/30 ps-1">
      {aenderungen.map((aenderung, stelle) => (
        <li key={stelle}>
          <Zeile
            fassung={aenderung.fassung}
            onAufgabe={onAufgabe}
            taskId={aenderung.task_id}
            text={aenderungText(aenderung, nummern.get(aenderung.task_id ?? ''))}
          />
        </li>
      ))}
    </ul>
  )
}

type AusformuliertNachricht = Extract<Nachricht, { art: 'ausformuliert' }>

export function ausformuliertText({ task_id, fehler }: AusformuliertNachricht, nummern: AufgabenBezug['nummern']): string {
  const nummer = nummern.get(task_id ?? '')
  return `${nummer === undefined ? 'Eine Aufgabe' : `Aufgabe ${nummer}`} ${fehler === null ? 'ist ausformuliert' : 'ließ sich nicht ausformulieren'}`
}

/** What became of a task that was to be written out; that takes longer than the round that asked for it. */
export function Ausformuliert({ nachricht, nummern, onAufgabe }: AufgabenBezug & { nachricht: AusformuliertNachricht }) {
  const text = ausformuliertText(nachricht, nummern)
  if (nachricht.fehler === null) return <Zeile fassung={nachricht.fassung} onAufgabe={onAufgabe} taskId={nachricht.task_id} text={text} />
  return (
    <div className="px-2 text-sm">
      <p className="font-medium text-amber-800">{text}</p>
      <p className="text-gray-700">{ausformulierenText(nachricht.fehler)}</p>
    </div>
  )
}

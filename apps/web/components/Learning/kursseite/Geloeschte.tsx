import { useId } from 'react'
import type { Kursstand } from '@/services/learning/werkstatt'

import { nebenKnopf } from '../KursZustaende'
import MathTitle from '../MathTitle'
import Ablehnung from './Ablehnung'
import { klappTitel } from './Fassungen'

export type GeloeschteAufgabe = Kursstand['geloescht'][number]

export interface GeloeschteProps {
  aufgaben: GeloeschteAufgabe[]
  /** `$…$` is a formula here. */
  math: boolean
  /** The task that is being brought back. */
  laeuft: string | null
  gesperrt: boolean
  fehler: { grund: unknown; onNochmal: () => void } | null
  /** null: this person may only look. */
  onZurueck: ((_aufgabe: GeloeschteAufgabe, _knopf: HTMLElement) => void) | null
}

/** Below the outline, folded away: what was deleted and can come back, a mere idea too. */
export default function Geloeschte({ aufgaben, math, laeuft, gesperrt, fehler, onZurueck }: GeloeschteProps) {
  const id = useId()

  return (
    <>
      {fehler ? <Ablehnung grund={fehler.grund} onNochmal={fehler.onNochmal} /> : null}
      {aufgaben.length ? (
        <details className="min-w-0 border-t border-gray-100 px-2 pt-2">
          <summary className={klappTitel}>Gelöschte Aufgaben ({aufgaben.length})</summary>
          <ul className="flex flex-col divide-y divide-gray-100">
            {aufgaben.map((aufgabe) => (
              <li className="flex flex-wrap items-center justify-between gap-2 py-2" key={aufgabe.task_id}>
                <span className="min-w-0 flex-1 basis-32 overflow-x-clip text-sm text-gray-900 [overflow-wrap:anywhere]" dir="auto" id={`${id}-${aufgabe.task_id}`}>
                  <MathTitle math={math} text={aufgabe.titel} />
                </span>
                {onZurueck ? (
                  <button
                    aria-describedby={`${id}-${aufgabe.task_id}`}
                    className={nebenKnopf}
                    disabled={gesperrt}
                    onClick={(event) => onZurueck(aufgabe, event.currentTarget)}
                    type="button"
                  >
                    {laeuft === aufgabe.task_id ? 'Wird geprüft …' : 'Zurückholen'}
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </>
  )
}

import { useRef, useState, type RefObject } from 'react'
import { useFokusRetter } from '@/hooks/queries/useVerwaltung'
import { FACH_TEXT, type Fach } from '@/services/learning/werkstatt'

import { nebenKnopf } from '../KursZustaende'
import { beschriftung, feld, Rueckfrage } from '../verwaltung/bausteine'
import Ablehnung from './Ablehnung'

const FAECHER = Object.keys(FACH_TEXT) as Fach[]

export function FachOptionen() {
  return FAECHER.map((fach) => <option key={fach} value={fach}>{FACH_TEXT[fach]}</option>)
}

/** What a select of the options above holds. */
export const alsFach = (wert: string): Fach | null => FAECHER.find((fach) => fach === wert) ?? null

/**
 * The Fach of the course. As with the visibility in the administration, a button of its own changes it:
 * arrow keys on a closed list change its value at once.
 */
export default function FachWahl({ fach, laeuft, gesperrt, fehler, kopf, onWechseln }: {
  fach: Fach
  laeuft: boolean
  gesperrt: boolean
  fehler: { fach: Fach; grund: unknown } | null
  /** The heading above: it takes the keyboard while the list is locked. */
  kopf: RefObject<HTMLElement | null>
  /** Whether it worked, once the page has what came of it. */
  onWechseln: (_fach: Fach) => Promise<boolean>
}) {
  const liste = useRef<HTMLSelectElement>(null)
  const danach = useRef<HTMLElement>(null)
  const wechselt = useRef(false)
  const fokusRetten = useFokusRetter()
  const [wahl, setWahl] = useState<Fach | null>(null)
  const [gefragt, setGefragt] = useState(fach)
  const [fragt, setFragt] = useState(false)
  const [gewollt, setGewollt] = useState<Fach | null>(null)
  const gewaehlt = wahl ?? fach

  async function wechseln(neues: Fach) {
    if (wechselt.current) return
    wechselt.current = true
    danach.current = kopf.current
    kopf.current?.focus()
    setFragt(false)
    setGewollt(neues)
    if (await onWechseln(neues)) setWahl(null)
    wechselt.current = false
    // The answer may be there before the closed question has handed on the keyboard.
    danach.current = liste.current
    fokusRetten(() => liste.current, kopf.current ?? undefined)
  }

  function fragen() {
    setGefragt(gewaehlt)
    setFragt(true)
  }

  function verwerfen() {
    danach.current = liste.current
    setFragt(false)
    setWahl(null)
    liste.current?.focus()
  }

  return (
    <div className="flex min-w-0 flex-col gap-2">
      <div className="flex flex-wrap items-end gap-2">
        <label className={`${beschriftung} w-48 max-w-full`}>
          Fach
          <select
            className={`${feld} mt-1`}
            disabled={gesperrt}
            onChange={(event) => setWahl(alsFach(event.target.value))}
            ref={liste}
            value={gewaehlt}
          >
            <FachOptionen />
          </select>
        </label>
        {gewaehlt === fach ? null : (
          <>
            <button className={nebenKnopf} disabled={gesperrt} onClick={fragen} type="button">
              {laeuft ? 'Wird geprüft …' : 'Fach wechseln'}
            </button>
            <button className={nebenKnopf} disabled={gesperrt} onClick={verwerfen} type="button">Abbrechen</button>
          </>
        )}
      </div>
      <p className="text-sm text-gray-600 empty:sr-only" role="status">
        {gewollt === fach && !laeuft ? `Das Fach ist jetzt ${FACH_TEXT[fach]}.` : ''}
      </p>
      {/* If the course has the Fach by now, only the answer got lost. */}
      {fehler && fehler.fach !== fach ? <Ablehnung grund={fehler.grund} onNochmal={() => { void wechseln(fehler.fach) }} /> : null}
      <Rueckfrage
        danach={danach}
        ja="Fach wechseln"
        offen={fragt}
        onAbbrechen={verwerfen}
        onJa={() => { void wechseln(gefragt) }}
        text={`Alle Aufgaben werden nach den Regeln für ${FACH_TEXT[gefragt]} neu geprüft.`}
        titel="Fach wechseln?"
      />
    </div>
  )
}

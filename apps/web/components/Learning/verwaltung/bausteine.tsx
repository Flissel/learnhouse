import type { RefObject } from 'react'
import Modal from '@components/Objects/StyledElements/Modal/Modal'

import { hauptKnopf, LadeFehler, nebenKnopf } from '../KursZustaende'

/** What the three areas of the administration share. */

export const karte = 'nice-shadow rounded-xl bg-white p-4 sm:p-5'
export const feld =
  'min-h-11 w-full min-w-0 rounded-lg border border-gray-300 bg-white px-3 text-[15px] focus:border-[#0E6B5C] focus:outline-none focus:ring-2 focus:ring-[#0E6B5C]/30'
export const beschriftung = 'flex min-w-0 flex-col text-sm font-semibold text-gray-700'

export const datum = (iso: string | null): string => {
  if (!iso) return ''
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric' })
}

export const BITTE_WAEHLEN = 'Bitte wählen'

/**
 * The course a form is about: the first one until somebody has chosen (`wahl` null). If the chosen one is
 * gone from the list, none: moving on to another in silence would change what the form does.
 */
export function kursAuswahl(kurse: ReadonlyArray<{ course_uuid: string }>, wahl: string | null): string {
  if (wahl === null) return kurse[0]?.course_uuid ?? ''
  return kurse.some((kurs) => kurs.course_uuid === wahl) ? wahl : ''
}

export function Hinweis({ text }: { text: string | null | undefined }) {
  return text ? (
    <div className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900" role="alert">{text}</div>
  ) : null
}

/** Above a list: loading for the first time, or a failure (older entries stay below it). */
export function ListenStand({ liste, fehler, neuLaden, laden }: {
  liste: readonly unknown[] | null
  fehler: string | null
  neuLaden: () => void
  laden: string
}) {
  if (fehler) return <LadeFehler onNeuLaden={neuLaden} text={fehler} />
  return liste ? null : <p className="text-sm text-gray-600" role="status">{laden}</p>
}

/** Asks before a change that reaches further than its button says. Closed, the keyboard goes on at `danach`. */
export function Rueckfrage({ offen, titel, text, ja, onJa, onAbbrechen, danach }: {
  offen: boolean
  titel: string
  text: string
  ja: string
  onJa: () => void
  onAbbrechen: () => void
  danach?: RefObject<HTMLElement | null>
}) {
  return (
    <Modal
      customWidth="md:max-w-[520px]"
      dialogContent={
        <div className="flex flex-wrap justify-end gap-2">
          <button className={nebenKnopf} onClick={onAbbrechen} type="button">Abbrechen</button>
          <button className={hauptKnopf} onClick={onJa} type="button">{ja}</button>
        </div>
      }
      dialogDescription={text}
      dialogTitle={titel}
      isDialogOpen={offen}
      onCloseAutoFocus={(event) => {
        if (!danach?.current) return
        event.preventDefault()
        danach.current.focus()
      }}
      onOpenChange={(open) => { if (!open) onAbbrechen() }}
    />
  )
}

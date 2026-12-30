import type { RefObject } from 'react'
import type { Anhang } from '@/services/learning/gespraech'

import { feld, beschriftung } from '../../verwaltung/bausteine'
import { nebenKnopf } from '../../KursZustaende'

const TITEL_MAX = 300

/** A picture next to the message that is being written: on its way up, there (`anhang`) or failed (`fehler`). */
export interface Eintrag {
  schluessel: number
  name: string
  anhang: Anhang | null
  /** Why it is not part of the message; stays until somebody has taken it away. */
  fehler: string | null
}

/** The pictures of a message before it is sent. */
export default function Anhaenge({ eintraege, onTitel, onEntfernen }: {
  eintraege: Eintrag[]
  onTitel: (_schluessel: number, _titel: string) => void
  onEntfernen: (_schluessel: number) => void
}) {
  return (
    <ul className="flex min-w-0 flex-col gap-2">
      {eintraege.map((eintrag) => (
        <li
          className={`flex min-w-0 flex-wrap items-center gap-2 rounded-lg border p-2 ${eintrag.fehler === null ? 'border-gray-200' : 'border-amber-300 bg-amber-50'}`}
          key={eintrag.schluessel}
        >
          <Inhalt eintrag={eintrag} onTitel={onTitel} />
          <button className={nebenKnopf} onClick={() => onEntfernen(eintrag.schluessel)} type="button">
            Entfernen<span className="sr-only">: {eintrag.anhang?.titel || eintrag.name}</span>
          </button>
        </li>
      ))}
    </ul>
  )
}

/** The word that the pictures may be used. Without it nothing is sent, so it stays in view next to the button. */
export function Rechte({ rechte, haken, onRechte }: {
  rechte: boolean
  haken: RefObject<HTMLInputElement | null>
  onRechte: (_ja: boolean) => void
}) {
  return (
    <label className="flex min-h-11 items-center gap-2 text-sm text-gray-900">
      <input checked={rechte} className="size-5 shrink-0 accent-[#0E6B5C]" onChange={(event) => onRechte(event.target.checked)} ref={haken} type="checkbox" />
      Ich darf diese Bilder im Kurs verwenden
    </label>
  )
}

function Inhalt({ eintrag: { schluessel, name, anhang, fehler }, onTitel }: {
  eintrag: Eintrag
  onTitel: (_schluessel: number, _titel: string) => void
}) {
  const satz = 'min-w-0 flex-1 basis-32 text-sm [overflow-wrap:anywhere]'
  if (fehler !== null) return <p className={`${satz} text-amber-900`} key="fehler" role="alert">{name}: {fehler}</p>
  if (anhang === null) return <p className={`${satz} text-gray-600`} key="laedt" role="status">{name}: Wird hochgeladen …</p>
  return (
    <>
      <img
        alt="" className="size-16 shrink-0 rounded bg-gray-50 object-contain" height={anhang.height} referrerPolicy="no-referrer"
        src={anhang.url} width={anhang.width}
      />
      <label className={`${beschriftung} flex-1 basis-32`}>
        Titel
        <input
          className={`${feld} font-normal`}
          maxLength={TITEL_MAX}
          onChange={(event) => onTitel(schluessel, event.target.value)}
          // In a form this key would send the message.
          onKeyDown={(event) => { if (event.key === 'Enter') event.preventDefault() }}
          type="text"
          value={anhang.titel}
        />
      </label>
    </>
  )
}

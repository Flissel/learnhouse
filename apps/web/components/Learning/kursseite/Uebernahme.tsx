import Link from 'next/link'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { getUriWithOrg } from '@services/config/config'
import { useKursAenderung, useUebernahme } from '@/hooks/queries/useKursseite'
import { useFokusRetter } from '@/hooks/queries/useVerwaltung'
import {
  ART_TEXT, fehlerCode, NICHT_ZU_UEBERNEHMEN, uebernehmen, werkstattText, type Fach, type Uebernahme as Vorschau,
} from '@/services/learning/werkstatt'

import { hauptKnopf, Leer } from '../KursZustaende'
import MathText from '../MathText'
import { beschriftung, BITTE_WAEHLEN, feld, karte } from '../verwaltung/bausteine'
import Ablehnung from './Ablehnung'
import { alsFach, FachOptionen } from './FachWahl'
import { klappTitel, mitFormeln } from './Fassungen'

const GRUND_TEXT: ReadonlyMap<string, string> = new Map([
  ['typ_nicht_uebernehmbar', 'Diese Aufgabenart lässt sich nicht übernehmen.'],
  ['inhalt_ungueltig', 'Der Inhalt ist nicht lesbar.'],
  ['aktivitaet_fehlt', 'Die Aufgabe fehlt im gespeicherten Entwurf.'],
  ['ohne_kapitel', 'Gehört zu keinem Kapitel'],
])
/** An older course may know kinds the Werkstatt has no name for. */
const ARTEN: ReadonlyMap<string, string> = new Map(Object.entries(ART_TEXT))
/** Asking again would not change these. */
const ENDGUELTIG = ['nicht_veroeffentlicht', 'entwurf_nicht_lesbar']

/**
 * A published course that is not in the Werkstatt yet: what would come along, and taking it over. The Fach
 * has no preset, the checks depend on it. `onUebernommen` when the course is there, whoever brought it;
 * `onGesendet` before: the answer may get lost, and the course be there all the same.
 */
export default function Uebernahme({ courseUuid, titel, orgslug, onGesendet, onUebernommen }: {
  courseUuid: string
  titel: string
  orgslug: string
  onGesendet: () => void
  onUebernommen: () => void
}) {
  const kopf = useRef<HTMLHeadingElement>(null)
  const knopf = useRef<HTMLButtonElement>(null)
  const fokusRetten = useFokusRetter()
  const [fach, setFach] = useState<Fach | null>(null)
  const { vorschau, grund, neuLaden } = useUebernahme(courseUuid)
  const { aendern, laeuft, fehler } = useKursAenderung<Fach>(courseUuid)

  const schonDa = laeuft === null && fehlerCode(grund) === 'schon_uebernommen'
  useEffect(() => { if (schonDa) onUebernommen() }, [onUebernommen, schonDa])

  async function starten(gewaehlt: Fach) {
    onGesendet()
    const ergebnis = await aendern(gewaehlt, async (zugang) => {
      try {
        await uebernehmen(courseUuid, gewaehlt, zugang)
      } catch (ablehnung) {
        if (fehlerCode(ablehnung) !== 'schon_uebernommen') throw ablehnung
      }
    })
    if (ergebnis && 'wert' in ergebnis) onUebernommen()
    else fokusRetten(() => knopf.current ?? kopf.current, kopf.current ?? undefined)
  }

  /** The message goes, and its button with it. */
  function nochmal(arbeit: () => void) {
    kopf.current?.focus()
    arbeit()
  }

  const nichts = laeuft === null && vorschau?.mit.length === 0
  const endgueltig = [fehler?.grund, grund].find((einer) => ENDGUELTIG.includes(fehlerCode(einer) ?? ''))
  const editor = getUriWithOrg(orgslug, `/dash/courses/course/${courseUuid.replace(/^course_/, '')}/content`)
  return (
    <>
      <h1 className="text-2xl font-extrabold tracking-tight [overflow-wrap:anywhere] focus:outline-none" dir="auto" ref={kopf} tabIndex={-1}>{titel}</h1>
      <p className="sr-only" role="status">{laeuft === null ? '' : 'Wird übernommen …'}</p>
      {laeuft === null && (endgueltig || nichts) ? (
        <>
          <Leer titel={endgueltig ? werkstattText(endgueltig) : NICHT_ZU_UEBERNEHMEN}>
            <Link className={hauptKnopf} href={editor} prefetch={false}>Zum Text-Editor</Link>
          </Leer>
          {!endgueltig && vorschau && (vorschau.ohne.length || vorschau.lektionen_ohne.length) ? (
            <section aria-label="Was nicht mitkommt" className={karte}><Listen math={false} vorschau={vorschau} /></section>
          ) : null}
        </>
      ) : vorschau ? (
        <section aria-labelledby="kursseite-uebernahme" className={`${karte} flex min-w-0 flex-col gap-4`}>
          <div>
            <h2 className="text-lg font-bold tracking-tight" id="kursseite-uebernahme">In die Werkstatt übernehmen</h2>
            <p className="mt-1 text-sm text-gray-600">Am veröffentlichten Kurs ändert das Übernehmen nichts.</p>
          </div>
          <Listen math={fach === 'mathe'} vorschau={vorschau} />
          <div className="flex flex-wrap items-end gap-2">
            <label className={`${beschriftung} w-48 max-w-full`}>
              Fach
              <select
                className={`${feld} mt-1`}
                disabled={laeuft !== null}
                onChange={(event) => setFach(alsFach(event.target.value))}
                value={fach ?? ''}
              >
                <option disabled value="">{BITTE_WAEHLEN}</option>
                <FachOptionen />
              </select>
            </label>
            <button
              className={hauptKnopf}
              disabled={fach === null || laeuft !== null}
              onClick={() => { if (fach) void starten(fach) }}
              ref={knopf}
              type="button"
            >
              {laeuft === null ? 'In die Werkstatt übernehmen' : 'Wird übernommen …'}
            </button>
          </div>
          {fehler ? <Ablehnung grund={fehler.grund} onNochmal={() => nochmal(() => { void starten(fehler.was) })} /> : null}
        </section>
      ) : grund && !schonDa ? <Ablehnung grund={grund} onNochmal={() => nochmal(neuLaden)} /> : (
        <p className="text-sm text-gray-600" role="status">Der Inhalt des Kurses wird geladen …</p>
      )}
    </>
  )
}

/** `math`: only the chosen Fach tells whether `$…$` is a formula in this course. */
function Listen({ math, vorschau: { mit, ohne, lektionen_ohne } }: { math: boolean; vorschau: Vorschau }) {
  return (
    <div className="flex min-w-0 flex-col gap-2">
      {mit.length ? (
        <Liste titel={`Kommt mit (${mit.length})`}>
          {mit.map((zeile) => <Zeile key={zeile.activity_id} math={math} {...zeile} />)}
        </Liste>
      ) : null}
      {ohne.length ? (
        <Liste titel={`Kommt nicht mit (${ohne.length})`}>
          {ohne.map((zeile) => <Zeile key={zeile.activity_id} math={math} {...zeile} />)}
        </Liste>
      ) : null}
      {lektionen_ohne.length ? (
        <Liste titel={`Lektionen, die nicht mitkommen (${lektionen_ohne.length})`}>
          {lektionen_ohne.map((lektion) => (
            <li className="py-1 text-gray-900" key={lektion.lesson_id}>
              <div className={mitFormeln} dir="auto"><MathText math={math} text={lektion.titel} /></div>
            </li>
          ))}
        </Liste>
      ) : null}
    </div>
  )
}

function Liste({ titel, children }: { titel: string; children: ReactNode }) {
  return (
    <details className="min-w-0" open>
      <summary className={klappTitel}>{titel}</summary>
      <ul className="flex flex-col divide-y divide-gray-100 text-sm">{children}</ul>
    </details>
  )
}

function Zeile({ math, text, art, kapitel, grund }: Vorschau['mit'][number] & { math: boolean; grund?: string }) {
  const herkunft = [ARTEN.get(art ?? ''), kapitel].filter(Boolean).join(' · ')
  return (
    <li className="min-w-0 py-1">
      <div className={`text-gray-900 ${mitFormeln}`} dir="auto"><MathText math={math} text={text?.trim() || 'Ohne Text'} /></div>{' '}
      {herkunft ? <div className={`text-gray-600 ${mitFormeln}`} dir="auto"><MathText math={math} text={herkunft} /></div> : null}{' '}
      {grund === undefined ? null : <p className="font-medium text-amber-800">{GRUND_TEXT.get(grund) ?? 'Diese Aufgabe kommt nicht mit.'}</p>}
    </li>
  )
}

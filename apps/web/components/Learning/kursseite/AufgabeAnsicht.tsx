import { useEffect, useRef, type ReactNode, type RefObject } from 'react'
import type { AufgabeZustand } from '@/hooks/queries/useKursseite'
import { fokusRetten } from '@/hooks/queries/useVerwaltung'
import { ART_TEXT, fehlerCode, type AufgabeDetail, type AufgabenZeile, type Fach, type Zustand } from '@/services/learning/werkstatt'

import { LadeFehler, nebenKnopf } from '../KursZustaende'
import MathText from '../MathText'
import MathTitle from '../MathTitle'
import { karte } from '../verwaltung/bausteine'
import Ablehnung from './Ablehnung'
import { ZustandsZeichen } from './Aufbau'
import Fassungen, { AlteFassung, klappTitel, mitFormeln } from './Fassungen'
import Vorschau, { istWebadresse } from './Vorschau'

interface AufgabeAnsichtProps {
  /** What the outline says about the task; undefined for one that is not in it (any more). */
  zeile: AufgabenZeile | undefined
  fach: Fach
  zustand: AufgabeZustand
  onNeuLaden: () => void
  /** The heading: where the keyboard goes on when what it was at is gone. */
  kopf: RefObject<HTMLHeadingElement | null>
  /** The version the address asks for; null: the newest. */
  fassung: number | null
  onFassung: (_fassung: number | null) => void
  zurueck: {
    laeuft: boolean
    gesperrt: boolean
    fehler: { grund: unknown; text?: string; onNochmal: () => void } | null
    /** What came of it, once it worked. */
    meldung: string
    /** null: this person may only look, or the task is deleted. */
    onZurueck: ((_nummer: number, _neueste: number) => void) | null
  }
}

/** The state of a version the outline does not speak of; it only knows that of the newest. */
function zustandAus(befunde: AufgabeDetail['befunde']): Zustand {
  if (befunde.some((befund) => befund.blockiert)) return 'blockiert'
  return befunde.length ? 'hinweis' : 'geprueft'
}

/** The chosen task: its preview and, folded away, solution, findings and versions. */
export default function AufgabeAnsicht({ zeile, fach, zustand, onNeuLaden, kopf, fassung, onFassung, zurueck }: AufgabeAnsichtProps) {
  const aufgabe = zustand.art === 'bereit' ? zustand.aufgabe : null
  const andere = zustand.art === 'bereit' && zustand.andere
  const alte = aufgabe && !andere && aufgabe.fassung !== null && aufgabe.neueste !== null && aufgabe.fassung !== aufgabe.neueste
    ? { fassung: aufgabe.fassung, neueste: aufgabe.neueste } : null
  const wieImAufbau = aufgabe ? aufgabe.fassung === zeile?.fassung : fassung === null
  const eigener = aufgabe && aufgabe.fassung !== null ? zustandAus(aufgabe.befunde) : null
  const zeichen = wieImAufbau ? zeile?.zustand : eigener
  const math = fach === 'mathe'
  const nummer = zeile?.nummer ?? aufgabe?.nummer
  const titel = zeile?.titel ?? aufgabe?.titel
  const art = aufgabe ? aufgabe.art : zeile?.art

  // Bringing back a version would undo the deletion without a word; "Gelöschte Aufgaben" says so.
  const onZurueck = aufgabe?.geloescht ? null : zurueck.onZurueck

  // What the keyboard was at goes with the content, and with the way back.
  const vorher = useRef({ art: zustand.art, darf: onZurueck !== null })
  useEffect(() => {
    const jetzt = { art: zustand.art, darf: onZurueck !== null }
    const { art: davor, darf } = vorher.current
    vorher.current = jetzt
    if ((davor === 'bereit' && jetzt.art === 'fehler') || (darf && !jetzt.darf)) fokusRetten(kopf.current)
  })

  function aktuelleZeigen() {
    onFassung(null)
    kopf.current?.focus()
  }

  function nochmalLaden() {
    kopf.current?.focus()
    onNeuLaden()
  }

  return (
    <section aria-labelledby="kursseite-aufgabe" className={`${karte} flex min-w-0 flex-col gap-4`}>
      <header className="min-w-0">
        <h2 className="relative scroll-mt-24 overflow-x-clip text-lg font-bold tracking-tight [overflow-wrap:anywhere] focus:outline-none" dir="auto" id="kursseite-aufgabe" ref={kopf} tabIndex={-1}>
          {nummer ? `Aufgabe ${nummer}` : 'Aufgabe'}{titel ? <>: <MathTitle math={math} text={titel} /></> : null}
        </h2>
        <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-gray-600">
          {art ? <span>{ART_TEXT[art]}</span> : null}
          {aufgabe?.fassung ? <span>Fassung {aufgabe.fassung}</span> : null}
          {zeichen ? <ZustandsZeichen zustand={zeichen} /> : null}
        </p>
      </header>
      <p className="text-sm text-gray-600 empty:sr-only" role="status">{zurueck.meldung}</p>
      {zurueck.fehler && (!aufgabe?.geloescht || fehlerCode(zurueck.fehler.grund) === 'konflikt') ? <Ablehnung {...zurueck.fehler} /> : null}
      {zustand.art === 'laden' ? <p className="text-sm text-gray-600" role="status">Aufgabe wird geladen …</p> : null}
      {zustand.art === 'fehler' ? <LadeFehler onNeuLaden={nochmalLaden} text={zustand.text} /> : null}
      {zustand.art === 'fehler' && fassung !== null ? (
        <div><button className={nebenKnopf} onClick={aktuelleZeigen} type="button">Aktuelle zeigen</button></div>
      ) : null}
      {zustand.art === 'bereit' ? (
        <>
          {zustand.fehler ? <LadeFehler onNeuLaden={nochmalLaden} text={zustand.fehler} /> : null}
          {andere ? (
            <p className="text-sm text-gray-600" role="status">
              {fassung === null ? 'Die aktuelle Fassung' : `Fassung ${fassung}`} wird geladen …
            </p>
          ) : null}
          {alte ? (
            <AlteFassung
              {...alte}
              frisch={zustand.frisch}
              gesperrt={zurueck.gesperrt}
              key={`${zustand.aufgabe.task_id} ${alte.fassung}`}
              kopf={kopf}
              laeuft={zurueck.laeuft}
              onAktuelle={aktuelleZeigen}
              onZurueck={onZurueck}
            />
          ) : null}
          <Inhalt aufgabe={zustand.aufgabe} fach={zustand.fach} frisch={zustand.frisch} zeile={zeile} />
          {zustand.aufgabe.fassung === null ? null : (
            <LoesungUndPruefung aufgabe={zustand.aufgabe} key={zustand.aufgabe.task_id} math={math} />
          )}
          {zustand.aufgabe.fassungen.length ? (
            <Fassungen
              fassungen={zustand.aufgabe.fassungen}
              gewaehlt={fassung ?? zustand.aufgabe.neueste}
              key={`fassungen ${zustand.aufgabe.task_id}`}
              math={math}
              onZeigen={(nummer) => onFassung(nummer === zustand.aufgabe.neueste ? null : nummer)}
            />
          ) : null}
        </>
      ) : null}
    </section>
  )
}

/** Why there is no preview; null when there is one. */
function ohneVorschau(aufgabe: AufgabeDetail, zeile: AufgabenZeile | undefined): string | null {
  if (aufgabe.geloescht) return 'Diese Aufgabe ist gelöscht.'
  if (aufgabe.fassung === null) {
    return !zeile || zeile.zustand === 'idee'
      ? 'Diese Aufgabe ist noch eine Idee und hat keinen Inhalt.'
      : 'Diese Aufgabe wird gerade gebaut. Sie erscheint hier, sobald sie fertig ist.'
  }
  if (aufgabe.ansicht_url === null) return 'Der Inhalt dieser Aufgabe ist nicht lesbar.'
  return istWebadresse(aufgabe.ansicht_url) ? null : 'Die Vorschau dieser Aufgabe lässt sich hier nicht anzeigen.'
}

function Inhalt({ aufgabe, zeile, fach, frisch }: {
  aufgabe: AufgabeDetail
  zeile: AufgabenZeile | undefined
  fach: Fach | null
  frisch: boolean
}) {
  const satz = ohneVorschau(aufgabe, zeile)
  if (satz !== null || aufgabe.ansicht_url === null) return <p className="text-sm text-gray-600">{satz}</p>
  // By the Fach of the answer, not of the course: a new frame starts with the link that came for it.
  return <Vorschau frisch={frisch} key={`${aufgabe.task_id} ${aufgabe.fassung} ${fach}`} url={aufgabe.ansicht_url} />
}

function hinweiseText(anzahl: number): string {
  if (anzahl === 0) return 'keine Hinweise'
  return `${anzahl} ${anzahl === 1 ? 'Hinweis' : 'Hinweise'}`
}

function LoesungUndPruefung({ aufgabe, math }: { aufgabe: AufgabeDetail; math: boolean }) {
  const { befunde, loesung, lektion } = aufgabe

  return (
    <details className="min-w-0 border-t border-gray-100 pt-2">
      <summary className={klappTitel}>
        Lösung und Prüfung ({hinweiseText(befunde.length)})
      </summary>
      <div className="flex min-w-0 flex-col gap-4 pt-2 text-sm">
        {loesung ? <Text titel="Lösung"><MathText math={math} text={loesung} /></Text> : null}
        <div className="min-w-0">
          <h3 className="font-semibold text-gray-900">Prüfung</h3>
          {befunde.length === 0 ? <p className="mt-1 text-gray-600">Keine Hinweise.</p> : (
            <ul className="mt-1 flex flex-col gap-2">
              {befunde.map((befund, stelle) => (
                <li className="min-w-0 text-gray-700" key={stelle}>
                  <ZustandsZeichen zustand={befund.blockiert ? 'blockiert' : 'hinweis'} />
                  <div className={mitFormeln} dir="auto"><MathText math={math} text={befund.text} /></div>
                </li>
              ))}
            </ul>
          )}
        </div>
        {lektion ? <Text titel="Lektion zur Aufgabe"><MathText math={math} text={lektion} /></Text> : null}
      </div>
    </details>
  )
}

function Text({ titel, children }: { titel: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <h3 className="font-semibold text-gray-900">{titel}</h3>
      <div className={`mt-1 whitespace-pre-wrap text-gray-700 ${mitFormeln}`} dir="auto">{children}</div>
    </div>
  )
}

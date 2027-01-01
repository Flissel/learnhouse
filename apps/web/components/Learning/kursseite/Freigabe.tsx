import Link from 'next/link'
import { Fragment, useRef, type ReactNode, type RefObject } from 'react'
import { ChevronRight } from 'lucide-react'
import { useOrg } from '@components/Contexts/OrgContext'
import { getUriWithOrg } from '@services/config/config'
import { useFreigabe, type FreigabeStufe, type Ueberholt, type UebungenStand } from '@/hooks/queries/useFreigabe'
import { useFokusRetter } from '@/hooks/queries/useVerwaltung'
import { kursPfad } from '@/lib/learning/kursliste'
import {
  zeitpunkt, type AenderungsArt, type FreigabeBefund, type KapitelFolge, type Vergleich,
} from '@/services/learning/freigabe'
import { SICHT_OFFEN, SICHT_TEXT } from '@/services/learning/verwaltung'
import { FACH_TEXT, fehlerCode, WERKSTATT_WEG, werkstattText, type Kursstand } from '@/services/learning/werkstatt'

import { hauptKnopf, nebenKnopf } from '../KursZustaende'
import MathText from '../MathText'
import MathTitle from '../MathTitle'
import { karte } from '../verwaltung/bausteine'
import { ZustandsZeichen } from './Aufbau'
import { klappTitel, mitFormeln } from './Fassungen'

const GLEICHZEITIG = 'Gerade vergleicht noch jemand.'
const ZEIGT_DER_NEUE = 'Ob der Kurs freigegeben wurde, zeigt der neue Vergleich.'
const UEBERHOLT_TEXT: Record<Ueberholt, string> = {
  abgelehnt: 'LearnHouse hat die Freigabe abgelehnt.',
  abgelaufen: 'Der Vergleich ist abgelaufen.',
  geaendert: 'Der Kurs wurde seit dem Vergleich geändert.',
  gleichzeitig: GLEICHZEITIG,
  ungueltig: 'Der Vergleich gilt nicht mehr.',
}
/** In the order they are shown. */
const ARTEN: ReadonlyArray<{ art: AenderungsArt; name: string; zusatz?: string }> = [
  { art: 'neu', name: 'Neu' },
  { art: 'geaendert', name: 'Geändert', zusatz: 'gilt für Lernende als neue Aufgabe' },
  { art: 'textkorrektur', name: 'Textkorrektur', zusatz: 'Lösung unverändert' },
  { art: 'geloescht', name: 'Gelöscht' },
]
const wortlaut = 'min-w-0 [overflow-wrap:anywhere]'

/** `fassung` null: the newest. */
type AufgabeOeffnen = (_taskId: string, _fassung: number | null) => void

/** The sentence and, where it is known and not just the network, why. */
function mitGrund(satz: string, grund: unknown): string {
  const text = werkstattText(grund)
  return text === WERKSTATT_WEG ? satz : `${satz} ${text}`
}

/** An attempt whose outcome is open: the same one again tells, unless it was refused as out of date or by LearnHouse. */
const nochmalFreigeben = (stufe: FreigabeStufe): boolean =>
  stufe.art === 'da' && stufe.offen && stufe.versuch?.art !== 'ueberholt' && stufe.ueberholt !== 'abgelehnt'

function meldungenZu(stufe: FreigabeStufe): string[] {
  switch (stufe.art) {
    case 'laedt':
      return ['Vergleich wird geholt …']
    case 'fehler':
      return [fehlerCode(stufe.grund) === 'freigabe_gleichzeitig'
        ? GLEICHZEITIG : mitGrund('Der Vergleich ist gerade nicht möglich.', stufe.grund), ...(stufe.offen ? [ZEIGT_DER_NEUE] : [])]
    case 'freigegeben':
      return ['Freigegeben. Lernende sehen jetzt den neuen Stand.']
    case 'da': {
      const { offen, versuch, ueberholt, vergleich } = stufe
      if (nochmalFreigeben(stufe)) {
        return [versuch?.art === 'ungeprueft'
          ? 'Eine Aufgabe ließ sich gerade nicht nachrechnen. Ob der Kurs freigegeben wurde, ist noch offen. Drücken Sie noch einmal.'
          : mitGrund(
            'Es ist nicht sicher, ob der Kurs freigegeben wurde. Drücken Sie noch einmal, doppelt freigegeben wird nichts.', versuch?.grund,
          )]
      }
      const texte: string[] = []
      if (versuch?.art === 'ungeprueft') texte.push('Eine Aufgabe ließ sich gerade nicht nachrechnen. Es wurde nichts veröffentlicht.')
      if (versuch?.art === 'abgelehnt' && ueberholt !== 'abgelehnt') texte.push(werkstattText(versuch.grund))
      if (ueberholt) texte.push(`${UEBERHOLT_TEXT[ueberholt]}${ueberholt === 'abgelehnt' && !offen ? ' Es wurde nichts veröffentlicht.' : ''}`)
      else if (vergleich.blockiert) texte.push('Etwas blockiert die Freigabe.')
      else if (vergleich.nichts_geaendert) texte.push('Seit der letzten Freigabe hat sich nichts geändert.')
      if (offen) texte.push(ZEIGT_DER_NEUE)
      return texte
    }
  }
}

/** `freigegeben`: just now and here; else the exercises are those of an earlier release. */
function uebungenText(uebungen: UebungenStand, freigegeben: boolean): string {
  switch (uebungen.art) {
    case 'fehlen': return 'Die Übungen dazu fehlen noch.'
    case 'nachgezogen': return 'Die Übungen sind jetzt da.'
    case 'fehler': return mitGrund(
      `Die Übungen ließen sich nicht nachziehen.${freigegeben ? ' Der Kurs selbst ist freigegeben.' : ''}`, uebungen.grund,
    )
  }
}

/**
 * What a release would change, who would see it, and releasing exactly that. It asks for the comparison on opening,
 * so take it out of the page to close it, and give each course its own.
 */
export default function Freigabe({ courseUuid, stand, math, kopf, onAufgabe, onFreigegeben, onZu }: {
  courseUuid: string
  stand: Kursstand
  /** `$…$` is a formula here. */
  math: boolean
  /** The heading: the keyboard goes on there when the button it was at is gone. */
  kopf: RefObject<HTMLHeadingElement | null>
  onAufgabe: AufgabeOeffnen
  /** Once, after it worked. The course and the lists of courses are being asked again by then. */
  onFreigegeben: () => void
  onZu: () => void
}) {
  const org = useOrg() as { slug?: string } | null
  const { stufe, uebungen, laeuft, vergleichen, freigeben, nachziehen } = useFreigabe(courseUuid, stand, onFreigegeben)
  const freigebenKnopf = useRef<HTMLButtonElement>(null)
  const uebungenKnopf = useRef<HTMLButtonElement>(null)
  const fokusRetten = useFokusRetter()

  /** The button if it is still there afterwards, else the heading. */
  async function mitKnopf(knopf: RefObject<HTMLButtonElement | null>, arbeit: () => Promise<void>) {
    const benutzt = knopf.current ?? undefined
    await arbeit()
    fokusRetten(() => knopf.current ?? kopf.current, benutzt)
  }

  function neuVergleichen() {
    // The button goes at once.
    kopf.current?.focus()
    void vergleichen()
  }

  const da = stufe.art === 'da' ? stufe : null
  const kannFreigeben = da !== null
    && (laeuft === 'freigabe' || nochmalFreigeben(da) || (da.vergleich.freigebbar && da.ueberholt === null))
  const kannVergleichen = stufe.art === 'fehler' || (da !== null && da.ueberholt !== null && !kannFreigeben)
  const uebungenMeldung = uebungen && uebungenText(uebungen, da === null)
  const meldungen = meldungenZu(stufe)
  /** For those who cannot see it happen; the others have the button and the comparison. */
  const nurVorgelesen = laeuft === 'freigabe' ? 'Wird freigegeben …'
    : da?.vergleich.freigebbar && meldungen.length === 0 ? 'Der Vergleich ist da.' : null
  const uebungenWeg = uebungen && uebungen.art !== 'nachgezogen' ? (
    <button
      className={nebenKnopf}
      disabled={laeuft !== null}
      onClick={() => { void mitKnopf(uebungenKnopf, nachziehen) }}
      ref={uebungenKnopf}
      type="button"
    >
      {laeuft === 'uebungen' ? 'Übungen werden nachgezogen …' : 'Übungen nachziehen'}
    </button>
  ) : null

  return (
    <section aria-labelledby="kursseite-freigabe" className={`${karte} flex min-w-0 flex-col gap-4`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="scroll-mt-24 text-lg font-bold tracking-tight focus:outline-none" id="kursseite-freigabe" ref={kopf} tabIndex={-1}>Freigabe</h2>
        <button className={nebenKnopf} onClick={onZu} type="button">Zurück zur Aufgabe</button>
      </div>
      {da ? <Sichtbarkeit letzte={da.vergleich.letzte} sichtbar={da.vergleich.sichtbar} /> : null}
      {/* Both places for messages are always there: what is read out is what changes in them. */}
      <div className={da && uebungen ? 'flex flex-col items-start gap-2 text-sm text-gray-900' : 'sr-only'}>
        <p role="status">{da ? uebungenMeldung : null}</p>
        {da ? uebungenWeg : null}
      </div>
      {da ? <Inhalt math={math} onAufgabe={onAufgabe} stand={stand} vergleich={da.vergleich} /> : null}
      <div className={nurVorgelesen ? 'sr-only' : 'flex flex-col gap-1 text-sm text-gray-900 empty:sr-only'} role="status">
        {nurVorgelesen ? <p>{nurVorgelesen}</p> : meldungen.map((text) => <p key={text}>{text}</p>)}
        {stufe.art === 'freigegeben' && uebungenMeldung ? <p>{uebungenMeldung}</p> : null}
      </div>
      {kannFreigeben || kannVergleichen ? (
        <div>
          {/* One element for both: if the other one takes its place by itself, the keyboard stays at it. */}
          <button
            className={hauptKnopf}
            disabled={laeuft !== null}
            onClick={kannFreigeben ? () => { void mitKnopf(freigebenKnopf, freigeben) } : neuVergleichen}
            ref={kannFreigeben ? freigebenKnopf : undefined}
            type="button"
          >
            {kannVergleichen ? 'Neu vergleichen' : laeuft === 'freigabe' ? 'Wird freigegeben …' : 'Jetzt freigeben'}
          </button>
        </div>
      ) : null}
      {stufe.art === 'freigegeben' ? (
        <div className="flex flex-wrap gap-2">
          <Link className={hauptKnopf} href={getUriWithOrg(org?.slug ?? '', kursPfad(courseUuid))} prefetch={false}>Zum Kurs</Link>
          {uebungenWeg}
        </div>
      ) : null}
    </section>
  )
}

/** Who sees the course after the release. */
function Sichtbarkeit({ sichtbar, letzte }: Pick<Vergleich, 'sichtbar' | 'letzte'>) {
  const { sichtbarkeit, kundengruppen, weitere_gruppen, ohne_anmeldung, veroeffentlicht } = sichtbar
  // For a course that is open to all, its groups make no difference.
  const nachGruppen = sichtbarkeit !== 'alle'
  const zeit = letzte && zeitpunkt(letzte)
  return (
    <div className={`${wortlaut} flex flex-col gap-1 text-sm text-gray-600`}>
      <p className="font-semibold text-gray-900">Sichtbar für: {sichtbarkeit === null ? SICHT_OFFEN : SICHT_TEXT[sichtbarkeit]}</p>
      {kundengruppen.length ? <p>Kundengruppen: {kundengruppen.join(', ')}</p> : null}
      {nachGruppen && weitere_gruppen.length ? <p>Weitere Gruppen: {weitere_gruppen.join(', ')}</p> : null}
      {nachGruppen && kundengruppen.length + weitere_gruppen.length === 0 ? (
        <p>Kein Kunde zugeordnet: Alle Mitglieder des Anbieters können den Kurs lesen.</p>
      ) : null}
      {ohne_anmeldung ? <p>Auch ohne Anmeldung lesbar.</p> : null}
      {veroeffentlicht ? null : <p>Mit dieser Freigabe wird der Kurs sichtbar.</p>}
      {zeit ? <p>Letzte Freigabe: {zeit}</p> : null}
    </div>
  )
}

function Inhalt({ vergleich, stand, math, onAufgabe }: {
  vergleich: Vergleich
  stand: Kursstand
  math: boolean
  onAufgabe: AufgabeOeffnen
}) {
  const { aufgaben, befunde, code_regeln, fach, lektionen_weg, nichts_geaendert, reihenfolge, titel, unveraendert } = vergleich
  const anzahl = aufgaben.length + lektionen_weg.length + code_regeln.length + [titel, fach, reihenfolge].filter(Boolean).length
  // Something that cannot be shown may have changed all the same; a finding says so then.
  const zahl = anzahl ? `${anzahl} ${anzahl === 1 ? 'Änderung' : 'Änderungen'}` : nichts_geaendert ? 'Keine Änderungen' : null
  const rest = unveraendert ? `${unveraendert} ${unveraendert === 1 ? 'Aufgabe' : 'Aufgaben'} unverändert` : null
  // Progress belongs to a topic, not to a task: one of these starts it anew, for the corrected ones next to it as well.
  const lernstandNeu = vergleich.letzte !== null && aufgaben.some(({ art }) => art !== 'textkorrektur')
  const befundListe = { stand, vergleich, math, onAufgabe }

  return (
    <>
      <p className="text-sm text-gray-900 empty:hidden">{[zahl, rest].filter(Boolean).join(' · ')}</p>
      <Befunde {...befundListe} befunde={befunde.filter(({ blockiert }) => blockiert)} titel="Blockierende Befunde" />
      {anzahl ? (
        <Abschnitt titel="Änderungen">
          {ARTEN.map(({ art, name, zusatz }) => {
            const davon = aufgaben.filter((aufgabe) => aufgabe.art === art)
            return davon.length ? (
              <Gruppe key={art} titel={`${name} (${davon.length})`} zusatz={zusatz}>
                {davon.map((aufgabe) => (
                  <li key={aufgabe.task_id}>
                    <Zeile onOeffnen={art === 'geloescht' ? null : () => onAufgabe(aufgabe.task_id, aufgabe.fassung_neu)}>
                      <span className="block text-gray-900" dir="auto">
                        {aufgabe.nummer === null ? null : `Aufgabe ${aufgabe.nummer}: `}<MathTitle math={math} text={aufgabe.titel} />
                      </span>{' '}
                      <span className="block text-xs text-gray-600" dir="auto"><MathTitle math={math} text={aufgabe.kapitel} /></span>
                    </Zeile>
                  </li>
                ))}
              </Gruppe>
            ) : null
          })}
          {titel ? <Wechsel alt={titel.alt} name="Titel" neu={titel.neu} /> : null}
          {fach ? <Wechsel alt={FACH_TEXT[fach.alt]} name="Fach" neu={FACH_TEXT[fach.neu]} /> : null}
          {reihenfolge ? (
            <details className="min-w-0">
              <summary className={klappTitel}>Reihenfolge</summary>
              <div className="grid gap-4 sm:grid-cols-2">
                <Folge kapitel={reihenfolge.vorher} math={math} name="vorher" />
                <Folge kapitel={reihenfolge.jetzt} math={math} name="jetzt" />
              </div>
            </details>
          ) : null}
          {code_regeln.length ? (
            <Gruppe titel="Regeln für Programmieraufgaben">
              {code_regeln.map(({ text, alt, neu }) => <li className="px-2 py-1" key={text}>{text}: vorher {alt}, jetzt {neu}</li>)}
            </Gruppe>
          ) : null}
          {lektionen_weg.length ? (
            <Gruppe titel={`Lektionen, die wegfallen (${lektionen_weg.length})`}>
              {lektionen_weg.map((lektion, stelle) => (
                <li className="px-2 py-1" key={stelle}>
                  <div className={mitFormeln} dir="auto"><MathText math={math} text={lektion.titel} /></div>
                  {lektion.zusammengefuehrt ? <p className="text-xs text-gray-600">Mit der ersten Lektion ihres Kapitels zusammengeführt</p> : null}
                </li>
              ))}
            </Gruppe>
          ) : null}
          {lernstandNeu ? (
            <p className="text-gray-600">
              Kommt zu einem Thema eine Aufgabe neu dazu oder wird eine geändert oder gelöscht, fängt der Lernstand zu diesem Thema neu an.
            </p>
          ) : null}
        </Abschnitt>
      ) : null}
      <Befunde {...befundListe} befunde={befunde.filter(({ blockiert }) => !blockiert)} titel="Hinweise" />
    </>
  )
}

function Abschnitt({ titel, children }: { titel: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-3 border-t border-gray-100 pt-3 text-sm text-gray-700">
      <h3 className="font-semibold text-gray-900">{titel}</h3>
      {children}
    </div>
  )
}

function Gruppe({ titel, zusatz, children }: { titel: string; zusatz?: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <h4 className="font-semibold text-gray-700">{titel}{zusatz ? <span className="font-normal text-gray-600">, {zusatz}</span> : null}</h4>
      <ul className={`${wortlaut} mt-1 flex flex-col divide-y divide-gray-100`}>{children}</ul>
    </div>
  )
}

/** With somewhere to go it is a button. */
function Zeile({ onOeffnen, children }: { onOeffnen: (() => void) | null; children: ReactNode }) {
  if (!onOeffnen) return <div className={`${wortlaut} relative overflow-x-clip px-2 py-2`}>{children}</div>
  return (
    <button
      className="flex min-h-11 w-full min-w-0 items-center gap-2 rounded-lg px-2 py-2 text-start transition-colors hover:bg-gray-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[#0E6B5C]"
      onClick={onOeffnen}
      type="button"
    >
      <span className={`${wortlaut} relative flex-1 overflow-x-clip`}>{children}</span>
      <ChevronRight aria-hidden="true" className="size-4 shrink-0 text-[#0E6B5C] rtl:rotate-180" />
    </button>
  )
}

function Befunde({ titel, befunde, vergleich, stand, math, onAufgabe }: {
  titel: string
  befunde: FreigabeBefund[]
  vergleich: Vergleich
  stand: Kursstand
  math: boolean
  onAufgabe: AufgabeOeffnen
}) {
  if (befunde.length === 0) return null
  const zeilen = stand.kapitel.flatMap((kapitel) => kapitel.aufgaben)
  return (
    <Abschnitt titel={titel}>
      <ul className="flex min-w-0 flex-col divide-y divide-gray-100">
        {befunde.map(({ text, blockiert, task_id }, stelle) => {
          const geaendert = vergleich.aufgaben.find((aufgabe) => aufgabe.task_id === task_id)
          const nummer = geaendert ? geaendert.nummer : zeilen.find((zeile) => zeile.task_id === task_id)?.nummer
          const ziel = geaendert?.art === 'geloescht' ? null : task_id
          return (
            <li key={stelle}>
              <Zeile onOeffnen={ziel === null ? null : () => onAufgabe(ziel, geaendert?.fassung_neu ?? null)}>
                <span className="flex flex-wrap items-center gap-x-2">
                  <ZustandsZeichen zustand={blockiert ? 'blockiert' : 'hinweis'} />{' '}
                  {nummer ? <span className="font-medium text-gray-900">Aufgabe {nummer}</span> : null}
                </span>{' '}
                <span className="block" dir="auto"><MathTitle math={math} text={text} /></span>
              </Zeile>
            </li>
          )
        })}
      </ul>
    </Abschnitt>
  )
}

/** The title is no place for formulas, on the page of the course either. */
function Wechsel({ name, alt, neu }: { name: string; alt: string; neu: string }) {
  return (
    <div className={wortlaut}>
      <h4 className="font-semibold text-gray-700">{name}</h4>
      <p className="px-2">vorher: <bdi>{alt}</bdi></p>
      <p className="px-2">jetzt: <bdi>{neu}</bdi></p>
    </div>
  )
}

function Folge({ name, kapitel, math }: { name: string; kapitel: KapitelFolge[]; math: boolean }) {
  return (
    <div className={`${wortlaut} relative overflow-x-clip`}>
      <h4 className="font-semibold text-gray-900">{name}</h4>
      {/* Chapters have no id, and two may carry the same title. */}
      {kapitel.map((eines, stelle) => (
        <Fragment key={stelle}>
          <h5 className="mt-2 font-medium text-gray-900" dir="auto"><MathTitle math={math} text={eines.kapitel} /></h5>
          <ol className="ms-5 list-decimal">
            {eines.aufgaben.map((aufgabe, platz) => <li dir="auto" key={platz}><MathTitle math={math} text={aufgabe} /></li>)}
          </ol>
        </Fragment>
      ))}
    </div>
  )
}

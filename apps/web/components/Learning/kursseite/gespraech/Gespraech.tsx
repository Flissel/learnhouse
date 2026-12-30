import { useRef, useState, type RefObject } from 'react'
import { Trash2 } from 'lucide-react'
import { usePersonDerAnsicht, type Person } from '@components/Contexts/LHSessionContext'
import { useGespraech } from '@/hooks/queries/useGespraech'

import MathTitle from '../../MathTitle'
import { karte, Rueckfrage } from '../../verwaltung/bausteine'
import Ablage from './Ablage'
import type { AufgabenBezug } from './Aenderungen'
import Ansage, { type NeuesArt } from './Ansage'
import Eingabe, { type EingabeGriff } from './Eingabe'
import Statuszeile, { zustandAnsage } from './Statuszeile'
import Verlauf from './Verlauf'

export interface GespraechProps extends AufgabenBezug {
  courseUuid: string
  /** The task a message is about, unless somebody says it is about the whole course. */
  gewaehlt: { taskId: string; nummer: number; titel: string } | null
  /** `$…$` is a formula in this course. */
  math: boolean
  /** The heading: where the keyboard goes on when what it was at is gone. */
  kopf: RefObject<HTMLHeadingElement | null>
  /** Something has come in that was not in the history when it was first loaded. */
  onNeues: (_art: NeuesArt) => void
}

/**
 * As high as what is left below the start of the column when the page opens: less stands above it in three columns
 * than in two with tabs, and less there than in one. The last 76 px of the window stay free for the badge.
 * The least it needs is more with pictures.
 */
const hoehe =
  'h-[calc(100dvh-25rem)] lg:h-[calc(100dvh-23rem)] xl:h-[calc(100dvh-19rem)] min-h-[27rem] has-[form_li]:min-h-[28.5rem]'

const leiserKnopf =
  'inline-flex min-h-11 items-center gap-1.5 rounded-lg px-2 text-sm font-medium text-gray-600 transition-colors hover:bg-gray-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0E6B5C] disabled:opacity-50 disabled:hover:bg-transparent'

/** The conversation with the agent about one course. Only for those who may change the course: it asks at once. */
export default function Gespraech(props: GespraechProps) {
  const person = usePersonDerAnsicht()
  const gespraech = useGespraech(props.courseUuid, true)
  // What is typed, chosen and scrolled to belongs to one person and one course, also while a call is on its way.
  return <Kursgespraech {...props} gespraech={gespraech} key={`${person} ${props.courseUuid}`} person={person} />
}

function Kursgespraech({ courseUuid, gewaehlt, math, kopf, nummern, onAufgabe, onNeues, person, gespraech }: GespraechProps & {
  person: Person | undefined
  gespraech: ReturnType<typeof useGespraech>
}) {
  const { zustand, hochladen, senden, bildWaehlen, stoppen, nochmal, leeren } = gespraech
  const verlauf = zustand.art === 'da' ? zustand.verlauf : null
  const meldung = zustand.art === 'da' ? zustand.meldung : zustand.art === 'fehler' ? zustand.text : null
  const amEndeRef = useRef(true)
  const eingabe = useRef<EingabeGriff>(null)

  // The task that was left out; with another choice the message is about the chosen task again.
  const [ohne, setOhne] = useState<string | null>(null)
  if (ohne !== null && ohne !== gewaehlt?.taskId) setOhne(null)
  const bezogen = gewaehlt !== null && ohne !== gewaehlt.taskId ? gewaehlt : null

  /** Its button goes or is locked. Not into the field: on a phone that would open the keyboard. */
  function zumKopf() {
    kopf.current?.focus({ preventScroll: true })
  }

  return (
    <Ablage
      beschriftetVon="kursseite-gespraech"
      className={`${karte} ${hoehe} flex min-w-0 flex-col gap-3`}
      onDateien={(dateien) => eingabe.current?.anhaengen(dateien)}
    >
      <header className="min-w-0 border-b border-gray-100 pb-2">
        <div className="flex flex-wrap items-center justify-between gap-x-3">
          <h2 className="text-lg font-bold tracking-tight focus:outline-none" id="kursseite-gespraech" ref={kopf} tabIndex={-1}>Gespräch</h2>
          <Leeren
            gesperrt={!verlauf || verlauf.runde !== null || verlauf.nachrichten.length === 0}
            kopf={kopf}
            onLeeren={() => { void leeren() }}
          />
        </div>
      </header>
      {verlauf ? (
        <>
          <Verlauf
            aeltere={verlauf.aeltere}
            amEndeRef={amEndeRef}
            math={math}
            nachrichten={verlauf.nachrichten}
            nummern={nummern}
            onAufgabe={onAufgabe}
            onBildWaehlen={(auswahlId, nummer) => { zumKopf(); return bildWaehlen(auswahlId, nummer) }}
            onNochmal={(rundeId) => { zumKopf(); return nochmal(rundeId) }}
            onZuruecknehmen={(rundeId) => { zumKopf(); return stoppen(rundeId) }}
            zwischentext={verlauf.runde?.state === 'laeuft' ? verlauf.runde.text : ''}
          />
          <Ansage math={math} nachrichten={verlauf.nachrichten} nummern={nummern} onNeues={onNeues} />
        </>
      ) : (
        <div className="flex-1">
          {zustand.art === 'laedt' ? <p className="text-sm text-gray-600" role="status">Gespräch wird geladen …</p> : null}
        </div>
      )}
      <p aria-live="polite" className="sr-only" data-testid="zustand-ansage">{verlauf ? zustandAnsage(verlauf) : ''}</p>
      {verlauf ? <Statuszeile lauf={verlauf} onStoppen={() => { zumKopf(); if (verlauf.runde) void stoppen(verlauf.runde.id) }} /> : null}
      <Eingabe
        bezug={bezogen?.taskId ?? null}
        courseUuid={courseUuid}
        hochladen={hochladen}
        meldung={meldung}
        onSenden={async (text, bilder, rechte, doch) => {
          const geklappt = await senden(text, bezogen?.taskId ?? null, bilder, rechte, doch)
          if (geklappt) amEndeRef.current = true
          return geklappt
        }}
        person={person}
        ref={eingabe}
      >
        <div className="flex min-w-0 flex-wrap items-center justify-between gap-x-2 text-sm text-gray-600">
          {/* Two lines: the whole title stands at the task. */}
          <p className="relative max-h-10 min-w-0 flex-1 basis-40 overflow-clip [overflow-wrap:anywhere]" dir="auto">
            {bezogen ? <>Zu Aufgabe {bezogen.nummer} · <MathTitle math={math} text={bezogen.titel} /></> : 'Zum ganzen Kurs'}
          </p>
          {gewaehlt ? (
            <button className={leiserKnopf} onClick={() => setOhne(bezogen ? gewaehlt.taskId : null)} type="button">
              {bezogen ? 'Zum ganzen Kurs' : `Zu Aufgabe ${gewaehlt.nummer}`}
            </button>
          ) : null}
        </div>
      </Eingabe>
    </Ablage>
  )
}

function Leeren({ gesperrt, kopf, onLeeren }: { gesperrt: boolean; kopf: RefObject<HTMLElement | null>; onLeeren: () => void }) {
  const [fragt, setFragt] = useState(false)
  const knopf = useRef<HTMLButtonElement>(null)
  const danach = useRef<HTMLElement>(null)

  function schliessen(ziel: HTMLElement | null) {
    danach.current = ziel
    setFragt(false)
  }

  return (
    <>
      <button className={leiserKnopf} disabled={gesperrt} onClick={() => setFragt(true)} ref={knopf} type="button">
        <Trash2 aria-hidden="true" className="size-4 shrink-0" />
        Verlauf leeren
      </button>
      <Rueckfrage
        danach={danach}
        ja="Leeren"
        offen={fragt}
        onAbbrechen={() => schliessen(knopf.current)}
        onJa={() => { schliessen(kopf.current); onLeeren() }}
        text="Der Kurs bleibt, wie er ist."
        titel="Verlauf leeren?"
      />
    </>
  )
}

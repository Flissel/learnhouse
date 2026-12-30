import { useCallback, useEffect, useLayoutEffect, useRef, type RefObject } from 'react'
import { Clock } from 'lucide-react'
import { rundenText, type Nachricht, type Runde } from '@/services/learning/gespraech'

import { nebenKnopf } from '../../KursZustaende'
import Aenderungen, { Ausformuliert, type AufgabenBezug } from './Aenderungen'
import Bildauswahl from './Bildauswahl'
import { useEinmal } from './einmal'
import Formeltext from './Formeltext'

/** How far from the end counts as being there, on the way down. */
const AM_ENDE_PX = 48
/** Where Learning keeps the pictures of its tasks, whatever host it is reached by. */
const ABLAGE = /^\/lernsequenz-medien\/[A-Za-z0-9][A-Za-z0-9._-]{0,127}\.(png|jpg|webp)$/

/** Clipped on all sides: a formula may be set to reach over what stands above or below it. */
const reinerText = 'relative overflow-clip whitespace-pre-wrap text-sm leading-6 text-gray-900 [overflow-wrap:anywhere]'

function ausAblage(url: string): boolean {
  try {
    const { protocol, pathname } = new URL(url)
    return ['http:', 'https:'].includes(protocol) && ABLAGE.test(pathname)
  } catch {
    return false
  }
}

interface VerlaufProps extends AufgabenBezug {
  nachrichten: Nachricht[]
  aeltere: boolean
  /** What the agent has written so far in the round that is running. */
  zwischentext: string
  /** `$…$` is a formula here. */
  math: boolean
  /** Whether the reader is at the end, where new things come in; whoever sends something goes there. */
  amEndeRef: RefObject<boolean>
  onNochmal: (_rundeId: string) => Promise<boolean>
  onZuruecknehmen: (_rundeId: string) => Promise<boolean>
  onBildWaehlen: (_auswahlId: string, _nummer: number) => Promise<boolean>
}

/** The history. It follows what comes in only as long as its end is in view. */
export default function Verlauf({ nachrichten, aeltere, zwischentext, math, amEndeRef, onNochmal, onZuruecknehmen, onBildWaehlen, ...bezug }: VerlaufProps) {
  const kasten = useRef<HTMLDivElement>(null)
  const inhalt = useRef<HTMLDivElement>(null)

  /** Where it stood last, to tell which way somebody scrolls. */
  const zuletzt = useRef(0)
  const mitrollen = useCallback(() => {
    if (!kasten.current || !amEndeRef.current) return
    kasten.current.scrollTop = kasten.current.scrollHeight
    zuletzt.current = kasten.current.scrollTop
  }, [amEndeRef])

  useLayoutEffect(mitrollen)
  // Pictures arrive later, the field below grows, and the tab with all this may open only now.
  useEffect(() => {
    const beobachter = new ResizeObserver(mitrollen)
    for (const teil of [kasten.current, inhalt.current]) if (teil) beobachter.observe(teil)
    return () => beobachter.disconnect()
  }, [mitrollen])

  function gerollt() {
    const { scrollHeight, scrollTop, clientHeight } = kasten.current ?? { scrollHeight: 0, scrollTop: 0, clientHeight: 0 }
    // Without a height it is hidden; and where `mitrollen` has put it, nobody has scrolled.
    if (clientHeight === 0 || scrollTop === zuletzt.current) return
    // Up is away from the end at once, unless there is no further down: then only the history got shorter.
    const nah = scrollTop < zuletzt.current ? 1 : AM_ENDE_PX
    zuletzt.current = scrollTop
    amEndeRef.current = scrollHeight - scrollTop - clientHeight <= nah
  }

  return (
    <div
      aria-label="Verlauf"
      // The first to give way when the column gets short, all of it if need be.
      className="relative min-h-0 flex-1 overflow-y-auto overscroll-contain rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[#0E6B5C]"
      onScroll={gerollt}
      ref={kasten}
      role="region"
      tabIndex={0}
    >
      <div className="flex min-w-0 flex-col gap-3 py-1" ref={inhalt}>
        {aeltere ? <p className="text-xs text-gray-600">Ältere Nachrichten werden hier nicht gezeigt.</p> : null}
        {nachrichten.length === 0 && !zwischentext ? (
          <p className="text-sm text-gray-600">Noch keine Nachrichten. Schreiben Sie, was am Kurs neu oder anders werden soll.</p>
        ) : null}
        <ol className="flex min-w-0 flex-col gap-3">
          {nachrichten.map((nachricht) => (
            <li className="min-w-0" key={nachricht.id}>
              <Eintrag
                {...bezug}
                math={math}
                nachricht={nachricht}
                onBildWaehlen={onBildWaehlen}
                onNochmal={onNochmal}
                onZuruecknehmen={onZuruecknehmen}
              />
            </li>
          ))}
          {/* At the end, where the finished answer will be. */}
          {zwischentext ? <li className="min-w-0"><Antwort math={math} text={zwischentext} /></li> : null}
        </ol>
      </div>
    </div>
  )
}

const bezugText = (nummer: number | undefined) => (nummer === undefined ? 'Zu einer Aufgabe' : `Zu Aufgabe ${nummer}`)

type EintragProps = AufgabenBezug & Pick<VerlaufProps, 'math' | 'onNochmal' | 'onZuruecknehmen' | 'onBildWaehlen'> & { nachricht: Nachricht }

function Eintrag({ nachricht, math, onNochmal, onZuruecknehmen, onBildWaehlen, ...bezug }: EintragProps) {
  switch (nachricht.art) {
    case 'agent':
      return <Antwort math={math} text={nachricht.text} />
    case 'ausformuliert':
      return <Ausformuliert nachricht={nachricht} {...bezug} />
    case 'bildauswahl':
      return <Bildauswahl nachricht={nachricht} onWaehlen={onBildWaehlen} />
    case 'mensch':
      return (
        <div className="flex min-w-0 flex-col gap-2">
          <div className="flex min-w-0 flex-col gap-2 rounded-lg bg-gray-100 px-3 py-2">
            <p className="sr-only">Nachricht:</p>
            {nachricht.task_id === null ? null : <p className="text-xs text-gray-600">{bezugText(bezug.nummern.get(nachricht.task_id))}</p>}
            {nachricht.text ? <p className={reinerText} dir="auto">{nachricht.text}</p> : null}
            {nachricht.bilder.length ? <Bilder bilder={nachricht.bilder} /> : null}
          </div>
          <Rundenstand
            key={`${nachricht.runde.id} ${nachricht.runde.state}`}
            onNochmal={onNochmal}
            onZuruecknehmen={onZuruecknehmen}
            runde={nachricht.runde}
          />
          <Aenderungen aenderungen={nachricht.runde.aenderungen} {...bezug} />
        </div>
      )
  }
}

/** Plain text: whatever the agent has read somewhere, nothing of it becomes a link, a picture or a script. */
function Antwort({ text, math }: { text: string; math: boolean }) {
  return (
    <>
      <p className="sr-only">Antwort:</p>
      <div className={reinerText} dir="auto"><Formeltext math={math} text={text} /></div>
    </>
  )
}

function Bilder({ bilder }: { bilder: Array<{ url: string; titel: string }> }) {
  return (
    <ul className="flex flex-wrap gap-2">
      {bilder.map(({ url, titel }, stelle) => (
        <li className="w-28 min-w-0 text-xs text-gray-600 [overflow-wrap:anywhere]" key={stelle}>
          {ausAblage(url) ? <img alt="" className="h-20 w-full rounded bg-white object-contain" referrerPolicy="no-referrer" src={url} /> : null}
          <span dir="auto">{titel}</span>
        </li>
      ))}
    </ul>
  )
}

/** That a message is still waiting, or why its round ended without a result; with what can be done about it. */
function Rundenstand({ runde, onNochmal, onZuruecknehmen }: Pick<VerlaufProps, 'onNochmal' | 'onZuruecknehmen'> & { runde: Runde }) {
  // Another state or another round is built anew, and with it the lock is gone.
  const { gesperrt, einmal } = useEinmal()
  const wartet = runde.state === 'wartet'
  const text = wartet ? 'Wartet' : rundenText(runde)
  if (text === null) return null

  return (
    <div className="flex flex-wrap items-center justify-between gap-2 px-2 text-sm text-gray-700">
      <p className="flex min-w-0 flex-1 basis-40 items-center gap-2">
        {wartet ? <Clock aria-hidden="true" className="size-4 shrink-0" /> : null}
        <span className="min-w-0">{text}</span>
      </p>
      <button
        className={nebenKnopf}
        disabled={gesperrt}
        onClick={() => { void einmal(() => (wartet ? onZuruecknehmen(runde.id) : onNochmal(runde.id))) }}
        type="button"
      >
        {wartet ? 'Zurücknehmen' : 'Noch einmal'}
      </button>
    </div>
  )
}

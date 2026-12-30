import { useEffect, useImperativeHandle, useRef, useState, type ClipboardEvent, type KeyboardEvent, type ReactNode, type Ref } from 'react'
import { ArrowUp, ImagePlus } from 'lucide-react'
import type { Person } from '@components/Contexts/LHSessionContext'
import { useFokusRetter } from '@/hooks/queries/useVerwaltung'
import { gespraechText, type Anhang } from '@/services/learning/gespraech'

import { hauptKnopf, nebenKnopf } from '../../KursZustaende'
import { Hinweis } from '../../verwaltung/bausteine'
import Anhaenge, { Rechte, type Eintrag } from './Anhaenge'
import { entwurfLesen, entwurfMerken, fremdeEntwuerfeEntfernen } from './entwurf'

const TEXT_MAX = 4000
const BILDER_MAX = 3
const ZU_VIELE = 'An eine Nachricht passen höchstens drei Bilder.'
const ZU_LANG = 'Die Nachricht ist zu lang: höchstens 4.000 Zeichen.'

/**
 * The field and what gives it its height: a copy of the text lies below it and grows with it up to a limit.
 * 16 px: with less, a phone zooms into the page when the field is touched.
 */
const schrift = 'col-start-1 row-start-1 min-w-0 whitespace-pre-wrap px-3 py-2.5 text-base leading-6 [overflow-wrap:anywhere]'

/** On a touch keyboard there is no other key for a new line. */
const grobesZeigen = () => window.matchMedia?.('(pointer: coarse)').matches ?? false
const zusammen = (vorn: string, hinten: string) => (vorn && hinten ? `${vorn}\n${hinten}` : vorn || hinten)

/** What the page around the field may ask of it. */
export interface EingabeGriff { anhaengen: (_dateien: File[]) => void }

interface EingabeProps {
  ref: Ref<EingabeGriff>
  person: Person | undefined
  courseUuid: string
  /** The task the message is about, null for the whole course. */
  bezug: string | null
  /** Says what the message is about, above the field. */
  children: ReactNode
  /** Why the last call failed, or null. */
  meldung: string | null
  hochladen: (_datei: File) => Promise<Anhang>
  /** Whether it was sent; if not, everything comes back to where it was typed. `doch`: it turns out later that it was. */
  onSenden: (_text: string, _bilder: Anhang[], _rechte: boolean, _doch: () => void) => Promise<boolean>
}

/** Where a message is written, with its pictures. What it holds is about one person and one course. */
export default function Eingabe({ ref, person, courseUuid, bezug, children, meldung, hochladen, onSenden }: EingabeProps) {
  const [text, setText] = useState(() => entwurfLesen(person, courseUuid))
  const [eintraege, setEintraege] = useState<Eintrag[]>([])
  // By picture: a word given for some does not count for one that comes later.
  const [bestaetigt, setBestaetigt] = useState<ReadonlySet<number>>(new Set())
  const [sendet, setSendet] = useState(false)
  // Whether the last attempt has got through.
  const [gesendet, setGesendet] = useState(false)
  const naechster = useRef(0)
  // The text in the field and the one that is being sent, as they are now and not when a call began.
  const jetzt = useRef<{ text: string; unterwegs: string | null }>({ text, unterwegs: null })
  const offen = useRef(false)
  const versuche = useRef(0)
  const bezugJetzt = useRef(bezug)
  const feld = useRef<HTMLTextAreaElement>(null)
  const auswahl = useRef<HTMLInputElement>(null)
  const anhaengenKnopf = useRef<HTMLButtonElement>(null)
  const haken = useRef<HTMLInputElement>(null)
  const nachherRetten = useFokusRetter()
  useEffect(() => fremdeEntwuerfeEntfernen(person), [person])
  useEffect(() => {
    offen.current = true
    return () => { offen.current = false }
  }, [])
  useEffect(() => { bezugJetzt.current = bezug }, [bezug])
  useImperativeHandle(ref, () => ({ anhaengen }))

  const dabei = eintraege.filter(({ fehler }) => fehler === null)
  const bilder = dabei.flatMap(({ name, anhang }) => (anhang ? [{ ...anhang, titel: anhang.titel.trim() || name }] : []))
  const rechte = dabei.length > 0 && dabei.every(({ schluessel }) => bestaetigt.has(schluessel))
  // By characters, as the API counts them.
  const zuLang = text.length > TEXT_MAX && Array.from(text).length > TEXT_MAX
  // Pictures that came back from a failed attempt may be too many together with those added meanwhile.
  const zuViele = dabei.length > BILDER_MAX
  const ohneRechte = dabei.length > 0 && !rechte
  const bereit = !sendet && !zuLang && !zuViele && bilder.length === dabei.length && (text.trim() !== '' || bilder.length > 0)

  function schreiben(neu: string) {
    jetzt.current.text = neu
    setText(neu)
    // What is on its way may still fail: until it has arrived, it belongs to what must not get lost.
    entwurfMerken(person, courseUuid, zusammen(jetzt.current.unterwegs ?? '', neu))
  }

  /** The message leaves the field at once, so that the next one can be written there; if it fails, it comes back. */
  async function senden() {
    if (!bereit || jetzt.current.unterwegs !== null) return
    if (ohneRechte) {
      haken.current?.focus()
      return
    }
    versuche.current += 1
    const versuch = versuche.current
    jetzt.current.unterwegs = text
    setSendet(true)
    setGesendet(false)
    schreiben('')
    setEintraege((alt) => alt.filter(({ fehler }) => fehler !== null))
    const geklappt = await onSenden(text, bilder, rechte, () => {
      // The same words may by now be meant for another task, or be those of a later attempt.
      if (versuch !== versuche.current || bezug !== bezugJetzt.current) return
      // Whoever has gone on writing, or is sending something else, keeps it.
      if (!offen.current || jetzt.current.unterwegs !== null || jetzt.current.text !== text) return
      schreiben('')
      setEintraege((alt) => alt.filter((eintrag) => !dabei.includes(eintrag)))
      setGesendet(true)
      nachherRetten(() => feld.current)
    })
    const { text: neues } = jetzt.current
    if (!offen.current) {
      // Somebody may have gone on with this draft elsewhere, or it was cleared away: only what is still ours is changed.
      if (geklappt && entwurfLesen(person, courseUuid) === zusammen(text, neues)) entwurfMerken(person, courseUuid, neues)
      return
    }
    jetzt.current.unterwegs = null
    setSendet(false)
    setGesendet(geklappt)
    schreiben(geklappt ? neues : zusammen(text, neues))
    if (!geklappt) setEintraege((neue) => [...dabei, ...neue])
    // The button was locked while it was sending, and may be so now.
    nachherRetten(() => feld.current)
  }

  function aendern(schluessel: number, neu: (_eintrag: Eintrag) => Eintrag) {
    setEintraege((alt) => alt.map((eintrag) => (eintrag.schluessel === schluessel ? neu(eintrag) : eintrag)))
  }

  async function einesHochladen(datei: File, schluessel: number) {
    try {
      const anhang = await hochladen(datei)
      aendern(schluessel, (eintrag) => ({ ...eintrag, anhang }))
    } catch (grund) {
      aendern(schluessel, (eintrag) => ({ ...eintrag, fehler: gespraechText(grund) }))
    }
  }

  function neuerEintrag(name: string, fehler: string | null): Eintrag {
    naechster.current += 1
    return { schluessel: naechster.current, name, anhang: null, fehler }
  }

  function anhaengen(dateien: File[]) {
    if (dateien.length === 0) return
    const platz = Math.max(0, BILDER_MAX - dabei.length)
    const neue = dateien.slice(0, platz).map((datei) => ({ datei, eintrag: neuerEintrag(datei.name, null) }))
    const uebrige = dateien.slice(platz).map(({ name }) => name)
    const abgewiesen = uebrige.length ? [neuerEintrag(uebrige.join(', '), ZU_VIELE)] : []
    setEintraege((alt) => [...alt, ...neue.map(({ eintrag }) => eintrag), ...abgewiesen])
    neue.forEach(({ datei, eintrag }) => { void einesHochladen(datei, eintrag.schluessel) })
  }

  function entfernen(schluessel: number) {
    setEintraege((alt) => alt.filter((eintrag) => eintrag.schluessel !== schluessel))
    nachherRetten(() => anhaengenKnopf.current)
  }

  function taste(event: KeyboardEvent<HTMLTextAreaElement>) {
    // 229: Safari ends a composition before the key that ended it arrives.
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing || event.keyCode === 229 || grobesZeigen()) return
    event.preventDefault()
    void senden()
  }

  function einfuegen(event: ClipboardEvent) {
    const { files, types } = event.clipboardData
    // Office programs put a picture of the text next to the text.
    if (files.length === 0 || types.includes('text/plain')) return
    event.preventDefault()
    anhaengen(Array.from(files))
  }

  return (
    <form
      aria-label="Nachricht schreiben"
      className="flex min-h-0 flex-col gap-2"
      onSubmit={(event) => { event.preventDefault(); void senden() }}
    >
      {children}
      {/* In a short column this and a long text get shorter and scroll; the rest keeps its height. */}
      {meldung || zuLang || zuViele || eintraege.length ? (
        <div className="relative flex max-h-60 min-h-0 min-w-0 flex-col gap-2 overflow-y-auto">
          <Hinweis text={meldung} />
          <Hinweis text={zuLang ? ZU_LANG : null} />
          <Hinweis text={zuViele ? ZU_VIELE : null} />
          {eintraege.length ? (
            <Anhaenge
              eintraege={eintraege}
              onEntfernen={entfernen}
              onTitel={(schluessel, titel) => aendern(schluessel, (eintrag) => (
                eintrag.anhang ? { ...eintrag, anhang: { ...eintrag.anhang, titel } } : eintrag
              ))}
            />
          ) : null}
        </div>
      ) : null}
      {dabei.length ? (
        <Rechte haken={haken} onRechte={(ja) => setBestaetigt(new Set(ja ? dabei.map(({ schluessel }) => schluessel) : []))} rechte={rechte} />
      ) : null}
      <div className="grid max-h-48 min-h-11 min-w-0 grid-rows-[minmax(0,1fr)] overflow-hidden rounded-lg border border-gray-300 bg-white focus-within:border-[#0E6B5C] focus-within:ring-2 focus-within:ring-[#0E6B5C]/30">
        <div aria-hidden="true" className={`${schrift} invisible max-h-48 overflow-hidden`}>{`${text}\n`}</div>
        <textarea
          aria-label="Nachricht an den Kurs-Agenten"
          className={`${schrift} max-h-48 w-full resize-none overflow-y-auto border-0 bg-transparent focus:outline-none focus:ring-0`}
          dir="auto"
          onChange={(event) => schreiben(event.target.value)}
          onKeyDown={taste}
          onPaste={einfuegen}
          placeholder="Nachricht …"
          ref={feld}
          rows={1}
          value={text}
        />
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <input
          accept="image/png,image/jpeg,image/webp"
          className="hidden"
          multiple
          onChange={(event) => {
            const dateien = Array.from(event.target.files ?? [])
            // So that the same file can be chosen again.
            event.target.value = ''
            anhaengen(dateien)
          }}
          ref={auswahl}
          type="file"
        />
        <button className={nebenKnopf} disabled={dabei.length >= BILDER_MAX} onClick={() => auswahl.current?.click()} ref={anhaengenKnopf} type="button">
          <ImagePlus aria-hidden="true" className="size-4 shrink-0" />
          Bild anhängen
        </button>
        <button className={hauptKnopf} disabled={!bereit || ohneRechte} type="submit">
          <ArrowUp aria-hidden="true" className="size-4 shrink-0" />
          {sendet ? 'Wird gesendet …' : 'Senden'}
        </button>
      </div>
      <p aria-live="polite" className="sr-only" data-testid="gesendet">{gesendet ? 'Nachricht gesendet.' : ''}</p>
    </form>
  )
}

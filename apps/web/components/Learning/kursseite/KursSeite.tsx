'use client'

import Link from 'next/link'
import { useSearchParams } from 'next/navigation'
import { useCallback, useEffect, useRef, useState } from 'react'
import GeneralWrapperStyled from '@components/Objects/StyledElements/Wrappers/GeneralWrapper'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@components/ui/tabs'
import { getUriWithOrg } from '@services/config/config'
import { useAufgabe, useKursAenderung, useKursseite } from '@/hooks/queries/useKursseite'
import { fokusRetten, useFokusRetter } from '@/hooks/queries/useVerwaltung'
import {
  FACH_TEXT, fachSetzen, fehlerCode, KONFLIKT_ANDERSWO, KURS_FEHLT, NICHT_IN_WERKSTATT, WERKSTATT_WEG, zurueckholen,
  type Fach, type Kursstand,
} from '@/services/learning/werkstatt'

import { hauptKnopf, LadeFehler, Leer } from '../KursZustaende'
import { Hinweis } from '../verwaltung/bausteine'
import Aufbau from './Aufbau'
import AufgabeAnsicht from './AufgabeAnsicht'
import FachWahl from './FachWahl'
import Uebernahme from './Uebernahme'

const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i

/** The page of one course in the administration. `courseuuid` comes from the address, without its `course_`. */
export default function KursSeite({ orgslug, courseuuid }: { orgslug: string; courseuuid: string }) {
  return (
    <GeneralWrapperStyled>
      {UUID.test(courseuuid) ? <Kurs courseuuid={courseuuid} orgslug={orgslug} /> : <KursFehlt orgslug={orgslug} />}
    </GeneralWrapperStyled>
  )
}

function KursFehlt({ orgslug }: { orgslug: string }) {
  return (
    <Leer titel={KURS_FEHLT}>
      <Link className={hauptKnopf} href={getUriWithOrg(orgslug, '/verwaltung')}>Zur Verwaltung</Link>
    </Leer>
  )
}

function Kurs({ orgslug, courseuuid }: { orgslug: string; courseuuid: string }) {
  const courseUuid = `course_${courseuuid}`
  const { zustand, laedt, neuLaden } = useKursseite(courseUuid)
  const { adresse } = useAuswahl()
  // From then on there is no way back to the preview, even if the course cannot be loaded at once.
  const [uebernommen, setUebernommen] = useState(false)
  // Sent, but perhaps without an answer: if the course is in the Werkstatt after that, it worked.
  const [gesendet, setGesendet] = useState(false)
  const nachUebernahme = useCallback(() => {
    setUebernommen(true)
    neuLaden()
  }, [neuLaden])

  switch (zustand.art) {
    case 'laden':
      return <p className="py-4 text-sm text-gray-600" role="status">Kurs wird geladen …</p>
    case 'abgemeldet':
      return (
        <Leer titel="Bitte melden Sie sich an, um den Kurs zu öffnen.">
          <a className={hauptKnopf} href={`/login?next=${encodeURIComponent(`/verwaltung/kurse/${courseuuid}${adresse}`)}`}>Zur Anmeldung</a>
        </Leer>
      )
    case 'unbekannt':
      return <KursFehlt orgslug={orgslug} />
    case 'fehler':
      return <LadeFehler onNeuLaden={neuLaden} text={zustand.text} />
    case 'bereit': {
      const { kurs, stand } = zustand.daten
      const fehlt = uebernommen && !stand && !laedt
      const fehler = zustand.fehler ?? (fehlt ? WERKSTATT_WEG : null)
      return (
        <div className="flex flex-col gap-4">
          {fehler ? <LadeFehler onNeuLaden={neuLaden} text={fehler} /> : null}
          <p className="text-sm text-gray-600 empty:sr-only" role="status">
            {(uebernommen || gesendet) && stand ? 'Der Kurs liegt jetzt in der Werkstatt.' : ''}
            {uebernommen && !stand && !fehler ? 'Kurs wird geladen …' : ''}
          </p>
          {stand ? (
            <Werkstatt courseUuid={courseUuid} darfAendern={kurs.darf_aendern} ebenUebernommen={uebernommen || gesendet} stand={stand} />
          ) : null}
          {!stand && !kurs.darf_aendern ? <Leer titel={NICHT_IN_WERKSTATT} /> : null}
          {!stand && kurs.darf_aendern && !uebernommen ? (
            <Uebernahme
              courseUuid={courseUuid}
              onGesendet={() => setGesendet(true)}
              onUebernommen={nachUebernahme}
              orgslug={orgslug}
              titel={kurs.titel}
            />
          ) : null}
        </div>
      )
    }
  }
}

/** The choice as the address holds it, so that reloading and going back keep it. `fassung` null: the newest. */
function useAuswahl() {
  const suche = useSearchParams()
  const task = suche?.get('aufgabe') ?? ''
  const nummer = suche?.get('fassung') ?? ''
  const taskId = UUID.test(task) ? task.toLowerCase() : null
  const fassung = taskId && /^[1-9]\d{0,8}$/.test(nummer) ? Number(nummer) : null

  function waehlen(naechste: string, welche: number | null = null) {
    if (naechste === taskId && welche === fassung) return
    const neu = new URLSearchParams(suche?.toString())
    neu.set('aufgabe', naechste)
    if (welche === null) neu.delete('fassung')
    else neu.set('fassung', String(welche))
    // Next follows this without asking its server for the page again.
    window.history.pushState(null, '', `?${neu.toString()}`)
  }
  const adresse = taskId ? `?aufgabe=${taskId}${fassung ? `&fassung=${fassung}` : ''}` : ''
  return { taskId, fassung, adresse, waehlen }
}

type Reiter = 'aufbau' | 'aufgabe'
const reiterKnopf =
  'min-h-11 flex-1 px-3 text-gray-600 focus-visible:ring-[#0E6B5C] data-[state=active]:bg-white data-[state=active]:text-gray-900'
/** Side by side on a wide page, where the tabs are gone; else one at a time. */
const flaeche = 'mt-0 min-w-0 max-lg:data-[state=inactive]:hidden'

/** What is being changed. `neueste`: the newest version the person knew of when asking for it. */
type Aenderung =
  | { art: 'fassung' | 'geloeschte'; taskId: string; nummer: number | null; neueste: number | null }
  | { art: 'fach'; fach: Fach }

function Werkstatt({ courseUuid, stand, darfAendern, ebenUebernommen }: {
  courseUuid: string
  stand: Kursstand
  darfAendern: boolean
  ebenUebernommen: boolean
}) {
  const auswahl = useAuswahl()
  const aufgaben = stand.kapitel.flatMap((kapitel) => kapitel.aufgaben)
  const taskId = auswahl.taskId ?? aufgaben[0]?.task_id ?? null
  const zeile = aufgaben.find((aufgabe) => aufgabe.task_id === taskId)
  const { zustand, neuLaden } = useAufgabe(
    courseUuid, taskId, auswahl.fassung, stand.fach, [zeile?.fassung, zeile?.zustand, stand.quellen_bereit].join(),
  )

  // The tab follows the address: with a task in it the task, and going back leads to the outline again.
  const [reiter, setReiter] = useState<Reiter>(auswahl.taskId ? 'aufgabe' : 'aufbau')
  const [zuletzt, setZuletzt] = useState(auswahl.taskId)
  if (auswahl.taskId !== zuletzt) {
    setZuletzt(auswahl.taskId)
    setReiter(auswahl.taskId ? 'aufgabe' : 'aufbau')
  }
  const leiste = useRef<HTMLDivElement>(null)
  const aufgabeReiter = useRef<HTMLButtonElement>(null)
  const kursKopf = useRef<HTMLHeadingElement>(null)
  const aufgabeKopf = useRef<HTMLHeadingElement>(null)
  const nachherRetten = useFokusRetter()
  // The button that took the course over went with its page.
  useEffect(() => { if (ebenUebernommen) fokusRetten(kursKopf.current) }, [ebenUebernommen])

  const {
    aendern, laeuft, fehler, fehlerLeeren, standLaden, standJetzt, standEintragen, fassungenVergessen,
  } = useKursAenderung<Aenderung>(courseUuid)
  const [meldung, setMeldung] = useState<{ taskId: string; text: string } | null>(null)
  // A change may take a minute: what counts then is the choice of that moment.
  const jetzt = useRef(auswahl)
  useEffect(() => { jetzt.current = auswahl })

  /** Brings back a version or a deleted task and shows it, unless something else has been chosen meanwhile. */
  async function zurueck(was: Extract<Aenderung, { taskId: string }>, knopf?: HTMLElement) {
    const { taskId: ziel, nummer, neueste, art } = was
    const vorher = jetzt.current
    setMeldung(null)
    const ergebnis = await aendern(was, async (zugang) => {
      const neu = await zurueckholen(courseUuid, ziel, nummer, neueste, zugang)
      await standLaden()
      return neu
    })
    if (!ergebnis) return
    const gelungen = 'wert' in ergebnis
    const code = gelungen ? null : fehlerCode(ergebnis.grund)
    fassungenVergessen(ziel)
    if (gelungen) {
      const text = art === 'fassung' && ergebnis.wert !== null
        ? `Fassung ${nummer} ist jetzt die neue Fassung ${ergebnis.wert}.` : 'Die Aufgabe ist wieder da.'
      setMeldung({ taskId: ziel, text })
    }
    const unveraendert = jetzt.current.taskId === vorher.taskId && jetzt.current.fassung === vorher.fassung
    const hin = gelungen || (art === 'fassung' && (code === 'konflikt' || code === 'fassung_unbekannt'))
    if (hin && unveraendert) {
      jetzt.current.waehlen(ziel)
      setReiter('aufgabe')
    }
    if (art === 'geloeschte') {
      // Its button goes when somebody else was faster, too.
      const nochDa = standJetzt()?.geloescht.some((aufgabe) => aufgabe.task_id === ziel)
      nachherRetten(() => (
        gelungen && unveraendert ? aufgabeKopf.current : nochDa && knopf?.isConnected ? knopf : kursKopf.current
      ), knopf ?? kursKopf.current ?? undefined)
    }
  }

  async function fachWechseln(fach: Fach): Promise<boolean> {
    const ergebnis = await aendern({ art: 'fach', fach }, async (zugang) => {
      await standEintragen(await fachSetzen(courseUuid, fach, zugang))
    })
    return ergebnis !== null && 'wert' in ergebnis
  }

  function zeigen(naechste: string, fassung: number | null = null) {
    // What is about another task waits there until it has been seen.
    if (meldung?.taskId === taskId) setMeldung(null)
    if (fehler && 'taskId' in fehler.was && (fehler.was.art === 'geloeschte' || fehler.was.taskId === taskId)) fehlerLeeren()
    auswahl.waehlen(naechste, fassung)
  }

  function waehlen(naechste: string) {
    zeigen(naechste)
    // On a narrow page the task takes the place of the outline: focus opens its tab, and the keyboard goes on there.
    if (leiste.current && getComputedStyle(leiste.current).display !== 'none') aufgabeReiter.current?.focus()
  }

  function nochmal() {
    if (!fehler || fehler.was.art === 'fach') return
    // The message goes, and its button with it.
    const kopf = fehler.was.art === 'fassung' ? aufgabeKopf : kursKopf
    kopf.current?.focus()
    void zurueck(fehler.was)
  }

  const gesperrt = laeuft !== null
  // The outline may know before the task itself has been asked again.
  const geloescht = stand.geloescht.some((aufgabe) => aufgabe.task_id === taskId)
  const fassungsFehler = fehler?.was.art === 'fassung' && fehler.was.taskId === taskId && !geloescht ? {
    grund: fehler.grund,
    // Going back in the browser may lead away from the newest version again.
    text: fehlerCode(fehler.grund) === 'konflikt' && auswahl.fassung !== null ? KONFLIKT_ANDERSWO : undefined,
    onNochmal: nochmal,
  } : null
  const aufbau = (
    <Aufbau
      geloeschte={{
        gesperrt,
        laeuft: laeuft?.art === 'geloeschte' ? laeuft.taskId : null,
        fehler: fehler?.was.art === 'geloeschte' ? { grund: fehler.grund, onNochmal: nochmal } : null,
        onZurueck: darfAendern ? ({ task_id, fassung }, knopf) => {
          void zurueck({ art: 'geloeschte', taskId: task_id, nummer: fassung, neueste: fassung }, knopf)
        } : null,
      }}
      gewaehlt={taskId}
      onWaehlen={waehlen}
      stand={stand}
    />
  )
  // Without the tab stop Radix gives each panel: on a wide page they would be two empty ones.
  const teil = { forceMount: true, tabIndex: undefined } as const
  return (
    <>
      <header className="min-w-0">
        <h1 className="text-2xl font-extrabold tracking-tight [overflow-wrap:anywhere] focus:outline-none" dir="auto" ref={kursKopf} tabIndex={-1}>
          {stand.titel}
        </h1>
        <p className="text-sm text-gray-600">
          {darfAendern ? null : `${FACH_TEXT[stand.fach]} · `}{aufgaben.length} {aufgaben.length === 1 ? 'Aufgabe' : 'Aufgaben'}
        </p>
        <p className="sr-only" role="status">{gesperrt ? 'Wird geprüft …' : ''}</p>
        {darfAendern ? (
          <div className="mt-2">
            <FachWahl
              fach={stand.fach}
              fehler={fehler?.was.art === 'fach' ? { fach: fehler.was.fach, grund: fehler.grund } : null}
              gesperrt={gesperrt}
              kopf={kursKopf}
              laeuft={laeuft?.art === 'fach'}
              onWechseln={fachWechseln}
            />
          </div>
        ) : null}
      </header>
      {stand.quellen_bereit ? null : (
        <Hinweis text="Die Quellen dieses Kurses sind gerade nicht lesbar. Einige Prüfungen fehlen deshalb." />
      )}
      {taskId === null ? aufbau : (
        <Tabs onValueChange={(wert) => setReiter(wert === 'aufgabe' ? 'aufgabe' : 'aufbau')} value={reiter}>
          <TabsList aria-label="Teile der Kursseite" className="mb-4 flex h-auto w-full items-stretch bg-gray-100 lg:hidden" ref={leiste}>
            <TabsTrigger className={reiterKnopf} value="aufbau">Aufbau</TabsTrigger>
            <TabsTrigger className={reiterKnopf} ref={aufgabeReiter} value="aufgabe">Aufgabe</TabsTrigger>
          </TabsList>
          <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
            <TabsContent className={`${flaeche} lg:sticky lg:top-20`} {...teil} value="aufbau">
              {aufbau}
            </TabsContent>
            <TabsContent className={flaeche} {...teil} value="aufgabe">
              <AufgabeAnsicht
                fach={stand.fach}
                fassung={auswahl.fassung}
                kopf={aufgabeKopf}
                onFassung={(fassung) => { if (taskId !== null) zeigen(taskId, fassung) }}
                onNeuLaden={neuLaden}
                zeile={zeile}
                zurueck={{
                  gesperrt,
                  laeuft: laeuft?.art === 'fassung' && laeuft.taskId === taskId,
                  fehler: fassungsFehler,
                  meldung: meldung?.taskId === taskId ? meldung.text : '',
                  onZurueck: darfAendern && taskId !== null && !geloescht
                    ? (nummer, neueste) => { void zurueck({ art: 'fassung', taskId, nummer, neueste }) } : null,
                }}
                zustand={zustand}
              />
            </TabsContent>
          </div>
        </Tabs>
      )}
    </>
  )
}

'use client'

import Link from 'next/link'
import { useId, useRef, useState } from 'react'
import { getUriWithOrg } from '@services/config/config'
import { fokusRetten, useAenderungen, useVerwaltungsliste } from '@/hooks/queries/useVerwaltung'
import {
  SICHT_OFFEN, SICHT_TEXT, sichtbarkeitSetzen, type Person, type Sichtbarkeit, type VerwaltungsKurs,
} from '@/services/learning/verwaltung'

import { hauptKnopf, nebenKnopf } from '../KursZustaende'
import { beschriftung, feld, Hinweis, karte, ListenStand, Rueckfrage } from './bausteine'

/**
 * The courses of a provider: who sees each, who leads it, and the way into its editor. `orgslug` is that
 * of the provider shown, which need not be the one whose pages are open.
 */
export default function KurseBereich({ orgId, orgslug, demo }: { orgId: number; orgslug: string; demo: boolean }) {
  const kurse = useVerwaltungsliste('kurse', orgId)
  const personen = useVerwaltungsliste('personen', orgId)

  return (
    <section aria-labelledby="verwaltung-kurse" className={`${karte} flex flex-col gap-3`}>
      <h2 className="text-lg font-bold tracking-tight" id="verwaltung-kurse">Kurse</h2>
      {demo ? null : (
        <p className="text-sm text-gray-600">
          „{SICHT_TEXT.alle}“ heißt: Jede angemeldete Person sieht den Kurs, auch Kunden mit Konto, sobald er veröffentlicht ist.
        </p>
      )}
      <ListenStand fehler={kurse.fehler} laden="Kurse werden geladen …" liste={kurse.liste} neuLaden={kurse.neuLaden} />
      {kurse.liste?.length === 0 ? <p className="text-sm text-gray-600">Noch keine Kurse bei diesem Anbieter.</p> : null}
      {kurse.liste?.length ? (
        <ul className="flex flex-col divide-y divide-gray-100">
          {kurse.liste.map((kurs) => (
            <KursZeile
              besuche={besucheText(kurs, personen.liste)}
              demo={demo}
              key={kurs.course_uuid}
              kurs={kurs}
              orgId={orgId}
              orgslug={orgslug}
            />
          ))}
        </ul>
      ) : null}
    </section>
  )
}

/**
 * Who visits the course; null while the people are unknown or there is nobody. Guests come once: to Root
 * among the people, without a role, and to everybody else as `weitere_besuche`.
 */
function besucheText(kurs: VerwaltungsKurs, personen: Person[] | null): string | null {
  if (!personen) return null
  const besuchende = personen.filter((person) => person.besucht.some((besuch) => besuch.course_uuid === kurs.course_uuid))
  const eigene = besuchende.filter((person) => person.rolle !== null).length
  const weitere = besuchende.length - eigene + kurs.weitere_besuche
  if (eigene + weitere === 0) return null
  return `${eigene} ${eigene === 1 ? 'Person' : 'Personen'}${weitere ? ` und ${weitere} weitere aus anderen Organisationen` : ''}`
}

function KursZeile({ kurs, besuche, demo, orgId, orgslug }: {
  kurs: VerwaltungsKurs
  besuche: string | null
  demo: boolean
  orgId: number
  orgslug: string
}) {
  const id = useId()
  const offen = ohneAnmeldung(kurs)
  const editor = getUriWithOrg(orgslug, `/dash/courses/course/${kurs.course_uuid.replace(/^course_/, '')}/content`)

  return (
    <li className="grid gap-3 py-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,24rem)] lg:gap-6">
      <div className="flex min-w-0 flex-col gap-1 text-sm text-gray-600">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="min-w-0 break-words text-base font-semibold text-gray-900" dir="auto" id={`${id}-titel`}>{kurs.titel}</h3>
          <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${kurs.veroeffentlicht ? 'bg-[#E8F2EF] text-[#0E6B5C]' : 'bg-gray-100 text-gray-600'}`}>
            {kurs.veroeffentlicht ? 'Veröffentlicht' : 'Entwurf'}
          </span>
        </div>
        <p className="break-words">
          {kurs.leitung.length ? `Leitung: ${kurs.leitung.map((person) => person.anzeigename).join(', ')}` : 'Noch keine Kursleitung'}
        </p>
        {kurs.kundengruppen.length ? <p className="break-words">Kundengruppen: {kurs.kundengruppen.join(', ')}</p> : null}
        {besuche ? <p>Besucht: {besuche}</p> : null}
      </div>
      <div className="flex min-w-0 flex-col gap-3">
        {kurs.darf_einstellen ? <SichtWahl demo={demo} id={id} kurs={kurs} orgId={orgId} /> : (
          <div className="text-sm text-gray-600">
            <p>Sichtbar für: {kurs.sichtbarkeit === null ? SICHT_OFFEN : SICHT_TEXT[kurs.sichtbarkeit]}</p>
            {offen ? <p>{offen}</p> : null}
          </div>
        )}
        {kurs.darf_bearbeiten ? (
          <div className="flex flex-col gap-2">
            <div>
              <Link
                aria-describedby={kurs.aus_werkstatt ? `${id}-titel ${id}-werkstatt` : `${id}-titel`}
                className={nebenKnopf}
                href={editor}
                prefetch={false}
              >
                Bearbeiten
              </Link>
            </div>
            {kurs.aus_werkstatt ? (
              <p className="text-sm text-gray-600" id={`${id}-werkstatt`}>
                Änderungen im Editor werden bei der nächsten Freigabe aus der Werkstatt überschrieben.
              </p>
            ) : null}
          </div>
        ) : null}
      </div>
    </li>
  )
}

/** What a course that needs no signing in says about itself; undefined for every other one. */
function ohneAnmeldung(kurs: VerwaltungsKurs): string | undefined {
  if (kurs.ohne_anmeldung) return 'Auch ohne Anmeldung lesbar'
  return kurs.spaeter_ohne_anmeldung ? 'Nach dem Veröffentlichen auch ohne Anmeldung lesbar' : undefined
}

/** `sicht` is what is saved on „ja“, whatever a fresh list shows by then. */
interface Frage { sicht: Sichtbarkeit; titel: string; text: string; ja: string }
const ANMELDUNG_VERLANGEN: Frage = {
  sicht: 'bestimmte',
  titel: 'Nur bestimmte Personen?',
  text: 'Dieser Kurs ist heute auch ohne Anmeldung lesbar. Danach sehen ihn nur noch bestimmte Personen.',
  ja: SICHT_TEXT.bestimmte,
}
const ANMELDUNG_VERLANGEN_ENTWURF: Frage = {
  ...ANMELDUNG_VERLANGEN,
  text: 'Dieser Kurs wäre nach dem Veröffentlichen auch ohne Anmeldung lesbar. Mit dieser Einstellung sehen ihn auch dann nur bestimmte Personen.',
}
const fuerAlle = (text: string): Frage => ({ sicht: 'alle', titel: 'Für alle öffnen?', text, ja: 'Für alle öffnen' })

/**
 * Saved with a button of its own: arrow keys on a closed list change its value at once, and that
 * alone must not open a course to everybody.
 */
function SichtWahl({ kurs, demo, orgId, id }: { kurs: VerwaltungsKurs; demo: boolean; orgId: number; id: string }) {
  const liste = useRef<HTMLSelectElement>(null)
  const [wahl, setWahl] = useState<Sichtbarkeit | null>(null)
  const [frage, setFrage] = useState(ANMELDUNG_VERLANGEN)
  const [fragt, setFragt] = useState(false)
  const { aendern, kursEintragen, laeuft, fehler } = useAenderungen(orgId)
  const gewaehlt = wahl ?? kurs.sichtbarkeit
  const geaendert = gewaehlt !== kurs.sichtbarkeit
  // Then „bestimmte“ is not true yet, even if it has been chosen before.
  const offen = ohneAnmeldung(kurs)
  const verlangtAnmeldung = gewaehlt === 'bestimmte' && offen !== undefined

  function fragen(naechste: Frage) {
    setFrage(naechste)
    setFragt(true)
  }

  async function speichern(sicht: Sichtbarkeit, bestaetigt: boolean) {
    setFragt(false)
    const gesetzt = await aendern('sicht', ['kurse'], async (zugang) => {
      const rueckfrage = await sichtbarkeitSetzen(kurs.course_uuid, sicht, bestaetigt, zugang)
      if (rueckfrage !== null) {
        fragen(fuerAlle(rueckfrage))
        return false
      }
      kursEintragen(kurs.course_uuid, sicht === 'bestimmte'
        ? { sichtbarkeit: sicht, ohne_anmeldung: false, spaeter_ohne_anmeldung: false } : { sichtbarkeit: sicht })
      return true
    })
    if (!gesetzt) return
    setWahl(null)
    fokusRetten(liste.current)
  }

  function speichernOderFragen() {
    if (verlangtAnmeldung) fragen(kurs.ohne_anmeldung ? ANMELDUNG_VERLANGEN : ANMELDUNG_VERLANGEN_ENTWURF)
    else if (gewaehlt !== null) void speichern(gewaehlt, false)
  }

  function verwerfen() {
    setFragt(false)
    setWahl(null)
    liste.current?.focus()
  }

  return (
    <div className="flex flex-col gap-2">
      <label className={beschriftung}>
        Sichtbar für
        <select
          aria-describedby={offen ? `${id}-titel ${id}-offen` : `${id}-titel`}
          className={`${feld} mt-1`}
          disabled={laeuft('sicht')}
          onChange={(event) => setWahl(event.target.value === 'alle' ? 'alle' : 'bestimmte')}
          ref={liste}
          value={gewaehlt ?? ''}
        >
          {kurs.sichtbarkeit === null ? <option disabled value="">{SICHT_OFFEN}</option> : null}
          {demo && gewaehlt !== 'alle' ? null : <option value="alle">{SICHT_TEXT.alle}</option>}
          <option value="bestimmte">{SICHT_TEXT.bestimmte}</option>
        </select>
      </label>
      {offen ? <p className="text-sm text-gray-600" id={`${id}-offen`}>{offen}</p> : null}
      {geaendert || verlangtAnmeldung ? (
        <div className="flex flex-wrap gap-2">
          <button aria-describedby={`${id}-titel`} className={hauptKnopf} disabled={laeuft('sicht')} onClick={speichernOderFragen} type="button">
            Speichern
          </button>
          {geaendert ? <button className={nebenKnopf} disabled={laeuft('sicht')} onClick={verwerfen} type="button">Abbrechen</button> : null}
        </div>
      ) : null}
      <Hinweis text={fehler.sicht} />
      <Rueckfrage
        danach={liste}
        ja={frage.ja}
        offen={fragt}
        onAbbrechen={verwerfen}
        onJa={() => { void speichern(frage.sicht, true) }}
        text={frage.text}
        titel={frage.titel}
      />
    </div>
  )
}

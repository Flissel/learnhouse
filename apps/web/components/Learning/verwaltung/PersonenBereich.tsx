'use client'

import { useId, useRef, useState, type FormEvent } from 'react'
import { ChevronDown, Search } from 'lucide-react'
import { searchMatches } from '@/lib/search/normalize'
import { fokusRetten, useAenderungen, useVerwaltungsliste } from '@/hooks/queries/useVerwaltung'
import {
  leitungGeben, leitungNehmen, personEntfernen, type Person, type Rolle, type VerwaltungsKurs,
} from '@/services/learning/verwaltung'

import { hauptKnopf, LadeFehler, nebenKnopf } from '../KursZustaende'
import { beschriftung, BITTE_WAEHLEN, datum, feld, Hinweis, karte, kursAuswahl, ListenStand, Rueckfrage } from './bausteine'

const ROLLEN_LABEL: Record<Rolle, string> = {
  root: 'Root',
  admin: 'Admin',
  kursleiter: 'Kursleiter (Anbieter)',
  teilnehmend: 'Teilnehmend',
}

/** From this many people on there is a search. */
const SUCHE_AB = 10

const KEINE_KURSE: VerwaltungsKurs[] = []

/** The people of a provider: which courses each leads and visits. `rolle` is that of the person looking. */
export default function PersonenBereich({ orgId, rolle }: { orgId: number; rolle: Rolle }) {
  const personen = useVerwaltungsliste('personen', orgId)
  const kurse = useVerwaltungsliste('kurse', orgId)
  const [suche, setSuche] = useState('')
  const ueberschrift = useRef<HTMLHeadingElement>(null)

  const alle = personen.liste ?? []
  const treffer = alle.filter((person) => searchMatches(person.anzeigename, suche))
  const mitSuche = alle.length >= SUCHE_AB || suche !== ''

  return (
    <section aria-labelledby="verwaltung-personen" className={`${karte} flex flex-col gap-3`}>
      <h2 className="text-lg font-bold tracking-tight focus:outline-none" id="verwaltung-personen" ref={ueberschrift} tabIndex={-1}>Personen</h2>
      <ListenStand fehler={personen.fehler} laden="Personen werden geladen …" liste={personen.liste} neuLaden={personen.neuLaden} />
      {/* Without the courses nobody can be given one; the people are fine. */}
      {personen.liste && !personen.fehler && kurse.fehler ? <LadeFehler onNeuLaden={kurse.neuLaden} text={kurse.fehler} /> : null}
      {mitSuche ? (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <div className="relative w-full sm:w-80">
            <Search aria-hidden="true" className="absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
            <input
              aria-label="Personen suchen"
              className={`${feld} ps-10`}
              onChange={(event) => setSuche(event.target.value)}
              placeholder="Personen suchen …"
              type="search"
              value={suche}
            />
          </div>
          <p className="text-sm text-gray-600" role="status">{suche.trim() ? `${treffer.length} von ${alle.length} Personen` : ''}</p>
        </div>
      ) : null}
      {personen.liste && alle.length === 0 ? <p className="text-sm text-gray-600">Noch keine Personen bei diesem Anbieter.</p> : null}
      {alle.length > 0 && treffer.length === 0 ? <p className="text-sm text-gray-600">Keine Person gefunden.</p> : null}
      {treffer.length ? (
        <ul className="flex flex-col divide-y divide-gray-100">
          {treffer.map((person) => (
            <PersonZeile
              darfEntfernen={rolle !== 'teilnehmend' && person.rolle !== null}
              key={person.user_id}
              kurse={person.rolle === null ? KEINE_KURSE : kurse.liste ?? KEINE_KURSE}
              onEntfernt={() => fokusRetten(ueberschrift.current)}
              orgId={orgId}
              person={person}
            />
          ))}
        </ul>
      ) : null}
    </section>
  )
}

function PersonZeile({ person, kurse, darfEntfernen, orgId, onEntfernt }: {
  person: Person
  kurse: VerwaltungsKurs[]
  darfEntfernen: boolean
  orgId: number
  onEntfernt: () => void
}) {
  const id = useId()
  const zeile = useRef<HTMLButtonElement>(null)
  const [offen, setOffen] = useState(false)
  const [weist, setWeist] = useState(false)
  const [kursWahl, setKursWahl] = useState<string | null>(null)
  const [fragt, setFragt] = useState(false)
  const { aendern, laeuft, fehler } = useAenderungen(orgId)

  const geleitet = new Set(person.leitet.map((kurs) => kurs.course_uuid))
  const vergebbar = kurse.filter((kurs) => kurs.darf_leitung)
  const zuweisbar = vergebbar.filter((kurs) => !geleitet.has(kurs.course_uuid))
  const kursUuid = kursAuswahl(zuweisbar, kursWahl)

  function zuweisenBeginnen() {
    setKursWahl(kursAuswahl(zuweisbar, null))
    setWeist(true)
  }

  async function zuweisen(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!kursUuid) return
    if (await aendern('zuweisen', ['personen', 'kurse'], (zugang) => leitungGeben(kursUuid, person.user_id, zugang))) {
      setWeist(false)
      fokusRetten(zeile.current)
    }
  }

  async function entziehen(courseUuid: string) {
    if (await aendern(courseUuid, ['personen', 'kurse'], (zugang) => leitungNehmen(courseUuid, person.user_id, zugang))) {
      fokusRetten(zeile.current)
    }
  }

  async function entfernen() {
    setFragt(false)
    if (await aendern('entfernen', ['personen', 'kurse', 'links'], (zugang) => personEntfernen(person.user_id, orgId, zugang))) {
      onEntfernt()
    }
  }

  return (
    <li>
      <h3>
        <button
          aria-controls={`${id}-kurse`}
          aria-expanded={offen}
          className="flex min-h-14 w-full items-center gap-3 rounded-lg py-3 text-start hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0E6B5C]"
          onClick={() => setOffen(!offen)}
          ref={zeile}
          type="button"
        >
          <span className="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-4 gap-y-1">
            <span className="min-w-0 flex-1 basis-44">
              <span className="block break-words font-semibold text-gray-900" id={`${id}-name`}>{person.anzeigename}</span>
              <span className="block break-words text-sm text-gray-600">
                {person.rolle === null ? 'Nicht Mitglied' : ROLLEN_LABEL[person.rolle]}
                {person.gruppen.length ? ` · ${person.gruppen.join(', ')}` : ''}
              </span>
            </span>
            <span className="flex gap-4 text-sm text-gray-600">
              <span className="whitespace-nowrap">leitet {person.leitet.length}</span>
              <span className="whitespace-nowrap">besucht {person.besucht.length}</span>
            </span>
          </span>
          <ChevronDown aria-hidden="true" className={`shrink-0 text-gray-400 transition-transform ${offen ? 'rotate-180' : ''}`} size={18} />
        </button>
      </h3>
      <div className="pb-4 sm:ps-4" hidden={!offen} id={`${id}-kurse`}>
        {offen ? (
          <div className="flex flex-col gap-4 rounded-lg bg-gray-50 p-3 sm:p-4">
            <div className="flex flex-col gap-2">
              <h4 className="text-sm font-semibold text-gray-700">Leitet</h4>
              {person.leitet.length ? (
                <ul className="flex flex-col gap-2">
                  {person.leitet.map((kurs) => (
                    <li className="flex flex-col gap-2" key={kurs.course_uuid}>
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="min-w-0 break-words text-sm text-gray-900" id={`${id}-${kurs.course_uuid}`}>{kurs.titel}</span>
                        {vergebbar.some((eintrag) => eintrag.course_uuid === kurs.course_uuid) ? (
                          <button
                            aria-describedby={`${id}-${kurs.course_uuid}`}
                            className={nebenKnopf}
                            disabled={laeuft(kurs.course_uuid)}
                            onClick={() => { void entziehen(kurs.course_uuid) }}
                            type="button"
                          >
                            Leitung entziehen
                          </button>
                        ) : null}
                      </div>
                      <Hinweis text={fehler[kurs.course_uuid]} />
                    </li>
                  ))}
                </ul>
              ) : <p className="text-sm text-gray-600">Keinen Kurs</p>}
              {zuweisbar.length && !weist ? (
                <div>
                  <button aria-describedby={`${id}-name`} className={nebenKnopf} onClick={zuweisenBeginnen} type="button">Kurs zuweisen</button>
                </div>
              ) : null}
              {zuweisbar.length && weist ? (
                <form className="flex flex-wrap items-end gap-2" onSubmit={(event) => { void zuweisen(event) }}>
                  <label className={`${beschriftung} flex-1 basis-52`}>
                    Kurs
                    <select autoFocus className={`${feld} mt-1`} onChange={(event) => setKursWahl(event.target.value)} value={kursUuid}>
                      {kursUuid ? null : <option disabled value="">{BITTE_WAEHLEN}</option>}
                      {zuweisbar.map((kurs) => <option key={kurs.course_uuid} value={kurs.course_uuid}>{kurs.titel}</option>)}
                    </select>
                  </label>
                  <button className={hauptKnopf} disabled={laeuft('zuweisen') || !kursUuid} type="submit">Zuweisen</button>
                  <button className={nebenKnopf} onClick={() => { setWeist(false); zeile.current?.focus() }} type="button">Abbrechen</button>
                </form>
              ) : null}
              <Hinweis text={fehler.zuweisen} />
            </div>

            <div className="flex flex-col gap-2">
              <h4 className="text-sm font-semibold text-gray-700">Besucht</h4>
              {person.besucht.length ? (
                <ul className="flex flex-col gap-1">
                  {person.besucht.map((kurs) => (
                    <li className="flex flex-wrap justify-between gap-x-4 text-sm" key={kurs.course_uuid}>
                      <span className="min-w-0 break-words text-gray-900">{kurs.titel}</span>
                      {datum(kurs.begonnen_am) ? <span className="text-gray-600">begonnen am {datum(kurs.begonnen_am)}</span> : null}
                    </li>
                  ))}
                </ul>
              ) : <p className="text-sm text-gray-600">Keinen Kurs</p>}
            </div>

            {darfEntfernen ? (
              <div className="flex flex-col gap-2 border-t border-gray-200 pt-3">
                <div>
                  <button aria-describedby={`${id}-name`} className={nebenKnopf} disabled={laeuft('entfernen')} onClick={() => setFragt(true)} type="button">
                    Entfernen
                  </button>
                </div>
                <Hinweis text={fehler.entfernen} />
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
      <Rueckfrage
        ja="Entfernen"
        offen={fragt}
        onAbbrechen={() => setFragt(false)}
        onJa={() => { void entfernen() }}
        text={`${person.anzeigename} verliert den Zugang zu diesem Anbieter, dazu alle Plätze in Gruppen und jede Kursleitung dort. Bei einer neuen Einladung kommt beides nicht von selbst zurück. Lernstand und Mappen bleiben erhalten.`}
        titel="Person entfernen?"
      />
    </li>
  )
}

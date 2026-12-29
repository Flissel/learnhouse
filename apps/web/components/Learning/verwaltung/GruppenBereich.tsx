'use client'

import { useEffect, useState, type FormEvent } from 'react'
import { Check, Copy } from 'lucide-react'
import { useAenderungen, useVerwaltungsliste } from '@/hooks/queries/useVerwaltung'
import {
  belegungText,
  gruppeAnlegen,
  gruppeSchliessen,
  kursleiterLinkErzeugen,
  linkZurueckziehen,
  type AktiverLink,
  type GruppeErzeugt,
  type LinkErzeugt,
  type Rolle,
  type VerwaltbarerKurs,
} from '@/services/learning/verwaltung'

import { hauptKnopf, nebenKnopf } from '../KursZustaende'
import { beschriftung, BITTE_WAEHLEN, datum, feld, Hinweis, karte, kursAuswahl, ListenStand } from './bausteine'

/** A freshly created link: shown once, copied by hand or with the button, kept nowhere. */
export function LinkAnzeige({ url, laeuftAb }: { url: string; laeuftAb?: string | null }) {
  const [kopiert, setKopiert] = useState<'nein' | 'ja' | 'fehler'>('nein')

  async function kopieren() {
    try {
      await navigator.clipboard.writeText(url)
      setKopiert('ja')
    } catch {
      setKopiert('fehler')
    }
  }

  return (
    <div className="flex flex-col gap-2 rounded-lg bg-[#E8F2EF] p-3">
      <label className="text-xs font-bold uppercase tracking-wide text-[#0E6B5C]">
        Einladungslink
        <input
          className={`${feld} mt-1 font-mono text-sm normal-case tracking-normal text-gray-900`}
          onFocus={(event) => event.currentTarget.select()}
          readOnly
          type="text"
          value={url}
        />
      </label>
      <div className="flex flex-wrap items-center gap-3">
        <button className={nebenKnopf} onClick={() => { void kopieren() }} type="button">
          {kopiert === 'ja' ? <Check aria-hidden="true" size={16} /> : <Copy aria-hidden="true" size={16} />}
          {kopiert === 'ja' ? 'Kopiert' : 'Kopieren'}
        </button>
        {laeuftAb ? <span className="text-sm text-gray-600">Gültig bis {datum(laeuftAb)}</span> : null}
        <span aria-live="polite" className="text-sm text-amber-800">
          {kopiert === 'fehler' ? 'Kopieren hat nicht geklappt. Bitte markieren und von Hand kopieren.' : ''}
        </span>
      </div>
    </div>
  )
}

function linkBeschreibung(link: AktiverLink): string {
  if (link.gruppe_id !== null) return `Gruppe „${link.gruppe ?? ''}“`
  if (link.art === 'kursleiter') return 'Kursleiter-Link'
  if (link.art === 'admin') return 'Admin-Link'
  return 'Einladungslink'
}

/**
 * Learning groups and invitation links. `kurse` are those groups may be created for, `rolle` is that
 * of the person looking: whoever only leads a course manages its groups and invites nobody else.
 * `onErzeugen` hears whether a link that is shown only once is on its way.
 */
export default function GruppenBereich({ orgId, kurse, rolle, onErzeugen }: {
  orgId: number
  kurse: VerwaltbarerKurs[]
  rolle: Rolle
  onErzeugen?: (_laeuft: boolean) => void
}) {
  const links = useVerwaltungsliste('links', orgId)
  const { aendern, laeuft, fehler } = useAenderungen(orgId)
  const erzeugt = laeuft('gruppe') || laeuft('link')
  useEffect(() => { onErzeugen?.(erzeugt) }, [erzeugt, onErzeugen])

  // A group belongs to one provider: only that provider's courses are offered.
  const kurseDesAnbieters = kurse.filter((kurs) => kurs.org_id === orgId)
  const [kursWahl, setKursWahl] = useState<string | null>(null)
  const kursUuid = kursAuswahl(kurseDesAnbieters, kursWahl)
  const [gruppenName, setGruppenName] = useState('')
  const [neueGruppe, setNeueGruppe] = useState<GruppeErzeugt | null>(null)
  const [neuerLink, setNeuerLink] = useState<LinkErzeugt | null>(null)

  function gruppeErzeugen(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const name = gruppenName.trim()
    if (!kursUuid || !name) return
    void aendern('gruppe', ['personen', 'kurse', 'links'], async (zugang) => {
      setNeueGruppe(await gruppeAnlegen(orgId, kursUuid, name, zugang))
      setGruppenName('')
    })
  }

  function schliessen(gruppeId: number) {
    void aendern(`gruppe-${gruppeId}`, ['personen', 'kurse', 'links'], async (zugang) => {
      await gruppeSchliessen(gruppeId, zugang)
      setNeueGruppe((neue) => (neue?.gruppe_id === gruppeId ? null : neue))
    })
  }

  function kursleiterLink() {
    void aendern('link', ['links'], async (zugang) => setNeuerLink(await kursleiterLinkErzeugen(orgId, zugang)))
  }

  function zurueckziehen(linkId: number) {
    void aendern(`link-${linkId}`, ['links'], async (zugang) => {
      await linkZurueckziehen(linkId, zugang)
      setNeuerLink((neuer) => (neuer?.link_id === linkId ? null : neuer))
    })
  }

  const offeneGruppen = (links.liste ?? []).filter((link) => link.gruppe_id !== null)
  const personenLinks = (links.liste ?? []).filter((link) => link.gruppe_id === null)

  return (
    <div className="flex flex-col gap-4">
      <section aria-labelledby="gruppe-anlegen" className={`${karte} flex flex-col gap-3`}>
        <h2 className="text-lg font-bold tracking-tight" id="gruppe-anlegen">Gruppe anlegen</h2>
        <form className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] sm:items-end" onSubmit={gruppeErzeugen}>
          <label className={beschriftung}>
            Kurs
            <select className={`${feld} mt-1`} onChange={(event) => setKursWahl(event.target.value)} value={kursUuid}>
              {kursUuid || !kurseDesAnbieters.length ? null : <option disabled value="">{BITTE_WAEHLEN}</option>}
              {kurseDesAnbieters.map((kurs) => (
                <option key={kurs.course_uuid} value={kurs.course_uuid}>{kurs.titel}</option>
              ))}
            </select>
          </label>
          <label className={beschriftung}>
            Name der Gruppe
            <input
              className={`${feld} mt-1`}
              maxLength={200}
              onChange={(event) => {
                setGruppenName(event.target.value)
                if (kursUuid) setKursWahl(kursUuid)
              }}
              type="text"
              value={gruppenName}
            />
          </label>
          <button className={hauptKnopf} disabled={laeuft('gruppe') || !kursUuid || !gruppenName.trim()} type="submit">
            Gruppe anlegen
          </button>
        </form>
        <Hinweis text={fehler.gruppe} />
        {neueGruppe ? <LinkAnzeige key={neueGruppe.url} url={neueGruppe.url} /> : null}
        <ListenStand fehler={links.fehler} laden="Gruppen werden geladen …" liste={links.liste} neuLaden={links.neuLaden} />
        {offeneGruppen.length ? (
          <ul className="flex flex-col divide-y divide-gray-100">
            {offeneGruppen.map((link) => {
              const belegung = belegungText(link)
              const schluessel = `gruppe-${link.gruppe_id}`
              return (
                <li className="flex flex-col gap-2 py-2" key={link.link_id}>
                  <div className="flex flex-wrap items-center gap-3">
                    <span className="min-w-0 flex-1 basis-40 break-words text-sm font-semibold" id={schluessel}>{linkBeschreibung(link)}</span>
                    {belegung ? <span className="text-xs text-gray-600">{belegung}</span> : null}
                    <span className="text-xs text-gray-500">seit {datum(link.erstellt_am)}</span>
                    <button
                      aria-describedby={schluessel}
                      className={nebenKnopf}
                      disabled={laeuft(schluessel)}
                      onClick={() => { if (link.gruppe_id !== null) schliessen(link.gruppe_id) }}
                      type="button"
                    >
                      Gruppe schließen
                    </button>
                  </div>
                  <Hinweis text={fehler[schluessel]} />
                </li>
              )
            })}
          </ul>
        ) : null}
      </section>

      {rolle !== 'teilnehmend' ? (
        <section aria-labelledby="kursleiter-link" className={`${karte} flex flex-col gap-3`}>
          <h2 className="text-lg font-bold tracking-tight" id="kursleiter-link">Kursleiter einladen</h2>
          <p className="text-sm text-gray-600">Ein Kursleiter-Link gilt sieben Tage und lässt sich jederzeit zurückziehen.</p>
          <div>
            <button className={hauptKnopf} disabled={laeuft('link')} onClick={kursleiterLink} type="button">Kursleiter-Link erzeugen</button>
          </div>
          <Hinweis text={fehler.link} />
          {neuerLink ? <LinkAnzeige key={neuerLink.link_id} laeuftAb={neuerLink.laeuft_ab} url={neuerLink.url} /> : null}
          {personenLinks.length ? (
            <ul className="flex flex-col divide-y divide-gray-100">
              {personenLinks.map((link) => {
                const schluessel = `link-${link.link_id}`
                return (
                  <li className="flex flex-col gap-2 py-2" key={link.link_id}>
                    <div className="flex flex-wrap items-center gap-3">
                      <span className="min-w-0 flex-1 text-sm font-semibold">{linkBeschreibung(link)}</span>
                      <span className="text-xs text-gray-500">
                        {link.laeuft_ab ? `gültig bis ${datum(link.laeuft_ab)}` : `seit ${datum(link.erstellt_am)}`}
                      </span>
                      <button className={nebenKnopf} disabled={laeuft(schluessel)} onClick={() => zurueckziehen(link.link_id)} type="button">
                        Zurückziehen
                      </button>
                    </div>
                    <Hinweis text={fehler[schluessel]} />
                  </li>
                )
              })}
            </ul>
          ) : null}
        </section>
      ) : null}
    </div>
  )
}

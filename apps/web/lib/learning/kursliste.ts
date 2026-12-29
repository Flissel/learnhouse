import type { UebersichtZustand } from '@/hooks/queries/useKursuebersicht'
import { searchMatchesAny } from '@/lib/search/normalize'
import { UEBERSICHT_WEG, type Kurs } from '@/services/learning/verwaltung'

/** What the pages make of the one course list. */

/** A course as LearnHouse's own cards on the start page expect it. */
export interface KatalogKurs {
  course_uuid: string
  name: string
  description: string
  thumbnail_image: string
  org_id: number
  org_uuid: string
  update_date: string
}

/**
 * Signed-out visitors and installations without the learning mode keep LearnHouse's public
 * catalogue; everybody signed in gets the overview, see `mitAnbieterliste`.
 */
export function giltAlterKatalog(zustand: UebersichtZustand): boolean {
  return zustand.art === 'abgemeldet' || zustand.art === 'aus'
}

/** LearnHouse's own course list of the opened provider. */
export type Anbieterliste = { art: 'laden' } | { art: 'fehler' } | { art: 'bereit'; kurse: Kurs[] }

const istObjekt = (wert: unknown): wert is Record<string, unknown> => typeof wert === 'object' && wert !== null
const text = (wert: unknown): string => (typeof wert === 'string' ? wert : '')

/**
 * That list as courses one can only read: it says nothing about practice, visits or visibility.
 * Drafts belong to managing courses, not to the pages that offer them.
 */
export function ausAnbieterliste(antwort: unknown, orgUuid: string): Kurs[] {
  return (Array.isArray(antwort) ? antwort : []).flatMap((kurs: unknown) => {
    if (!istObjekt(kurs) || typeof kurs.course_uuid !== 'string' || typeof kurs.name !== 'string') return []
    if (kurs.published !== true) return []
    return [{
      course_id: null,
      course_uuid: kurs.course_uuid,
      titel: kurs.name,
      beschreibung: text(kurs.description),
      bild: text(kurs.thumbnail_image) || null,
      org_id: typeof kurs.org_id === 'number' ? kurs.org_id : 0,
      org_uuid: orgUuid,
      sichtbarkeit: null,
      leitet: false,
      besucht_am: null,
      zuletzt: null,
      hat_uebungen: false,
      gruppen: [],
    }]
  })
}

/**
 * The overview plus the courses of the opened provider it does not name, so that nobody sees
 * less signed in than signed out. One source stands in for the other; it is an error only when
 * nothing is left to show, never "no courses".
 */
export function mitAnbieterliste(uebersicht: UebersichtZustand, liste: Anbieterliste): UebersichtZustand {
  // Asked again after a failure, the courses that stood in for the overview stay.
  const wiederholt = uebersicht.art === 'laden' && uebersicht.erneut && liste.art === 'bereit' && liste.kurse.length > 0
  if (uebersicht.art !== 'bereit' && uebersicht.art !== 'fehler' && !wiederholt) return uebersicht
  const daten = uebersicht.art === 'bereit' ? uebersicht.daten : { kurse: [], rollen: [], darf_verwalten: false }
  if (liste.art !== 'bereit') {
    if (daten.kurse.length) return uebersicht
    if (liste.art === 'laden') return { art: 'laden' }
    return uebersicht.art === 'fehler' ? uebersicht : { art: 'fehler', text: UEBERSICHT_WEG }
  }
  const bekannt = new Set(daten.kurse.map((kurs) => kurs.course_uuid))
  const ergaenzt = liste.kurse.filter((kurs) => !bekannt.has(kurs.course_uuid) && bekannt.add(kurs.course_uuid))
  return { art: 'bereit', daten: { ...daten, kurse: [...daten.kurse, ...ergaenzt] } }
}

/** Courses for the in-browser workspace: it practises and holds the course studio, both by Learning id. */
export function kurseImBrowser(kurse: Kurs[]): Array<{ id: string; name: string; description?: string }> {
  return kurse.filter((kurs) => kurs.course_id !== null).map((kurs) => ({
    id: kurs.course_uuid,
    name: kurs.titel,
    ...(kurs.beschreibung ? { description: kurs.beschreibung } : {}),
  }))
}

export function kannUeben(kurs: Kurs): boolean {
  return kurs.hat_uebungen && kurs.course_id !== null
}

export function passendeKurse(kurse: Kurs[], suche: string): Kurs[] {
  return suche.trim() ? kurse.filter((kurs) => searchMatchesAny([kurs.titel, kurs.beschreibung], suche)) : kurse
}

const zeitpunkt = (kurs: Kurs): number => (kurs.zuletzt === null ? 0 : Date.parse(kurs.zuletzt) || 0)

/** Courses the person has begun or belongs to through a learning group, the latest used first. */
export function begonneneKurse(kurse: Kurs[]): Kurs[] {
  return kurse
    .filter((kurs) => kurs.besucht_am !== null || kurs.gruppen.length > 0)
    .sort((a, b) => zeitpunkt(b) - zeitpunkt(a))
}

export function alsKatalogKurs(kurs: Kurs): KatalogKurs {
  return {
    course_uuid: kurs.course_uuid,
    name: kurs.titel,
    description: kurs.beschreibung,
    thumbnail_image: kurs.bild ?? '',
    org_id: kurs.org_id,
    org_uuid: kurs.org_uuid,
    update_date: '',
  }
}

/** The path of a course page; LearnHouse addresses courses without the `course_` prefix. */
export function kursPfad(courseUuid: string): string {
  return `/course/${courseUuid.replace(/^course_/, '')}`
}

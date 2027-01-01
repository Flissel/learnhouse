import {
  anfrage, erwarte, isRecord, istBoolean, istString, istStringOderNull, istZahl, LernFehler, SICHT_TEXT, type Sichtbarkeit,
} from './verwaltung'
import { FACH_TEXT, fehlerCode, istListe, istNummer, istNummerOderNull, istSchluessel, werkstattPfad, type Fach } from './werkstatt'

/** Releasing a course from its page: what would change, releasing exactly that, and exercises that are missing. */

const AENDERUNGS_ARTEN = { neu: true, geaendert: true, textkorrektur: true, geloescht: true } as const
export type AenderungsArt = keyof typeof AENDERUNGS_ARTEN

export interface GeaenderteAufgabe {
  art: AenderungsArt
  task_id: string
  titel: string
  /** null: deleted. */
  nummer: number | null
  kapitel: string
  /** null: new. */
  fassung_alt: number | null
  /** null: deleted. */
  fassung_neu: number | null
}

export interface FreigabeBefund { text: string; blockiert: boolean; task_id: string | null }
export interface KapitelFolge { kapitel: string; aufgaben: string[] }

/** What a release would change, and who would see it. The next one takes its place. */
export interface Vergleich {
  freigabe_id: string
  nummer: number
  /** For how many seconds it can be released. */
  gueltig_s: number
  letzte: string | null
  freigebbar: boolean
  blockiert: boolean
  nichts_geaendert: boolean
  /** Of the last release, not of this one. */
  uebungen_fehlen: boolean
  titel: { alt: string; neu: string } | null
  fach: { alt: Fach; neu: Fach } | null
  /** Only with the tasks there are before and after. */
  reihenfolge: { vorher: KapitelFolge[]; jetzt: KapitelFolge[] } | null
  aufgaben: GeaenderteAufgabe[]
  unveraendert: number
  /** `zusammengefuehrt`: its content has moved into another one. */
  lektionen_weg: Array<{ titel: string; zusammengefuehrt: boolean }>
  code_regeln: Array<{ text: string; alt: string; neu: string }>
  befunde: FreigabeBefund[]
  sichtbar: {
    sichtbarkeit: Sichtbarkeit | null
    kundengruppen: string[]
    /** Groups of the course that are no customers; without any group at all, every member of the provider reads it. */
    weitere_gruppen: string[]
    /** Also for a draft, once it is released. */
    ohne_anmeldung: boolean
    veroeffentlicht: boolean
  }
}

export interface Freigegeben { nummer: number; uebungen_bereit: boolean }

/**
 * What an answer says about a release: this comparison no longer holds; a task could not be worked out and nothing
 * was written; refused before anybody looked at it; or nobody knows whether it worked.
 */
export type Ausgang = 'ueberholt' | 'ungeprueft' | 'abgelehnt' | 'unsicher'

export function ausgangVon(fehler: unknown): Ausgang {
  if (!(fehler instanceof LernFehler)) return 'unsicher'
  const code = fehlerCode(fehler)
  if (fehler.status === 409 || (fehler.status === 404 && code === 'freigabe_unbekannt')) return 'ueberholt'
  if (fehler.status === 503 && code === 'pruefung_nicht_moeglich') return 'ungeprueft'
  return fehler.status >= 400 && fehler.status < 500 ? 'abgelehnt' : 'unsicher'
}

/** A time with its day and year; null for one that cannot be read. */
export function zeitpunkt(iso: string): string | null {
  const zeit = new Date(iso)
  if (Number.isNaN(zeit.getTime())) return null
  const tag = zeit.toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric' })
  return `${tag}, ${zeit.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' })} Uhr`
}

// --- Answers --------------------------------------------------------------------------------

const istFach = (value: unknown): value is Fach => istSchluessel(FACH_TEXT, value)

function istWechsel<T>(value: unknown, pruefe: (_wert: unknown) => _wert is T): value is { alt: T; neu: T } {
  return isRecord(value) && pruefe(value.alt) && pruefe(value.neu)
}

function istKapitelFolge(value: unknown): value is KapitelFolge {
  return isRecord(value) && istString(value.kapitel) && istListe(value.aufgaben, istString)
}

function istReihenfolge(value: unknown): value is NonNullable<Vergleich['reihenfolge']> {
  return isRecord(value) && istListe(value.vorher, istKapitelFolge) && istListe(value.jetzt, istKapitelFolge)
}

function istGeaenderteAufgabe(value: unknown): value is GeaenderteAufgabe {
  return isRecord(value) && istSchluessel(AENDERUNGS_ARTEN, value.art) && istString(value.task_id) && istString(value.titel)
    && istNummerOderNull(value.nummer) && istString(value.kapitel) && istNummerOderNull(value.fassung_alt)
    && istNummerOderNull(value.fassung_neu)
}

function istLektionWeg(value: unknown): value is Vergleich['lektionen_weg'][number] {
  return isRecord(value) && istString(value.titel) && istBoolean(value.zusammengefuehrt)
}

function istRegel(value: unknown): value is Vergleich['code_regeln'][number] {
  return isRecord(value) && istString(value.text) && istWechsel(value, istString)
}

function istBefund(value: unknown): value is FreigabeBefund {
  return isRecord(value) && istString(value.text) && istBoolean(value.blockiert) && istStringOderNull(value.task_id)
}

function istSichtbar(value: unknown): value is Vergleich['sichtbar'] {
  return isRecord(value) && (value.sichtbarkeit === null || istSchluessel(SICHT_TEXT, value.sichtbarkeit))
    && istListe(value.kundengruppen, istString) && istListe(value.weitere_gruppen, istString)
    && istBoolean(value.ohne_anmeldung) && istBoolean(value.veroeffentlicht)
}

function istVergleich(value: unknown): value is Vergleich {
  return isRecord(value) && istString(value.freigabe_id) && istNummer(value.nummer) && istNummer(value.gueltig_s)
    && istStringOderNull(value.letzte) && istBoolean(value.freigebbar) && istBoolean(value.blockiert)
    && istBoolean(value.nichts_geaendert) && istBoolean(value.uebungen_fehlen)
    && (value.titel === null || istWechsel(value.titel, istString)) && (value.fach === null || istWechsel(value.fach, istFach))
    && (value.reihenfolge === null || istReihenfolge(value.reihenfolge)) && istListe(value.aufgaben, istGeaenderteAufgabe)
    && istZahl(value.unveraendert) && istListe(value.lektionen_weg, istLektionWeg) && istListe(value.code_regeln, istRegel)
    && istListe(value.befunde, istBefund) && istSichtbar(value.sichtbar)
}

function istUebungen(value: unknown): value is { uebungen_bereit: boolean } {
  return isRecord(value) && istBoolean(value.uebungen_bereit)
}

function istFreigegeben(value: unknown): value is Freigegeben {
  return isRecord(value) && istNummer(value.nummer) && istUebungen(value)
}

// --- Calls ------------------------------------------------------------------------------------

const freigabePfad = (courseUuid: string) => `${werkstattPfad(courseUuid)}/freigabe`

/** Every call discards the comparison before it, whoever is looking at that one. */
export async function vergleichen(courseUuid: string, accessToken: string): Promise<Vergleich> {
  return erwarte(await anfrage(freigabePfad(courseUuid), 'POST', accessToken, {}), istVergleich)
}

/** Releases what this comparison showed; the same one again succeeds and writes nothing. */
export async function freigeben(courseUuid: string, freigabeId: string, accessToken: string): Promise<Freigegeben> {
  const pfad = `${freigabePfad(courseUuid)}/${encodeURIComponent(freigabeId)}/freigeben`
  return erwarte(await anfrage(pfad, 'POST', accessToken, {}), istFreigegeben)
}

/** Writes the exercises of the last release that could not be written with it. */
export async function uebungenNachziehen(courseUuid: string, accessToken: string): Promise<{ uebungen_bereit: boolean }> {
  return erwarte(await anfrage(`${freigabePfad(courseUuid)}/uebungen`, 'POST', accessToken, {}), istUebungen)
}

import {
  anfrage, erwarte, HIER_NEU_ANMELDEN, isRecord, istBoolean, istString, istStringOderNull, istZahl, LernFehler,
  PASSWORT_ABGESCHALTET, ZU_VIELE_VERSUCHE, ZWEI_FAKTOREN_NOETIG,
} from './verwaltung'

/**
 * The course page of the administration: a Werkstatt course, its tasks with solutions and findings,
 * and what changes them. The backend holds the rights; `courseUuid` always comes with its `course_`.
 */

export const WERKSTATT_WEG = 'Die Werkstatt ist gerade nicht erreichbar. Bitte versuchen Sie es gleich noch einmal.'
export const KURS_FEHLT = 'Diesen Kurs gibt es hier nicht.'
export const NICHT_IN_WERKSTATT = 'Dieser Kurs liegt noch nicht in der Werkstatt.'
export const NICHT_ZU_UEBERNEHMEN = 'Dieser Kurs lässt sich nicht übernehmen. Sie können ihn im Text-Editor bearbeiten.'
/** For a conflict whose outcome is not what the page shows. */
export const KONFLIKT_ANDERSWO = 'Die Aufgabe wurde inzwischen geändert. Es wurde nichts zurückgeholt.'

export const ART_TEXT = {
  quiz: 'Auswahl', open: 'Offen', case: 'Fall', cloze: 'Lückentext', ordering: 'Reihenfolge', matching: 'Zuordnung',
  number: 'Zahl', sketch: 'Skizze', code: 'Code',
} as const
export const FACH_TEXT = { terminal: 'Terminal', mathe: 'Mathe', consulting: 'Consulting' } as const
export const ZUSTAND_TEXT = {
  geprueft: 'Geprüft', hinweis: 'Hinweis', blockiert: 'Blockiert die Freigabe', in_arbeit: 'Wird gebaut', idee: 'Noch Idee',
} as const

export type Aufgabenart = keyof typeof ART_TEXT
export type Fach = keyof typeof FACH_TEXT
export type Zustand = keyof typeof ZUSTAND_TEXT

export interface AufgabenZeile {
  task_id: string
  nummer: number
  titel: string
  /** null: an idea, or a kind that cannot be read. */
  art: Aufgabenart | null
  zustand: Zustand
  /** The newest one; null for an idea. */
  fassung: number | null
}

export interface Kursstand {
  course_id: string
  titel: string
  fach: Fach
  /** false: the findings that need the sources are missing. */
  quellen_bereit: boolean
  /** The plan of a new course: waiting, being written, or failed. */
  grobentwurf: 'queued' | 'running' | 'fehler' | null
  kapitel: Array<{ titel: string; aufgaben: AufgabenZeile[] }>
  geloescht: Array<{ task_id: string; titel: string; fassung: number | null }>
}

export interface Kursseite {
  kurs: { course_uuid: string; titel: string; darf_aendern: boolean }
  /** null: the course is not in the Werkstatt. */
  stand: Kursstand | null
}

export interface AufgabeDetail {
  task_id: string
  titel: string
  /** null: deleted. */
  nummer: number | null
  geloescht: boolean
  neueste: number | null
  /** The version shown here; null for an idea. */
  fassung: number | null
  art: Aufgabenart | null
  /** Expires; null for an idea, a deleted task and unreadable content. */
  ansicht_url: string | null
  loesung: string | null
  lektion: string | null
  befunde: Array<{ text: string; blockiert: boolean }>
  /** The newest first. */
  fassungen: Array<{ number: number; art: string; reason: string; created_at: string }>
}

interface UebernahmeZeile {
  activity_id: string
  kapitel: string | null
  /** Older courses know kinds the Werkstatt does not. */
  art: string | null
  text: string | null
}

/** What taking the course over would bring along. */
export interface Uebernahme {
  titel: string
  mit: UebernahmeZeile[]
  ohne: Array<UebernahmeZeile & { grund: string }>
  lektionen_ohne: Array<{ lesson_id: string; titel: string }>
}

export interface UebernahmeErgebnis {
  aufgaben: number
  kapitel: number
  uebersprungen: number
}

// --- Refusals -------------------------------------------------------------------------------

const CODE_TEXT: ReadonlyMap<string, string> = new Map([
  ['aufgabe_unbekannt', 'Diese Aufgabe gibt es in diesem Kurs nicht.'],
  ['fassung_unbekannt', 'Diese Fassung gibt es nicht.'],
  ['kurs_unbekannt', NICHT_IN_WERKSTATT],
  ['nicht_veroeffentlicht', NICHT_ZU_UEBERNEHMEN],
  ['schon_uebernommen', 'Dieser Kurs liegt schon in der Werkstatt.'],
  ['entwurf_nicht_lesbar', 'Der gespeicherte Entwurf dieses Kurses ist nicht lesbar.'],
  ['konflikt', 'Die Aufgabe wurde inzwischen geändert. Sie sehen jetzt den neuesten Stand.'],
  ['wird_gebaut', 'Diese Aufgabe wird gerade gebaut. Bitte warten Sie, bis sie fertig ist.'],
  ['AUTH_METHOD_NOT_ALLOWED', PASSWORT_ABGESCHALTET],
  ['MFA_REQUIRED_BY_ORG', ZWEI_FAKTOREN_NOETIG],
  ['SESSION_NOT_BOUND_TO_ORG', HIER_NEU_ANMELDEN],
])
const STATUS_TEXT: ReadonlyMap<number, string> = new Map([
  [401, 'Ihre Anmeldung ist abgelaufen. Bitte melden Sie sich neu an.'],
  [403, 'Das dürfen Sie bei diesem Kurs nicht.'],
  [404, KURS_FEHLT],
  [429, ZU_VIELE_VERSUCHE],
])

/** The code of a refusal; null for one that is only a text, such as the 404 of whoever has no access. */
export function fehlerCode(fehler: unknown): string | null {
  const antwort = fehler instanceof LernFehler ? fehler.antwort : null
  const detail = isRecord(antwort) ? antwort.detail : null
  return isRecord(detail) && istString(detail.code) ? detail.code : null
}

/** The text for anything a call threw; never one from the answer. */
export function werkstattText(fehler: unknown): string {
  if (!(fehler instanceof LernFehler)) return WERKSTATT_WEG
  const code = fehlerCode(fehler)
  return (code === null ? STATUS_TEXT.get(fehler.status) : CODE_TEXT.get(code)) ?? WERKSTATT_WEG
}

/** Whether the same call may succeed a little later; every other refusal stands. */
export function lohntNochmal(fehler: unknown): boolean {
  return [WERKSTATT_WEG, ZU_VIELE_VERSUCHE].includes(werkstattText(fehler))
}

// --- Answers: the known fields are checked, more of them do no harm ---------------------------

export function istListe<T>(value: unknown, pruefe: (_eintrag: unknown) => _eintrag is T): value is T[] {
  return Array.isArray(value) && value.every(pruefe)
}

export const istNummer = (value: unknown): value is number => istZahl(value) && Number.isInteger(value) && value >= 1
export const istNummerOderNull = (value: unknown): value is number | null => value === null || istNummer(value)
export const istSchluessel = <T extends object>(texte: T, value: unknown): value is keyof T => istString(value) && Object.hasOwn(texte, value)
const istArtOderNull = (value: unknown): value is Aufgabenart | null => value === null || istSchluessel(ART_TEXT, value)

function istAufgabenZeile(value: unknown): value is AufgabenZeile {
  return isRecord(value) && istString(value.task_id) && istNummer(value.nummer) && istString(value.titel)
    && istArtOderNull(value.art) && istSchluessel(ZUSTAND_TEXT, value.zustand) && istNummerOderNull(value.fassung)
}

function istKapitel(value: unknown): value is Kursstand['kapitel'][number] {
  return isRecord(value) && istString(value.titel) && istListe(value.aufgaben, istAufgabenZeile)
}

function istGeloeschte(value: unknown): value is Kursstand['geloescht'][number] {
  return isRecord(value) && istString(value.task_id) && istString(value.titel) && istNummerOderNull(value.fassung)
}

function istKursstand(value: unknown): value is Kursstand {
  return isRecord(value) && istString(value.course_id) && istString(value.titel) && istSchluessel(FACH_TEXT, value.fach)
    && istBoolean(value.quellen_bereit)
    && (value.grobentwurf === null || value.grobentwurf === 'queued' || value.grobentwurf === 'running' || value.grobentwurf === 'fehler')
    && istListe(value.kapitel, istKapitel) && istListe(value.geloescht, istGeloeschte)
}

function istKursseite(value: unknown): value is Kursseite {
  return isRecord(value) && isRecord(value.kurs) && istString(value.kurs.course_uuid) && istString(value.kurs.titel)
    && istBoolean(value.kurs.darf_aendern) && (value.stand === null || istKursstand(value.stand))
}

function istBefund(value: unknown): value is AufgabeDetail['befunde'][number] {
  return isRecord(value) && istString(value.text) && istBoolean(value.blockiert)
}

function istFassung(value: unknown): value is AufgabeDetail['fassungen'][number] {
  return isRecord(value) && istNummer(value.number) && istString(value.art) && istString(value.reason) && istString(value.created_at)
}

function istAufgabeDetail(value: unknown): value is AufgabeDetail {
  return isRecord(value) && istString(value.task_id) && istString(value.titel) && istNummerOderNull(value.nummer)
    && istBoolean(value.geloescht) && istNummerOderNull(value.neueste) && istNummerOderNull(value.fassung)
    && istArtOderNull(value.art) && istStringOderNull(value.ansicht_url) && istStringOderNull(value.loesung)
    && istStringOderNull(value.lektion) && istListe(value.befunde, istBefund) && istListe(value.fassungen, istFassung)
}

function istZurueckgeholt(value: unknown): value is { fassung: number | null } {
  return isRecord(value) && istNummerOderNull(value.fassung)
}

function istUebernahmeZeile(value: unknown): value is UebernahmeZeile {
  return isRecord(value) && istString(value.activity_id) && istStringOderNull(value.kapitel)
    && istStringOderNull(value.art) && istStringOderNull(value.text)
}

function istOhne(value: unknown): value is Uebernahme['ohne'][number] {
  return isRecord(value) && istString(value.grund) && istUebernahmeZeile(value)
}

function istLektionOhne(value: unknown): value is Uebernahme['lektionen_ohne'][number] {
  return isRecord(value) && istString(value.lesson_id) && istString(value.titel)
}

function istUebernahme(value: unknown): value is Uebernahme {
  return isRecord(value) && istString(value.titel) && istListe(value.mit, istUebernahmeZeile)
    && istListe(value.ohne, istOhne) && istListe(value.lektionen_ohne, istLektionOhne)
}

function istUebernahmeErgebnis(value: unknown): value is UebernahmeErgebnis {
  return isRecord(value) && istZahl(value.aufgaben) && istZahl(value.kapitel) && istZahl(value.uebersprungen)
}

// --- Calls ------------------------------------------------------------------------------------

export const werkstattPfad = (courseUuid: string) => `verwaltung/kurse/${encodeURIComponent(courseUuid)}/werkstatt`
const aufgabePfad = (courseUuid: string, taskId: string) => `${werkstattPfad(courseUuid)}/aufgaben/${encodeURIComponent(taskId)}`

export async function kursseiteLaden(courseUuid: string, accessToken?: string): Promise<Kursseite> {
  return erwarte(await anfrage(werkstattPfad(courseUuid), 'GET', accessToken), istKursseite)
}

/** One version of a task; `fassung` null: the newest. */
export async function aufgabeLaden(
  courseUuid: string, taskId: string, fassung: number | null, accessToken?: string,
): Promise<AufgabeDetail> {
  const welche = fassung === null ? '' : `?fassung=${encodeURIComponent(String(fassung))}`
  return erwarte(await anfrage(`${aufgabePfad(courseUuid, taskId)}${welche}`, 'GET', accessToken), istAufgabeDetail)
}

/**
 * Makes an earlier version the newest again, or brings a deleted task back. `basedOn` is the newest version
 * the person has seen; both are null for a mere idea. `geloescht`: whether she saw the task as deleted.
 * Returns the number of the new version.
 */
export async function zurueckholen(
  courseUuid: string, taskId: string, number: number | null, basedOn: number | null, accessToken?: string, geloescht?: boolean,
): Promise<number | null> {
  const antwort = await anfrage(
    `${aufgabePfad(courseUuid, taskId)}/zurueckholen`, 'POST', accessToken, { number, based_on: basedOn, geloescht },
  )
  return erwarte(antwort, istZurueckgeholt).fassung
}

/** Returns the course as it is under the new Fach, with every task checked again. */
export async function fachSetzen(courseUuid: string, fach: Fach, accessToken?: string): Promise<Kursstand> {
  return erwarte(await anfrage(`${werkstattPfad(courseUuid)}/fach`, 'PUT', accessToken, { fach }), istKursstand)
}

export async function uebernahmeLaden(courseUuid: string, accessToken?: string): Promise<Uebernahme> {
  return erwarte(await anfrage(`${werkstattPfad(courseUuid)}/uebernahme`, 'GET', accessToken), istUebernahme)
}

export async function uebernehmen(courseUuid: string, fach: Fach, accessToken?: string): Promise<UebernahmeErgebnis> {
  return erwarte(
    await anfrage(`${werkstattPfad(courseUuid)}/uebernahme`, 'POST', accessToken, { fach }), istUebernahmeErgebnis,
  )
}

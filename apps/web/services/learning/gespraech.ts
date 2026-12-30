import { anfrage, bytesSenden, erwarte, isRecord, istBoolean, istString, istStringOderNull, istZahl, LernFehler } from './verwaltung'
import { fehlerCode, istListe, istNummer, istNummerOderNull, istSchluessel, WERKSTATT_WEG, werkstattPfad, werkstattText } from './werkstatt'

/**
 * The conversation with the course agent: its history, the round that is open, and what a person sends.
 * The agent works elsewhere and takes its time; whoever sends gets no answer here, only a round to follow.
 */

const BILD_MAX_BYTES = 10 * 1024 * 1024
const TITEL_MAX = 300

const RUNDEN_ZUSTAENDE = { wartet: true, laeuft: true, fertig: true, gestoppt: true, abgebrochen: true, fehler: true } as const
const AGENT_ZUSTAENDE = { bereit: true, pc_aus: true, tagesmenge: true, angehalten: true } as const
const AENDERUNGEN = { fassung: true, angelegt: true, geloescht: true, zurueckgeholt: true, reihenfolge: true, titel: true } as const

export type RundenZustand = keyof typeof RUNDEN_ZUSTAENDE
export type AgentZustand = keyof typeof AGENT_ZUSTAENDE

export interface Aenderung {
  art: keyof typeof AENDERUNGEN
  task_id: string | null
  fassung: number | null
}

/** What became of a message. */
export interface Runde {
  id: string
  state: RundenZustand
  /** A code; `rundenText` has the sentence. */
  fehler: string | null
  weiter_ab: string | null
  aenderungen: Aenderung[]
}

export interface Treffer {
  nummer: number
  titel: string
  urheber: string
  lizenz: string
  seite: string
  vorschau_url: string
}

interface Kopf { id: string; created_at: string }
export type Nachricht =
  | (Kopf & { art: 'mensch'; text: string; task_id: string | null; bilder: Array<{ url: string; titel: string }>; runde: Runde })
  | (Kopf & { art: 'agent'; text: string })
  | (Kopf & { art: 'ausformuliert'; task_id: string | null; fassung: number | null; fehler: string | null })
  /** Its `id` is the `auswahlId` of the choice. */
  | (Kopf & { art: 'bildauswahl'; task_id: string | null; gewaehlt: number | null; treffer: Treffer[] })

export interface Lauf {
  agent: { zustand: AgentZustand; weiter_ab: string | null }
  /** The running round, else the one that waits longest. `text` and `schritt`: how far it is. */
  runde: { id: string; state: RundenZustand; text: string; schritt: string | null; stopp: boolean; wartende: number } | null
  /** Another one: there are new messages, or a round or the course has changed. */
  version: string
}

export interface Verlauf extends Lauf {
  /** There are older messages than these. */
  aeltere: boolean
  nachrichten: Nachricht[]
}

/** An uploaded picture; `titel` starts as the name of its file. */
export interface Anhang { beleg: string; url: string; width: number; height: number; titel: string }

// --- Sentences ------------------------------------------------------------------------------

const ALLGEMEIN = 'Das hat nicht geklappt.'

const RUNDEN_TEXT: ReadonlyMap<string, string> = new Map([
  ['anmeldung_fehlt', 'Der Agent ist am Rechner nicht angemeldet.'],
  ['abo_grenze', 'Das Kontingent des Agenten ist gerade aufgebraucht. Bitte später noch einmal.'],
  ['zeit_ueberschritten', 'Das hat zu lange gedauert. Bitte in kleineren Schritten.'],
  ['zu_alt', 'Die Nachricht hat zu lange gewartet und wurde nicht ausgeführt.'],
  ['tagesmenge', 'Die Tagesmenge ist erreicht.'],
  ['angehalten', 'Der Agent ist gerade angehalten.'],
  ['bild_nicht_gesetzt', 'Das Bild ließ sich nicht einsetzen.'],
])
/** Those that pass by themselves, so that `weiter_ab` is worth saying. */
const GEHT_VORBEI: ReadonlySet<string | null> = new Set(['tagesmenge', 'angehalten'])
const AUFRUF_TEXT: ReadonlyMap<string, string> = new Map([
  ['zu_viele_wartend', 'Es warten schon fünf Nachrichten.'],
  ['runde_offen', 'Der Agent arbeitet noch.'],
  ['runde_nicht_wiederholbar', 'Diese Nachricht ist schon erledigt.'],
  ['schon_gewaehlt', 'Hier ist schon ein Bild gewählt.'],
  ['zu_gross', 'Das Bild ist größer als 10 MB.'],
  ['kein_bild', 'Das ist kein PNG-, JPEG- oder WebP-Bild.'],
  ['zu_viele_punkte', 'Das Bild hat zu viele Bildpunkte.'],
  ['bild_unbekannt', 'Bitte laden Sie das Bild noch einmal hoch.'],
  ['rechte_fehlen', 'Bitte bestätigen Sie, dass Sie die Bilder verwenden dürfen.'],
])
const AUSFORMULIEREN_TEXT: ReadonlyMap<string, string> = new Map([
  ['konflikt', 'Die Aufgabe wurde inzwischen geändert.'],
  ['quellen_nicht_bereit', 'Die Quellen des Kurses sind nicht lesbar.'],
  ['modell_nicht_erreichbar', 'Das Modell war nicht erreichbar.'],
  ['modell_ausgabe_ungueltig', 'Das Ergebnis war nicht brauchbar.'],
  ['aufgabe_geloescht', 'Die Aufgabe gibt es nicht mehr.'],
  ['aufgabe_unbekannt', 'Die Aufgabe gibt es nicht mehr.'],
  ['abgebrochen', 'Der Vorgang wurde unterbrochen.'],
  ['interner_fehler', 'Der Vorgang wurde unterbrochen.'],
])

/** A time as "14:30 Uhr", on another day with its date; null for one that cannot be read. */
export function zeitText(iso: string, jetzt = new Date()): string | null {
  const zeit = new Date(iso)
  if (Number.isNaN(zeit.getTime())) return null
  const uhrzeit = `${zeit.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' })} Uhr`
  if (zeit.toDateString() === jetzt.toDateString()) return uhrzeit
  return `${zeit.toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit' })}, ${uhrzeit}`
}

/** Why a round ended without its result; null for one that did not. */
export function rundenText(runde: Runde): string | null {
  switch (runde.state) {
    case 'wartet':
    case 'laeuft':
    case 'fertig':
      return null
    case 'gestoppt':
      return 'Gestoppt.'
    case 'abgebrochen':
      return 'Die Verbindung zum Rechner ist abgebrochen. Was gespeichert ist, bleibt.'
    case 'fehler': {
      const satz = RUNDEN_TEXT.get(runde.fehler ?? '') ?? ALLGEMEIN
      const zeit = runde.weiter_ab !== null && GEHT_VORBEI.has(runde.fehler) ? zeitText(runde.weiter_ab) : null
      return zeit === null ? satz : `${satz} Weiter geht es ab ${zeit}.`
    }
  }
}

/** Why a task was not written out, for the `fehler` of a message `ausformuliert`. */
export function ausformulierenText(fehler: string): string {
  return AUSFORMULIEREN_TEXT.get(fehler) ?? ALLGEMEIN
}

/** The text for anything a call of the conversation threw; never one from the answer. */
export function gespraechText(grund: unknown): string {
  const status = grund instanceof LernFehler ? grund.status : 0
  // A server in front of the API may refuse a big picture without a code.
  const eigener = AUFRUF_TEXT.get(fehlerCode(grund) ?? (status === 413 ? 'zu_gross' : ''))
  if (eigener) return eigener
  const text = werkstattText(grund)
  // Refused is not unreachable, even where the reason has no sentence of its own.
  return text === WERKSTATT_WEG && status >= 400 && status < 500 ? ALLGEMEIN : text
}

// --- Answers --------------------------------------------------------------------------------

const istRundenZustand = (value: unknown): value is RundenZustand => istSchluessel(RUNDEN_ZUSTAENDE, value)

function istAenderung(value: unknown): value is Aenderung {
  return isRecord(value) && istSchluessel(AENDERUNGEN, value.art) && istStringOderNull(value.task_id) && istNummerOderNull(value.fassung)
}

function istRunde(value: unknown): value is Runde {
  return isRecord(value) && istString(value.id) && istRundenZustand(value.state) && istStringOderNull(value.fehler)
    && istStringOderNull(value.weiter_ab) && istListe(value.aenderungen, istAenderung)
}

function istBild(value: unknown): value is { url: string; titel: string } {
  return isRecord(value) && istString(value.url) && istString(value.titel)
}

function istTreffer(value: unknown): value is Treffer {
  return isRecord(value) && istNummer(value.nummer) && istString(value.titel) && istString(value.urheber)
    && istString(value.lizenz) && istString(value.seite) && istString(value.vorschau_url)
}

function istNachricht(value: unknown): value is Nachricht {
  if (!isRecord(value) || !istString(value.id) || !istString(value.created_at)) return false
  switch (value.art) {
    case 'mensch':
      return istString(value.text) && istStringOderNull(value.task_id) && istListe(value.bilder, istBild) && istRunde(value.runde)
    case 'agent':
      return istString(value.text)
    case 'ausformuliert':
      return istStringOderNull(value.task_id) && istNummerOderNull(value.fassung) && istStringOderNull(value.fehler)
    case 'bildauswahl':
      return istStringOderNull(value.task_id) && istNummerOderNull(value.gewaehlt) && istListe(value.treffer, istTreffer)
    default:
      return false
  }
}

function istOffeneRunde(value: unknown): value is NonNullable<Lauf['runde']> {
  return isRecord(value) && istString(value.id) && istRundenZustand(value.state) && istString(value.text)
    && istStringOderNull(value.schritt) && istBoolean(value.stopp) && istZahl(value.wartende)
}

function istLauf(value: unknown): value is Lauf {
  return isRecord(value) && isRecord(value.agent) && istSchluessel(AGENT_ZUSTAENDE, value.agent.zustand)
    && istStringOderNull(value.agent.weiter_ab) && (value.runde === null || istOffeneRunde(value.runde)) && istString(value.version)
}

function istVerlauf(value: unknown): value is Verlauf {
  return isRecord(value) && istBoolean(value.aeltere) && istListe(value.nachrichten, istNachricht) && istLauf(value)
}

function istHochgeladen(value: unknown): value is Omit<Anhang, 'titel'> {
  return isRecord(value) && istString(value.beleg) && istString(value.url) && istZahl(value.width) && istZahl(value.height)
}

function istNeueRunde(value: unknown): value is { runde_id: string } {
  return isRecord(value) && istString(value.runde_id)
}

// --- Calls ------------------------------------------------------------------------------------

const gespraechPfad = (courseUuid: string) => `${werkstattPfad(courseUuid)}/gespraech`
const rundePfad = (courseUuid: string, rundeId: string) => `${gespraechPfad(courseUuid)}/runden/${encodeURIComponent(rundeId)}`

export async function verlaufLaden(courseUuid: string, accessToken?: string): Promise<Verlauf> {
  return erwarte(await anfrage(gespraechPfad(courseUuid), 'GET', accessToken), istVerlauf)
}

/** The history without its messages, small enough to ask every second. */
export async function laufLaden(courseUuid: string, accessToken?: string): Promise<Lauf> {
  const { agent, runde, version } = erwarte(await anfrage(`${gespraechPfad(courseUuid)}/lauf`, 'GET', accessToken), istLauf)
  return { agent, runde, version }
}

export async function bildHochladen(courseUuid: string, datei: File, accessToken: string): Promise<Anhang> {
  // The API stops reading there, and a browser cut off while sending does not get to see why.
  if (datei.size > BILD_MAX_BYTES) throw new LernFehler(413, ALLGEMEIN, { detail: { code: 'zu_gross' } })
  const { beleg, url, width, height } = erwarte(
    await bytesSenden(`${gespraechPfad(courseUuid)}/bilder`, datei, accessToken), istHochgeladen,
  )
  // By characters, not UTF-16 units: none is cut in half.
  const titel = Array.from(datei.name.replace(/\.[^.]*$/, '')).slice(0, TITEL_MAX).join('')
  return { beleg, url, width, height, titel }
}

/** `id` is made by the sender: the same one again is the same message. */
export async function nachrichtSenden(
  courseUuid: string,
  nachricht: { id: string; text: string; task_id: string | null; bilder: Array<Pick<Anhang, 'beleg' | 'titel'>>; rechte: boolean },
  accessToken?: string,
): Promise<void> {
  erwarte(await anfrage(`${gespraechPfad(courseUuid)}/nachrichten`, 'POST', accessToken, nachricht), istNeueRunde)
}

/** Takes one of the offered pictures; `id` as for a message. */
export async function bildWaehlen(
  courseUuid: string, wahl: { id: string; auswahl_id: string; nummer: number }, accessToken?: string,
): Promise<void> {
  erwarte(await anfrage(`${gespraechPfad(courseUuid)}/bildwahl`, 'POST', accessToken, wahl), istNeueRunde)
}

export async function rundeWiederholen(courseUuid: string, rundeId: string, accessToken?: string): Promise<void> {
  erwarte(await anfrage(`${rundePfad(courseUuid, rundeId)}/nochmal`, 'POST', accessToken, {}), istNeueRunde)
}

/** A running round ends only when the agent hears of it. */
export async function rundeStoppen(courseUuid: string, rundeId: string, accessToken?: string): Promise<void> {
  await anfrage(`${rundePfad(courseUuid, rundeId)}/stopp`, 'POST', accessToken, {})
}

export async function verlaufLeeren(courseUuid: string, accessToken?: string): Promise<void> {
  await anfrage(gespraechPfad(courseUuid), 'DELETE', accessToken)
}

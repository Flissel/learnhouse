// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, test } from 'bun:test'
import { isValidElement, type ReactElement, type ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

import { begonneneKurse } from '@/lib/learning/kursliste'
import { beiRueckkehr } from '@/hooks/useFlaecheOeffnen'
import { aufDerFlaecheLernen, KNOPF_GRUPPENFLAECHE, LERNBEREICH_AUS, type AnbieterRolle, type Kurs } from '@/services/learning/verwaltung'
import KursKarte from './KursKarte'
import { KursuebersichtAnsicht, type KursuebersichtAnsichtProps } from './Kursuebersicht'

const kurs = (felder: Partial<Kurs> & Pick<Kurs, 'course_id' | 'titel'>): Kurs => ({
  course_uuid: `course_${felder.course_id}`, beschreibung: '', bild: null, org_id: 1, org_uuid: 'org_a',
  sichtbarkeit: null, leitet: false, besucht_am: null, zuletzt: null, hat_uebungen: true, gruppen: [], ...felder,
})

const kursAllein = kurs({ course_id: 'kurs-a', titel: 'Bruchrechnen', besucht_am: '2026-12-01T08:00:00', zuletzt: '2026-12-02T08:00:00' })
const kursInGruppe = kurs({ course_id: 'kurs-b', titel: 'Geometrie', gruppen: [{ id: 7, name: 'Gruppe Nord' }, { id: 9, name: 'Gruppe Süd' }] })
const kursNeu = kurs({ course_id: 'kurs-c', titel: 'Nie geöffnet' })
const kursGestern = kurs({ course_id: 'kurs-d', titel: 'Zuletzt benutzt', besucht_am: '2026-11-01T08:00:00', zuletzt: '2026-12-20T08:00:00' })

const teilnehmend: AnbieterRolle[] = [{ org_id: 1, org_name: 'Anbieter A', slug: 'anbieter-a', demo: false, rolle: 'teilnehmend', darf_verwalten: false }]

type Props = { children?: ReactNode; onClick?: () => void; type?: string }

function buttons(node: ReactNode): ReactElement<Props>[] {
  if (Array.isArray(node)) return node.flatMap((child) => buttons(child as ReactNode))
  if (!isValidElement<Props>(node)) return []
  const own = node.type === 'button' ? [node] : []
  return [...own, ...buttons(node.props.children)]
}

const originalFetch = globalThis.fetch
afterEach(() => {
  globalThis.fetch = originalFetch
})

const bereit = (kurse: Kurs[]): KursuebersichtAnsichtProps['zustand'] =>
  ({ art: 'bereit', daten: { kurse, rollen: teilnehmend, darf_verwalten: false } })

function ansicht(zustand: KursuebersichtAnsichtProps['zustand']) {
  return renderToStaticMarkup(
    <KursuebersichtAnsicht
      oeffnen={{}} onNeuLaden={() => undefined} onOeffnen={() => undefined} orgslug="anbieter-a" zustand={zustand}
    />,
  )
}

const karte = (eintrag: Kurs) =>
  renderToStaticMarkup(<KursKarte ansicht="lernen" kurs={eintrag} onOeffnen={() => undefined} orgslug="anbieter-a" />)

describe('Seite „Lernen“', () => {
  test('zeigt nur begonnene Kurse und Kurse der eigenen Gruppen', () => {
    const html = ansicht(bereit([kursAllein, kursInGruppe, kursNeu]))

    expect(html).toContain('Bruchrechnen')
    expect(html).toContain('Geometrie')
    expect(html).not.toContain('Nie geöffnet')
  })

  test('die zuletzt genutzten stehen vorn, ohne Zeitpunkt am Ende', () => {
    expect(begonneneKurse([kursInGruppe, kursAllein, kursNeu, kursGestern]).map((eintrag) => eintrag.course_id))
      .toEqual(['kurs-d', 'kurs-a', 'kurs-b'])
  })

  test('begonnene Kurse haben „Weiter üben“ und „Lesen“, noch nicht begonnene „Üben“', () => {
    expect(karte(kursAllein)).toContain('>Weiter üben<')
    expect(karte(kursAllein)).toContain('>Lesen<')
    expect(karte(kursInGruppe)).toContain('>Üben<')
    expect(karte(kursInGruppe)).not.toContain('Weiter üben')
    expect(karte({ ...kursAllein, hat_uebungen: false })).not.toContain('üben')
  })

  test('ohne Learning-Kennung gibt es weder „Weiter üben“ noch die Gruppenfläche', () => {
    const html = karte({ ...kursInGruppe, course_uuid: 'course_x', course_id: null, besucht_am: '2026-12-01T08:00:00' })

    expect(html).toContain('>Lesen<')
    expect(html).not.toContain('üben')
    expect(html).not.toContain(KNOPF_GRUPPENFLAECHE)
  })

  test('nichts begonnen: der Text und der Weg zu den Kursen', () => {
    for (const html of [ansicht(bereit([])), ansicht(bereit([kursNeu]))]) {
      expect(html).toContain('Sie haben noch keinen Kurs begonnen')
      expect(html).toMatch(/href="[^"]*\/courses"[^>]*>Kurse ansehen</)
    }
  })

  test('ein Ladefehler zeigt seine Meldung statt des leeren Textes', () => {
    const html = ansicht({ art: 'fehler', text: 'Gerade nicht erreichbar.' })

    expect(html).toContain('role="alert"')
    expect(html).toContain('Gerade nicht erreichbar.')
    expect(html).not.toContain('Sie haben noch keinen Kurs begonnen')
    expect(ansicht({ art: 'laden' })).not.toContain('Sie haben noch keinen Kurs begonnen')
  })

  test('ohne Lernmodus steht der eigene Satz, nicht „erneut versuchen“', () => {
    const html = ansicht({ art: 'aus' })

    expect(LERNBEREICH_AUS).toBe('Der Lernbereich ist hier nicht eingeschaltet.')
    expect(html).toContain(LERNBEREICH_AUS)
    expect(html).not.toContain('Erneut versuchen')
    expect(html).not.toContain('Sie haben noch keinen Kurs begonnen')
  })

  test('abgemeldet führt zur Anmeldung, „Im Browser üben“ bleibt', () => {
    expect(ansicht({ art: 'abgemeldet' })).toContain('/login?next=%2Flearning')
    expect(ansicht(bereit([kursAllein]))).toContain('/learning?bereich=browser')
  })

  test('das Öffnen ruft die Übergabe-Route und navigiert zur gelieferten Adresse', async () => {
    const aufrufe: Array<{ url: string; init?: RequestInit }> = []
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      aufrufe.push({ url: String(input), init })
      return new Response(JSON.stringify({ url: 'https://huelle.example/lernen/uebergabe/abc' }), { status: 200 })
    }) as typeof fetch
    const ziele: string[] = []

    await aufDerFlaecheLernen('kurs-a', 'zugang', (url) => ziele.push(url))

    expect(aufrufe).toHaveLength(1)
    expect(aufrufe[0].url.endsWith('learning/uebergabe')).toBe(true)
    expect(aufrufe[0].init?.method).toBe('POST')
    expect(JSON.parse(String(aufrufe[0].init?.body))).toEqual({ course_id: 'kurs-a' })
    expect(ziele).toEqual(['https://huelle.example/lernen/uebergabe/abc'])
  })

  test('ein verweigerter Kurs navigiert nicht und meldet den Text aus detail', async () => {
    globalThis.fetch = (async () =>
      new Response(JSON.stringify({ detail: 'Nicht erlaubt.' }), { status: 403 })) as typeof fetch
    const ziele: string[] = []

    await expect(aufDerFlaecheLernen('kurs-x', 'zugang', (url) => ziele.push(url))).rejects.toThrow('Nicht erlaubt.')
    expect(ziele).toEqual([])
  })

  test('Rückkehr per Zurück-Taste (bfcache) gibt gesperrte Knöpfe wieder frei', () => {
    const fenster = new EventTarget()
    let zurueckgesetzt = 0
    const abmelden = beiRueckkehr(
      fenster as unknown as Pick<Window, 'addEventListener' | 'removeEventListener'>,
      () => { zurueckgesetzt += 1 },
    )

    fenster.dispatchEvent(Object.assign(new Event('pageshow'), { persisted: false }))
    expect(zurueckgesetzt).toBe(0)
    fenster.dispatchEvent(Object.assign(new Event('pageshow'), { persisted: true }))
    expect(zurueckgesetzt).toBe(1)

    abmelden()
    fenster.dispatchEvent(Object.assign(new Event('pageshow'), { persisted: true }))
    expect(zurueckgesetzt).toBe(1)
  })

  test('zeigt_knopf_gruppenflaeche_je_gruppe', () => {
    const html = renderToStaticMarkup(<KursKarte ansicht="lernen" kurs={kursInGruppe} onOeffnen={() => undefined} orgslug="anbieter-a" />)

    expect(html).toContain('Gruppe: Gruppe Nord')
    expect(html).toContain('Gruppe: Gruppe Süd')
    expect(html.split('Gruppenfläche öffnen').length - 1).toBe(2)
    expect(KNOPF_GRUPPENFLAECHE).toBe('Gruppenfläche öffnen')
  })

  test('klick_gruppenflaeche_sendet_gruppe_id', async () => {
    const geoeffnet: unknown[] = []
    const karte = KursKarte({
      ansicht: 'lernen', kurs: kursInGruppe, onOeffnen: (id, gruppe) => geoeffnet.push([id, gruppe]), orgslug: 'anbieter-a',
    })
    const knoepfe = buttons(karte).filter((element) => renderToStaticMarkup(element).includes('Gruppenfläche öffnen'))

    expect(knoepfe).toHaveLength(2)
    knoepfe[1].props.onClick?.()
    expect(geoeffnet).toEqual([['kurs-b', 9]])

    const aufrufe: Array<{ init?: RequestInit }> = []
    globalThis.fetch = (async (_input: RequestInfo | URL, init?: RequestInit) => {
      aufrufe.push({ init })
      return new Response(JSON.stringify({ url: 'https://huelle.example/x?gruppe=9' }), { status: 200 })
    }) as typeof fetch
    const ziele: string[] = []
    await aufDerFlaecheLernen('kurs-b', 'zugang', (url) => ziele.push(url), 9)
    expect(JSON.parse(String(aufrufe[0].init?.body))).toEqual({ course_id: 'kurs-b', gruppe_id: 9 })
    expect(ziele).toEqual(['https://huelle.example/x?gruppe=9'])
  })

  test('kein_gruppe_spaeter_text_mehr', () => {
    const html = renderToStaticMarkup(<KursKarte ansicht="lernen" kurs={kursInGruppe} onOeffnen={() => undefined} orgslug="anbieter-a" />)

    expect(html).not.toContain('späteren Schritt')
    expect(html).not.toContain('kommt in einem')
  })
})

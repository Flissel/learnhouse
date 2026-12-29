// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, expect, mock, test } from 'bun:test'

import { queryKeys } from '@lib/query/keys'

const navigation = await import('next/navigation')
mock.module('next/navigation', () => ({
  ...navigation,
  usePathname: () => '/course/k1/activity/l1/edit',
  useRouter: () => ({ push: () => undefined, refresh: () => undefined }),
}))
const { anmeldungAbbauen, buehneMitAnmeldung } = await import('@/tests/anmeldung')
const { default: EditorLoader } = await import('./EditorLoader')

afterEach(anmeldungAbbauen)

const FEHLER = 'Diese Lektion ist gerade nicht lesbar.'
const nichtLesbar = () => Response.json({ detail: FEHLER }, { status: 503 })
const lektion = {
  activity: { activity_uuid: 'activity_l1', activity_sub_type: 'SUBTYPE_DYNAMIC_EMBED', content: { embed_url: 'https://example.invalid/alt' } },
  course: { course_uuid: 'course_k1' }, org: { slug: 'anbieter-a' },
}
const laden = async (antwort: () => Response | Promise<Response>, profilDa?: (_von: string) => boolean) => {
  const seite = await buehneMitAnmeldung(<EditorLoader activityuuid="l1" courseid="k1" />, antwort, profilDa)
  return { seite, eingabe: () => seite.seite.querySelector<HTMLInputElement>('input') }
}

test('scheitert ein erneutes Laden, bleibt die geöffnete Lektion mit der Eingabe stehen', async () => {
  let erreichbar = true
  const { seite, eingabe } = await laden(() => (erreichbar ? Response.json(lektion) : nichtLesbar()))
  await seite.eingeben(eingabe(), 'https://example.invalid/neu')
  erreichbar = false

  await seite.client.invalidateQueries({ queryKey: queryKeys.activity.editorBootstrap('l1') })
  await seite.ruhe()

  expect(seite.client.getQueryState(queryKeys.activity.editorBootstrap('l1'))?.status).toBe('error')
  expect(eingabe()?.value).toBe('https://example.invalid/neu')
  expect(seite.text()).not.toContain(FEHLER)
})

test('kam die Lektion erst nach dem Abmelden an, gehört die Ansicht trotzdem der Person, die sie geöffnet hat', async () => {
  let ankommen: (_antwort: Response) => void = () => undefined
  let gefragt = 0
  const { seite, eingabe } = await laden(
    () => { gefragt += 1; return new Promise<Response>((fertig) => { ankommen = fertig }) }, () => false,
  )
  expect(gefragt).toBe(1)
  await seite.abgemeldetImAnderenTab()
  ankommen(Response.json(lektion))
  await seite.ruhe()
  await seite.eingeben(eingabe(), 'https://example.invalid/neu')
  await seite.spaeterAngemeldet(2)

  gefragt = 0
  await seite.druecken('Save')

  expect(gefragt).toBe(0)
  expect(eingabe()?.value).toBe('https://example.invalid/neu')
})

test('ohne Daten steht da, warum die Lektion nicht geladen werden konnte', async () => {
  const { seite } = await laden(nichtLesbar)
  expect(seite.text()).toContain(FEHLER)
  expect(seite.knopf('Zur Anmeldung')).toBeUndefined()
})

test('ohne Anmeldung führt der Weg zur Anmeldung und zurück in den Editor', async () => {
  for (const antwort of [nichtLesbar, () => new Promise<Response>(() => undefined)]) {
    const { seite } = await laden(antwort)
    await seite.abgemeldetImAnderenTab()
    expect(seite.knopf('Zur Anmeldung')?.getAttribute('href')).toBe(`/login?next=${encodeURIComponent('/course/k1/activity/l1/edit')}`)
    expect(seite.text()).not.toContain(FEHLER)
    await anmeldungAbbauen()
  }
})

test('wieder angemeldet öffnet sich der Editor', async () => {
  let erreichbar = false
  const { seite, eingabe } = await laden(() => (erreichbar ? Response.json(lektion) : nichtLesbar()))
  await seite.abgemeldetImAnderenTab()
  erreichbar = true
  await seite.spaeterAngemeldet(1)
  await seite.ruhe()
  expect(eingabe()?.value).toBe('https://example.invalid/alt')
})

test('ist die Lektion offen, bleibt sie beim Abmelden stehen', async () => {
  const { seite, eingabe } = await laden(() => Response.json(lektion))
  await seite.eingeben(eingabe(), 'https://example.invalid/neu')
  await seite.abgemeldetImAnderenTab()
  expect(eingabe()?.value).toBe('https://example.invalid/neu')
  expect(seite.knopf('Zur Anmeldung')).toBeUndefined()
})

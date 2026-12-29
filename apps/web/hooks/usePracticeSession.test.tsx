// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, mock, test } from 'bun:test'

const navigation = await import('next/navigation')
mock.module('next/navigation', () => ({
  ...navigation,
  useRouter: () => ({ push: () => undefined, refresh: () => undefined }),
}))
const { anmeldungAbbauen, buehneMitAnmeldung } = await import('@/tests/anmeldung')
const { default: LearningShell } = await import('@components/Learning/LearningShell')

const FormDataVonBun = globalThis.FormData
afterEach(async () => {
  globalThis.FormData = FormDataVonBun
  await anmeldungAbbauen()
})

const sitzung = (von: string) => ({
  session_id: `s${von}`, session_revision: 1, state: 'active', mode: 'training', progress: { completed: 0, total: 1 },
  task: { id: `t${von}`, type: 'open_response', prompt: `Aufgabe von ${von}`, options: [], source_refs: [] },
})

/** Person 1 has a task open and an answer in it that is not sent yet. */
const offeneAufgabe = async () => {
  const beantwortet: string[] = []
  const seite = await buehneMitAnmeldung(
    <LearningShell courses={[{ id: 'course_k1', name: 'Kurs' }]} orgslug="anbieter-a" state="ready" />,
    (url, von, init) => {
      if (von === 'anon') return Response.json({}, { status: 401 })
      if (url.endsWith('/answer')) beantwortet.push(`${von}: ${JSON.parse(String(init?.body)).answer.text}`)
      return Response.json({ state: 'ok', result: { session: sitzung(von) } })
    },
  )
  // Only the page's own one can read its form.
  globalThis.FormData = (window as Window & typeof globalThis).FormData
  await seite.tippen('meine Antwort')
  return { seite, beantwortet }
}

describe('Offene Aufgabe', () => {
  test('bleibt samt Antwort stehen, wenn die Anmeldung abläuft, und lässt sich nach der Rückkehr abgeben', async () => {
    const { seite, beantwortet } = await offeneAufgabe()

    await seite.abgemeldetImAnderenTab()
    expect(seite.text()).toContain('Aufgabe von 1')
    expect(seite.feld()?.value).toBe('meine Antwort')

    await seite.angemeldetImAnderenTab(1)
    expect(seite.feld()?.value).toBe('meine Antwort')
    await seite.druecken(seite.seite.querySelector('form button[type="submit"]'))
    expect(beantwortet).toEqual(['1: meine Antwort'])
  })

  test('niemand ist angemeldet: Abgeben sagt es, und die Antwort bleibt', async () => {
    const { seite, beantwortet } = await offeneAufgabe()
    await seite.abgemeldetImAnderenTab()

    await seite.druecken(seite.seite.querySelector('form button[type="submit"]'))

    expect(beantwortet).toEqual([])
    expect(seite.feld()?.value).toBe('meine Antwort')
    expect(seite.text()).toContain('Bitte melden Sie sich wieder an, Ihr Text bleibt hier stehen. Geht das Speichern danach noch nicht, kopieren Sie den Text und laden Sie die Seite neu.')
  })

  test('eine andere Person bekommt ihre eigene', async () => {
    const { seite, beantwortet } = await offeneAufgabe()
    await seite.abgemeldetImAnderenTab()
    await seite.angemeldetImAnderenTab(2)

    expect(seite.text()).toContain('Aufgabe von 2')
    expect(seite.text()).not.toContain('Aufgabe von 1')
    expect(seite.feld()?.value).toBe('')
    expect(beantwortet).toEqual([])
  })
})

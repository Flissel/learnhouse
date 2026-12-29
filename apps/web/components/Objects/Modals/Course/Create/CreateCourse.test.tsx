// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, test } from 'bun:test'

import { OrgContext } from '@components/Contexts/OrgContext'
import { Deutsch } from '@/tests/deutsch'
import '@/tests/navigation'
import { A, buehne, buehneAbbauen } from '@/tests/kontobuehne'
import { createNewCourse } from '@services/courses/courses'
import CreateCourseModal from './CreateCourse'

const originalFetch = globalThis.fetch
afterEach(() => {
  buehneAbbauen()
  globalThis.fetch = originalFetch
})

describe('Dialog „Neuer Kurs“', () => {
  test('schlägt „Alle in VibeMind“ vor und bietet „Nur bestimmte Personen“', async () => {
    const { seite, zeigen } = await buehne(
      <CreateCourseModal closeModal={() => undefined} orgslug="anbieter-a" />, () => Response.json({ id: 1 }),
    )
    await zeigen(A)
    const wahl = seite.querySelector('select')

    expect(Array.from(wahl?.options ?? []).map((option) => option.textContent)).toEqual(['Alle in VibeMind', 'Nur bestimmte Personen'])
    expect(wahl?.value).toBe('alle')
  })

  test('in der Demo gibt es nur „Nur bestimmte Personen“', async () => {
    const { seite, zeigen } = await buehne(
      <OrgContext.Provider value={{ org: { id: 1, slug: 'demo', is_demo: true }, isUserPartOfTheOrg: true, orgslug: 'demo' }}>
        <CreateCourseModal closeModal={() => undefined} orgslug="demo" />
      </OrgContext.Provider>, () => Response.json({ id: 1 }),
    )
    await zeigen(A)
    const wahl = seite.querySelector('select')

    expect(Array.from(wahl?.options ?? []).map((option) => option.textContent)).toEqual(['Nur bestimmte Personen'])
    expect(wahl?.value).toBe('bestimmte')
  })

  test('spricht Deutsch, auch bei Beschreibung und Bild', async () => {
    const { text, knopf, zeigen } = await buehne(
      <Deutsch><CreateCourseModal closeModal={() => undefined} orgslug="anbieter-a" /></Deutsch>, () => Response.json({ id: 1 }),
    )
    await zeigen(A)

    expect(text()).toContain('Beschreibung')
    expect(text()).not.toContain('Description')
    expect(knopf('Mit KI erzeugen')).toBeDefined()
  })

  test('schickt die Wahl und öffnet den Kurs nie ohne Anmeldung', async () => {
    const formulare: FormData[] = []
    globalThis.fetch = (async (_url: string, init?: RequestInit) => {
      formulare.push(init?.body as FormData)
      return Response.json({ id: 1 })
    }) as unknown as typeof fetch
    for (const sichtbarkeit of ['alle', 'bestimmte']) {
      await createNewCourse('1', { name: 'Kurs', description: 'Text', sichtbarkeit }, null, 'zugang')
    }

    expect(formulare.map((formular) => formular.get('sichtbarkeit'))).toEqual(['alle', 'bestimmte'])
    expect(formulare.map((formular) => formular.get('public'))).toEqual(['false', 'false'])
  })
})

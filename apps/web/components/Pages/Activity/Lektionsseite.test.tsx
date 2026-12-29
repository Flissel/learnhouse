// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, mock, test } from 'bun:test'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import '@/lib/i18n'
import texte from '@/locales/en.json'
import { renderToReadableStream, renderToStaticMarkup } from 'react-dom/server'

import type { UseSessionReturn } from '@components/Contexts/AuthContext'
import { SessionContext } from '@components/Contexts/LHSessionContext'
import { OrgContext } from '@components/Contexts/OrgContext'
import { queryKeys } from '@/lib/query/keys'
import { getActivityWithAuthHeader } from '@services/courses/activities'

const navigation = await import('next/navigation')
mock.module('next/navigation', () => ({
  ...navigation,
  usePathname: () => '/course/kurs-a/activity/lektion-a',
  useRouter: () => ({ push: () => undefined }),
  useSearchParams: () => new URLSearchParams(),
}))

const { default: ActivityClient, MarkStatus } = await import(
  '../../../app/orgs/[orgslug]/(withmenu)/course/[courseuuid]/activity/[activityid]/activity'
)

const { default: CourseClient } = await import('../../../app/orgs/[orgslug]/(withmenu)/course/[courseuuid]/course')

const originalFetch = globalThis.fetch
afterEach(() => {
  globalThis.fetch = originalFetch
})

const HINWEIS = 'Diese Lektion ist nicht verfügbar.'

const kurs = {
  id: 1, course_uuid: 'course_kurs-a', name: 'Bruchrechnen', org_id: 2, org_uuid: 'org_fremd', thumbnail_image: 'bild.png',
  creation_date: '2026-12-01T08:00:00', update_date: '2026-12-01T08:00:00',
  authors: [], chapters: [{ id: 1, chapter_uuid: 'chapter_a', name: 'Kapitel', activities: [] }],
}

async function seite(activity: unknown, activityid = 'lektion-a'): Promise<string> {
  const client = new QueryClient()
  client.setQueryData(queryKeys.courses.metaFor('kurs-a', 'anon'), kurs)
  client.setQueryData(queryKeys.activity.detail(activityid, 'anon'), activity)
  // Streams, because the page loads its parts lazily.
  const strom = await renderToReadableStream(
    <QueryClientProvider client={client}>
      <SessionContext.Provider value={{ data: null, status: 'unauthenticated', update: async () => undefined }}>
        <OrgContext.Provider value={{ org: { id: 1, org_uuid: 'org_eigen' }, isUserPartOfTheOrg: true, orgslug: 'anbieter-a' }}>
          <ActivityClient activity={null} activityid={activityid} course={null} courseuuid="kurs-a" orgslug="anbieter-a" />
        </OrgContext.Provider>
      </SessionContext.Provider>
    </QueryClientProvider>,
  )
  await strom.allReady
  return new Response(strom).text()
}

const ABGEMELDET: UseSessionReturn = { data: null, status: 'unauthenticated', update: async () => undefined }
const ANGEMELDET: UseSessionReturn = {
  data: { user: { id: 3 }, tokens: { access_token: 'zugang' } }, status: 'authenticated', update: async () => undefined,
}

/** The course page and the lesson page after the course could not be read. */
async function ohneKurs(session: UseSessionReturn, status: number): Promise<string[]> {
  const client = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  const person = session.data ? 3 : 'anon'
  client.getQueryCache().build(client, { queryKey: queryKeys.courses.metaFor('kurs-a', person) }).setState({
    status: 'error', fetchStatus: 'idle', error: Object.assign(new Error('nein'), { status }),
  })
  return Promise.all([
    <CourseClient course={null} courseuuid="kurs-a" key="kurs" orgslug="anbieter-a" serverError={null} />,
    <ActivityClient activity={null} activityid="lektion-a" course={null} courseuuid="kurs-a" key="lektion" orgslug="anbieter-a" />,
  ].map(async (inhalt) => {
    const strom = await renderToReadableStream(
      <QueryClientProvider client={client}>
        <SessionContext.Provider value={session}>
          <OrgContext.Provider value={{ org: { id: 1, org_uuid: 'org_eigen' }, isUserPartOfTheOrg: true, orgslug: 'anbieter-a' }}>
            {inhalt}
          </OrgContext.Provider>
        </SessionContext.Provider>
      </QueryClientProvider>,
    )
    await strom.allReady
    return new Response(strom).text()
  }))
}

async function antwort(status: number, body: unknown): Promise<unknown> {
  globalThis.fetch = (async () => new Response(JSON.stringify(body), { status })) as unknown as typeof fetch
  return getActivityWithAuthHeader('lektion-a', {}, 'zugang')
}

describe('Kurs nicht lesbar', () => {
  const ANMELDEN = 'Für diesen Kurs müssen Sie sich anmelden.'

  test('ohne Anmeldung führt der Weg zur Anmeldung und zurück zum Kurs, gleich ob es den Kurs gibt', async () => {
    for (const status of [401, 403, 404]) {
      const [kursseite, lektion] = await ohneKurs(ABGEMELDET, status)

      expect(kursseite).toContain(ANMELDEN)
      expect(lektion).toContain(ANMELDEN)
      expect(kursseite).toContain(`/login?next=${encodeURIComponent('/course/kurs-a')}"`)
      expect(lektion).toContain(`/login?next=${encodeURIComponent('/course/kurs-a/activity/lektion-a')}"`)
    }
    expect(await ohneKurs(ABGEMELDET, 403)).toEqual(await ohneKurs(ABGEMELDET, 404))
  })

  test('angemeldet oder bei einem Ausfall steht die Fehlermeldung da, kein endloses Laden', async () => {
    for (const html of await ohneKurs(ANGEMELDET, 403)) expect(html).toContain(texte.course.noPermission)
    for (const lage of [ohneKurs(ANGEMELDET, 500), ohneKurs(ABGEMELDET, 500)]) {
      for (const html of await lage) {
        expect(html).toContain(texte.course.loadError)
        expect(html).not.toContain(ANMELDEN)
      }
    }
  })
})

describe('Lektionsseite', () => {
  test('eine unbekannte oder nicht veröffentlichte Lektion (404) sagt, dass sie nicht verfügbar ist, und führt zurück zum Kurs', async () => {
    const html = await seite(await antwort(404, { detail: 'Activity not found' }))

    expect(html).toContain(HINWEIS)
    expect(html).toMatch(/href="[^"]*\/course\/kurs-a"/)
  })

  test('andere Antworten zeigen den Hinweis nicht', async () => {
    const lektion = {
      id: 5, activity_uuid: 'activity_lektion-a', name: 'Lektion', published: true, content: {}, details: {},
      activity_type: 'TYPE_DOCUMENT', activity_sub_type: 'SUBTYPE_DOCUMENT_PDF',
    }

    expect(await seite(await antwort(200, lektion))).not.toContain(HINWEIS)
  })

  test('das Kursende ist keine Lektion und bleibt die Abschlussseite', async () => {
    expect(await seite(await antwort(404, { detail: 'Activity not found' }), 'end')).not.toContain(HINWEIS)
  })

  test('das Kursbild kommt vom Anbieter des Kurses, nicht vom geöffneten', async () => {
    const html = await seite(await antwort(200, { activity_uuid: 'activity_x', published: true, content: {}, activity_type: 'x' }))

    expect(html).toContain('/orgs/org_fremd/courses/course_kurs-a/')
    expect(html).not.toContain('org_eigen')
  })

  test('als erledigt melden darf, wer angemeldet liest, auch ohne Mitgliedschaft beim geöffneten Anbieter', () => {
    const knopf = (angemeldet: boolean) => renderToStaticMarkup(
      <QueryClientProvider client={new QueryClient()}>
        <SessionContext.Provider
          value={{
            data: angemeldet ? { user: { id: 3 }, tokens: { access_token: 'zugang' } } : null,
            status: angemeldet ? 'authenticated' : 'unauthenticated', update: async () => undefined,
          }}
        >
          <OrgContext.Provider value={{ org: { id: 1 }, isUserPartOfTheOrg: false, orgslug: 'anbieter-a' }}>
            <MarkStatus activity={{ id: 5 }} activityid="lektion-a" course={kurs} orgslug="anbieter-a" trailData={{ runs: [] }} />
          </OrgContext.Provider>
        </SessionContext.Provider>
      </QueryClientProvider>,
    )

    expect(knopf(true)).toContain(texte.common.status)
    expect(knopf(false)).toBe('')
  })
})

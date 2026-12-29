// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { describe, expect, mock, test } from 'bun:test'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'

import { SessionContext } from '@components/Contexts/LHSessionContext'
import { OrgContext } from '@components/Contexts/OrgContext'
import '@/lib/i18n'
import texte from '@/locales/en.json'

const navigation = await import('next/navigation')
mock.module('next/navigation', () => ({
  ...navigation,
  useParams: () => ({ orgslug: 'anbieter-a', courseuuid: 'kurs-a' }),
  usePathname: () => '/course/kurs-a',
  useRouter: () => ({ push: () => undefined, refresh: () => undefined }),
}))

const { default: CoursesActions } = await import('./CoursesActions')
const { default: CourseActionsMobile } = await import('./CourseActionsMobile')
const { default: PaidCourseActivityDisclaimer } = await import('./PaidCourseActivityDisclaimer')

const GEOEFFNET = 1
const FREMD = 2

interface Lage {
  /** Provider of the course. */
  anbieter?: number
  anbieterName?: string
  angebote?: Array<Record<string, unknown>>
  /** Providers the signed-in person belongs to. */
  mitgliedBei?: number[]
  sichtbarkeit?: 'alle' | 'bestimmte' | null
  begonnen?: boolean
}

const AKTIONEN = [CoursesActions, CourseActionsMobile]

function seiten(lage: Lage = {}, teile = AKTIONEN): string[] {
  const { anbieter = FREMD, anbieterName, angebote = [], mitgliedBei = [], sichtbarkeit = null, begonnen = false } = lage
  // The session carries the roles as objects, whatever its type says.
  const roles = mitgliedBei.map((id) => ({ org: { id } })) as unknown as string[]
  const client = new QueryClient()
  client.setQueryData(['offers', 'by-resource', anbieter, 'course_kurs-a'], angebote)
  const kurs = { id: '7', course_uuid: 'course_kurs-a', org_id: anbieter, org_name: anbieterName, sichtbarkeit, authors: [], chapters: [] }
  const runs = begonnen ? [{ course: { course_uuid: 'course_kurs-a' }, steps: [] }] : []
  return teile.map((Aktionen) => renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <SessionContext.Provider
        value={{ data: { user: { id: 3 }, roles, tokens: { access_token: 'zugang' } }, status: 'authenticated', update: async () => undefined }}
      >
        <OrgContext.Provider value={{ org: { id: GEOEFFNET, slug: 'anbieter-a' }, isUserPartOfTheOrg: mitgliedBei.includes(GEOEFFNET), orgslug: 'anbieter-a' }}>
          <Aktionen course={kurs} courseuuid="kurs-a" orgslug="anbieter-a" trailData={{ runs }} />
        </OrgContext.Provider>
      </SessionContext.Provider>
    </QueryClientProvider>,
  ))
}

describe('Kurs beginnen', () => {
  const ANGEBOT = { offer_id: 4, offer_uuid: 'offer_4', offer_name: 'Vollzugang', offer_type: 'one_time', amount: 20, currency: 'EUR' }
  const KAUFSEITEN = [...AKTIONEN, PaidCourseActivityDisclaimer]

  test('ein Kurs des geöffneten Anbieters lässt sich in dessen Laden kaufen', () => {
    for (const html of seiten({ anbieter: GEOEFFNET, angebote: [ANGEBOT] }, KAUFSEITEN)) {
      expect(html).toContain('Vollzugang')
      expect(html).toContain('/store/offers/')
    }
  })

  test('ein fremder Kurs nennt seinen Anbieter, statt in den falschen Laden zu führen', () => {
    for (const html of seiten({ angebote: [ANGEBOT], anbieterName: 'Anbieter B' }, KAUFSEITEN)) {
      expect(html).toContain('Diesen Kurs gibt es bei Anbieter B.')
      expect(html).not.toContain('/store/offers/')
      expect(html).not.toContain('Vollzugang')
    }
    for (const html of seiten({ angebote: [ANGEBOT] }, KAUFSEITEN)) expect(html).toContain('Diesen Kurs gibt es bei einem anderen Anbieter.')
  })

  const BEITRETEN = texte.courses.join_organization
  const BEGINNEN = texte.courses.start_course

  test('wer nur beim Anbieter des Kurses Mitglied ist, beginnt ihn auch unter einem anderen', () => {
    for (const html of seiten({ mitgliedBei: [FREMD] })) {
      expect(html).toContain(BEGINNEN)
      expect(html).not.toContain(BEITRETEN)
    }
  })

  test('ein Kurs für „alle“ verlangt keine Mitgliedschaft bei seinem Anbieter', () => {
    for (const lage of [{ mitgliedBei: [GEOEFFNET] }, { anbieter: GEOEFFNET, mitgliedBei: [FREMD] }]) {
      for (const html of seiten({ ...lage, sichtbarkeit: 'alle' })) {
        expect(html).toContain(BEGINNEN)
        expect(html).not.toContain(BEITRETEN)
      }
    }
    for (const html of seiten({ sichtbarkeit: 'alle', begonnen: true })) expect(html).toContain(texte.courses.leave_course)
  })

  test('ohne Mitgliedschaft und ohne „alle“ steht „Mitglied werden“ zusätzlich da', () => {
    for (const html of seiten({ anbieter: GEOEFFNET, mitgliedBei: [FREMD], sichtbarkeit: 'bestimmte' })) {
      expect(html).toContain(BEITRETEN)
      expect(html).toContain(BEGINNEN)
    }
  })

  test('bei einem fremden Anbieter führt kein Beitritt zum falschen', () => {
    for (const html of seiten({ mitgliedBei: [GEOEFFNET] })) {
      expect(html).not.toContain(BEITRETEN)
      expect(html).toContain(BEGINNEN)
    }
  })
})

// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, test } from 'bun:test'
import toast from 'react-hot-toast'

import { CourseContext, CourseDispatchContext, type CourseState } from '@components/Contexts/CourseContext'
import { OrgContext } from '@components/Contexts/OrgContext'
import '@/tests/navigation'
import { A, buehne, buehneAbbauen } from '@/tests/kontobuehne'
import { CourseOverviewTop } from './CourseOverviewTop'

afterEach(buehneAbbauen)

const KURS: CourseState = {
  courseStructure: { course_uuid: 'course_k1', name: 'Kurs 1', thumbnail_image: 'bild.png' }, courseOrder: {}, pendingChanges: {},
  unsyncedChanges: {}, isSaved: true, isLoading: false, isSaving: false, saveError: null, withUnpublishedActivities: true, lastSyncedAt: null,
}

async function kopf(is_admin: boolean) {
  const seite = await buehne(
    <OrgContext.Provider value={{ org: { id: 1, slug: 'anbieter-a' }, isUserPartOfTheOrg: true, orgslug: 'anbieter-a' }}>
      <CourseContext.Provider value={KURS}>
        <CourseDispatchContext.Provider value={() => undefined}>
          <CourseOverviewTop params={{ orgslug: 'anbieter-a', courseuuid: 'k1', subpage: 'content' }} />
        </CourseDispatchContext.Provider>
      </CourseContext.Provider>
    </OrgContext.Provider>,
    (url) => {
      if (url.endsWith('/rights')) return Response.json({ permissions: { update: true }, roles: { is_admin } })
      return Response.json({ detail: { code: 'MFA_REQUIRED_BY_ORG', message: 'Two factors are required.' } }, { status: 403 })
    },
  )
  await seite.zeigen(A)
  return { ...seite, index: () => seite.seite.querySelector('[aria-label="Index course for AI"]') }
}

describe('Kopf des Kurseditors', () => {
  test('den KI-Index bietet er nur an, wem die API ihn erlaubt', async () => {
    const leitung = await kopf(false)
    expect(leitung.text()).toContain('Kurs 1')
    expect(leitung.index() === null).toBe(true)
    buehneAbbauen()
    expect((await kopf(true)).index() === null).toBe(false)
  })

  test('eine Absage in Objektform ist lesbar', async () => {
    const echt = toast.error
    const gemeldet: unknown[] = []
    toast.error = ((meldung: unknown) => { gemeldet.push(meldung); return '' }) as typeof toast.error
    try {
      const { druecken, index } = await kopf(true)
      await druecken(index())
    } finally {
      toast.error = echt
    }
    expect(gemeldet).toEqual(['Two factors are required.'])
  })
})

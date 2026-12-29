// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, mock, test } from 'bun:test'
import { useEffect } from 'react'

import { AssignmentContext } from '@components/Contexts/Assignments/AssignmentContext'
import { AssignmentsTaskProvider, useAssignmentsTaskDispatch } from '@components/Contexts/Assignments/AssignmentsTaskContext'
import type { UseSessionReturn } from '@components/Contexts/AuthContext'
import { OrgContext } from '@components/Contexts/OrgContext'
import * as navigation from 'next/navigation'
import { navigationStellen } from '@/tests/navigation'
import { A, buehne, buehneAbbauen } from '@/tests/kontobuehne'
import AssignmentTaskContentEdit from './_components/TaskEditor/Subs/AssignmentTaskContentEdit'
import AssignmentEdit from './page'

// The code task fetches these once it is shown; loaded only then, they would come after the page is gone.
await Promise.all([import('@codemirror/lang-python'), import('@uiw/codemirror-theme-tokyo-night')])

navigationStellen()
let adresse = ''
mock.module('next/navigation', () => ({
  ...navigation, useParams: () => ({ assignmentuuid: 'a1' }), useSearchParams: () => new URLSearchParams(adresse),
}))

afterEach(() => {
  buehneAbbauen()
  adresse = ''
})

const ANBIETER_A = { id: 1, slug: 'anbieter-a', org_uuid: 'org_a', config: { config: {} } }
const mitRechten = (courses: Record<string, boolean>, id = 1): UseSessionReturn => ({
  ...A, data: { ...A.data!, roles: [{ org: { id }, role: { id: 4, rights: { courses } } }] as unknown as string[] },
})
const AUFGABE = { assignment_uuid: 'assignment_a1', title: 'Aufgabe 1', course_uuid: 'course_k1', activity_uuid: 'activity_l1', org_slug: 'anbieter-a' }
const ABGABEN = /detail\.tabs\.submissions|Submissions/
const AUSWERTUNG = /detail\.tabs\.analytics|Analytics/

async function editor(sitzung: UseSessionReturn, is_owner: boolean) {
  const seite = await buehne(
    <OrgContext.Provider value={{ org: ANBIETER_A, isUserPartOfTheOrg: true, orgslug: 'anbieter-a' }}><AssignmentEdit /></OrgContext.Provider>,
    (url) => {
      if (url.endsWith('/rights')) return Response.json({ permissions: { update: true }, ownership: { is_owner }, roles: {} })
      return Response.json(/tasks|submissions/.test(url) ? [] : AUFGABE)
    },
  )
  await seite.zeigen(sitzung)
  await seite.ruhe()
  return seite
}

describe('Aufgaben-Editor', () => {
  test('Abgaben und Auswertung sieht nur, wer bewerten darf', async () => {
    for (const [rechte, eigen, darf] of [
      [{ action_update: true }, false, true],
      [{ action_update_own: true }, true, true],
      [{ action_update_own: true }, false, false],
      [{}, true, false], // a course lead without a role
    ] as const) {
      const { text } = await editor(mitRechten(rechte), eigen)
      expect(text()).toContain('Aufgabe 1')
      expect([ABGABEN.test(text()), AUSWERTUNG.test(text())]).toEqual([darf, darf])
      buehneAbbauen()
    }
  })

  test('auch über die Adresse kommt sonst niemand zu den Abgaben', async () => {
    adresse = 'subpage=submissions'
    const { anfragen, text } = await editor(mitRechten({}), true)
    expect(text()).toContain('Aufgabe 1')
    expect(anfragen.filter((anfrage) => anfrage.includes('submissions'))).toEqual([])
  })
})

/** With one address for all providers only the course tells whose it is: Anbieter A is open. */
describe('Aufgabe eines anderen Anbieters', () => {
  async function fremde(sitzung: UseSessionReturn, anbieter: () => Response | Promise<Response>) {
    const seite = await buehne(
      <OrgContext.Provider value={{ org: ANBIETER_A, isUserPartOfTheOrg: true, orgslug: 'anbieter-a' }}><AssignmentEdit /></OrgContext.Provider>,
      (url) => {
        if (url.includes('/orgs/slug/')) return anbieter()
        if (url.endsWith('/rights')) return Response.json({ permissions: { update: true }, ownership: { is_owner: false }, roles: {} })
        return Response.json(/tasks|submissions/.test(url) ? [] : { ...AUFGABE, org_slug: 'anbieter-b' })
      },
    )
    await seite.zeigen(sitzung)
    await seite.ruhe()
    return seite
  }
  const anbieterB = () => Response.json({ ...ANBIETER_A, id: 2, slug: 'anbieter-b', org_uuid: 'org_b' })

  test('bewerten darf, wer bei seinem Anbieter die Rolle hat', async () => {
    for (const [org, darf] of [[1, false], [2, true]] as const) {
      const seite = await fremde(mitRechten({ action_update: true }, org), anbieterB)
      expect(seite.anfragen.filter((anfrage) => anfrage.includes('/orgs/slug/anbieter-b'))).toHaveLength(1)
      expect([seite.text().includes('Aufgabe 1'), ABGABEN.test(seite.text())]).toEqual([true, darf])
      buehneAbbauen()
    }
  })

  test('der Weg zurück führt beim geöffneten Anbieter dorthin, wo jemand etwas verwalten darf', async () => {
    const admin = (org: number): UseSessionReturn => ({
      ...A, data: { ...A.data!, roles: [{ org: { id: org }, role: { id: 1, rights: { dashboard: { action_access: true } } } }] as unknown as string[] },
    })
    for (const [org, ziele] of [[1, ['/dash/assignments']], [2, ['/verwaltung', '/dash/courses/course/k1/content']]] as const) {
      const { seite } = await fremde(admin(org), anbieterB)
      expect(Array.from(seite.querySelectorAll('nav a')).map((link) => link.getAttribute('href'))).toEqual([...ziele])
      buehneAbbauen()
    }
  })

  test('lässt sich die Aufgabe nicht laden, steht da, warum', async () => {
    const seite = await buehne(
      <OrgContext.Provider value={{ org: ANBIETER_A, isUserPartOfTheOrg: true, orgslug: 'anbieter-a' }}><AssignmentEdit /></OrgContext.Provider>,
      () => Response.json({ detail: { code: 'MFA_REQUIRED_BY_ORG', message: 'Zwei Faktoren sind hier verlangt.' } }, { status: 403 }),
    )
    await seite.zeigen(A)
    expect(seite.text()).toContain('Zwei Faktoren sind hier verlangt.')
  })

  test('bis er geladen ist, wird gewartet', async () => {
    const seite = await fremde(mitRechten({ action_update: true }), () => new Promise<Response>(() => undefined))
    expect(seite.text()).not.toContain('Aufgabe 1')
  })
})

describe('Inhalt einer Frage', () => {
  const INHALT = {
    QUIZ: { questions: [{ questionUUID: 'f1', questionText: '2 + 2?', options: [{ optionUUID: 'o1', text: '4', type: 'text', fileID: '' }] }] },
    FORM: { questions: [{ questionUUID: 'f1', questionText: '2 + 2 =', blanks: [{ blankUUID: 'b1', placeholder: '?' }] }] },
    SHORT_ANSWER: { prompt: '2 + 2?' },
    NUMBER_ANSWER: { prompt: '2 + 2?', tolerance: 0 },
    CODE: { language_id: 71, starter_code: '', test_cases: [] },
  }
  const SPEICHERN = /^(common\.save|Save)$/

  function Gewaehlt() {
    const dispatch = useAssignmentsTaskDispatch()
    useEffect(() => dispatch({ type: 'setSelectedAssignmentTaskUUID', payload: 'task_1' }), [dispatch])
    return <AssignmentTaskContentEdit />
  }

  async function frage(art: keyof typeof INHALT, answer_key_withheld: boolean) {
    const seite = await buehne(
      <OrgContext.Provider value={{ org: ANBIETER_A, isUserPartOfTheOrg: true, orgslug: 'anbieter-a' }}>
        <AssignmentContext.Provider value={{ assignment_object: AUFGABE, assignment_tasks: [], course_object: { course_uuid: 'course_k1' } }}>
          <AssignmentsTaskProvider><Gewaehlt /></AssignmentsTaskProvider>
        </AssignmentContext.Provider>
      </OrgContext.Provider>,
      () => Response.json({ assignment_task_uuid: 'task_1', assignment_type: art, contents: INHALT[art], answer_key_withheld }),
    )
    await seite.zeigen(A)
    await seite.ruhe()
    return { ...seite, speichern: () => Array.from(seite.seite.querySelectorAll('div, button, p')).filter((e) => SPEICHERN.test(e.textContent?.trim() ?? '')).length }
  }

  test('ohne ihre Lösungen geladen, lässt sie sich nicht speichern', async () => {
    for (const art of Object.keys(INHALT) as Array<keyof typeof INHALT>) {
      const gekuerzt = await frage(art, true)
      expect([art, gekuerzt.speichern()]).toEqual([art, 0])
      expect(gekuerzt.text()).toContain('ohne ihre Lösungen geladen')
      buehneAbbauen()
      const ganz = await frage(art, false)
      expect(ganz.speichern()).toBeGreaterThan(0)
      expect(ganz.text()).not.toContain('ohne ihre Lösungen geladen')
      buehneAbbauen()
    }
  })
})

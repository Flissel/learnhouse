// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, test } from 'bun:test'

import type { UseSessionReturn } from '@components/Contexts/AuthContext'
import { OrgContext } from '@components/Contexts/OrgContext'
import { queryKeys } from '@/lib/query/keys'
import { navigationStellen, ort } from '@/tests/navigation'
import { A, ABGEMELDET, buehne, buehneAbbauen } from '@/tests/kontobuehne'
import AdminAuthorization from './AdminAuthorization'

// A file before this one may have put its own navigation in place.
navigationStellen()

afterEach(() => {
  buehneAbbauen()
  ort.pfad = '/'
})

const mitRolle = (id: number, zugang: boolean): UseSessionReturn => ({
  ...A,
  data: { ...A.data!, roles: [{ org: { id: 1 }, role: { id, rights: { dashboard: { action_access: zugang } } } }] as unknown as string[] },
})
const TEILNEHMEND = mitRolle(4, false)

async function tuer(pfad: string, sitzung: UseSessionReturn, rechte: (_url: string) => Response | Promise<Response>) {
  ort.pfad = pfad
  const seite = await buehne(
    <OrgContext.Provider value={{ org: { id: 1, slug: 'anbieter-a' }, isUserPartOfTheOrg: true, orgslug: 'anbieter-a' }}>
      <AdminAuthorization authorizationMode="page"><p>Inhalt der Seite</p></AdminAuthorization>
    </OrgContext.Provider>,
    rechte,
  )
  await seite.zeigen(sitzung)
  return seite
}
const darf = (update: boolean) => () => Response.json({ permissions: { update } })

describe('Zugang zum Kurseditor', () => {
  const KURS = '/dash/courses/course/kurs-a/content'

  test('die Leitung ohne Anbieterrolle kommt in den Editor ihres Kurses', async () => {
    const seite = await tuer(KURS, TEILNEHMEND, darf(true))
    expect(seite.text()).toContain('Inhalt der Seite')
    expect(seite.anfragen.map((anfrage) => anfrage.replace(/^1 .*\/courses\//, ''))).toEqual(['course_kurs-a/rights'])
  })

  test('ohne Recht an diesem Kurs nicht', async () => {
    expect((await tuer(KURS, TEILNEHMEND, darf(false))).text()).not.toContain('Inhalt der Seite')
  })

  test('das Recht an einem Kurs öffnet keine andere Seite', async () => {
    for (const pfad of ['/dash', '/dash/courses', '/dash/courses/course', '/dash/users/settings/users']) {
      const seite = await tuer(pfad, TEILNEHMEND, darf(true))
      expect(seite.text()).not.toContain('Inhalt der Seite')
      expect(seite.anfragen).toEqual([])
      buehneAbbauen()
    }
  })

  test('auch nicht beim Weitergehen aus dem Editor', async () => {
    const seite = await tuer(KURS, TEILNEHMEND, darf(true))
    ort.pfad = '/dash/courses'
    await seite.zeigen({ ...TEILNEHMEND })
    expect(seite.text()).not.toContain('Inhalt der Seite')
  })

  test('von Kurs B zu Kurs A: jeder nach seinem Recht, und die Absage blitzt nicht noch einmal auf', async () => {
    let antworten: (_antwort: Response) => void = () => undefined
    const seite = await tuer('/dash/courses/course/kurs-b/content', TEILNEHMEND, (url) =>
      url.includes('kurs-b') ? darf(false)() : new Promise<Response>((fertig) => { antworten = fertig }))
    const absage = seite.text()
    expect(absage).not.toContain('Inhalt der Seite')

    ort.pfad = KURS
    await seite.zeigen({ ...TEILNEHMEND })
    expect(seite.text()).not.toBe(absage)
    expect(seite.text()).not.toContain('Inhalt der Seite')
    antworten(darf(true)())
    await seite.ruhe()
    expect(seite.text()).toContain('Inhalt der Seite')

    ort.pfad = '/dash/courses/course/kurs-b/content'
    await seite.zeigen({ ...TEILNEHMEND })
    expect(seite.text()).toBe(absage)
  })

  test('abgemeldet bleibt der Editor stehen und die Antwort erhalten, wie lange es auch dauert', async () => {
    const seite = await tuer(KURS, TEILNEHMEND, darf(true))
    await seite.zeigen(ABGEMELDET)
    expect(seite.text()).toContain('Inhalt der Seite')
    // An answer nobody holds is dropped after some minutes, and a loading screen would take the editor's place.
    expect(seite.client.getQueryCache().find({ queryKey: queryKeys.courses.rights('course_kurs-a', 1) })?.getObserversCount()).toBe(1)
  })

  test('Rechte und Aufgabe werden je Person abgelegt', async () => {
    const seite = await tuer('/dash/assignments/a1', TEILNEHMEND, (url) =>
      url.endsWith('/rights') ? darf(true)() : Response.json({ course_uuid: 'course_kurs-a' }))
    const abgelegt = seite.client.getQueryCache().getAll()
    expect(abgelegt.filter(({ state }) => state.data !== undefined).map(({ queryKey }) => queryKey.at(-1))).toEqual([1, 1])
  })

  test('ohne Zugriffstoken endet das Warten mit der Bitte, sich neu anzumelden', async () => {
    const seite = await tuer(KURS, { ...TEILNEHMEND, data: { ...TEILNEHMEND.data!, tokens: undefined } }, darf(true))
    expect(seite.text()).toContain('Your session expired')
    expect(seite.text()).not.toContain('Inhalt der Seite')
  })

  test('wer die Rolle hat, wird nicht nach Kursrechten gefragt', async () => {
    const seite = await tuer(KURS, mitRolle(1, true), darf(false))
    expect(seite.text()).toContain('Inhalt der Seite')
    expect(seite.anfragen).toEqual([])
  })
})

describe('Zugang zu einer Aufgabe', () => {
  const AUFGABE = '/dash/assignments/aufgabe-1'
  const dienst = (update: boolean) => (url: string) =>
    url.endsWith('/assignments/assignment_aufgabe-1') ? Response.json({ course_uuid: 'course_kurs-a' }) : darf(update)()

  test('die Leitung des Kurses, zu dem sie gehört, darf hinein', async () => {
    const seite = await tuer(AUFGABE, TEILNEHMEND, dienst(true))
    expect(seite.text()).toContain('Inhalt der Seite')
    expect(seite.anfragen.map((anfrage) => anfrage.replace(/^1 .*\/api\/v1\//, '')))
      .toEqual(['assignments/assignment_aufgabe-1', 'courses/course_kurs-a/rights'])
  })

  test('ohne Recht an dem Kurs, ohne die Aufgabe und bei der Übersicht nicht', async () => {
    for (const [pfad, antworten] of [
      [AUFGABE, dienst(false)],
      [AUFGABE, () => Response.json({ detail: 'Assignment not found' }, { status: 404 })],
      [AUFGABE, () => Response.json({ course_uuid: null, permissions: { update: true } })],
      ['/dash/assignments', dienst(true)],
    ] as const) {
      const seite = await tuer(pfad, TEILNEHMEND, antworten)
      expect(seite.text()).not.toContain('Inhalt der Seite')
      expect(seite.text()).not.toBe('')
      buehneAbbauen()
    }
  })
})

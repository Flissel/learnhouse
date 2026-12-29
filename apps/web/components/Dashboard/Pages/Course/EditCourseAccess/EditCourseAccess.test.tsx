// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, spyOn, test } from 'bun:test'

import type { UseSessionReturn } from '@components/Contexts/AuthContext'
import { CourseProvider } from '@components/Contexts/CourseContext'
import { OrgContext } from '@components/Contexts/OrgContext'
import { Deutsch } from '@/tests/deutsch'
import '@/tests/navigation'
import { A, buehne, buehneAbbauen } from '@/tests/kontobuehne'
import EditCourseAccess from './EditCourseAccess'

afterEach(buehneAbbauen)

const mitRolle = (darf: boolean): UseSessionReturn => ({
  ...A,
  data: { ...A.data!, roles: [
    { org: { id: 1 }, role: { id: darf ? 2 : 4, rights: { usergroups: { action_create: darf, action_read: true, action_delete: darf } } } },
  ] as unknown as string[] },
})
const VERKNUEPFEN = 'Mit einer Benutzergruppe verknüpfen'
const LOESEN = 'Verknüpfung löschen'
const OEFFENTLICH = 'Öffentlich'
const SATZ = 'Alle in VibeMind können diesen Kurs lesen.'

async function reiter(sitzung: UseSessionReturn, sichtbarkeit: string | null, published = true, gruppen = ['Gruppe Nord']) {
  const seite = await buehne(
    <OrgContext.Provider value={{ org: { id: 1, slug: 'anbieter-a' }, isUserPartOfTheOrg: true, orgslug: 'anbieter-a' }}>
      <CourseProvider courseuuid="k1"><Deutsch><EditCourseAccess orgslug="anbieter-a" /></Deutsch></CourseProvider>
    </OrgContext.Provider>,
    (url) => Response.json(url.includes('usergroups/resource')
      ? gruppen.map((name, id) => ({ id, name }))
      : { course_uuid: 'course_k1', name: 'Kurs 1', public: false, published, sichtbarkeit }),
  )
  await seite.zeigen(sitzung)
  await seite.ruhe() // the groups are asked for once the course is there
  return seite
}

describe('Reiter „Zugriff“', () => {
  test('wer Gruppen weder verknüpfen noch lösen darf, sieht sie ohne Knöpfe; der Zugang bleibt schaltbar', async () => {
    const leitung = await reiter(mitRolle(false), 'bestimmte')
    expect(leitung.text()).toContain('Gruppe Nord')
    expect(leitung.text()).not.toContain(VERKNUEPFEN)
    expect(leitung.text()).not.toContain(LOESEN)
    expect(leitung.text()).toContain(OEFFENTLICH)
    buehneAbbauen()

    const mitRecht = await reiter(mitRolle(true), 'bestimmte')
    expect(mitRecht.text()).toContain(VERKNUEPFEN)
    expect(mitRecht.text()).toContain(LOESEN)
  })

  test('sagt, wo die Sichtbarkeit in VibeMind eingestellt wird, und führt dorthin', async () => {
    const seite = await reiter(mitRolle(false), 'bestimmte')
    expect(seite.text()).toContain('Wer den Kurs in VibeMind sieht, stellen Sie in der Verwaltung ein.')
    expect(seite.knopf('Verwaltung')?.getAttribute('href')).toBe('/verwaltung')
  })

  test('zählt die Gruppen auf Deutsch und zeigt mehrere ohne Meldung von React', async () => {
    const meldungen = spyOn(console, 'error').mockImplementation(() => undefined)
    try {
      expect((await reiter(mitRolle(false), 'bestimmte')).text()).toContain('1 Gruppe')
      buehneAbbauen()
      const seite = await reiter(mitRolle(false), 'bestimmte', true, ['Gruppe Nord', 'Gruppe Süd'])
      expect(seite.text()).toContain('2 Gruppen')
      expect(seite.text()).toContain('Aktiv')
      expect(seite.text()).not.toMatch(/Active|group/)
      expect(meldungen.mock.calls.filter(([meldung]: unknown[]) => String(meldung).includes('unique "key"'))).toEqual([])
    } finally {
      meldungen.mockRestore()
    }
  })

  test('ist der Kurs für alle offen, steht das da', async () => {
    expect((await reiter(mitRolle(false), 'alle')).text()).toContain(SATZ)
    for (const sichtbarkeit of ['bestimmte', null]) {
      buehneAbbauen()
      expect((await reiter(mitRolle(false), sichtbarkeit)).text()).not.toContain(SATZ)
    }
    buehneAbbauen()
    expect((await reiter(mitRolle(false), 'alle', false)).text()).not.toContain(SATZ) // a draft
  })
})

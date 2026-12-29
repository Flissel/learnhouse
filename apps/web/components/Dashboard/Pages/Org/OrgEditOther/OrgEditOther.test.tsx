// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, test } from 'bun:test'

import type { UseSessionReturn } from '@components/Contexts/AuthContext'
import { OrgContext } from '@components/Contexts/OrgContext'
import '@/tests/navigation'
import { A, buehne, buehneAbbauen } from '@/tests/kontobuehne'
import OrgEditOther from './OrgEditOther'

afterEach(buehneAbbauen)

const mitRolle = (id: number): UseSessionReturn => ({
  ...A, data: { ...A.data!, roles: [{ org: { id: 1 }, role: { id } }] as unknown as string[] },
})
const org = { id: 1, slug: 'anbieter-a', scripts: { scripts: [{ name: 'Zähler', content: 'zaehle()' }] } }

async function einstellungen(rolle: number) {
  const seite = await buehne(
    <OrgContext.Provider value={{ org, isUserPartOfTheOrg: true, orgslug: 'anbieter-a' }}><OrgEditOther /></OrgContext.Provider>,
    () => Response.json(null),
  )
  await seite.zeigen(mitRolle(rolle))
  return seite
}

/** The key without i18n, the text once another test has started it. */
const HINZUFUEGEN = /scripts\.add_script|Add Script/

describe('Skripte einer Organisation', () => {
  test('role_id 2 sieht den Hinweis statt der Felder', async () => {
    const { text } = await einstellungen(2)
    expect(text()).toContain('Skripte kann nur ein Admin ändern.')
    expect(text()).not.toContain('zaehle()')
    expect(text()).not.toMatch(HINZUFUEGEN)
  })

  test('ein Admin sieht die Felder', async () => {
    const { text } = await einstellungen(1)
    expect(text()).not.toContain('Skripte kann nur ein Admin ändern.')
    expect(text()).toContain('zaehle()')
    expect(text()).toMatch(HINZUFUEGEN)
  })
})

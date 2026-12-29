// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, expect, test } from 'bun:test'
import { useState } from 'react'

import { OrgContext, useOrg } from '@components/Contexts/OrgContext'
import '@/tests/navigation'
import { A, buehne, buehneAbbauen } from '@/tests/kontobuehne'
import KursAnbieter from './KursAnbieter'

afterEach(buehneAbbauen)

function Editor() {
  const org = useOrg() as { name: string }
  return <><p>{org.name}</p><textarea /></>
}

/** The answer to a change comes without the provider and takes the place of the course. */
function Seite() {
  const [slug, setSlug] = useState<string | undefined>('anbieter-b')
  return <><button onClick={() => setSlug(undefined)}>Gespeichert</button><KursAnbieter slug={slug}><Editor /></KursAnbieter></>
}

test('verliert der Kurs seinen Anbieter beim Speichern, bleibt der Editor samt Text stehen', async () => {
  const seite = await buehne(
    <OrgContext.Provider value={{ org: { id: 1, name: 'Anbieter A' }, isUserPartOfTheOrg: true, orgslug: 'anbieter-a' }}><Seite /></OrgContext.Provider>,
    () => Response.json({ id: 2, name: 'Anbieter B', slug: 'anbieter-b' }),
  )
  await seite.zeigen(A)
  expect(seite.text()).toContain('Anbieter B')
  await seite.tippen('Mein Text')
  await seite.druecken('Gespeichert')
  expect(seite.text()).toContain('Anbieter B')
  expect(seite.feld()?.value).toBe('Mein Text')
  expect(seite.anfragen).toHaveLength(1)
})

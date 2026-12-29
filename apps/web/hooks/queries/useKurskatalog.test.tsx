// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, mock, test } from 'bun:test'

import { OrgContext } from '@components/Contexts/OrgContext'

const navigation = await import('next/navigation')
mock.module('next/navigation', () => ({
  ...navigation,
  useRouter: () => ({ push: () => undefined, refresh: () => undefined }),
}))
const { A, buehne, buehneAbbauen } = await import('@/tests/kontobuehne')
const { useKurskatalog } = await import('./useKurskatalog')

afterEach(buehneAbbauen)

const stand = (kurse: unknown[]) => Response.json({ kurse, rollen: [], darf_verwalten: false })
const liste = (...namen: string[]) =>
  Response.json(namen.map((name) => ({ course_uuid: `course_${name}`, name, org_id: 1, published: true })))
const ausfall = () => Response.json({}, { status: 503 })

function Seite() {
  const { zustand, liste: quelle, uebenFehlt, neuLaden } = useKurskatalog('anbieter-a')
  const kurse = zustand.art === 'bereit' ? zustand.daten.kurse.map((kurs) => kurs.titel).join() : zustand.art
  return <><p>{`${kurse} | ${quelle} | ${uebenFehlt}`}</p><button onClick={neuLaden}>Erneut</button></>
}

async function gezeigt(uebersicht: () => Response, anbieter: () => Response): Promise<string> {
  const seite = await buehne(
    <OrgContext.Provider value={{ org: { id: 1, org_uuid: 'org_a' }, isUserPartOfTheOrg: true, orgslug: 'anbieter-a' }}><Seite /></OrgContext.Provider>,
    (url) => (url.includes('/kursuebersicht') ? uebersicht() : anbieter()),
  )
  await seite.zeigen(A)
  // The overview asks a second time before it gives up.
  for (let runde = 0; runde < 8; runde += 1) await seite.ruhe()
  return seite.text()
}

describe('Kurskatalog', () => {
  test('sagt, welche der beiden Quellen fehlt', async () => {
    expect(await gezeigt(() => stand([]), () => liste('a'))).toBe('a | bereit | falseErneut')
    expect(await gezeigt(ausfall, () => liste('a'))).toBe('a | bereit | trueErneut')
    expect(await gezeigt(ausfall, ausfall)).toBe('fehler | fehler | falseErneut')
  }, 20_000)
  test('beim erneuten Versuch bleiben die Kurse und der Hinweis stehen', async () => {
    let zweiter: ((_antwort: Response) => void) | undefined
    let wieder = false
    const seite = await buehne(
      <OrgContext.Provider value={{ org: { id: 1, org_uuid: 'org_a' }, isUserPartOfTheOrg: true, orgslug: 'anbieter-a' }}><Seite /></OrgContext.Provider>,
      (url) => {
        if (!url.includes('/kursuebersicht')) return liste('a')
        return wieder ? new Promise<Response>((fertig) => { zweiter = fertig }) : ausfall()
      },
    )
    await seite.zeigen(A)
    for (let runde = 0; runde < 8; runde += 1) await seite.ruhe()
    expect(seite.text()).toContain('a | bereit | trueErneut')
    wieder = true

    await seite.druecken('Erneut')
    expect(seite.text()).toContain('a | bereit | trueErneut')

    zweiter?.(stand([]))
    await seite.ruhe()
    expect(seite.text()).toContain('a | bereit | falseErneut')
  }, 20_000)
})

// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, mock, test } from 'bun:test'

import type { UseSessionReturn } from '@components/Contexts/AuthContext'
import { OrgContext } from '@components/Contexts/OrgContext'
import { navigationStellen, ort } from '@/tests/navigation'
import { A, buehne, buehneAbbauen } from '@/tests/kontobuehne'
import CourseOverviewPage from './page'

navigationStellen()
// Next hands a picture over with its size, Bun only its path.
mock.module('@/public/empty_thumbnail.png', () => ({ default: { src: '/empty_thumbnail.png', height: 57, width: 100 } }))

afterEach(() => {
  buehneAbbauen()
  ort.gerufen.length = 0
})

async function editor(subpage: string, action_update: boolean) {
  const sitzung: UseSessionReturn = {
    ...A, data: { ...A.data!, roles: [{ org: { id: 1 }, role: { id: 4, rights: { organizations: { action_update } } } }] as unknown as string[] },
  }
  const params = Promise.resolve({ orgslug: 'anbieter-a', courseuuid: 'k1', subpage })
  const seite = await buehne(
    <OrgContext.Provider value={{ org: { id: 1, slug: 'anbieter-a' }, isUserPartOfTheOrg: true, orgslug: 'anbieter-a' }}>
      <CourseOverviewPage params={params} />
    </OrgContext.Provider>,
    (url) => Response.json(url.endsWith('/rights')
      ? { permissions: { update: true }, roles: {} } : { course_uuid: 'course_k1', org_slug: 'anbieter-a', name: 'Kurs 1', thumbnail_image: 'bild.png' }),
  )
  await seite.zeigen(sitzung)
  return Array.from(seite.seite.querySelectorAll('a')).map((link) => link.getAttribute('href')).filter((ziel) => ziel?.endsWith('/analytics'))
}

describe('Reiter des Kurseditors', () => {
  test('die Auswertung sieht nur, wer die Organisation verwalten darf', async () => {
    expect(await editor('nirgends', true)).toHaveLength(1)
    buehneAbbauen()
    ort.gerufen.length = 0
    expect(await editor('analytics', false)).toEqual([])
    expect(ort.gerufen).toContain('/dash/courses/course/k1/general')
  })
})

/** With one address for all providers only the course tells whose it is: Anbieter A is open. */
describe('Kurs eines anderen Anbieters', () => {
  const merkmale = (certifications: boolean) => ({ config: { config: {
    plan: 'enterprise', resolved_features: { certifications: { enabled: certifications }, seo: { enabled: certifications } },
  } } })
  const ANBIETER_A = { id: 1, slug: 'anbieter-a', org_uuid: 'org_a', name: 'Anbieter A', ...merkmale(true) }
  const ANBIETER_B = { id: 2, slug: 'anbieter-b', org_uuid: 'org_b', name: 'Anbieter B', ...merkmale(false) }
  const ALLES = { read: true, update: true, update_content: true, manage_access: true, manage_contributors: true, create_certifications: true }
  const ROOT: UseSessionReturn = { ...A, data: { ...A.data!, user: { id: 1, is_superadmin: true }, roles: [] } }
  const mitRolle = (org: number): UseSessionReturn => ({
    ...A, data: { ...A.data!, roles: [
      { org: { id: org }, role: { id: 1, rights: { organizations: { action_update: true }, dashboard: { action_access: true } } } },
    ] as unknown as string[] },
  })

  async function kursseite(
    subpage: string, sitzung = ROOT, org_slug = 'anbieter-b', anbieter: () => Response | Promise<Response> = () => Response.json(ANBIETER_B),
    kurs?: () => Response,
  ) {
    const params = Promise.resolve({ orgslug: 'anbieter-a', courseuuid: 'k1', subpage })
    const seite = await buehne(
      <OrgContext.Provider value={{ org: ANBIETER_A, isUserPartOfTheOrg: true, orgslug: 'anbieter-a' }}>
        <CourseOverviewPage params={params} />
      </OrgContext.Provider>,
      (url) => {
        if (url.endsWith('/rights')) return Response.json({ permissions: ALLES, ownership: {}, roles: {} })
        if (url.includes('/orgs/slug/')) return anbieter()
        if (url.includes('/meta')) {
          if (kurs) return kurs()
          return Response.json({
            course_uuid: 'course_k1', org_slug, name: 'Kurs 1', thumbnail_image: 'bild.png', thumbnail_type: 'image', public: false, chapters: [],
          })
        }
        return Response.json([])
      },
    )
    await seite.zeigen(sitzung)
    await seite.ruhe()
    await seite.ruhe()
    return seite
  }
  const bilder = (seite: Document) => Array.from(seite.querySelectorAll('img')).map((bild) => bild.getAttribute('src') ?? '').join(' ')
  const auswertung = (seite: Document) => seite.querySelectorAll('a[href$="/analytics"]').length

  test('Vorschaubild, Gruppen und Personensuche sind die seines Anbieters', async () => {
    const allgemein = await kursseite('general')
    expect(bilder(allgemein.seite)).toContain('org_b')
    expect(bilder(allgemein.seite)).not.toContain('org_a')
    buehneAbbauen()

    const zugriff = await kursseite('access')
    expect(zugriff.anfragen.filter((anfrage) => anfrage.includes('org_id=')).map((anfrage) => anfrage.split('org_id=')[1])).toEqual(['2'])
    buehneAbbauen()

    const beteiligte = await kursseite('contributors')
    await beteiligte.eingeben(beteiligte.seite.querySelector('input[type="text"], input:not([type])'), 'Muster')
    await new Promise((fertig) => setTimeout(fertig, 600))
    await beteiligte.ruhe()
    const gesucht = beteiligte.anfragen.filter((anfrage) => anfrage.includes('/search/'))
    expect(gesucht).toHaveLength(1)
    expect(gesucht[0]).toContain('/search/org_slug/anbieter-b?')
  })

  test('Zertifikate und Funktionsschalter richten sich nach seinem Anbieter', async () => {
    const aus = await kursseite('certification')
    expect(aus.anfragen.filter((anfrage) => anfrage.includes('/certifications/'))).toEqual([])
    buehneAbbauen()

    const an = await kursseite('certification', ROOT, 'anbieter-b', () => Response.json({ ...ANBIETER_B, ...merkmale(true) }))
    const gefragt = an.anfragen.filter((anfrage) => anfrage.includes('/certifications/'))
    expect(gefragt).toHaveLength(1)
    expect(gefragt[0]).toContain('org_id=2')
  })

  test('was jemand darf, entscheidet die Rolle bei seinem Anbieter', async () => {
    for (const [sitzung, reiter] of [[ROOT, 1], [mitRolle(1), 0], [mitRolle(2), 1]] as const) {
      expect(auswertung((await kursseite('general', sitzung)).seite)).toBe(reiter)
      buehneAbbauen()
    }
  })

  test('bis er geladen ist, wird gewartet und nichts vom geöffneten gezeigt', async () => {
    let antworten: (_antwort: Response) => void = () => undefined
    const seite = await kursseite('access', ROOT, 'anbieter-b', () => new Promise<Response>((fertig) => { antworten = fertig }))
    expect(seite.seite.querySelectorAll('a, img')).toHaveLength(0)
    expect(seite.anfragen.filter((anfrage) => anfrage.includes('org_id='))).toEqual([])

    antworten(Response.json(ANBIETER_B))
    await seite.ruhe()
    await seite.ruhe()
    expect(seite.text()).toContain('Kurs 1')
    expect(seite.anfragen.some((anfrage) => anfrage.includes('org_id=2'))).toBe(true)
  })

  test('der Weg zurück führt beim geöffneten Anbieter dorthin, wo jemand etwas verwalten darf', async () => {
    for (const [sitzung, ziel] of [[ROOT, '/dash/courses'], [mitRolle(1), '/dash/courses'], [mitRolle(2), '/verwaltung']] as const) {
      const { seite } = await kursseite('general', sitzung)
      expect(seite.querySelector('nav a')?.getAttribute('href')).toBe(ziel)
      buehneAbbauen()
    }
  })

  test('lässt sich der Kurs nicht laden, steht da, warum', async () => {
    const meldung = 'Zwei Faktoren sind hier verlangt.'
    for (const [detail, status] of [[{ code: 'MFA_REQUIRED_BY_ORG', message: meldung }, 403], [meldung, 404], [meldung, 500]] as const) {
      const seite = await kursseite('general', ROOT, 'anbieter-b', undefined, () => Response.json({ detail }, { status }))
      expect(seite.text()).toContain(meldung)
      expect(seite.seite.querySelectorAll('nav, .animate-spin')).toHaveLength(0)
      buehneAbbauen()
    }
  })

  test('nennt der Kurs keinen Anbieter, wird nicht endlos geladen', async () => {
    const seite = await kursseite('general', ROOT, 'anbieter-b', undefined, () => Response.json({ course_uuid: 'course_k1', name: 'Kurs 1' }))
    expect(seite.text()).toContain('Es ist nicht bekannt, zu welchem Anbieter dieser Kurs gehört.')
  })

  test('scheitert erst das Nachladen, bleibt der Editor stehen', async () => {
    let geht = true
    const seite = await kursseite('general', ROOT, 'anbieter-a', undefined, () => geht
      ? Response.json({ course_uuid: 'course_k1', org_slug: 'anbieter-a', name: 'Kurs 1', thumbnail_image: 'bild.png' })
      : Response.json({ detail: 'weg' }, { status: 500 }))
    geht = false
    void seite.client.invalidateQueries({ queryKey: ['course', 'k1', 'meta'] })
    await seite.ruhe()
    expect(seite.anfragen.filter((anfrage) => anfrage.includes('/meta'))).toHaveLength(2)
    expect(seite.seite.querySelectorAll('nav')).toHaveLength(1)
  })

  test('beim geöffneten Anbieter wird nichts zusätzlich gefragt', async () => {
    const seite = await kursseite('access', ROOT, 'anbieter-a')
    expect(seite.text()).toContain('Kurs 1')
    expect(seite.anfragen.filter((anfrage) => anfrage.includes('/orgs/'))).toEqual([])
    expect(seite.anfragen.some((anfrage) => anfrage.includes('org_id=1'))).toBe(true)
  })
})

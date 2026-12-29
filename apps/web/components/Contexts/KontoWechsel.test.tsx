// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, mock, test } from 'bun:test'
import { useQuery } from '@tanstack/react-query'
import { act, startTransition, use, useReducer, useState } from 'react'

import type { Playground } from '@services/playgrounds/playgrounds'
import type { UseSessionReturn } from '@components/Contexts/AuthContext'
import { SessionContext, useLHSession } from '@components/Contexts/LHSessionContext'
import { queryKeys } from '@lib/query/keys'
import { useCourseMeta, useCourses } from '@/hooks/queries/useCourses'
import { useKursuebersicht } from '@/hooks/queries/useKursuebersicht'

const ORT = { pfad: '/course/kurs-a', erneuern: (): void => undefined }
const ort = { ...ORT }
const navigation = await import('next/navigation')
mock.module('next/navigation', () => ({
  ...navigation,
  useParams: () => ({ orgslug: 'anbieter-a', courseuuid: 'kurs-a' }),
  usePathname: () => ort.pfad,
  useRouter: () => ({ push: () => undefined, refresh: () => ort.erneuern() }),
}))

const { default: KontoWechsel } = await import('./KontoWechsel')
const { A, ABGEMELDET, B, buehne, LAEDT } = await import('@/tests/kontobuehne')
const { anmeldungAbbauen, buehneMitAnmeldung, zugangVon } = await import('@/tests/anmeldung')
const { CourseProvider, useCourse } = await import('./CourseContext')
const { default: NotesShell } = await import('@components/Learning/NotesShell')
const { OrgContext } = await import('./OrgContext')
const { default: Kursseite } = await import('../../app/orgs/[orgslug]/(withmenu)/course/[courseuuid]/course')

const { AssignmentTaskSubmissionsContext, default: AssignmentSubmissionProvider } = await import('./Assignments/AssignmentSubmissionContext')
const { default: PlaygroundsClient } = await import('../../app/orgs/[orgslug]/(withmenu)/playgrounds/playgrounds')
const { default: MagicLinkConsumePage } = await import('../../app/auth/magic/page')

afterEach(async () => {
  Object.assign(ort, ORT)
  await anmeldungAbbauen()
})

const kursVon = (von: string) => ({ course_uuid: 'course_kurs-a', name: `Kurs von ${von}`, org_id: 1, authors: [], chapters: [] })
const notizVon = (von: string) => ({
  id: 'n1', course_id: 'kurs-a', sequence_id: 's', anchor: { section_id: 'f1' }, selection: `Stelle von ${von}`, explanation: '',
  extra: '', extra_sources: [], own_text: '', created_at: '2026-10-27T10:00:00+00:00', updated_at: '2026-10-27T10:00:00+00:00',
})

/** A private provider: nothing without signing in. */
const antworten = (url: string, von: string): Response => {
  if (von === 'anon') return Response.json({ detail: 'nicht angemeldet' }, { status: 401 })
  if (url.includes('/org_slug/')) return Response.json([{ name: `Liste von ${von}` }])
  if (url.includes('/kursuebersicht')) {
    return Response.json({ kurse: [], rollen: [{ org_id: Number(von), org_name: 'Anbieter', slug: 'anbieter', demo: false, rolle: 'admin', darf_verwalten: true }], darf_verwalten: true })
  }
  if (url.includes('/notes') || url.includes('/notizen')) return Response.json({ notes: [notizVon(von)] })
  if (url.includes('/courses/')) return Response.json(kursVon(von))
  return Response.json({ titel: `Lektion von ${von}` })
}

function Eingabe({ titel }: { titel: string }) {
  const [text, setText] = useState('')
  return <label>{titel}<textarea onChange={(event) => setText(event.target.value)} value={text} /></label>
}

/** Built like EditorLoader: asks with a token only and shows the editor once there is an answer. */
function Editor() {
  const zugang = useLHSession()?.data?.tokens?.access_token
  const { data } = useQuery({
    queryKey: queryKeys.activity.editorBootstrap('l1'),
    queryFn: async (): Promise<{ titel: string }> =>
      (await fetch('/bootstrap', { headers: { Authorization: `Bearer ${zugang}` } })).json(),
    enabled: !!zugang,
    staleTime: 60_000,
  })
  return data ? <Eingabe titel={data.titel} /> : <p>lädt</p>
}

/** Built like the lesson page: replaces everything while its course is missing. */
function Lektion() {
  const { data, isLoading } = useCourseMeta('kurs-a')
  return isLoading || !data ? <p>lädt</p> : <Eingabe titel={data.name} />
}

function KursImEditor() {
  return <Eingabe titel={useCourse().courseStructure.name ?? ''} />
}

function UebenOderVerwalten() {
  const { zustand } = useKursuebersicht({ halten: true })
  return zustand.art === 'bereit' ? <Eingabe titel={`Rolle bei ${zustand.daten.rollen[0]?.org_id}`} /> : <p>{zustand.art}</p>
}

const ANSICHTEN = {
  Lektionseditor: { inhalt: <Editor />, von: 'Lektion von ' },
  'Kurs um den Editor': {
    inhalt: <CourseProvider courseuuid="kurs-a" withUnpublishedActivities><KursImEditor /></CourseProvider>, von: 'Kurs von ',
  },
  'Lektionsseite mit Aufgaben': { inhalt: <Lektion />, von: 'Kurs von ' },
  'Üben im Browser und Verwaltung': { inhalt: <UebenOderVerwalten />, von: 'Rolle bei ' },
  Notizen: {
    inhalt: (
      <OrgContext.Provider value={{ org: { id: 1 }, isUserPartOfTheOrg: true, orgslug: 'anbieter-a' }}>
        <NotesShell orgslug="anbieter-a" />
      </OrgContext.Provider>
    ),
    von: 'Stelle von ',
  },
}

describe('Ungespeicherter Text', () => {
  for (const [name, { inhalt, von }] of Object.entries(ANSICHTEN)) {
    test(`${name}: bleibt beim Abmelden und wenn dieselbe Person zurückkommt`, async () => {
      const seite = await buehne(inhalt, antworten)
      await seite.zeigen(A)
      await seite.tippen('nicht gespeichert')

      await seite.zeigen(ABGEMELDET)
      expect(seite.feld()?.value).toBe('nicht gespeichert')

      await seite.zeigen(A)
      expect(seite.feld()?.value).toBe('nicht gespeichert')
      expect(seite.text()).toContain(`${von}1`)
    })

    test(`${name}: einer anderen Person bleibt nichts von der ersten`, async () => {
      for (const weg of [[B], [ABGEMELDET, B]]) {
        const seite = await buehne(inhalt, antworten)
        await seite.zeigen(A)
        await seite.tippen('nicht gespeichert')

        for (const session of weg) await seite.zeigen(session)

        expect(seite.feld()?.value).toBe('')
        expect(seite.text()).not.toContain(`${von}1`)
        expect(seite.text()).toContain(`${von}2`)
      }
    })
  }

  test('die Kursseite mit dem Formular für Neuigkeiten bleibt beim Abmelden stehen', async () => {
    const seite = await buehne(
      <OrgContext.Provider value={{ org: { id: 1, org_uuid: 'org_a' }, isUserPartOfTheOrg: true, orgslug: 'anbieter-a' }}>
        <Kursseite course={null} courseuuid="kurs-a" orgslug="anbieter-a" serverError={null} />
      </OrgContext.Provider>,
      // Next to the course the page asks for its updates, its community and offers: there are none.
      (url, von) => (url.includes('/meta') ? antworten(url, von) : Response.json(url.endsWith('/updates') ? [] : null)),
    )
    await seite.zeigen(A)
    expect(seite.text()).toContain('Kurs von 1')

    await seite.zeigen(ABGEMELDET)
    expect(seite.text()).toContain('Kurs von 1')

    await seite.zeigen(B)
    expect(seite.text()).toContain('Kurs von 2')
    expect(seite.text()).not.toContain('Kurs von 1')
  })

  test('was die Kursseite für eine Lektion vorab lädt, liegt unter der Person, abgemeldet lädt sie nichts vor', async () => {
    const lektion = { id: 5, activity_uuid: 'activity_l1', name: 'Lektion 1', activity_type: 'TYPE_VIDEO', published: true }
    const seite = await buehne(
      <OrgContext.Provider value={{ org: { id: 1, org_uuid: 'org_a' }, isUserPartOfTheOrg: true, orgslug: 'anbieter-a' }}>
        <Kursseite course={null} courseuuid="kurs-a" orgslug="anbieter-a" serverError={null} />
      </OrgContext.Provider>,
      (url, von) => {
        if (url.includes('/meta')) return Response.json({ ...kursVon(von), chapters: [{ id: 1, chapter_uuid: 'chapter_a', name: 'Kapitel', activities: [lektion] }] })
        return Response.json(url.includes('/activities/') ? lektion : url.endsWith('/updates') ? [] : null)
      },
    )
    const zeigenAuf = async () => {
      const link = seite.seite.querySelector('a.activity-container')
      if (!link) throw new Error('Keine Lektion')
      await act(async () => { link.dispatchEvent(new window.MouseEvent('mouseover', { bubbles: true })) })
      await seite.ruhe()
    }
    const vorab = () => seite.client.getQueryCache().getAll().map(({ queryKey }) => queryKey).filter(([art]) => art === 'activity')
    await seite.zeigen(A)
    await zeigenAuf()
    expect(vorab()).toEqual([['activity', 'l1', 1]])

    await seite.zeigen(ABGEMELDET)
    seite.anfragen.length = 0
    await zeigenAuf()
    expect(seite.anfragen.filter((anfrage) => anfrage.includes('/activities/'))).toEqual([])
  })

  test('nach der Rückkehr lädt eine stehen gebliebene Ansicht wieder', async () => {
    const seite = await buehne(<Editor />, antworten)
    for (const session of [A, ABGEMELDET, A]) await seite.zeigen(session)
    const zuvor = seite.anfragen.length

    await seite.client.invalidateQueries({ queryKey: queryKeys.activity.editorBootstrap('l1') })
    await seite.ruhe()

    expect(seite.anfragen.slice(zuvor)).toEqual(['1 /bootstrap'])
  })

  test('niemand fragt ohne Zugang unter dem Namen der Person nach', async () => {
    const seite = await buehne(<Lektion />, antworten)
    for (const session of [A, ABGEMELDET]) await seite.zeigen(session)
    await seite.client.invalidateQueries({ queryKey: queryKeys.courses.meta('kurs-a') })
    await seite.ruhe()

    expect(seite.anfragen.filter((anfrage) => anfrage.startsWith('anon'))).toEqual([])
    expect(seite.text()).toContain('Kurs von 1')
  })
})

describe('Nach dem Abmelden', () => {
  function Liste() {
    const kurse = useCourses('anbieter-a').data as Array<{ name: string }> | undefined
    return <p>{kurse?.[0]?.name ?? 'keine Liste'}</p>
  }

  test('sind private Kurslisten weg, auch aus dem Zwischenspeicher', async () => {
    const seite = await buehne(<Liste />, antworten)
    await seite.zeigen(A)
    seite.client.setQueryData(['ohne Beobachter'], 'von A')
    expect(seite.text()).toBe('Liste von 1')

    await seite.zeigen(ABGEMELDET)

    expect(seite.text()).toBe('keine Liste')
    expect(seite.client.getQueryCache().getAll().map((q) => q.state.data).filter(Boolean)).toEqual([])
  })

  test('geht eine stehen gebliebene Ansicht zu, geht ihr Eintrag mit', async () => {
    let schliessen = () => undefined as void
    function Seite() {
      const [offen, setOffen] = useState(true)
      schliessen = () => setOffen(false)
      return offen ? <Editor /> : null
    }
    const seite = await buehne(<Seite />, antworten)
    for (const session of [A, ABGEMELDET]) await seite.zeigen(session)
    const eintrag = () => seite.client.getQueryData(queryKeys.activity.editorBootstrap('l1'))
    expect(eintrag()).toBeDefined()

    schliessen()
    await seite.ruhe()

    expect(eintrag()).toBeUndefined()
  })
})

describe('Vom Server mitgegebene Daten', () => {
  const spielwieseVon = (name: string) => [{ playground_uuid: `p-${name}`, name: `Spielwiese von ${name}` } as Playground]
  const setTimeoutVorher = globalThis.setTimeout
  const clearTimeoutVorher = globalThis.clearTimeout
  afterEach(() => {
    globalThis.setTimeout = setTimeoutVorher
    globalThis.clearTimeout = clearTimeoutVorher
  })

  /** Person 1's page; `wechseln` signs in person 2, whose page comes only once the server delivers it. */
  const seiteVomServer = async () => {
    let liefern: (_daten: Playground[]) => void = () => undefined
    let anmelden: (_session: UseSessionReturn) => void = () => undefined
    /** Like Next's router: around everything, and a refresh is a transition waiting for the server. */
    function Router() {
      const [session, setSession] = useState(A)
      const [antwort, setAntwort] = useState<Playground[] | Promise<Playground[]>>(spielwieseVon('1'))
      anmelden = setSession
      ort.erneuern = () => startTransition(() => setAntwort(new Promise((fertig) => { liefern = fertig })))
      const daten = antwort instanceof Promise ? use(antwort) : antwort
      return (
        <SessionContext.Provider value={session}>
          <KontoWechsel>
            <OrgContext.Provider value={{ org: { id: 1, config: { config: { resolved_features: { playgrounds: { enabled: true } } } } }, isUserPartOfTheOrg: true, orgslug: 'anbieter-a' }}>
              <PlaygroundsClient initialPlaygrounds={daten} org_id={1} orgslug="anbieter-a" />
            </OrgContext.Provider>
          </KontoWechsel>
        </SessionContext.Provider>
      )
    }
    const seite = await buehne(<Router />, () => Response.json([]))
    await seite.zeigen(LAEDT)

    // Ten seconds pass only when a test says so.
    const wartend = new Map<unknown, () => void>()
    globalThis.setTimeout = ((ablauf: () => void, dauer?: number) => {
      if (dauer !== 10_000) return setTimeoutVorher(ablauf, dauer)
      const kennung = {}
      wartend.set(kennung, ablauf)
      return kennung
    }) as unknown as typeof setTimeout
    globalThis.clearTimeout = ((kennung: number) => {
      if (!wartend.delete(kennung)) clearTimeoutVorher(kennung)
    }) as typeof clearTimeout
    const neuGeladen = mock(() => undefined)
    Object.defineProperty(window.location, 'reload', { configurable: true, value: neuGeladen })
    return {
      seite, wartend, neuGeladen,
      wechseln: async () => { await act(async () => anmelden(B)); await seite.ruhe() },
      ankommen: async () => { await act(async () => liefern(spielwieseVon('2'))); await seite.ruhe() },
    }
  }

  test('einer anderen Person wird erst etwas gezeigt, wenn ihre eigenen da sind', async () => {
    const { seite, wechseln, ankommen } = await seiteVomServer()
    expect(seite.text()).toContain('Spielwiese von 1')

    await wechseln()
    expect(seite.text()).not.toContain('Spielwiese von')

    await ankommen()
    expect(seite.text()).toContain('Spielwiese von 2')
    expect(seite.text()).not.toContain('Spielwiese von 1')
  })

  test('kommen sie nicht, lädt die Seite nach zehn Sekunden ganz neu', async () => {
    const { wartend, neuGeladen, wechseln } = await seiteVomServer()
    expect(wartend.size).toBe(0)

    await wechseln()
    expect(wartend.size).toBe(1)
    expect(neuGeladen).not.toHaveBeenCalled()

    wartend.forEach((ablauf) => ablauf())
    expect(neuGeladen).toHaveBeenCalledTimes(1)
  })

  test('sind sie da oder wird die Seite geschlossen, lädt nichts mehr neu', async () => {
    const da = await seiteVomServer()
    await da.wechseln()
    expect(da.wartend.size).toBe(1)
    await da.ankommen()
    expect(da.wartend.size).toBe(0)
    await anmeldungAbbauen()

    const geschlossen = await seiteVomServer()
    await geschlossen.wechseln()
    expect(geschlossen.wartend.size).toBe(1)
    await anmeldungAbbauen()
    expect(geschlossen.wartend.size).toBe(0)
  })
})

test('der Anmeldelink wird nur einmal eingelöst, auch wenn sich damit eine andere Person anmeldet', async () => {
  let offen = false
  function Postfach() {
    const [, zeichnen] = useReducer((n: number) => n + 1, 0)
    return offen ? <MagicLinkConsumePage /> : <button onClick={() => { offen = true; zeichnen() }}>Link öffnen</button>
  }
  const eingeloest: string[] = []
  const seite = await buehneMitAnmeldung(<Postfach />, (url, _von, init) => {
    if (!url.endsWith('/magic-link/verify')) return Response.json({})
    eingeloest.push(String(init?.body))
    return eingeloest.length === 1
      ? Response.json({ user: { id: 2 }, tokens: { access_token: zugangVon(2) } })
      : Response.json({ detail: { message: 'Link verbraucht' } }, { status: 400 })
  })
  ort.pfad = '/auth/magic'
  window.history.replaceState({}, '', '/auth/magic?token=einmal')
  const ziele: string[] = []
  Object.defineProperty(window.location, 'href', { configurable: true, get: () => 'http://127.0.0.1/auth/magic', set: (ziel: string) => { ziele.push(ziel) } })

  await seite.druecken('Link öffnen')

  expect(eingeloest).toHaveLength(1)
  expect(seite.text()).not.toContain('Link verbraucht')
  expect(ziele).toEqual(['http://127.0.0.1/redirect_from_auth?next=%2Fhome'])
})

test('die eigenen Abgaben liegen unter der Person und bleiben beim Abmelden stehen', async () => {
  function Abgabe() {
    return <p>{String(use(AssignmentTaskSubmissionsContext)?.aufgabe ?? 'nichts')}</p>
  }
  const seite = await buehne(
    <AssignmentSubmissionProvider assignment_uuid="a1"><Abgabe /></AssignmentSubmissionProvider>,
    (_url, von) => Response.json({ aufgabe: `Abgabe von ${von}` }),
  )
  const schluessel = () => seite.client.getQueryCache().getAll().map(({ queryKey }) => queryKey)
  await seite.zeigen(A)
  expect(schluessel()).toEqual([['assignment', 'a1', 'submission', 'me', 1], ['assignment', 'a1', 'task-submission', 'me', 1]])

  await seite.zeigen(ABGEMELDET)
  expect(seite.text()).toBe('Abgabe von 1')

  await seite.zeigen(B)
  expect(seite.text()).toBe('Abgabe von 2')
})

// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, mock, test } from 'bun:test'
import type { Editor } from '@tiptap/react'
import { act, useState, type ReactNode } from 'react'
import toast, { Toaster } from 'react-hot-toast'

import '@/lib/i18n'
import en from '@/locales/en.json'
import type { CourseState } from '@components/Contexts/CourseContext'
import { OrgContext } from '@components/Contexts/OrgContext'

const navigation = await import('next/navigation')
mock.module('next/navigation', () => ({
  ...navigation,
  useParams: () => ({ orgslug: 'anbieter-a' }),
  useRouter: () => ({ push: () => undefined, refresh: () => undefined }),
}))
const { anmeldungAbbauen, buehneMitAnmeldung, zugangVon } = await import('@/tests/anmeldung')
const { default: CourseRating } = await import('@components/Learning/CourseRating')
const { CourseContext } = await import('@components/Contexts/CourseContext')
const { default: CourseAuthors } = await import('@components/Objects/Courses/CourseAuthors/CourseAuthors')
const { default: EditorLoader } = await import('@components/Objects/Editor/EditorLoader')

afterEach(async () => {
  toast.remove()
  await anmeldungAbbauen()
})

const HINWEIS = 'Bitte melden Sie sich wieder an, Ihr Text bleibt hier stehen. Geht das Speichern danach noch nicht, kopieren Sie den Text und laden Sie die Seite neu.'
const ORG = { id: 1, org_uuid: 'org_a', slug: 'anbieter-a' }
const ABSATZ = { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Anfang' }] }] }
const lektion = (art: string, content: unknown) => ({
  activity: { activity_uuid: 'activity_l1', name: 'Lektion', activity_type: 'TYPE_DYNAMIC', activity_sub_type: art, current_version: 1, content },
  course: { course_uuid: 'course_k1', name: 'Kurs', chapters: [] },
  org: ORG,
})

type Seite = Awaited<ReturnType<typeof buehneMitAnmeldung>>
interface Weg {
  inhalt: ReactNode
  bootstrap?: unknown
  oeffnen?: (_seite: Seite) => Promise<unknown>
  eingeben: (_seite: Seite) => Promise<unknown>
  senden: (_seite: Seite) => Promise<unknown>
  steht: (_seite: Seite) => unknown
}

const eingabe = (seite: Seite) => seite.seite.querySelector<HTMLInputElement>('input')
// The markdown editor only takes addresses on its known hosts.
const MD_ADRESSE = 'https://raw.githubusercontent.com/beispiel/kurs/main/neu.md'

const WEGE: Record<string, Weg> = {
  Kursbewertung: {
    inhalt: <CourseRating courseUuid="course_k1" />,
    eingeben: async (seite) => { await seite.druecken(seite.seite.querySelector('[aria-label="gut"]')); await seite.eingeben(eingabe(seite), 'Mein Text') },
    senden: (seite) => seite.druecken('Absenden'),
    steht: (seite) => eingabe(seite)?.value,
  },
  Neuigkeiten: {
    inhalt: (
      <OrgContext.Provider value={{ org: ORG, isUserPartOfTheOrg: true, orgslug: 'anbieter-a' }}>
        <CourseContext.Provider value={{ courseStructure: { course_uuid: 'course_k1' } } as CourseState}><CourseAuthors authors={[]} /></CourseContext.Provider>
      </OrgContext.Provider>
    ),
    oeffnen: (seite) => seite.druecken(en.courses.new_update),
    eingeben: async (seite) => { await seite.eingeben(eingabe(seite), 'Titel'); await seite.tippen('Mein Text') },
    senden: (seite) => seite.druecken(en.courses.publish_update),
    steht: (seite) => seite.feld()?.value,
  },
  'Lektionseditor, Seite aus dem Netz': {
    inhalt: <EditorLoader activityuuid="l1" courseid="k1" />,
    bootstrap: lektion('SUBTYPE_DYNAMIC_EMBED', { embed_url: 'https://example.invalid/alt' }),
    eingeben: (seite) => seite.eingeben(eingabe(seite), 'Mein Text'),
    senden: (seite) => seite.druecken('Save'),
    steht: (seite) => eingabe(seite)?.value,
  },
  'Lektionseditor, Markdown': {
    inhalt: <EditorLoader activityuuid="l1" courseid="k1" />,
    bootstrap: lektion('SUBTYPE_DYNAMIC_MARKDOWN', { markdown_url: 'https://raw.githubusercontent.com/beispiel/kurs/main/alt.md' }),
    eingeben: (seite) => seite.eingeben(eingabe(seite), MD_ADRESSE),
    senden: (seite) => seite.druecken('Save'),
    steht: (seite) => (eingabe(seite)?.value === MD_ADRESSE ? 'Mein Text' : undefined),
  },
  Lektionseditor: {
    inhalt: <EditorLoader activityuuid="l1" courseid="k1" />,
    bootstrap: lektion('SUBTYPE_DYNAMIC_PAGE', ABSATZ),
    eingeben: async (seite) => {
      // Tiptap hangs its editor on the element.
      const flaeche = seite.seite.querySelector('.ProseMirror') as (Element & { editor: Editor }) | null
      await act(async () => { flaeche?.editor.commands.insertContent('Mein Text') })
    },
    senden: async (seite) => {
      window.dispatchEvent(new window.KeyboardEvent('keydown', { key: 's', ctrlKey: true, cancelable: true }))
      await seite.ruhe()
    },
    steht: (seite) => (seite.seite.querySelector('.ProseMirror')?.textContent?.includes('Mein Text') ? 'Mein Text' : undefined),
  },
}

/** Opens its content only when asked to, long after the page itself. */
function Spaeter({ children }: { children: ReactNode }) {
  const [offen, setOffen] = useState(false)
  return offen ? <>{children}</> : <button onClick={() => setOffen(true)} type="button">Öffnen</button>
}

/** `api` may answer in place of the API as it is when all goes well. */
const oeffnen = async (
  { inhalt, bootstrap, oeffnen: auf, eingeben }: Weg,
  api: (_url: string, _init?: RequestInit) => Response | undefined = () => undefined, profilDa?: (_von: string) => boolean,
) => {
  const gespeichert: string[] = []
  const seite = await buehneMitAnmeldung(<>{inhalt}<Toaster /></>, (url, von, init) => {
    const schreibt = init?.method && init.method !== 'GET' && !url.includes('analytics')
    if (schreibt) gespeichert.push(von)
    const eigene = api(url, init)
    if (eigene) return eigene
    if (schreibt) return Response.json({ current_version: 2 })
    if (url.endsWith('/editor-bootstrap')) return Response.json(bootstrap)
    if (url.endsWith('/updates')) return Response.json([])
    if (url.endsWith('.md')) return new Response('# Text')
    return Response.json({ current_version: 1 })
  }, profilDa)
  await auf?.(seite)
  await eingeben(seite)
  return { seite, gespeichert }
}

for (const [name, weg] of Object.entries(WEGE)) {
  describe(name, () => {
    test('speichert für die angemeldete Person', async () => {
      const { seite, gespeichert } = await oeffnen(weg)
      await weg.senden(seite)
      expect(gespeichert).toEqual(['1'])
      expect(seite.text()).not.toContain(HINWEIS)
    })

    test('niemand ist angemeldet: es geht nichts hinaus, der Text bleibt und der Hinweis sagt es', async () => {
      const { seite, gespeichert } = await oeffnen(weg)
      await seite.abgemeldetImAnderenTab()

      await weg.senden(seite)

      expect(gespeichert).toEqual([])
      expect(weg.steht(seite)).toBe('Mein Text')
      expect(seite.text()).toContain(HINWEIS)
    })

    test('jemand anderes hat sich angemeldet, ohne dass dieser Tab es weiß: nichts geht unter dessen Namen hinaus', async () => {
      const { seite, gespeichert } = await oeffnen(weg)
      await seite.abgemeldetImAnderenTab()
      // A third tab was quicker, so this one leaves the news to it.
      localStorage.setItem('lh_xtab_refresh_at', String(Date.now()))
      await seite.angemeldetImAnderenTab(2)

      await weg.senden(seite)

      expect(gespeichert).toEqual([])
      expect(weg.steht(seite)).toBe('Mein Text')
      expect(seite.text()).toContain(HINWEIS)
    })
  })
}

test('„Alles super“ lässt abgemeldet die Stichworte stehen', async () => {
  const { seite, gespeichert } = await oeffnen(WEGE.Kursbewertung)
  await seite.abgemeldetImAnderenTab()

  await seite.druecken('Alles super')

  expect(gespeichert).toEqual([])
  expect(eingabe(seite)?.value).toBe('Mein Text')
  expect(seite.text()).toContain(HINWEIS)
})

test('abgemeldet lässt sich keine Neuigkeit löschen, auch nicht aus der offenen Rückfrage', async () => {
  const { seite } = await oeffnen(
    { ...WEGE.Neuigkeiten, oeffnen: undefined, eingeben: async () => undefined },
    (url) => (url.endsWith('/updates') ? Response.json([{ id: 1, courseupdate_uuid: 'u1', title: 'Neu', content: 'Text', creation_date: '2026-12-01' }]) : undefined),
  )
  await seite.druecken(seite.seite.querySelector('#delete-update-button'))
  expect(seite.knopf(en.courses.delete_update)).toBeDefined()

  await seite.abgemeldetImAnderenTab()
  expect(seite.knopf(en.courses.delete_update)).toBeUndefined()
})

for (const [name, meldung] of [['Lektionseditor, Seite aus dem Netz', 'Embed URL updated'], ['Lektionseditor, Markdown', 'Markdown URL updated']]) {
  test(`${name}: „gespeichert“ steht nur da, wenn die Antwort es sagt`, async () => {
    let status = 403
    const { seite } = await oeffnen(WEGE[name], (_url, init) => (init?.method === 'PUT' ? Response.json({}, { status }) : undefined))
    await WEGE[name].senden(seite)
    expect(seite.text()).toContain('Failed to update URL')
    expect(seite.text()).not.toContain(meldung)
    expect(WEGE[name].steht(seite)).toBe('Mein Text')

    status = 200
    await WEGE[name].senden(seite)
    expect(seite.text()).toContain(meldung)
  })
}

for (const [name, weg] of Object.entries(WEGE).filter(([name]) => name.startsWith('Lektionseditor'))) {
  describe(`${name}, die Profilabfrage scheitert`, () => {
    test('der Editor ist offen und das Token da: es wird gespeichert', async () => {
      const { seite, gespeichert } = await oeffnen(weg, undefined, () => false)
      await weg.senden(seite)
      expect(gespeichert).toEqual(['1'])
    })

    test('nach dem Abmelden gehört das neue Token jemand anderem: es geht nichts hinaus', async () => {
      const { seite, gespeichert } = await oeffnen(weg, undefined, (von) => von === '1')
      await seite.abgemeldetImAnderenTab()
      await seite.angemeldetImAnderenTab(2)

      await weg.senden(seite)

      expect(gespeichert).toEqual([])
      expect(weg.steht(seite)).toBe('Mein Text')
      expect(seite.text()).toContain(HINWEIS)
    })

    test('Token und Sitzung nennen verschiedene Personen: es geht nichts hinaus, bis beide wieder die erste nennen', async () => {
      const { seite, gespeichert } = await oeffnen(weg, undefined, (von) => von === '1')
      await seite.angemeldetImAnderenTab(2)

      await weg.senden(seite)
      expect(gespeichert).toEqual([])
      expect(weg.steht(seite)).toBe('Mein Text')
      expect(seite.text()).toContain(HINWEIS)

      await seite.spaeterAngemeldet(1)
      expect(weg.steht(seite)).toBe('Mein Text')
      await weg.senden(seite)
      expect(gespeichert).toEqual(['1'])
    })

    for (const [lage, profilKommt] of [['beide nennen die zweite', true], ['nur noch das Token der zweiten ist da', false]] as const) {
      test(`geöffnet, während Token und Sitzung verschiedene Personen nennen: gespeichert wird erst, wenn es klar ist (${lage})`, async () => {
        let profilDa = false
        const spaeter = { ...weg, inhalt: <Spaeter>{weg.inhalt}</Spaeter>, eingeben: async () => undefined }
        const { seite, gespeichert } = await oeffnen(spaeter, undefined, (von) => von === '1' || profilDa)
        await seite.angemeldetImAnderenTab(2)
        await seite.druecken('Öffnen')
        await weg.eingeben(seite)
        await weg.senden(seite)
        expect(gespeichert).toEqual([])
        expect(weg.steht(seite)).toBe('Mein Text')
        expect(seite.text()).toContain(HINWEIS)

        profilDa = profilKommt
        if (!profilKommt) await seite.abgemeldetImAnderenTab()
        await seite.spaeterAngemeldet(2)
        // Once the second person is known, the pages are built anew for them.
        if (profilKommt) {
          await seite.druecken('Öffnen')
          await weg.eingeben(seite)
        }
        await weg.senden(seite)
        expect(gespeichert).toEqual(['2'])
      })
    }

    for (const [lage, profilDa] of [['mit', (von: string) => von === '2'], ['ohne', () => false]] as const) {
      test(`das Profil der ersten Person kam nie, eine andere meldet sich ${lage} Profil an: erst für die erste geht wieder etwas hinaus`, async () => {
        const { seite, gespeichert } = await oeffnen(weg, undefined, profilDa)
        for (const abgemeldet of [false, true]) {
          if (abgemeldet) await seite.abgemeldetImAnderenTab()
          await seite.spaeterAngemeldet(2)
          await weg.senden(seite)
          expect(gespeichert).toEqual([])
          expect(weg.steht(seite)).toBe('Mein Text')
          expect(seite.text()).toContain(HINWEIS)
        }

        // The profile of the second one would otherwise still name them.
        await seite.abgemeldetImAnderenTab()
        await seite.spaeterAngemeldet(1)
        expect(weg.steht(seite)).toBe('Mein Text')
        await weg.senden(seite)
        expect(gespeichert).toEqual(['1'])
      })
    }

    test('ein Token, das niemanden nennt, wird nicht benutzt', async () => {
      const { seite, gespeichert } = await oeffnen(weg, undefined, () => false)
      await seite.spaeterAngemeldet(1, false)
      await weg.senden(seite)
      expect(gespeichert).toEqual([])
      expect(seite.text()).toContain(HINWEIS)
    })
  })

  describe(`${name}, erneuertes Token derselben Person`, () => {
    for (const [lage, profile] of [['mit Profil', [true, true]], ['ohne Profil', [false, false]], ['das Profil kommt diesmal nicht', [true, false]]] as const) {
      test(`${lage}: es wird mit dem neuen gespeichert, auch nach einem Abmelden`, async () => {
        let profilDa: boolean = profile[0]
        const zugaenge: Array<string | null> = []
        const { seite, gespeichert } = await oeffnen(weg, (_url, init) => {
          if (init?.method === 'PUT') zugaenge.push(new Headers(init.headers).get('Authorization'))
          return undefined
        }, () => profilDa)
        profilDa = profile[1]

        await seite.spaeterAngemeldet(1)
        await weg.senden(seite)
        await seite.abgemeldetImAnderenTab()
        await seite.spaeterAngemeldet(1)
        await weg.eingeben(seite)
        await weg.senden(seite)

        expect(gespeichert).toEqual(['1', '1'])
        expect(zugaenge).toEqual([`Bearer ${zugangVon(1, 2)}`, `Bearer ${zugangVon(1, 3)}`])
      })
    }
  })
}

describe('Lektionseditor, Versionsstand', () => {
  const weg = WEGE.Lektionseditor
  const mitStand = (antwort: () => Response) => oeffnen(weg, (url) => (url.endsWith('/state') ? antwort() : undefined))
  const TROTZDEM = 'Trotzdem speichern'

  test('nicht lesbar für diese Person oder diesen Tarif: es wird gespeichert', async () => {
    const { seite, gespeichert } = await mitStand(() => Response.json({ detail: 'nicht erlaubt' }, { status: 403 }))
    await weg.senden(seite)
    expect(gespeichert).toEqual(['1'])
    expect(seite.knopf(TROTZDEM)).toBeUndefined()
  })

  test('die Anmeldung gilt nicht mehr: der Hinweis sagt es', async () => {
    const { seite, gespeichert } = await mitStand(() => {
      document.cookie = 'LH_session=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT'
      return Response.json({}, { status: 401 })
    })
    await weg.senden(seite)
    expect(gespeichert).toEqual([])
    expect(weg.steht(seite)).toBe('Mein Text')
    expect(seite.text()).toContain(HINWEIS)
    expect(seite.knopf(TROTZDEM)).toBeUndefined()
  })

  const UNGEPRUEFT: Record<string, () => Response> = {
    'die Antwort ist ein Serverfehler': () => Response.json({ detail: 'nicht da' }, { status: 503 }),
    'die Antwort ist nicht lesbar': () => new Response('<html>'),
    'die Verbindung bricht ab': () => { throw new TypeError('keine Verbindung') },
  }
  for (const [grund, antwort] of Object.entries(UNGEPRUEFT)) {
    test(`${grund}: gespeichert wird erst auf „Trotzdem speichern“`, async () => {
      const { seite, gespeichert } = await mitStand(antwort)

      await weg.senden(seite)
      expect(gespeichert).toEqual([])
      expect(weg.steht(seite)).toBe('Mein Text')
      expect(seite.text()).toContain('nicht prüfen')

      await seite.druecken(TROTZDEM)
      expect(gespeichert).toEqual(['1'])
      expect(seite.knopf(TROTZDEM)).toBeUndefined()
      const verlassen = new window.Event('beforeunload', { cancelable: true })
      window.dispatchEvent(verlassen)
      expect(verlassen.defaultPrevented).toBe(false)
    })
  }
})

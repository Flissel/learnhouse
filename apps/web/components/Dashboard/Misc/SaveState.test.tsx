// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, test } from 'bun:test'

import { CourseProvider, useCourseFieldSync } from '@components/Contexts/CourseContext'
import '@/tests/navigation'
import { A, buehne, buehneAbbauen } from '@/tests/kontobuehne'
import SaveState from './SaveState'

afterEach(buehneAbbauen)

type Aenderung = Record<string, unknown>
const KURS = { course_uuid: 'course_k1', name: 'Kurs 1', public: true }

function Reiter({ aenderung }: { aenderung: Aenderung }) {
  const { syncChanges } = useCourseFieldSync('probe')
  return <button onClick={() => syncChanges(aenderung, true)} type="button">Ändern</button>
}

async function gespeichert(aenderung: Aenderung): Promise<Aenderung[]> {
  const gesendet: Aenderung[] = []
  const { druecken, seite, zeigen } = await buehne(
    <CourseProvider courseuuid="k1"><Reiter aenderung={aenderung} /><SaveState orgslug="anbieter-a" /></CourseProvider>,
    (_url, _von, init) => {
      if (init?.method === 'PUT' && typeof init.body === 'string') gesendet.push(JSON.parse(init.body) as Aenderung)
      return Response.json(KURS)
    },
  )
  await zeigen(A)
  await druecken('Ändern')
  await druecken(seite.querySelectorAll('button')[1])
  return gesendet
}

describe('Speichern im Editor', () => {
  // An editor opened before the administration chose „bestimmte“ still holds the old value.
  test('schickt „ohne Anmeldung lesbar“ nur mit, wenn es hier geändert wurde', async () => {
    const [titel] = await gespeichert({ name: 'Neuer Titel' })
    expect(titel.name).toBe('Neuer Titel')
    expect('public' in titel).toBe(false)

    const [zugang] = await gespeichert({ public: false })
    expect(zugang.public).toBe(false)
  })
})

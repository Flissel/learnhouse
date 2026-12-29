// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { afterEach, describe, expect, mock, test } from 'bun:test'
import { useQuery } from '@tanstack/react-query'
import { act, useState } from 'react'

import { queryKeys } from '@lib/query/keys'
import { getOrgCourses } from '@services/courses/courses'
import { usePerson } from '@components/Contexts/LHSessionContext'
import { useCourseMeta, useCourses } from './useCourses'

const navigation = await import('next/navigation')
mock.module('next/navigation', () => ({
  ...navigation,
  useRouter: () => ({ push: () => undefined, refresh: () => undefined }),
}))
const { A, ABGEMELDET, B, buehne, buehneAbbauen, LAEDT } = await import('@/tests/kontobuehne')

afterEach(buehneAbbauen)

async function aufbauen() {
  const gezeigt: string[] = []
  function Seite() {
    const liste = useCourses('anbieter-a').data as Array<{ name: string }> | undefined
    const kurs = useCourseMeta('kurs-a').data as { name: string } | undefined
    const anderes = useQuery({ queryKey: ['trail', 'org', 1], queryFn: async () => (await (await fetch('/trail')).json()).name })
    const text = [liste?.[0]?.name, kurs?.name].filter(Boolean).join(', ')
    gezeigt.push(text)
    return <p>{text}<i>{String(anderes.data)}</i></p>
  }
  const seite = await buehne(<Seite />, (url, von) => {
    const name = von === 'anon' ? 'öffentlich' : `privat-${von}`
    return Response.json(url.includes('/org_slug/') ? [{ name: `Liste ${name}` }] : { name: `Kurs ${name}` })
  })
  return { ...seite, gezeigt }
}

describe('Kurslisten gehören zur angemeldeten Person', () => {
  test('nach einem Kontowechsel ohne Neuladen ist nichts von der vorigen Person zu sehen', async () => {
    const seite = await aufbauen()
    await seite.zeigen(A)
    expect(seite.text()).toContain('Liste privat-1, Kurs privat-1')

    seite.gezeigt.length = 0
    await seite.zeigen(B)

    expect(seite.gezeigt.join()).not.toContain('privat-1')
    expect(seite.text()).toContain('Liste privat-2, Kurs privat-2')
  })

  test('nach dem Abmelden ist die Liste weg, der geöffnete Kurs bleibt stehen', async () => {
    const seite = await aufbauen()
    await seite.zeigen(A)

    seite.gezeigt.length = 0
    await seite.zeigen(ABGEMELDET)

    expect(seite.gezeigt.join()).not.toContain('Liste privat-1')
    expect(seite.text()).toContain('Liste öffentlich, Kurs privat-1')
  })

  test('solange die Sitzung lädt, wird nichts gefragt und nichts als „anon“ gemerkt', async () => {
    const seite = await aufbauen()
    await seite.zeigen(LAEDT)
    expect(seite.gezeigt.join('')).toBe('')
    expect(seite.client.getQueryCache().findAll().filter((q) => q.queryKey[0] !== 'trail' && q.state.data !== undefined)).toEqual([])

    await seite.zeigen(A)
    expect(seite.gezeigt.join()).not.toContain('öffentlich')
    expect(seite.text()).toContain('Liste privat-1')
  })

  test('bleibt nach einer Störung nur der Status aus, gilt weiter die Person des Zugangs', async () => {
    const seite = await aufbauen()
    await seite.zeigen({ ...A, status: 'unauthenticated' })
    await seite.zeigen(ABGEMELDET)

    expect(seite.text()).toContain('Liste öffentlich')
  })

  test('übernimmt eine andere Person, ist der ganze Zwischenspeicher leer', async () => {
    const seite = await aufbauen()
    await seite.zeigen(A)
    seite.client.setQueryData(['notizen', 'ohne Beobachter'], 'von A')
    const trail = () => seite.client.getQueryData(['trail', 'org', 1])
    expect(trail()).toBeDefined()

    seite.stocken()
    await seite.zeigen(B)

    expect(seite.client.getQueryData(['notizen', 'ohne Beobachter'])).toBeUndefined()
    expect(trail()).toBeUndefined()
  })

  test('dieselbe Person mit neuem Zugang behält ihren Zwischenspeicher', async () => {
    const seite = await aufbauen()
    await seite.zeigen(A)
    const vorherige = seite.anfragen.length
    await seite.zeigen({ ...A, data: { user: { id: 1 }, tokens: { access_token: 'zugang-1' } } })

    expect(seite.anfragen.length).toBe(vorherige)
  })

  test('Auffrischen ohne Person trifft die Einträge weiter', async () => {
    const seite = await aufbauen()
    await seite.zeigen(A)
    const vorherige = seite.anfragen.length
    await act(async () => {
      await seite.client.invalidateQueries({ queryKey: queryKeys.courses.list('anbieter-a') })
      await seite.client.invalidateQueries({ queryKey: queryKeys.courses.meta('kurs-a') })
    })

    expect(seite.anfragen.length).toBe(vorherige + 2)
  })
})

describe('Verwaltungslisten', () => {
  test('nach „Kurse“ stehen die Entwürfe trotzdem da, und eine Auffrischung trifft beide', async () => {
    function Kurse() {
      return <p>{JSON.stringify(useCourses('anbieter-a').data)}</p>
    }
    function Verwaltung() {
      const person = usePerson()
      const { data } = useQuery({
        queryKey: queryKeys.courses.mitEntwuerfen('anbieter-a', 100, person),
        queryFn: () => getOrgCourses('anbieter-a', null, 'zugang-1', true),
        staleTime: 60_000,
      })
      return <p>{JSON.stringify(data)}</p>
    }
    let wechseln = () => undefined as void
    function Seite() {
      const [verwaltung, setVerwaltung] = useState(false)
      wechseln = () => setVerwaltung(true)
      return verwaltung ? <Verwaltung /> : <Kurse />
    }
    const seite = await buehne(<Seite />, (url) => Response.json(url.includes('include_unpublished') ? ['fertig', 'Entwurf'] : ['fertig']))
    await seite.zeigen(A)
    expect(seite.text()).toBe('["fertig"]')

    await act(async () => wechseln())
    await seite.ruhe()
    expect(seite.text()).toBe('["fertig","Entwurf"]')

    await seite.client.invalidateQueries({ queryKey: queryKeys.courses.list('anbieter-a'), refetchType: 'none' })
    expect(seite.client.getQueryCache().getAll().map((q) => q.state.isInvalidated)).toEqual([true, true])
  })
})

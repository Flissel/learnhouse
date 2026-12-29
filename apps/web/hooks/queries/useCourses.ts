'use client'

import { useQuery } from '@tanstack/react-query'
import { useLHSession, usePerson, usePersonDerAnsicht } from '@components/Contexts/LHSessionContext'
import { queryKeys } from '@lib/query/keys'
import { getOrgCourses, getCourseMetadata } from '@services/courses/courses'

export function useCourses(orgSlug: string, { enabled = true }: { enabled?: boolean } = {}) {
  const session = useLHSession() as any
  const person = usePerson()
  const accessToken = session?.data?.tokens?.access_token as string | undefined

  return useQuery({
    queryKey: queryKeys.courses.listFor(orgSlug, person),
    queryFn: () => getOrgCourses(orgSlug, {}, accessToken),
    enabled: enabled && !!orgSlug && person !== undefined,
    staleTime: 60_000,
  })
}

/** Lesson pages build on it, so it outlasts signing out. */
export function useCourseMeta(courseUuid: string) {
  const session = useLHSession() as any
  const angemeldet = usePerson()
  const person = usePersonDerAnsicht()
  const accessToken = session?.data?.tokens?.access_token as string | undefined

  return useQuery({
    queryKey: queryKeys.courses.metaFor(courseUuid, person),
    queryFn: () => getCourseMetadata(courseUuid, {}, accessToken, { slim: true }),
    enabled: !!courseUuid && person !== undefined && person === angemeldet,
    staleTime: 60_000,
  })
}

'use client'

import { useQuery } from '@tanstack/react-query'
import { useLHSession, usePerson, usePersonDerAnsicht } from '@components/Contexts/LHSessionContext'
import { queryKeys } from '@lib/query/keys'
import { getActivityWithAuthHeader } from '@services/courses/activities'

/** Lesson pages build on it, so it outlasts signing out. */
export function useActivity(activityUuid: string) {
  const session = useLHSession() as any
  const angemeldet = usePerson()
  const person = usePersonDerAnsicht()
  const accessToken = session?.data?.tokens?.access_token as string | undefined

  return useQuery({
    queryKey: queryKeys.activity.detail(activityUuid, person),
    queryFn: () => getActivityWithAuthHeader(activityUuid, {}, accessToken),
    enabled: !!activityUuid && person !== undefined && person === angemeldet,
    staleTime: 60_000,
  })
}

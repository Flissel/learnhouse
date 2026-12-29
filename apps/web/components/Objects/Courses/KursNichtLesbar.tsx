'use client'

import Link from 'next/link'
import { useTranslation } from 'react-i18next'
import { usePerson } from '@components/Contexts/LHSessionContext'
import { hauptKnopf } from '@components/Learning/KursZustaende'
import GeneralWrapperStyled from '@components/Objects/StyledElements/Wrappers/GeneralWrapper'
import { getUriWithOrg } from '@services/config/config'

/** What a refusal looks like to the API client; anything else is a failure. */
const statusVon = (fehler: unknown): number | undefined =>
  fehler instanceof Error && 'status' in fehler && typeof fehler.status === 'number' ? fehler.status : undefined

/** In place of a page of a course that nobody signed out may open. `pfad`: the page to come back to after signing in. */
export function AnmeldungNoetig({ pfad }: { pfad: string }) {
  return (
    <GeneralWrapperStyled>
      <div className="flex flex-col items-center justify-center min-h-[50vh] text-center px-4">
        <h2 className="text-xl font-semibold text-gray-700 mb-4">Für diesen Kurs müssen Sie sich anmelden.</h2>
        <a className={hauptKnopf} href={`/login?next=${encodeURIComponent(pfad)}`}>Zur Anmeldung</a>
      </div>
    </GeneralWrapperStyled>
  )
}

/**
 * In place of a course page or lesson whose course could not be read. Signed out, a refused course
 * and one that does not exist look the same.
 */
export default function KursNichtLesbar({ fehler, orgslug, pfad }: {
  fehler: unknown
  orgslug: string
  /** The page to come back to after signing in. */
  pfad: string
}) {
  const { t } = useTranslation()
  const status = statusVon(fehler)
  const anmelden = usePerson() === 'anon' && (status === 401 || status === 403 || status === 404)

  if (anmelden) return <AnmeldungNoetig pfad={pfad} />
  return (
    <GeneralWrapperStyled>
      <div className="flex flex-col items-center justify-center min-h-[50vh] text-center px-4">
        <h2 className="text-xl font-semibold text-gray-700 mb-2">
          {t('course.accessDenied', 'Unable to access this course')}
        </h2>
        <p className="text-gray-500 mb-4">
          {status === 403
            ? t('course.noPermission', 'You do not have permission to view this course.')
            : t('course.loadError', 'This course could not be found or there was an error loading it.')}
        </p>
        <Link href={getUriWithOrg(orgslug, '/courses')} className="text-blue-600 hover:underline">
          {t('course.backToCourses', 'Back to Courses')}
        </Link>
      </div>
    </GeneralWrapperStyled>
  )
}

import { UserPlus } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { useOrg } from '@components/Contexts/OrgContext'
import { getUriWithOrg } from '@services/config/config'
import { beitrittAnbieten, type KursAnbieter } from '@/lib/learning/beitritt'

/**
 * Offers to join the course's provider. Only an offer: whoever is signed in and got the course
 * from the API may begin it and report lessons as done, a membership is not asked for there.
 * Joining works at the opened provider only, so nothing shows for a course of another one.
 */
export default function BeitrittHinweis({ course, orgslug, className = '' }: {
  course: KursAnbieter
  orgslug: string
  className?: string
}) {
  const { t } = useTranslation()
  const session = useLHSession()
  const org = useOrg() as { id?: number } | null

  if (!beitrittAnbieten(session, org?.id, course)) return null

  return (
    <div className={`bg-white shadow-md shadow-gray-300/25 outline outline-1 outline-neutral-200/40 rounded-lg overflow-hidden p-4 space-y-4 ${className}`}>
      <p className="text-sm text-neutral-700">Sie sind bei diesem Anbieter noch nicht Mitglied.</p>
      <a
        href={getUriWithOrg(orgslug, '/signup')}
        className="w-full bg-neutral-100 text-neutral-900 py-3 rounded-lg font-semibold hover:bg-neutral-200 transition-colors flex items-center justify-center gap-2"
      >
        <UserPlus aria-hidden="true" className="w-5 h-5" />
        {t('courses.join_organization')}
      </a>
    </div>
  )
}

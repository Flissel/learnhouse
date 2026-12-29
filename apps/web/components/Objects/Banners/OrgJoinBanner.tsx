'use client'
import { useOrgMembership } from '@components/Contexts/OrgContext'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { useCourseMeta } from '@/hooks/queries/useCourses'
import { beitrittAnbieten } from '@/lib/learning/beitritt'
import { getUriWithOrg } from '@services/config/config'
import { UserPlus } from 'lucide-react'
import { useParams } from 'next/navigation'
import React, { createContext, useContext } from 'react'
import { useTranslation } from 'react-i18next'

// Height of the banner in pixels
export const JOIN_BANNER_HEIGHT = 48

// Context to share banner visibility state
const JoinBannerContext = createContext<{ isVisible: boolean }>({ isVisible: false })

export function useJoinBannerVisible() {
  return useContext(JoinBannerContext)
}

export function OrgJoinBannerProvider({ children }: { children: React.ReactNode }) {
  const { org } = useOrgMembership()
  const session = useLHSession()
  const courseuuid = useParams()?.courseuuid

  // On course pages the course decides, as it does for its actions; until it is there, no banner.
  const notMember = beitrittAnbieten(session, org?.id)
  const { data: course, isLoading } = useCourseMeta(notMember && typeof courseuuid === 'string' ? courseuuid : '')
  const shouldShow = notMember && !isLoading && beitrittAnbieten(session, org?.id, course)

  return (
    <JoinBannerContext.Provider value={{ isVisible: shouldShow }}>
      {children}
    </JoinBannerContext.Provider>
  )
}

export function OrgJoinBanner() {
  const { t } = useTranslation()
  const { org, orgslug } = useOrgMembership()
  const { isVisible } = useJoinBannerVisible()

  if (!isVisible) return null

  return (
    <div
      className="fixed top-0 start-0 end-0 bg-gradient-to-r from-yellow-500 to-amber-500 text-white"
      style={{ zIndex: 'var(--z-nav-menu)', height: JOIN_BANNER_HEIGHT }}
    >
      <div className="w-full max-w-(--breakpoint-2xl) mx-auto px-4 sm:px-6 lg:px-8 flex items-center h-full">
        <div className="flex items-center space-x-3">
          <UserPlus size={20} className="flex-shrink-0" />
          <p className="text-sm font-medium">
            {t('banner.viewing_as_guest', { name: org?.name })}{' '}
            <a
              href={getUriWithOrg(orgslug, '/signup')}
              className="underline hover:no-underline font-bold"
            >
              {t('banner.join_organization')}
            </a>{' '}
            {t('banner.to_access_features')}
          </p>
        </div>
      </div>
    </div>
  )
}

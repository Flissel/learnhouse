'use client'
import { createContext, useContext, useState, type ReactNode } from 'react'

import { OrgProvider, useOrg, useOrgMembership } from '@components/Contexts/OrgContext'
import { UpgradeModalProvider } from '@components/Dashboard/Shared/PlanRestricted/UpgradeModalContext'
import useAdminStatus from '@components/Hooks/useAdminStatus'
import PageLoading from '@components/Objects/Loaders/PageLoading'
import ErrorUI from '@components/Objects/StyledElements/Error/Error'
import { detailText } from '@services/utils/ts/requests'

const AdminImGeoeffneten = createContext<boolean | null>(null)

/** Whether the dashboard around the editor is open to the person: the provider of the course does not decide that. */
export function useDashboardOffen(): boolean {
  const { isAdmin } = useAdminStatus()
  return useContext(AdminImGeoeffneten) ?? isAdmin === true
}

/** In place of an editor whose course or assignment the API refuses: with its reason, such as a missing second factor. */
export function Ladefehler({ error }: { error: unknown }) {
  const detail = typeof error === 'object' && error !== null && 'detail' in error ? error.detail : undefined
  return <ErrorUI error={error} submessage={detailText(detail)} />
}

/**
 * Puts an editor under the provider its course belongs to. That need not be the opened one: Root edits the
 * courses of all providers, and where they share one address, nothing but the course tells them apart.
 * `slug` is that provider's; without it there is a wait while the course is loading (`laedt`), then an error.
 * Give it the course (or assignment) as its `key`.
 */
export default function KursAnbieter({ slug, laedt = false, children }: {
  slug: string | null | undefined
  laedt?: boolean
  children: ReactNode
}) {
  const { orgslug } = useOrgMembership()
  const { isAdmin } = useAdminStatus()
  // Kept: a course put back after saving may come without it, and the editor must not go away then.
  const [anbieter, setAnbieter] = useState(slug)
  if (slug && slug !== anbieter) setAnbieter(slug)

  if (!anbieter && laedt) return <PageLoading />
  if (!anbieter) {
    return <ErrorUI message="Es ist nicht bekannt, zu welchem Anbieter dieser Kurs gehört." submessage="Bitte laden Sie die Seite neu." />
  }
  if (anbieter === orgslug) return <>{children}</>
  return (
    <AdminImGeoeffneten.Provider value={isAdmin === true}>
      <OrgProvider orgslug={anbieter}>
        <WennGeladen>
          {/* The one of the dashboard speaks of the opened provider's plan. */}
          <UpgradeModalProvider>{children}</UpgradeModalProvider>
        </WennGeladen>
      </OrgProvider>
    </AdminImGeoeffneten.Provider>
  )
}

function WennGeladen({ children }: { children: ReactNode }) {
  return useOrg() ? <>{children}</> : <PageLoading />
}

import type { UseSessionReturn } from '@components/Contexts/AuthContext'
import type { Sichtbarkeit } from '@/services/learning/verwaltung'

export interface KursAnbieter {
  /** The provider the course belongs to; not necessarily the opened one. */
  org_id: number
  org_name?: string | null
  sichtbarkeit?: Sichtbarkeit | null
}

/** Whether the signed-in person belongs to a provider; superadmins belong to every one. */
function istMitglied(session: UseSessionReturn, orgId: number): boolean {
  if (session.data?.user?.is_superadmin) return true
  const rollen: unknown = session.data?.roles
  return Array.isArray(rollen) && rollen.some((rolle: { org?: { id?: unknown } } | null) => rolle?.org?.id === orgId)
}

/**
 * Whether to offer joining the opened provider. On a course only where joining changes something:
 * the course belongs to that provider and is not open to everybody anyway.
 */
export function beitrittAnbieten(
  session: UseSessionReturn | null,
  geoeffnet: number | undefined,
  kurs?: KursAnbieter,
): boolean {
  if (!session?.data?.user || geoeffnet === undefined) return false
  if (kurs && (kurs.org_id !== geoeffnet || kurs.sichtbarkeit === 'alle')) return false
  return !istMitglied(session, geoeffnet)
}

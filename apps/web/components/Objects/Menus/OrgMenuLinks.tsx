import { useOrg } from '@components/Contexts/OrgContext'
import { getUriWithOrg } from '@services/config/config'
import { Books, FolderSimple, ChatsCircle, Headphones, Cube, ShoppingBag, GraduationCap, Notepad, GearSix, type Icon } from '@phosphor-icons/react'
import { menuIcon } from '@components/Objects/Menus/menuIcons'
import Link from 'next/link'
import { usePathname } from 'next/navigation'
import React from 'react'
import { useTranslation } from 'react-i18next'
import { getMenuColorClasses } from '@services/utils/ts/colorUtils'
import { useKursuebersicht } from '@/hooks/queries/useKursuebersicht'

type Builtin = { feature: string; link: string; labelKey: string; Icon: any }

const BUILTIN: Record<string, Builtin> = {
  courses: { feature: 'courses', link: '/courses', labelKey: 'courses.courses', Icon: Books },
  library: { feature: 'folders', link: '/library', labelKey: 'library.library', Icon: FolderSimple },
  podcasts: { feature: 'podcasts', link: '/podcasts', labelKey: 'podcasts.podcasts', Icon: Headphones },
  communities: { feature: 'communities', link: '/communities', labelKey: 'communities.title', Icon: ChatsCircle },
  playgrounds: { feature: 'playgrounds', link: '/playgrounds', labelKey: 'common.playgrounds', Icon: Cube },
  store: { feature: 'payments', link: '/store', labelKey: 'common.store', Icon: ShoppingBag },
}

// Default order when an org has no custom menu config.
const DEFAULT_ORDER = ['courses', 'library', 'podcasts', 'communities', 'playgrounds', 'store']

/** `url`: as the provider wrote it, own entries only. */
type MenuEintrag = { key: string; label: string; Icon: Icon; href: string; external: boolean; url?: string }

const LERNBEREICH: Array<{ link: string; label: string; Icon: Icon }> = [
  { link: '/learning', label: 'Lernen', Icon: GraduationCap },
  { link: '/learning/notizen', label: 'Notizen', Icon: Notepad },
  { link: '/verwaltung', label: 'Verwaltung', Icon: GearSix },
]

/** The page a provider's own entry leads to, or null for another site. */
function eigeneSeite(url: string): string | null {
  const hier = typeof window === 'undefined' ? 'http://eigene.invalid' : window.location.origin
  try {
    const ziel = new URL(url, hier)
    if (ziel.origin !== hier) return null
    const bereich = ziel.searchParams.get('bereich')
    if (bereich === 'verwaltung') return '/verwaltung'
    return `${ziel.pathname.replace(/\/+$/, '')}${bereich ? `?bereich=${bereich}` : ''}`
  } catch {
    return null
  }
}

/**
 * `kompakt`: in the bar a tablet has room for the icons only, the names appear from `lg` on.
 */
function MenuLinks(props: { orgslug: string; primaryColor?: string; kompakt?: boolean }) {
  const { t } = useTranslation()
  const org = useOrg() as any
  const colors = getMenuColorClasses(props.primaryColor || '')
  const { zustand } = useKursuebersicht()
  const hier = eigeneSeite(usePathname() ?? '')

  const rf = org?.config?.config?.resolved_features
  const isEnabled = (feature: string) => rf?.[feature]?.enabled === true

  const configItems: any[] | undefined =
    org?.config?.config?.customization?.menu?.items ?? org?.config?.config?.general?.menu?.items

  // Build the items to render (config-driven, else feature-driven defaults)
  const source =
    configItems && configItems.length
      ? [...configItems].sort((a, b) => (a.order ?? 0) - (b.order ?? 0))
      : DEFAULT_ORDER.map((type, i) => ({ type, enabled: true, order: i, label: '', url: '' }))

  const rendered = source
    .map((item: any) => {
      if (item.type === 'custom') {
        if (!item.enabled || !item.url) return null
        const external = /^https?:\/\//i.test(item.url)
        return {
          key: `custom-${item.url}`,
          label: item.label || item.url,
          Icon: menuIcon(item.icon),
          href: external ? item.url : getUriWithOrg(props.orgslug, item.url),
          external,
          url: item.url,
        }
      }
      const meta = BUILTIN[item.type]
      if (!meta) return null
      if (!item.enabled) return null
      if (!isEnabled(meta.feature)) return null // plan/feature gating
      return {
        key: item.type,
        label: item.label || t(meta.labelKey),
        Icon: meta.Icon,
        href: getUriWithOrg(props.orgslug, meta.link),
        external: false,
      }
    })
    .filter(Boolean) as MenuEintrag[]

  // The learning area belongs to everybody signed in, right behind "Kurse"; a provider's own
  // entry for the same page stands instead of ours.
  if (zustand.art !== 'abgemeldet' && zustand.art !== 'aus') {
    const darfVerwalten = zustand.art === 'bereit' && zustand.daten.darf_verwalten
    let stelle = rendered.findIndex((it) => it.key === 'courses') + 1
    for (const { link, label, Icon } of LERNBEREICH) {
      if (link === '/verwaltung' && !darfVerwalten) continue
      const eigener = rendered.findIndex((it) => it.url !== undefined && eigeneSeite(it.url) === link)
      if (eigener >= 0) stelle = eigener
      else rendered.splice(stelle, 0, { key: link, label, Icon, href: getUriWithOrg(props.orgslug, link), external: false })
      stelle += 1
    }
  }

  const linkClass = `flex items-center space-x-2 rounded-md font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-current ${colors.text}`

  return (
    <div className="min-w-0 ps-1">
      <ul className={`flex flex-wrap gap-x-5 ${props.kompakt ? 'gap-y-1' : 'justify-center gap-y-4'}`}>
        {rendered.map((it) => {
          const content = (
            <>
              <it.Icon aria-hidden="true" className="shrink-0" size={20} weight="fill" /> <span className={props.kompakt ? 'max-lg:sr-only' : undefined}>{it.label}</span>
            </>
          )
          return (
            <li key={it.key}>
              {it.external ? (
                <a className={linkClass} href={it.href} rel="noopener noreferrer" target="_blank" title={props.kompakt ? it.label : undefined}>{content}</a>
              ) : (
                <Link aria-current={eigeneSeite(it.href) === hier ? 'page' : undefined} className={linkClass} href={it.href} title={props.kompakt ? it.label : undefined}>{content}</Link>
              )}
            </li>
          )
        })}
      </ul>
    </div>
  )
}

export default MenuLinks

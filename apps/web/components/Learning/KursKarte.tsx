import Link from 'next/link'
import { ArrowRight, Lock, Users } from 'lucide-react'
import { getUriWithOrg } from '@services/config/config'
import { getCourseThumbnailMediaDirectory } from '@services/media/media'
import { kannUeben, kursPfad } from '@/lib/learning/kursliste'
import type { KartenZustand } from '@/hooks/useFlaecheOeffnen'
import { KNOPF_GRUPPENFLAECHE, type Kurs } from '@/services/learning/verwaltung'

import { hauptKnopf, nebenKnopf } from './KursZustaende'

export interface KursKarteProps {
  kurs: Kurs
  orgslug: string
  /** "kurse" is the library with everything; "lernen" what the person has begun, with her groups. */
  ansicht: 'kurse' | 'lernen'
  onOeffnen: (courseId: string, gruppeId?: number) => void
  onLesen?: (kurs: Kurs) => void
  zustand?: KartenZustand
}

const marke = 'inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-semibold'

/** One course on "Kurse" and "Lernen": reading always, practice where the course has some. */
export default function KursKarte({ kurs, orgslug, ansicht, onOeffnen, onLesen, zustand }: KursKarteProps) {
  const courseId = kurs.course_id
  const lesen = getUriWithOrg(orgslug, kursPfad(kurs.course_uuid))
  const bild = kurs.bild
    ? getCourseThumbnailMediaDirectory(kurs.org_uuid, kurs.course_uuid, kurs.bild)
    : '/empty_thumbnail.png'
  const beschaeftigt = zustand?.beschaeftigt === true
  const titelId = `titel-${kurs.course_uuid}`
  const angefangen = ansicht === 'kurse' && kurs.besucht_am !== null
  const beschraenkt = kurs.sichtbarkeit === 'bestimmte'

  return (
    <article aria-labelledby={titelId} className="nice-shadow flex min-w-0 flex-col overflow-hidden rounded-xl bg-white">
      <Link aria-hidden="true" className="block aspect-video bg-gray-50" href={lesen} onClick={() => onLesen?.(kurs)} prefetch={false} tabIndex={-1}>
        <img alt="" className="h-full w-full object-cover" loading="lazy" src={bild} />
      </Link>
      <div className="flex min-w-0 flex-1 flex-col gap-2 p-4">
        <h2 className="break-words text-base font-bold leading-tight text-gray-900" dir="auto" id={titelId}>{kurs.titel}</h2>
        {angefangen || beschraenkt ? (
          <p className="flex flex-wrap gap-2">
            {angefangen ? <span className={`${marke} bg-[#E8F2EF] text-[#0E6B5C]`}>Angefangen</span> : null}
            {beschraenkt ? (
              <span className={`${marke} bg-gray-100 text-gray-600`}>
                <Lock aria-hidden="true" className="shrink-0" size={12} />
                Nur bestimmte Personen
              </span>
            ) : null}
          </p>
        ) : null}
        {kurs.beschreibung ? <p className="line-clamp-2 break-words text-sm text-gray-500" dir="auto">{kurs.beschreibung}</p> : null}
        {ansicht === 'lernen' && courseId !== null && kurs.gruppen.length ? (
          <ul className="flex flex-col gap-2 border-t border-gray-100 pt-2">
            {kurs.gruppen.map((gruppe) => (
              <li className="flex flex-wrap items-center justify-between gap-2" key={gruppe.id}>
                <span className="flex min-w-0 items-center gap-2 text-sm text-gray-700">
                  <Users aria-hidden="true" className="shrink-0" size={16} />
                  <span className="min-w-0 break-words">Gruppe: {gruppe.name}</span>
                </span>
                <button className={nebenKnopf} disabled={beschaeftigt} onClick={() => onOeffnen(courseId, gruppe.id)} type="button">
                  {KNOPF_GRUPPENFLAECHE}
                </button>
              </li>
            ))}
          </ul>
        ) : null}
        <div className="mt-auto flex flex-wrap gap-2 pt-2">
          <Link aria-describedby={titelId} className={nebenKnopf} href={lesen} onClick={() => onLesen?.(kurs)} prefetch={false}>Lesen</Link>
          {courseId !== null && kannUeben(kurs) ? (
            <button aria-describedby={titelId} className={hauptKnopf} disabled={beschaeftigt} onClick={() => onOeffnen(courseId)} type="button">
              <span>{ansicht === 'lernen' && kurs.besucht_am !== null ? 'Weiter üben' : 'Üben'}</span>
              <ArrowRight aria-hidden="true" size={16} />
            </button>
          ) : null}
        </div>
        {zustand?.fehler ? (
          <p className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900" role="alert">{zustand.fehler}</p>
        ) : null}
      </div>
    </article>
  )
}

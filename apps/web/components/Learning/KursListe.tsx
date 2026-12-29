'use client'

import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { Search, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import CatalogPagination, { useCatalogPagination } from '@components/Objects/Catalog/CatalogPagination'
import TypeOfContentTitle from '@components/Objects/StyledElements/Titles/TypeOfContentTitle'
import GeneralWrapperStyled from '@components/Objects/StyledElements/Wrappers/GeneralWrapper'
import { useKurskatalog, type Kurskatalog } from '@/hooks/queries/useKurskatalog'
import type { UebersichtZustand } from '@/hooks/queries/useKursuebersicht'
import { useFlaecheOeffnen, type KartenZustand } from '@/hooks/useFlaecheOeffnen'
import { passendeKurse } from '@/lib/learning/kursliste'
import { AnalyticsEvent, useLHAnalytics } from '@services/analytics'
import { UEBERSICHT_WEG, type Kurs } from '@/services/learning/verwaltung'

import KursKarte from './KursKarte'
import { hauptKnopf, KurseLaden, kursGitter, LadeFehler, Leer } from './KursZustaende'

export interface KursListeAnsichtProps {
  orgslug: string
  zustand: UebersichtZustand
  liste?: Kurskatalog['liste']
  uebenFehlt?: boolean
  suche: string
  onSuche: (suche: string) => void
  onOeffnen: (courseId: string, gruppeId?: number) => void
  onLesen?: (kurs: Kurs) => void
  onNeuLaden: () => void
  oeffnen?: Record<string, KartenZustand>
  /** The "Neuer Kurs" button; it checks the right itself. */
  neuerKurs?: ReactNode
}

const KEINE: Kurs[] = []

/** The page "Kurse" without network: the library with every course the person may open. */
export function KursListeAnsicht({
  orgslug, zustand, liste = 'bereit', uebenFehlt = false, suche, onSuche, onOeffnen, onLesen, onNeuLaden, oeffnen = {}, neuerKurs,
}: KursListeAnsichtProps) {
  const { t } = useTranslation()
  const kurse = zustand.art === 'bereit' ? zustand.daten.kurse : KEINE
  const treffer = useMemo(() => passendeKurse(kurse, suche), [kurse, suche])
  const nichtsGefunden = kurse.length > 0 && treffer.length === 0
  const { currentPage, totalPages, paginatedItems, pageNumbers, goToPage, resetPage } = useCatalogPagination(treffer)

  useEffect(() => { resetPage() }, [suche, resetPage])

  return (
    <GeneralWrapperStyled>
      <div className="flex flex-wrap items-center justify-between gap-x-3">
        <TypeOfContentTitle title={t('courses.courses', 'Kurse')} type="cou" />
        {neuerKurs}
      </div>

      {kurse.length ? (
        <div className="relative mb-4 w-full sm:w-80">
          <Search aria-hidden="true" className="absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
          <input
            aria-label={t('courses.search_courses', 'Kurse suchen...')}
            className="nice-shadow min-h-11 w-full rounded-lg border-0 bg-white pe-11 ps-10 text-sm focus:outline-none focus:ring-2 focus:ring-[#0E6B5C] focus:ring-offset-2"
            onChange={(event) => onSuche(event.target.value)}
            placeholder={t('courses.search_courses', 'Kurse suchen...')}
            type="text"
            value={suche}
          />
          {suche ? (
            <button
              aria-label="Suche leeren"
              className="absolute end-0 top-0 flex h-11 w-11 items-center justify-center rounded-lg text-gray-600 hover:text-gray-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0E6B5C]"
              onClick={() => onSuche('')}
              type="button"
            >
              <X aria-hidden="true" size={16} />
            </button>
          ) : null}
        </div>
      ) : null}

      {uebenFehlt ? (
        <div className="mb-4"><LadeFehler onNeuLaden={onNeuLaden} text="Üben ist gerade nicht erreichbar." /></div>
      ) : null}
      {zustand.art === 'laden' || (nichtsGefunden && liste === 'laden') ? <KurseLaden /> : null}
      {nichtsGefunden && liste === 'fehler' ? <LadeFehler onNeuLaden={onNeuLaden} text={UEBERSICHT_WEG} /> : null}
      {zustand.art === 'fehler' ? <LadeFehler onNeuLaden={onNeuLaden} text={zustand.text} /> : null}
      {zustand.art === 'bereit' && kurse.length === 0 ? <Leer titel="Es gibt noch keine Kurse für Sie" /> : null}
      {nichtsGefunden && liste === 'bereit' ? (
        <Leer
          text={t('courses.try_different_search', 'Versuchen Sie einen anderen Suchbegriff')}
          titel={t('courses.no_search_results', 'Keine Kurse gefunden')}
        >
          <button className={hauptKnopf} onClick={() => onSuche('')} type="button">Alle Kurse zeigen</button>
        </Leer>
      ) : null}
      {treffer.length ? (
        <div className={kursGitter}>
          {paginatedItems.map((kurs) => (
            <KursKarte
              ansicht="kurse"
              key={kurs.course_uuid}
              kurs={kurs}
              onLesen={onLesen}
              onOeffnen={onOeffnen}
              orgslug={orgslug}
              zustand={kurs.course_id === null ? undefined : oeffnen[kurs.course_id]}
            />
          ))}
        </div>
      ) : null}

      <CatalogPagination
        className="mt-8"
        currentPage={currentPage}
        nextLabel={t('pagination.next')}
        onPageChange={goToPage}
        pageNumbers={pageNumbers}
        previousLabel={t('pagination.previous')}
        totalPages={totalPages}
      />
    </GeneralWrapperStyled>
  )
}

export default function KursListe({ orgslug, neuerKurs }: { orgslug: string; neuerKurs?: ReactNode }) {
  const { zustand, liste, uebenFehlt, neuLaden } = useKurskatalog(orgslug)
  const { karten, oeffnen } = useFlaecheOeffnen(neuLaden)
  const { track } = useLHAnalytics('learner')
  const [suche, setSuche] = useState('')
  const kurse = zustand.art === 'bereit' ? zustand.daten.kurse : KEINE

  // Same events as LearnHouse's catalogue; debounced so not every keystroke counts.
  useEffect(() => {
    if (!suche.trim()) return
    const timer = setTimeout(() => {
      track(AnalyticsEvent.CourseSearched, {
        results_count: passendeKurse(kurse, suche).length, total_courses: kurse.length,
      })
    }, 500)
    return () => clearTimeout(timer)
  }, [suche, kurse, track])

  return (
    <KursListeAnsicht
      liste={liste}
      neuerKurs={neuerKurs}
      oeffnen={karten}
      onLesen={(kurs) => track(AnalyticsEvent.CourseCardOpened, {
        course_uuid: kurs.course_uuid.replace(/^course_/, ''), source: 'catalog',
      })}
      onNeuLaden={neuLaden}
      onOeffnen={oeffnen}
      onSuche={setSuche}
      orgslug={orgslug}
      suche={suche}
      uebenFehlt={uebenFehlt}
      zustand={zustand}
    />
  )
}

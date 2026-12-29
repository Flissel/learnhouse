import Link from 'next/link'
import { EyeOff } from 'lucide-react'
import GeneralWrapperStyled from '@components/Objects/StyledElements/Wrappers/GeneralWrapper'

/** Stands in place of a lesson the API answers with 404: drafts look like unknown lessons there. */
export default function LektionNichtVeroeffentlicht({ kursHref }: { kursHref: string }) {
  return (
    <GeneralWrapperStyled>
      <div className="max-w-2xl mx-auto my-16 bg-white rounded-2xl border border-gray-200/80 shadow-sm p-8 text-center">
        <div className="mx-auto w-14 h-14 rounded-full bg-gray-100 flex items-center justify-center mb-4">
          <EyeOff aria-hidden="true" className="text-gray-500" size={24} />
        </div>
        <h1 className="text-xl font-semibold text-gray-900 mb-6">Diese Lektion ist nicht verfügbar.</h1>
        <Link
          href={kursHref}
          className="inline-flex min-h-11 items-center justify-center px-4 bg-gray-100 text-gray-700 rounded-lg text-sm font-semibold hover:bg-gray-200 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gray-900 focus-visible:ring-offset-2"
        >
          Zurück zum Kurs
        </Link>
      </div>
    </GeneralWrapperStyled>
  )
}

/** In place of a purchase offer: the store of the opened provider does not have this course. */
export default function FremdesAngebot({ anbieter }: { anbieter?: string | null }) {
  return (
    <p className="rounded-lg border border-gray-200 bg-gray-50 p-3 text-sm text-gray-700">
      Diesen Kurs gibt es bei {anbieter || 'einem anderen Anbieter'}.
    </p>
  )
}

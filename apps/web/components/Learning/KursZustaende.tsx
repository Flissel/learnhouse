import type { ReactNode } from 'react'

/** The grid of course cards and what stands in its place while there are none. */

export const kursGitter = 'grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4'

export const hauptKnopf =
  'inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-[#0E6B5C] px-4 text-sm font-semibold text-white transition-colors hover:bg-[#0B5649] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0E6B5C] focus-visible:ring-offset-2 disabled:opacity-50'
export const nebenKnopf =
  'inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-gray-100 px-4 text-sm font-semibold text-gray-700 transition-colors hover:bg-gray-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0E6B5C] focus-visible:ring-offset-2 disabled:opacity-50'

export function KurseLaden() {
  return (
    <div role="status">
      <span className="sr-only">Kurse werden geladen …</span>
      <div aria-hidden="true" className={`${kursGitter} animate-pulse`}>
        {Array.from({ length: 8 }, (_, i) => (
          <div className="nice-shadow overflow-hidden rounded-xl bg-white" key={i}>
            <div className="aspect-video bg-gray-200" />
            <div className="space-y-2 p-4">
              <div className="h-4 w-3/4 rounded bg-gray-200" />
              <div className="h-3 w-1/2 rounded bg-gray-200" />
              <div className="mt-4 h-11 w-24 rounded-lg bg-gray-100" />
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

export function LadeFehler({ text, onNeuLaden }: { text: string; onNeuLaden: () => void }) {
  return (
    <div
      className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900"
      role="alert"
    >
      <span className="min-w-0">{text}</span>
      <button className={nebenKnopf} onClick={onNeuLaden} type="button">Erneut versuchen</button>
    </div>
  )
}

export function Leer({ titel, text, children }: { titel: string; text?: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center rounded-2xl border-2 border-dashed border-gray-200 bg-gray-50/30 px-4 py-12 text-center">
      <h2 className="text-lg font-bold text-gray-700">{titel}</h2>
      {text ? <p className="mt-1 max-w-sm text-sm text-gray-500">{text}</p> : null}
      {children ? <div className="mt-5">{children}</div> : null}
    </div>
  )
}

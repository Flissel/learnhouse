import { useCallback, useState, useSyncExternalStore } from 'react'

/** The parts of the course page, in the order of their tabs. */
export const TEILE = ['aufbau', 'aufgabe', 'gespraech'] as const
export type Teil = (typeof TEILE)[number]

/** Where Tailwind begins with `lg` and `xl`; the columns in `Flaechen` go by those. */
const ZWEI_SPALTEN = '(min-width: 64rem)'
const DREI_SPALTEN = '(min-width: 80rem)'

/** From the first paint on, so that no part flashes up that has no room. */
function useMedium(frage: string): boolean {
  const abonnieren = useCallback((melden: () => void) => {
    const medium = window.matchMedia(frage)
    medium.addEventListener('change', melden)
    return () => medium.removeEventListener('change', melden)
  }, [frage])
  return useSyncExternalStore(abonnieren, () => window.matchMedia(frage).matches, () => false)
}

/**
 * Which parts take turns, and whose turn it is. `aufgabe` is the task in the address: the tab follows it, and
 * going back leads to the outline again. `da`: the parts this course has for this person.
 */
export function useReiter(aufgabe: string | null, da: readonly Teil[]) {
  const [gewaehlt, setGewaehlt] = useState<Teil>(aufgabe ? 'aufgabe' : 'aufbau')
  const [zuletzt, setZuletzt] = useState(aufgabe)
  if (aufgabe !== zuletzt) {
    setZuletzt(aufgabe)
    setGewaehlt(aufgabe ? 'aufgabe' : 'aufbau')
  }

  const zwei = useMedium(ZWEI_SPALTEN)
  const drei = useMedium(DREI_SPALTEN)
  const spalten = drei ? 3 : zwei ? 2 : 1
  // In a course without tasks the conversation has the second column, and keeps it when the first task comes.
  if (spalten === 2 && !da.includes('aufgabe') && da.includes('gespraech') && gewaehlt !== 'gespraech') setGewaehlt('gespraech')
  // With two columns the outline keeps the first one, and the others share the second.
  const reiter: readonly Teil[] = da.length <= spalten ? [] : spalten === 1 ? da : da.filter((teil) => teil !== 'aufbau')
  const offen = reiter.includes(gewaehlt) ? gewaehlt : reiter[0] ?? null

  return {
    /** The parts that are tabs now; none if there is room for all. */
    reiter,
    /** The one whose turn it is; null without tabs. */
    offen,
    sichtbar: (teil: Teil) => teil === offen || !reiter.includes(teil),
    oeffnen: setGewaehlt,
  }
}

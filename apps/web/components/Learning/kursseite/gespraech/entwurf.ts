import type { Person } from '@components/Contexts/LHSessionContext'

/**
 * What somebody has typed but not sent. When the session runs out the app leads to the sign-in, and the page
 * with its field is gone; this is where the text waits, until it is sent or the browser tab is closed.
 */

const VORSATZ = 'kursgespraech-entwurf:'
const vonPerson = (person: number) => `${VORSATZ}${person}:`

/** The browser may refuse its storage at any time, by throwing; nobody typing should notice. */
function versuchen<T>(arbeit: (_speicher: Storage) => T, sonst: T): T {
  try {
    return arbeit(window.sessionStorage)
  } catch {
    return sonst
  }
}

export function entwurfLesen(person: Person | undefined, courseUuid: string): string {
  if (typeof person !== 'number') return ''
  return versuchen((speicher) => speicher.getItem(vonPerson(person) + courseUuid) ?? '', '')
}

/** An empty text leaves no entry. */
export function entwurfMerken(person: Person | undefined, courseUuid: string, text: string): void {
  if (typeof person !== 'number') return
  versuchen((speicher) => {
    if (text) speicher.setItem(vonPerson(person) + courseUuid, text)
    else speicher.removeItem(vonPerson(person) + courseUuid)
  }, undefined)
}

/** Whoever uses the browser tab next has no business with the texts of the one before. */
export function fremdeEntwuerfeEntfernen(person: Person | undefined): void {
  if (typeof person !== 'number') return
  versuchen((speicher) => {
    const alle = Array.from({ length: speicher.length }, (_, stelle) => speicher.key(stelle) ?? '')
    alle.filter((name) => name.startsWith(VORSATZ) && !name.startsWith(vonPerson(person))).forEach((name) => speicher.removeItem(name))
  }, undefined)
}

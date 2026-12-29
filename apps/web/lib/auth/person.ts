/**
 * Whose access token this is, as a value to compare; undefined when it cannot be read. The
 * signature is not checked: this only keeps the browser from sending one person's text as
 * another, what a token allows is up to the API.
 */
export function personDesZugangs(zugang: string | null | undefined): string | undefined {
  try {
    const inhalt: unknown = JSON.parse(atob((zugang ?? '').split('.')[1].replace(/-/g, '+').replace(/_/g, '/')))
    const sub = typeof inhalt === 'object' && inhalt !== null && 'sub' in inhalt ? inhalt.sub : undefined
    return typeof sub === 'string' && sub ? sub : undefined
  } catch {
    return undefined
  }
}

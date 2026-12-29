export const WIEDER_ANMELDEN = 'Bitte melden Sie sich wieder an, Ihr Text bleibt hier stehen. '
  + 'Geht das Speichern danach noch nicht, kopieren Sie den Text und laden Sie die Seite neu.'

/**
 * Whether something may be saved. Without an access token the API would go by the browser's cookie,
 * and that may belong to somebody who has signed in since; then nothing is sent, and `melden` says why.
 */
export function darfSchreiben(token: unknown, melden: (_hinweis: string) => unknown): token is string {
  if (typeof token === 'string' && token) return true
  melden(WIEDER_ANMELDEN)
  return false
}

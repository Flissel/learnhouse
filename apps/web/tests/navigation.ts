// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { mock } from 'bun:test'

/** Next's navigation without a running app: import this in a test and say where the page is. */
export const ort: { pfad: string; gerufen: string[] } = { pfad: '/', gerufen: [] }

const router = {
  push: (ziel: string) => { ort.gerufen.push(ziel) },
  replace: (ziel: string) => { ort.gerufen.push(ziel) },
  refresh: () => undefined,
}
const navigation = await import('next/navigation')
/** Called on import; a test calls it again if a file before it may have put its own navigation in place. */
export function navigationStellen() {
  mock.module('next/navigation', () => ({ ...navigation, usePathname: () => ort.pfad, useRouter: () => router }))
}
navigationStellen()

import { useLayoutEffect, useRef, useState } from 'react'

const MIN_HOEHE = 240
const MAX_HOEHE = 4000
/** How long a loaded page may take to report its height. */
const MELDEFRIST_MS = 1000

/** Whether the address may go into a frame: nothing but a web page does. */
export function istWebadresse(url: string): boolean {
  try {
    return ['http:', 'https:'].includes(new URL(url).protocol)
  } catch {
    return false
  }
}

function gemeldeteHoehe(daten: unknown): number | null {
  if (typeof daten !== 'object' || daten === null || !('typ' in daten) || !('hoehe' in daten)) return null
  if (daten.typ !== 'werkstatt-ansicht-hoehe' || typeof daten.hoehe !== 'number' || !Number.isFinite(daten.hoehe)) return null
  return Math.min(MAX_HOEHE, Math.max(MIN_HOEHE, Math.ceil(daten.hoehe)))
}

/**
 * The task as learners see it, in a frame of its own. Its `key` says what it shows; a new link to the same
 * keeps the frame as it is, with whatever was tried out in it. Only a link from before this opened
 * (`frisch` false) gives way to the first fresh one: it may have expired.
 */
export default function Vorschau({ url, frisch }: { url: string; frisch: boolean }) {
  const rahmen = useRef<HTMLIFrameElement>(null)
  const [hoehe, setHoehe] = useState(MIN_HOEHE)
  const [gezeigt, setGezeigt] = useState({ url, frisch })
  if (frisch && !gezeigt.frisch) setGezeigt({ url, frisch })
  // The address that has something to show by now: until its pictures are drawn, a frame may stay empty for long.
  const [da, setDa] = useState<string | null>(null)

  // Before the browser can load anything, so that nothing the page says is missed.
  useLayoutEffect(() => {
    const fenster = rahmen.current
    let hatGemeldet = false
    let frist: ReturnType<typeof setTimeout> | undefined
    const hoeren = (ereignis: MessageEvent) => {
      // The sandbox leaves the page without an origin ("null"), so only its window tells who is speaking.
      if (!ereignis.source || ereignis.source !== fenster?.contentWindow) return
      const gemeldet = gemeldeteHoehe(ereignis.data)
      if (gemeldet === null) return
      hatGemeldet = true
      setHoehe(gemeldet)
      setDa(gezeigt.url)
    }
    // A new link keeps the height of the frame before it until its page reports, or fails to.
    const geladen = () => {
      setDa(gezeigt.url)
      clearTimeout(frist)
      frist = setTimeout(() => { if (!hatGemeldet) setHoehe(MIN_HOEHE) }, MELDEFRIST_MS)
    }
    window.addEventListener('message', hoeren)
    fenster?.addEventListener('load', geladen)
    return () => {
      clearTimeout(frist)
      window.removeEventListener('message', hoeren)
      fenster?.removeEventListener('load', geladen)
    }
  }, [gezeigt.url])

  return (
    <div className="relative">
      <iframe
        className="block w-full rounded-lg border-0 bg-white"
        // Another address in the same frame would be a step of its own for "back".
        key={gezeigt.url}
        ref={rahmen}
        referrerPolicy="no-referrer"
        sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox"
        src={gezeigt.url}
        style={{ height: hoehe }}
        title="Vorschau der Aufgabe"
      />
      {da === gezeigt.url ? null : (
        <p className="pointer-events-none absolute inset-x-0 top-0 flex h-60 items-center justify-center text-sm text-gray-600" role="status">
          Vorschau wird geladen …
        </p>
      )}
    </div>
  )
}

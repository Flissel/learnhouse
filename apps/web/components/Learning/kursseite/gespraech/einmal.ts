import { useRef, useState } from 'react'

/**
 * For a button whose click may go out only once. Locked from the click on, and it stays so when it was
 * accepted: until the page has heard of the outcome, a further click could only be refused. A failure frees it.
 */
export function useEinmal(): { gesperrt: boolean; einmal: (_arbeit: () => Promise<boolean>) => Promise<void> } {
  const [gesperrt, setGesperrt] = useState(false)
  // Two clicks may come before the lock is on the page.
  const laeuft = useRef(false)

  async function einmal(arbeit: () => Promise<boolean>) {
    if (laeuft.current) return
    laeuft.current = true
    setGesperrt(true)
    if (await arbeit()) return
    laeuft.current = false
    setGesperrt(false)
  }
  return { gesperrt, einmal }
}

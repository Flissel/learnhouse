import { useEffect, useRef, useState } from 'react'
import { rundenText, type Nachricht } from '@/services/learning/gespraech'

import { formulaText, splitMath } from '../../mathSplit'
import { aenderungText, ausformuliertText, type AufgabenBezug } from './Aenderungen'

/** What somebody should come and see: an answer, pictures to choose from too, or that there will be none. */
export type NeuesArt = 'antwort' | 'fehler'
interface Neues {
  id: string
  text: string
  art: NeuesArt | null
  /** Only worth saying if no answer has come with it: that one says what was done. */
  ersatz?: boolean
}

/** What there is to say about a message; a round that ends without its result counts as news of its own. */
function ansagen(nachrichten: Nachricht[], math: boolean, nummern: AufgabenBezug['nummern']): Neues[] {
  return nachrichten.flatMap((nachricht): Neues[] => {
    switch (nachricht.art) {
      case 'agent': {
        const teile = math ? splitMath(nachricht.text) : []
        const text = math ? teile.map(({ kind, value }) => (kind === 'text' ? value : formulaText(value))).join('') : nachricht.text
        return [{ id: nachricht.id, text, art: 'antwort' }]
      }
      case 'mensch': {
        const { id, state, aenderungen } = nachricht.runde
        if (state === 'fertig' && aenderungen.length) {
          const saetze = aenderungen.map((aenderung) => aenderungText(aenderung, nummern.get(aenderung.task_id ?? '')))
          return [{ id, text: `Gespeichert: ${saetze.join(', ')}.`, art: 'antwort', ersatz: true }]
        }
        const text = rundenText(nachricht.runde)
        // Whoever has stopped a round knows.
        return text === null ? [] : [{ id, text, art: state === 'gestoppt' ? null : 'fehler' }]
      }
      case 'ausformuliert':
        return [{ id: nachricht.id, text: `${ausformuliertText(nachricht, nummern)}.`, art: null }]
      case 'bildauswahl':
        return [{ id: nachricht.id, text: 'Es gibt Bilder zur Auswahl.', art: 'antwort' }]
    }
  })
}

/**
 * Reads out what is new in the history, once and whole. The history itself is no live region: it would be read
 * again with every piece of an answer that is still being written.
 */
export default function Ansage({ nachrichten, math, nummern, onNeues }: {
  nachrichten: Nachricht[]
  math: boolean
  nummern: AufgabenBezug['nummern']
  /** Called once for what is new, with an error before anything else. */
  onNeues: (_art: NeuesArt) => void
}) {
  const [stand, setStand] = useState(() => ({
    nachrichten, bekannt: new Set(ansagen(nachrichten, math, nummern).map(({ id }) => id)), neu: [] as Neues[], eben: [] as Neues[],
  }))
  if (stand.nachrichten !== nachrichten) {
    const alle = ansagen(nachrichten, math, nummern)
    const dazu = alle.filter(({ id }) => !stand.bekannt.has(id))
    const beantwortet = nachrichten.some(({ id, art }) => art === 'agent' && !stand.bekannt.has(id))
    const neu = dazu.filter(({ ersatz }) => !(ersatz && beantwortet))
    const nochDa = new Set(alle.map(({ id }) => id))
    setStand({ nachrichten, bekannt: nochDa, neu: neu.length ? neu : stand.neu.filter(({ id }) => nochDa.has(id)), eben: neu })
  }
  // `neu` stays to be read; `eben` is only what this history has brought.
  const { eben } = stand
  const gemeldet = useRef(eben)
  useEffect(() => {
    if (gemeldet.current === eben) return
    gemeldet.current = eben
    const arten = eben.map(({ art }) => art)
    if (arten.includes('fehler')) onNeues('fehler')
    else if (arten.includes('antwort')) onNeues('antwort')
  }, [eben, onNeues])
  // By id: the same words a second time are news as well.
  return (
    <div aria-live="polite" className="sr-only" data-testid="neues">
      {stand.neu.map(({ id, text }) => <p key={id}>{text}</p>)}
    </div>
  )
}

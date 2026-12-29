import { lohntNochmal, werkstattText } from '@/services/learning/werkstatt'

import { LadeFehler } from '../KursZustaende'
import { Hinweis } from '../verwaltung/bausteine'

/** Why a change did not happen; the way to try again only where that may help. */
export default function Ablehnung({ grund, text = werkstattText(grund), onNochmal }: {
  grund: unknown
  text?: string
  onNochmal: () => void
}) {
  return lohntNochmal(grund) ? <LadeFehler onNeuLaden={onNochmal} text={text} /> : <Hinweis text={text} />
}

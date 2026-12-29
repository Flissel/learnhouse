// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { describe, expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'

import type { UebersichtZustand } from '@/hooks/queries/useKursuebersicht'
import { LERNBEREICH_AUS } from '@/services/learning/verwaltung'
import type { NoteRead } from '@/services/learning/practice'
import { NotizenAnsicht } from './NotesShell'

const notiz: NoteRead = {
  id: 'n1', course_id: 'b189a3ec', sequence_id: 's', anchor: { section_id: 'f1' }, selection: 'Stelle', explanation: 'Erklärung',
  extra: '', extra_sources: [], own_text: '', created_at: '2026-10-27T10:00:00+00:00', updated_at: '2026-10-27T10:00:00+00:00',
}
const bereit: UebersichtZustand = { art: 'bereit', daten: { kurse: [], rollen: [], darf_verwalten: false } }

const seite = (zustand: UebersichtZustand) => renderToStaticMarkup(
  <NotizenAnsicht error={null} notes={[notiz]} onNeuLaden={() => undefined} onSaved={() => undefined} orgslug="anbieter-a" zustand={zustand} />,
)

describe('Notizen', () => {
  test('ein unbekannter Kurs heißt „Kurs nicht verfügbar“, nicht nach seiner Kennung', () => {
    const html = seite(bereit)

    expect(html).toContain('>Kurs nicht verfügbar<')
    expect(html).not.toContain('Kurs b189a3ec')
    expect(html).not.toContain('role="alert"')
  })

  test('fehlt die Übersicht, steht das da, und die Notizen bleiben', () => {
    const html = seite({ art: 'fehler', text: 'Gerade nicht erreichbar.' })

    expect(html).toContain('role="alert"')
    expect(html).toContain('Gerade nicht erreichbar.')
    expect(html).toContain('Erneut versuchen')
    expect(html).toContain('Stelle')
    expect(seite({ art: 'aus' })).toContain(LERNBEREICH_AUS)
  })

  test('solange die Namen laden, behauptet niemand, der Kurs fehle', () => {
    expect(seite({ art: 'laden' })).not.toContain('Kurs nicht verfügbar')
  })
})

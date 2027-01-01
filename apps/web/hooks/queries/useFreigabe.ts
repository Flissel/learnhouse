'use client'

import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { ausgangVon, freigeben, uebungenNachziehen, vergleichen, type Ausgang, type Vergleich } from '@/services/learning/freigabe'
import { fehlerCode, type Kursstand } from '@/services/learning/werkstatt'
import { kursAuffrischen, useAnfragende, useKursAenderung } from './useKursseite'

/** Why a comparison no longer holds. `abgelehnt`: LearnHouse does not take its content, and would not the next time. */
export type Ueberholt = 'abgelaufen' | 'geaendert' | 'gleichzeitig' | 'ungueltig' | 'abgelehnt'

/**
 * `offen`: an attempt may have worked without anybody here knowing. Only a success or a new comparison settles that,
 * no refusal of a later attempt does.
 */
export type FreigabeStufe =
  | { art: 'laedt'; offen: boolean }
  | { art: 'fehler'; offen: boolean; grund: unknown }
  | {
    art: 'da'
    offen: boolean
    vergleich: Vergleich
    /** The course as it was just before the comparison. */
    stand: string
    /** Once set it stays: only a new comparison can be released then. */
    ueberholt: Ueberholt | null
    /** What came of the last attempt. */
    versuch: { art: Ausgang; grund: unknown } | null
  }
  | { art: 'freigegeben' }

/** The exercises of the last release, if there is something to say about them. */
export type UebungenStand = { art: 'fehlen' } | { art: 'nachgezogen' } | { art: 'fehler'; grund: unknown }

/** All that a release depends on; how the checks of a task turn out does not count. */
function abdruck({ titel, fach, kapitel }: Kursstand): string {
  return JSON.stringify([titel, fach, kapitel.map((eines) => [eines.titel, eines.aufgaben.map(({ task_id, fassung }) => [task_id, fassung])])])
}

function ueberholtDurch(grund: unknown): Ueberholt {
  const code = fehlerCode(grund)
  if (code === 'freigabe_abgelaufen') return 'abgelaufen'
  if (code === 'learnhouse_abgelehnt') return 'abgelehnt'
  return code === 'freigabe_gleichzeitig' ? 'gleichzeitig' : 'ungueltig'
}

/**
 * One visit to the release of a course: it asks for a comparison once and by itself, since every comparison
 * discards the one before it. `onFreigegeben` is not called any more once the view has gone.
 */
export function useFreigabe(courseUuid: string, stand: Kursstand, onFreigegeben: () => void) {
  const { person } = useAnfragende()
  const client = useQueryClient()
  const { aendern, laeuft, standJetzt, standLaden } = useKursAenderung<'vergleich' | 'freigabe' | 'uebungen'>(courseUuid)
  const [stufe, setStufe] = useState<FreigabeStufe>({ art: 'laedt', offen: false })
  const [uebungen, setUebungen] = useState<UebungenStand | null>(null)

  /** The last answer; `stand` may come a moment after it. */
  const abdruckJetzt = () => abdruck(standJetzt() ?? stand)
  if (stufe.art === 'da' && stufe.ueberholt === null && stufe.stand !== abdruckJetzt()) setStufe({ ...stufe, ueberholt: 'geaendert' })

  const vergleich = stufe.art === 'da' ? stufe.vergleich : null
  useEffect(() => {
    if (!vergleich) return
    const uhr = setTimeout(() => {
      setStufe((alt) => (alt.art === 'da' ? { ...alt, ueberholt: alt.ueberholt ?? 'abgelaufen' } : alt))
    }, vergleich.gueltig_s * 1000)
    return () => clearTimeout(uhr)
  }, [vergleich])

  /** The course is online now, or may be, or has its exercises. Also for whoever has closed the view meanwhile. */
  function neuLaden() {
    kursAuffrischen(client, courseUuid, person)
    for (const liste of ['courses', 'course', 'verwaltung']) void client.invalidateQueries({ queryKey: [liste] })
  }

  const sichtbar = useRef(false)
  useEffect(() => {
    sichtbar.current = true
    return () => { sichtbar.current = false }
  }, [])

  async function holen() {
    setStufe((alt) => ({ art: 'laedt', offen: alt.art !== 'freigegeben' && alt.offen }))
    setUebungen(null)
    const ergebnis = await aendern('vergleich', async (zugang) => {
      // What somebody else has changed is in the comparison, and the page may not know it yet. Failing does not matter.
      await standLaden()
      // Closed meanwhile: it would discard the comparison of whoever opens it next.
      if (!sichtbar.current) throw new Error('closed')
      // From before the call: what changes while it is on its way may be missing in it.
      const vorher = abdruckJetzt()
      return { vergleich: await vergleichen(courseUuid, zugang), stand: vorher }
    })
    if (!ergebnis) return
    if ('grund' in ergebnis) {
      const { grund } = ergebnis
      setStufe((alt) => ({ art: 'fehler', offen: alt.art !== 'freigegeben' && alt.offen, grund }))
      return
    }
    setStufe({ art: 'da', offen: false, ...ergebnis.wert, ueberholt: null, versuch: null })
    setUebungen(ergebnis.wert.vergleich.uebungen_fehlen ? { art: 'fehlen' } : null)
  }

  // In development effects run twice; the ref outlasts that.
  const geholt = useRef(false)
  useEffect(() => {
    if (geholt.current) return
    geholt.current = true
    void holen()
  })

  async function veroeffentlichen() {
    if (!vergleich) return
    const ergebnis = await aendern('freigabe', async (zugang) => {
      try {
        const antwort = await freigeben(courseUuid, vergleich.freigabe_id, zugang)
        neuLaden()
        return antwort
      } catch (grund) {
        if (ausgangVon(grund) === 'unsicher') neuLaden()
        throw grund
      }
    })
    if (!ergebnis) return
    if ('wert' in ergebnis) {
      setStufe({ art: 'freigegeben' })
      setUebungen(ergebnis.wert.uebungen_bereit ? null : { art: 'fehlen' })
      onFreigegeben()
      return
    }
    const { grund } = ergebnis
    const art = ausgangVon(grund)
    const vorbei = art === 'ueberholt' || fehlerCode(grund) === 'learnhouse_abgelehnt'
    setStufe((alt) => (alt.art === 'da' ? {
      ...alt,
      offen: alt.offen || art === 'unsicher',
      versuch: { art, grund },
      ueberholt: vorbei ? ueberholtDurch(grund) : alt.ueberholt,
    } : alt))
  }

  async function nachziehen() {
    const ergebnis = await aendern('uebungen', async (zugang) => {
      const antwort = await uebungenNachziehen(courseUuid, zugang)
      if (antwort.uebungen_bereit) neuLaden()
      return antwort
    })
    if (!ergebnis) return
    if ('grund' in ergebnis) setUebungen({ art: 'fehler', grund: ergebnis.grund })
    else setUebungen(ergebnis.wert.uebungen_bereit ? { art: 'nachgezogen' } : { art: 'fehler', grund: null })
  }

  return { stufe, uebungen, laeuft, vergleichen: holen, freigeben: veroeffentlichen, nachziehen }
}

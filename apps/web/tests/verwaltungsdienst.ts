import type { AktiverLink, AnbieterRolle, Kurs, Person, VerwaltungsKurs } from '@/services/learning/verwaltung'

/** The routes of the administration as a small service that remembers what was changed. */

export const kursZeile = (nummer: number, mehr: Partial<VerwaltungsKurs> = {}): VerwaltungsKurs => ({
  course_uuid: `course_k${nummer}`, course_id: `k${nummer}`, titel: `Kurs ${nummer}`, veroeffentlicht: true, ohne_anmeldung: false,
  spaeter_ohne_anmeldung: false,
  sichtbarkeit: 'bestimmte',
  leitung: [], kundengruppen: [], aus_werkstatt: false, darf_bearbeiten: true, darf_einstellen: true, darf_leitung: true,
  weitere_besuche: 0, werkstatt: null, uebernehmbar: false, ...mehr,
})

export const person = (user_id: number, mehr: Partial<Person> = {}): Person => ({
  user_id, anzeigename: `Person ${user_id}`, rolle: 'teilnehmend', gruppen: [], leitet: [], besucht: [], ...mehr,
})

export interface Aufruf { weg: string; body: unknown }

export interface Stand {
  personen: Person[]
  kurse: VerwaltungsKurs[]
  links: AktiverLink[]
  rollen: AnbieterRolle[]
  eigene: Kurs[]
}

export function dienst(anfang: Partial<Stand> = {}) {
  const stand: Stand = {
    personen: [], kurse: [], links: [], eigene: [],
    rollen: [{ org_id: 1, org_name: 'Anbieter A', slug: 'anbieter-a', demo: false, rolle: 'admin', darf_verwalten: true }], ...anfang,
  }
  const aufrufe: Aufruf[] = []
  /** Answers to give instead, by "METHOD path"; each is used once, the last one stays. */
  const statt = new Map<string, Array<() => Response | Promise<Response>>>()

  const leitung = (kurs: VerwaltungsKurs, wer: Person, gibt: boolean) => {
    kurs.leitung = kurs.leitung.filter((eintrag) => eintrag.user_id !== wer.user_id)
    wer.leitet = wer.leitet.filter((eintrag) => eintrag.course_uuid !== kurs.course_uuid)
    if (!gibt) return
    kurs.leitung.push({ user_id: wer.user_id, anzeigename: wer.anzeigename })
    wer.leitet.push({ course_uuid: kurs.course_uuid, titel: kurs.titel })
  }

  const antworten = (url: string, von: string, init?: RequestInit): Response | Promise<Response> => {
    const adresse = url.slice(url.indexOf('/learning/verwaltung/') + '/learning/verwaltung/'.length)
    const weg = `${init?.method ?? 'GET'} ${adresse}`
    const body: unknown = typeof init?.body === 'string' ? JSON.parse(init.body) : undefined
    aufrufe.push({ weg, body })
    if (von === 'anon') return Response.json({ detail: 'Nicht angemeldet' }, { status: 401 })
    const ersatz = statt.get(weg)
    if (ersatz?.length) return (ersatz.length > 1 ? ersatz.shift() : ersatz[0])!()

    if (weg === 'GET kursuebersicht') {
      return Response.json({
        kurse: stand.eigene, rollen: stand.rollen, darf_verwalten: stand.rollen.some((rolle) => rolle.darf_verwalten),
        verwaltbare_kurse: stand.kurse.map(({ course_uuid, titel }) => ({ course_uuid, titel, org_id: 1 })),
      })
    }
    if (weg === 'GET personen?org_id=1') return Response.json(stand.personen)
    if (weg === 'GET kurse?org_id=1') return Response.json(stand.kurse)
    if (weg === 'GET links?org_id=1') return Response.json(stand.links)
    if (weg.startsWith('GET ')) return Response.json([])

    const leitet = /^(PUT|DELETE) kurse\/(\w+)\/leitung\/(\d+)$/.exec(weg)
    const sicht = /^PUT kurse\/(\w+)\/sichtbarkeit$/.exec(weg)
    const weggehen = /^DELETE personen\/(\d+)\?org_id=1$/.exec(weg)
    if (leitet) {
      leitung(
        stand.kurse.find((kurs) => kurs.course_uuid === leitet[2])!,
        stand.personen.find((wer) => wer.user_id === Number(leitet[3]))!, leitet[1] === 'PUT',
      )
    } else if (sicht) {
      const kurs = stand.kurse.find((eintrag) => eintrag.course_uuid === sicht[1])!
      kurs.sichtbarkeit = (body as { sichtbarkeit: 'alle' | 'bestimmte' }).sichtbarkeit
      if (kurs.sichtbarkeit === 'bestimmte') kurs.ohne_anmeldung = kurs.spaeter_ohne_anmeldung = false
    } else if (weggehen) {
      const wer = stand.personen.find((eintrag) => eintrag.user_id === Number(weggehen[1]))!
      stand.kurse.forEach((kurs) => leitung(kurs, wer, false))
      stand.personen = stand.personen.filter((eintrag) => eintrag !== wer)
    } else {
      return Response.json({ detail: 'Unbekannt' }, { status: 404 })
    }
    return new Response(null, { status: 204 })
  }

  return {
    antworten, aufrufe, stand,
    statt: (weg: string, ...folge: Array<() => Response | Promise<Response>>) => { statt.set(weg, folge) },
    geaendert: () => aufrufe.filter(({ weg }) => !weg.startsWith('GET ')),
  }
}

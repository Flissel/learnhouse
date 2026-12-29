import { describe, expect, test } from 'bun:test'
import { readdirSync, readFileSync } from 'node:fs'

const WURZEL = new URL('../', import.meta.url)
const quellen = ['app', 'components', 'ee', 'hooks'].flatMap((ordner) =>
  readdirSync(new URL(ordner, WURZEL), { recursive: true })
    .filter((name) => /(?<!\.test)\.tsx?$/.test(name))
    .map((name) => `${ordner}/${name.replaceAll('\\', '/')}`),
)

describe('Schlüssel der Kurslisten', () => {
  test('jede Abfrage von Kurslisten und Kursen nennt am Ende die Person', () => {
    const ohnePerson = []
    let gefunden = 0
    for (const datei of quellen) {
      const text = readFileSync(new URL(datei.split('/').map(encodeURIComponent).join('/'), WURZEL), 'utf8')
      // Refreshing goes by prefix on purpose; everything else reads or stores.
      for (const [zeile] of text.matchAll(/^.*(?:courses\.(?:(?:list|meta)(?:For)?|mitEntwuerfen)\(|\['course', \w+, 'meta').*$/gm)) {
        if (/invalidateQueries/.test(zeile)) continue
        const davor = text.slice(0, text.indexOf(zeile))
        if (/invalidateQueries\(\{\s*$/.test(davor)) continue
        gefunden += 1
        if (!/\bperson\b[)\]]/.test(zeile)) ohnePerson.push(`${datei}: ${zeile.trim()}`)
      }
    }
    expect(gefunden).toBeGreaterThan(18)
    expect(ohnePerson).toEqual([])
  })

  test('wer auch Entwürfe lädt, legt sie nicht unter den Schlüssel der veröffentlichten Kurse', () => {
    const vermischt = []
    let gefunden = 0
    for (const datei of quellen) {
      const text = readFileSync(new URL(datei.split('/').map(encodeURIComponent).join('/'), WURZEL), 'utf8')
      for (const [abfrage] of text.matchAll(/queryKey: [^\n]*courses\.[\s\S]{0,200}?(?:getOrgCourses\([^\n]*, true\)|include_unpublished=true)/g)) {
        gefunden += 1
        if (!/mitEntwuerfen\(|'overview'/.test(abfrage)) vermischt.push(datei)
      }
    }
    expect(gefunden).toBeGreaterThan(6)
    expect(vermischt).toEqual([])
  })
})

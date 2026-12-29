// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { describe, expect, test } from 'bun:test'

import { isOrgAdminFromSession } from '@components/Hooks/useAdminStatus'
import { eintragGesperrt, waehlbareArten } from './EditCourseContributors'

const sitzung = (rolle: number, org = 1) => ({ data: { user: { id: 1 }, roles: [{ org: { id: org }, role: { id: rolle } }] } })

describe('Beteiligte eines Kurses', () => {
  test('über die Leitung entscheiden nur Admins des Anbieters und Root', () => {
    expect(isOrgAdminFromSession(sitzung(1), 1)).toBe(true)
    expect(isOrgAdminFromSession(sitzung(1, 2), 1)).toBe(false)
    for (const rolle of [2, 3, 4]) expect(isOrgAdminFromSession(sitzung(rolle), 1)).toBe(false)
    expect(isOrgAdminFromSession({ data: { user: { is_superadmin: true }, roles: [] } }, 1)).toBe(true)
    expect(isOrgAdminFromSession(null, 1)).toBe(false)
    expect(isOrgAdminFromSession(sitzung(1), undefined)).toBe(false)
  })

  test('nur wer Leitung vergeben darf, bekommt sie angeboten und kann ihren Eintrag ändern', () => {
    expect(waehlbareArten(true)).toEqual(['CONTRIBUTOR', 'MAINTAINER', 'REPORTER'])
    expect(waehlbareArten(false)).toEqual(['CONTRIBUTOR', 'REPORTER'])

    expect(eintragGesperrt('MAINTAINER', false)).toBe(true)
    expect(eintragGesperrt('MAINTAINER', true)).toBe(false)
    expect(eintragGesperrt('CREATOR', true)).toBe(true)
    expect(eintragGesperrt('CONTRIBUTOR', false)).toBe(false)
  })
})

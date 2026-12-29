// @ts-expect-error Bun supplies this runtime module; the web tsconfig intentionally omits Bun globals.
import { expect, test } from 'bun:test'

import { detailText } from './requests'

test('detailText liest jede Form, in der die API eine Absage begründet', () => {
  expect(detailText('Nein.')).toBe('Nein.')
  expect(detailText({ code: 'MFA_REQUIRED_BY_ORG', message: 'Two factors are required.' })).toBe('Two factors are required.')
  expect(detailText([{ msg: 'field required' }, { msg: 'too long' }])).toBe('field required, too long')
  for (const leer of [undefined, null, '', {}, [], { message: 7 }]) expect(detailText(leer)).toBeUndefined()
})

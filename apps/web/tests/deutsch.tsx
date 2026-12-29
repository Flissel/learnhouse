import { createInstance } from 'i18next'
import type { ReactNode } from 'react'
import { I18nextProvider } from 'react-i18next'

import de from '@/locales/de.json'
import en from '@/locales/en.json'

const i18n = createInstance()
void i18n.init({ lng: 'de', fallbackLng: 'en', ns: ['common'], defaultNS: 'common', resources: { de: { common: de }, en: { common: en } } })

/** Shows its content in German, whatever language other tests have loaded. */
export const Deutsch = ({ children }: { children: ReactNode }) => <I18nextProvider i18n={i18n}>{children}</I18nextProvider>

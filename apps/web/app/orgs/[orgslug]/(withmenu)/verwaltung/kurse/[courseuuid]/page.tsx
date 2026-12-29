'use client'

import { use } from 'react'
import KursSeite from '@components/Learning/kursseite/KursSeite'

interface KursPageProps {
  params: Promise<{ orgslug: string; courseuuid: string }>
}

export default function KursPage(props: KursPageProps) {
  const { orgslug, courseuuid } = use(props.params)
  return <KursSeite courseuuid={courseuuid} orgslug={orgslug} />
}

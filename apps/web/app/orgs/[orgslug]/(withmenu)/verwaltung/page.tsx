'use client'

import { use } from 'react'
import VerwaltungSeite from '@components/Learning/VerwaltungSeite'

interface VerwaltungPageProps {
  params: Promise<{ orgslug: string }>
}

export default function VerwaltungPage(props: VerwaltungPageProps) {
  const { orgslug } = use(props.params)
  return <VerwaltungSeite orgslug={orgslug} />
}

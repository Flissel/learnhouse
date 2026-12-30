import { useState, type DragEvent, type ReactNode } from 'react'

/** A section that takes files dropped anywhere on it; the browser would open them in place of the page. */
export default function Ablage({ beschriftetVon, className, onDateien, children }: {
  beschriftetVon: string
  className: string
  onDateien: (_dateien: File[]) => void
  children: ReactNode
}) {
  const [zieht, setZieht] = useState(false)
  const mitDateien = (event: DragEvent) => event.dataTransfer.types.includes('Files')

  return (
    <section
      aria-labelledby={beschriftetVon}
      className={`${className} ${zieht ? 'outline-2 outline-dashed outline-[#0E6B5C]' : ''}`}
      onDragLeave={(event) => { if (!(event.relatedTarget instanceof Node && event.currentTarget.contains(event.relatedTarget))) setZieht(false) }}
      onDragOver={(event) => {
        if (!mitDateien(event)) return
        event.preventDefault()
        setZieht(true)
      }}
      onDrop={(event) => {
        setZieht(false)
        if (!mitDateien(event)) return
        event.preventDefault()
        onDateien(Array.from(event.dataTransfer.files))
      }}
    >
      {children}
    </section>
  )
}

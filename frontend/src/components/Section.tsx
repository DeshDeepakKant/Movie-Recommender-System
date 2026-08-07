import { useId, type ReactNode } from 'react'

/** A page section with its heading set in the margin, as in an annotated document. */
export function Section({
  title,
  note,
  children,
}: {
  title: string
  note?: ReactNode
  children: ReactNode
}) {
  const id = useId()
  return (
    <section
      aria-labelledby={id}
      className="grid gap-x-10 gap-y-4 border-t border-rule py-8 md:grid-cols-[13rem_minmax(0,1fr)] md:py-10"
    >
      <div>
        <h2 id={id} className="font-serif text-xl leading-snug">
          {title}
        </h2>
        {note && <div className="mt-2 max-w-prose text-sm text-muted">{note}</div>}
      </div>
      <div className="min-w-0">{children}</div>
    </section>
  )
}

export function PageHeader({
  title,
  documentTitle = title,
  children,
}: {
  title: string
  documentTitle?: string
  children?: ReactNode
}) {
  return (
    <header className="pt-10 pb-8">
      <title>{`${documentTitle} · AI Interviewer`}</title>
      <h1 className="font-serif text-3xl leading-tight md:text-4xl">{title}</h1>
      {children}
    </header>
  )
}

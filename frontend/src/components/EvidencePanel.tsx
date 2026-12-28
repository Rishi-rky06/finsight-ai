import { useEffect, useRef } from 'react'
import { useEvidence, type Source } from '../api/client'
import { Button, Loading, Problem } from './ui'

const BASIS: Record<string, string> = { consolidated: 'Consolidated', standalone: 'Standalone', unknown: 'Basis not stated' }

/** One citation: where it comes from, what it says and what the checks made of it. */
export function EvidencePanel({ session, source, open, close }: {
  session: string; source: Source; open: (ref: string) => void; close: () => void
}) {
  const { data, error, refetch } = useEvidence(session, source.ref)
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => heading.current?.focus(), [source.ref])
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && close()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [close])
  return (
    <aside aria-label="Evidence"
      className="fixed inset-x-0 bottom-0 z-10 max-h-[75vh] overflow-y-auto border-t border-line bg-card p-5 shadow-xl lg:inset-y-0 lg:right-0 lg:left-auto lg:max-h-none lg:w-[26rem] lg:border-t-0 lg:border-l">
      <div className="mb-4 flex items-start justify-between gap-3">
        <h2 ref={heading} tabIndex={-1} className="font-semibold outline-none">Source {source.n || source.ref}</h2>
        <Button onClick={close}>Close</Button>
      </div>
      <div className="space-y-4 text-sm">
        {source.value && (
          <div>
            <p className="text-muted">{source.metric} {source.period}</p>
            <p className="text-xl font-semibold">{source.value}</p>
            {source.printed_as && <p className="text-muted">Reported as {source.printed_as}. {BASIS[source.basis ?? 'unknown']}.</p>}
          </div>
        )}
        <p>{source.title}{source.kind === 'passage' && source.page ? `, page ${source.page}` : ''}</p>
        {source.formula && (
          <div>
            <p className="text-muted">Formula</p>
            <p>{source.formula}</p>
            {source.warning && <p className="mt-1 text-muted">{source.warning}</p>}
            <p className="mt-3 text-muted">Inputs</p>
            <ul className="space-y-1">
              {source.inputs?.map((i) => (
                <li key={i.ref}>
                  <button type="button" className="cursor-pointer text-left text-accent underline" onClick={() => open(i.ref)}>{i.text}</button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {source.url && <a className="inline-block text-accent underline" href={source.url} target="_blank" rel="noreferrer">
          Open the original{source.page ? ` at page ${source.page}` : ''}</a>}
        {error ? <Problem error={error} retry={refetch} /> : !data ? <Loading what="evidence" /> : (
          <>
            {data.passage && <blockquote className="max-h-96 overflow-y-auto border-l-2 border-accent pl-3 whitespace-pre-line">{data.passage}</blockquote>}
            {data.printed_page && <p className="text-muted">Printed page number: {data.printed_page}</p>}
            {data.stale && <p className="text-bad">This comes from a filing that has since been replaced.</p>}
            {(data.contradicts?.length ?? 0) > 0 && <p className="text-bad">Another source gives a different figure. See the contradictions in the report.</p>}
            {data.checks?.map((c) => (
              <p key={c.claim}><span className="text-muted">Check result: </span>{c.label}{c.reason ? `. ${c.reason}` : ''}</p>
            ))}
          </>
        )}
      </div>
    </aside>
  )
}

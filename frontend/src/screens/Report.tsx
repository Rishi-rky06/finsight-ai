import { useCallback, useState } from 'react'
import { Link, useParams } from 'react-router'
import { useCompanyName, useSession, type Report as ReportData, type Source } from '../api/client'
import { Charts } from '../components/Charts'
import { EvidencePanel } from '../components/EvidencePanel'
import { Card, Loading, Notice, Problem } from '../components/ui'


export function Report() {
  const id = useParams().id!
  const { data, error, refetch } = useSession(id)
  const [ref, setRef] = useState<string | null>(null)
  const close = useCallback(() => setRef(null), [])
  if (error) return <Problem error={error} retry={refetch} />
  if (!data) return <Loading what="the report" />
  const { report } = data
  if (!report) return <Notice>This session has no report yet. <Link className="text-accent underline" to={`/run/${id}`}>See its progress</Link></Notice>
  const shown = ref ? findSource(report, ref) : null
  const byN = (n: number) => setRef(report.sources.find((s) => s.n === n)?.ref ?? null)
  return (
    <div className={shown ? 'lg:pr-[24rem]' : ''}>
      <article className="space-y-6">
        <header>
          <h1 className="text-2xl font-semibold">{report.question}</h1>
          <p className="mt-2 text-sm text-muted">
            {data.budget.calls} model calls{data.models.length ? ` to ${data.models.join(', ')}` : ''}. {report.stop_reason}{' '}
            <Link className="text-accent underline" to={`/run/${id}?replay`}>Replay this run</Link>
          </p>
        </header>
        {report.coverage && report.coverage.length > 0 && (
          <ul aria-label="What this answer is based on" className="flex flex-wrap gap-2 text-sm">
            {report.coverage.map((c) => (
              <li key={c.company} className="rounded-md border border-line px-3 py-1"><span className="font-medium">{c.name}:</span> {c.text}</li>
            ))}
          </ul>
        )}
        {report.partial && <Notice>This is a partial report, built by code from the evidence found before the run paused. <Link className="text-accent underline" to={`/run/${id}`}>Resume the run</Link></Notice>}
        {report.unresolved.length > 0 && (
          <Notice><p className="font-semibold">Unresolved</p><ul className="list-disc pl-5">{report.unresolved.map((u) => <li key={u}>{u}</li>)}</ul></Notice>
        )}
        <Card>
          <div className="space-y-5">
            {report.sections.map((s) => (
              <section key={s.title}>
                <h2 className="mb-1 text-lg font-semibold">{s.title}</h2>
                <p className="max-w-[75ch] leading-7"><Cited text={s.text} open={byN} /></p>
              </section>
            ))}
          </div>
        </Card>
        {report.tests && report.tests.length > 0 && (
          <Card title={report.tests.some((t) => t.verdict.endsWith('your view')) ? 'What the figures say about your view' : 'Explanations tested against the figures'}>
            <ul className="divide-y divide-line text-sm">
              {report.tests.map((t) => (
                <li key={t.name} className="grid gap-1 py-3 sm:grid-cols-[13rem_1fr]">
                  <span className="font-medium">{t.verdict}</span><div>{t.name}. <span className="text-muted"><Cited text={t.text} open={byN} /></span></div>
                </li>
              ))}
            </ul>
            <p className="mt-3 text-sm text-muted">Code did these tests. Figures can rule out an explanation or show that it is large enough to matter. The reason itself has to come from the filing.</p>
          </Card>
        )}
        {report.promises && report.promises.length > 0 && (
          <Card title="Plans and what became of them">
            <ul className="divide-y divide-line text-sm">
              {report.promises.map((p) => (
                <li key={p.n + p.quote} className="grid gap-1 py-4 sm:grid-cols-[13rem_1fr]">
                  <span className="font-medium">{p.outcome}</span>
                  <div className="space-y-2">
                    <p className="font-medium">{p.promise}</p>
                    <p>{p.period}: “{p.quote}” <Citation n={p.n} open={byN} /></p>
                    {p.outcome_quote && p.outcome_n && <p>Later: “{p.outcome_quote}” <Citation n={p.outcome_n} open={byN} /></p>}
                    {p.reason && <p className="text-muted">{p.reason}</p>}
                    {p.figures && <p><Cited text={p.figures} open={byN} /></p>}
                  </div>
                </li>
              ))}
            </ul>
          </Card>
        )}
        {report.charts.length > 0 && <Card title="Charts"><Charts charts={report.charts} /></Card>}
        {report.tables.map((t) => <FigureTable key={t.title} table={t} open={byN} />)}
        {report.claims.length > 0 && (
          <Card title="Claims and how far they were checked">
            <ul className="divide-y divide-line text-sm">
              {report.claims.map((c) => (
                <li key={c.text} className="grid gap-1 py-3 sm:grid-cols-[13rem_1fr]">
                  <span className="font-medium">{c.label}</span>
                  <div><Cited text={c.text} open={byN} /> {c.refs.filter((n) => !c.text.includes(`[${n}]`)).map((n) => <Citation key={n} n={n} open={byN} />)}
                    {c.reason && <p className="mt-1 text-muted">{c.reason}</p>}</div>
                </li>
              ))}
            </ul>
          </Card>
        )}
        {report.contradictions.length > 0 && (
          <Card title="Contradictions"><ul className="list-disc space-y-1 pl-5 text-sm">{report.contradictions.map((c) => <li key={c}><Cited text={c} open={byN} /></li>)}</ul></Card>
        )}
        {report.limitations.length > 0 && (
          <Card title="Limitations"><ul className="list-disc space-y-1 pl-5 text-sm">{report.limitations.map((l) => <li key={l} className="break-words">{l}</li>)}</ul></Card>
        )}
        <Card title="Sources">
          <ol className="space-y-1 text-sm">
            {report.sources.map((s) => (
              <li key={s.n}>
                <Citation n={s.n} open={byN} /> {s.metric ? `${s.metric} ${s.period}, ${s.value}. ` : ''}<span className="text-muted">{s.title}{s.kind === 'passage' && s.page ? `, page ${s.page}` : ''}</span>
              </li>
            ))}
          </ol>
        </Card>
        <Removed report={report} />
        <p className="text-sm text-muted">{report.disclaimer}</p>
      </article>
      {shown && <EvidencePanel session={id} source={shown} open={setRef} close={close} />}
    </div>
  )
}

/** Inputs of a calculation may not be cited themselves, so they are opened from what the calculation lists. */
function findSource(report: ReportData, ref: string): Source | null {
  const cited = report.sources.find((s) => s.ref === ref)
  if (cited) return cited
  const input = report.sources.flatMap((s) => s.inputs ?? []).find((i) => i.ref === ref)
  return input ? { n: 0, ref, kind: 'fact', title: `${input.text}. ${input.title}`, url: input.url, inputs: [], page: null, source: '', company_id: null, period: null } : null
}

function Citation({ n, open }: { n: number; open: (n: number) => void }) {
  return (
    <button type="button" aria-label={`Open source ${n}`} onClick={() => open(n)}
      className="cursor-pointer rounded bg-accent-soft px-1.5 text-xs leading-5 text-accent hover:underline">{n}</button>
  )
}

function Cited({ text, open }: { text: string; open: (n: number) => void }) {
  // The word joiner keeps a comma or full stop on the same line as the citation before it.
  return <>{text.split(/\[(\d+)\]/).map((part, i) => (i % 2 ? <Citation key={i} n={Number(part)} open={open} /> : i ? `\u2060${part}` : part))}</>
}

function FigureTable({ table, open }: { table: ReportData['tables'][number]; open: (n: number) => void }) {
  const companyName = useCompanyName()
  const several = new Set(table.rows.map((r) => r.company)).size > 1
  return (
    <Card title={table.title}>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead><tr className="border-b border-line text-right text-muted">
            <th className="py-2 pr-4 text-left font-medium">Figure</th>{table.columns.map((c) => <th key={c} className="py-2 pl-4 font-medium">{c}</th>)}
          </tr></thead>
          <tbody>
            {table.rows.map((r) => (
              <tr key={r.company + r.name} className="border-b border-line last:border-0">
                <th scope="row" className="py-2 pr-4 text-left font-normal">{several && <span className="text-muted">{companyName(r.company)} </span>}{r.name}</th>
                {r.cells.map((c, i) => (
                  <td key={table.columns[i]} className="py-2 pl-4 text-right whitespace-nowrap tabular-nums">{c ? <>{c.text} <Citation n={c.n} open={open} /></> : '–'}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {table.note && <p className="mt-3 text-sm text-muted">{table.note}</p>}
    </Card>
  )
}

function Removed({ report }: { report: ReportData }) {
  const { rejected_claims: claims, removed_sentences: sentences } = report.audit
  if (!claims.length && !sentences.length) return null
  return (
    <details className="rounded-lg border border-line bg-card p-5 text-sm">
      <summary className="cursor-pointer font-semibold">What the checks removed ({claims.length + sentences.length})</summary>
      <ul className="mt-3 space-y-2">
        {claims.map((c) => <li key={c.text}>{plain(c.text)} <span className="text-muted">Reason: {c.reasons.join('; ')}</span></li>)}
        {sentences.map((s) => <li key={s.text}>{plain(s.text)} <span className="text-muted">Reason: {s.reason}</span></li>)}
      </ul>
    </details>
  )
}

const plain = (text: string) => text.replace(/\s*\[\[[FCP]\d+\]\]/g, '')

import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { useOpenCase, useScan, useWarnings, useWatch, type Flag, type Warnings as Row } from '../api/client'
import { Button, Card, Loading, Notice, Problem } from '../components/ui'

const TRENDS = [['new', 'New'], ['worse', 'Got worse'], ['same', 'Same'], ['better', 'Got better'], ['resolved', 'Resolved']]

/** The full page. Its filters live in the address, so that a question such as "Which auto companies…" can open it. */
export function Warnings() {
  const [params, setParams] = useSearchParams()
  const set = (name: string, value: string) => setParams((old) => {
    const next = new URLSearchParams(old)
    if (value) next.set(name, value)
    else next.delete(name)
    return next
  }, { replace: true })
  return (
    <div className="space-y-5">
      <h1 className="text-2xl font-semibold">Warnings</h1>
      <WarningsList params={params} set={set} />
    </div>
  )
}

export function WarningsList({ params, set }: { params: URLSearchParams; set?: (name: string, value: string) => void }) {
  const { data, error, refetch } = useWarnings(params.toString())
  const scan = useScan()
  if (error) return <Problem error={error} retry={refetch} />
  if (!data) return <Loading what="warnings" />
  const running = data.scan?.status === 'running'
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-[70ch] text-sm text-muted">
          Code compares every company's figures and marks what does not fit together. A warning is a reason to look closer, not proof that something is wrong.
          {data.scan && !running && ` Last scan: ${new Date(data.scan.created_at).toLocaleString()}.`}
        </p>
        <Button disabled={running || scan.isPending} onClick={() => scan.mutate()}>{data.period ? 'Scan again' : 'Scan all companies'}</Button>
      </div>
      {scan.error && <Problem error={scan.error} />}
      {running && <Notice>Scanning: {data.scan!.done} of {data.scan!.total} companies. This calls no language model.</Notice>}
      {data.scan?.status === 'failed' && <Notice>The last scan did not finish. The list shows the scan before it, if there is one.</Notice>}
      {set && data.period && (
        <div className="flex flex-wrap gap-3 text-sm">
          <Select name="Year" value={params.get('period') ?? data.period} change={(v) => set('period', v)} items={data.periods.map((p) => [p, p])} />
          <Select name="Warning" value={params.get('rule') ?? ''} change={(v) => set('rule', v)} all="All warnings"
            items={withCurrent(Object.entries(data.rules), params.get('rule'), data.rules)} />
          <Select name="Trend" value={params.get('trend') ?? ''} change={(v) => set('trend', v)} all="All trends"
            items={withCurrent(TRENDS, params.get('trend'), Object.fromEntries(TRENDS))} />
          <Select name="Industry" value={params.get('industry') ?? ''} change={(v) => set('industry', v)} all="All industries"
            items={withCurrent(data.industries.map((i) => [i, i]), params.get('industry'), {})} />
          <label className="flex items-center gap-2"><input type="checkbox" checked={params.get('watched') === '1'}
            onChange={(e) => set('watched', e.target.checked ? '1' : '')} />Only watched</label>
        </div>
      )}
      {data.period && data.rows.length === 0 && <p className="text-sm">No company matches in {data.period}.</p>}
      {data.period && data.rows.length > 0 && (
        <>
          <p className="text-sm text-muted">{data.period}: {data.rows.length} of {data.matching} companies, heaviest first. Trends compare with the year before.</p>
          <ol className="space-y-3">{data.rows.map((r) => <li key={r.company}><WarningCard row={r} /></li>)}</ol>
        </>
      )}
    </div>
  )
}

/** A question can set several values at once, or the start of a name. That choice gets its own line in the menu. */
function withCurrent(items: string[][], value: string | null, names: Record<string, string>) {
  if (!value || items.some(([v]) => v === value)) return items
  return [[value, value.split(',').map((v) => names[v] ?? v).join(' or ')], ...items]
}

function Select({ name, value, items, all, change }: { name: string; value: string; items: string[][]; all?: string; change: (v: string) => void }) {
  return (
    <select aria-label={name} value={value} onChange={(e) => change(e.target.value)} className="max-w-full rounded-md border border-line bg-card px-2 py-1.5">
      {all && <option value="">{all}</option>}
      {items.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
    </select>
  )
}

export function WarningCard({ row, showYear }: { row: Row; showYear?: boolean }) {
  return (
    <Card>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        {showYear ? <h2 className="font-semibold">{row.period}</h2> : (
          <h2><Link className="font-semibold text-accent underline" to={`/company/${row.company}`}>{row.name}</Link> <span className="text-sm text-muted">{row.industry}</span></h2>
        )}
        <span className="text-sm text-muted">{row.points} points</span>
      </div>
      {row.changes.length > 0 && <p className="mt-1 text-sm font-medium">{row.changes.join('. ')}.</p>}
      <ul className="mt-2 divide-y divide-line">
        {row.flags.map((f) => <FlagLine key={f.rule} flag={f} row={row} />)}
        {row.resolved.map((f) => (
          <li key={f.rule} className="py-2 text-sm text-muted"><Trend flag={f} /> {f.title}</li>
        ))}
      </ul>
    </Card>
  )
}

function FlagLine({ flag, row }: { flag: Flag; row: Row }) {
  const navigate = useNavigate()
  const open = useOpenCase()
  return (
    <li className="flex flex-wrap items-center justify-between gap-3 py-2 text-sm">
      <div className="min-w-0 flex-1 basis-72">
        <p><span className="font-medium">{flag.title}</span> <Trend flag={flag} /></p>
        <p className="text-muted">{flag.text}</p>
        {open.error && <p role="alert" className="text-bad">{open.error.message}</p>}
      </div>
      {flag.case_id
        ? <Link className="text-accent underline" to={`/run/${flag.case_id}`}>Open the case</Link>
        : <Button aria-label={`Investigate ${row.name}: ${flag.title}`} disabled={open.isPending}
            onClick={() => open.mutate({ company_id: row.company, period: row.period, rule: flag.rule, again: false }, { onSuccess: ({ goto }) => navigate(goto) })}>
            Investigate</Button>}
    </li>
  )
}

function Trend({ flag }: { flag: Flag }) {
  const name = TRENDS.find(([v]) => v === flag.trend)?.[1] ?? flag.trend
  const look = flag.trend === 'new' || flag.trend === 'worse' ? 'border-notice-line bg-notice' : 'border-line text-muted'
  return <span className={`rounded border px-1.5 py-0.5 text-xs whitespace-nowrap ${look}`}>{name}</span>
}

export function WatchButton({ id, on }: { id: string; on: boolean }) {
  const watch = useWatch(id)
  const [failed, setFailed] = useState(false)
  return (
    <div className="text-right">
      <Button aria-pressed={on} disabled={watch.isPending} onClick={() => watch.mutate(!on, { onError: () => setFailed(true), onSuccess: () => setFailed(false) })}>
        {on ? 'Stop watching' : 'Watch'}</Button>
      {failed && <p role="alert" className="mt-1 text-sm text-bad">That did not work. Try again.</p>}
    </div>
  )
}

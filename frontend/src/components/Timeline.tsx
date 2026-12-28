import type { RunEvent } from '../api/client'

type Doc = { id: string; title: string; decision: string; url?: string }
type Gap = { question: string }
type Verdict = { claim: string; label: string; reason?: string }

const NAMES: Record<string, string> = {
  plan: 'Plan', plan_default: 'Plan', replan: 'Replanned', tool: 'Tool', analyst: 'Analysis', critic: 'Evidence check', report: 'Report',
  rate_limit_wait: 'Waiting for rate limit', llm_fallback: 'Switched model', llm_invalid: 'Model output rejected',
  sentence_removed: 'Sentence removed', queued: 'Queue', status: 'Session',
}

/** Routine model calls are counted in the budget meter, and a tool's start is replaced by its result. */
function visible(events: RunEvent[]) {
  const finished = new Set(events.filter((e) => e.type === 'tool').map((e) => `${e.data?.tool}|${e.data?.purpose}`))
  return events.filter((e) => {
    if (e.type === 'llm_attempt') return e.data?.ok === false
    if (e.type === 'tool_start') return !finished.has(`${e.data?.tool}|${e.summary}`)
    return true
  })
}

export function Timeline({ events }: { events: RunEvent[] }) {
  return (
    <ol className="space-y-3" aria-label="Steps of this run">
      {visible(events).map((e) => <Step key={e.seq} event={e} />)}
    </ol>
  )
}

function Step({ event }: { event: RunEvent }) {
  const { type, summary } = event
  const data = event.data ?? {}
  const docs = (data.documents ?? []) as Doc[]
  const steps = ((data.plan as { steps?: { purpose: string }[] } | undefined)?.steps ?? []).map((s) => s.purpose)
  const replan = type === 'replan'
  const failed = data.ok === false
  return (
    <li data-seq={event.seq} data-type={type}
      className={`rounded-md border p-3 text-sm ${replan ? 'border-notice-line bg-notice' : 'border-line bg-card'}`}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <span className="font-semibold">{failed ? 'Failed: ' : ''}{type === 'tool_start' ? 'Working' : NAMES[type] ?? 'Step'}</span>
        <time className="text-xs text-muted" dateTime={event.ts}>{new Date(event.ts).toLocaleTimeString()}</time>
      </div>
      <p className="mt-1 break-words">{type === 'tool' ? String(data.purpose) : summary}</p>
      {type === 'tool' && <p className="mt-1 break-words text-muted">{summary}</p>}
      {replan && <List title="Because" items={[...((data.anomalies ?? []) as string[]), ...((data.gaps ?? []) as Gap[]).map((g) => g.question)]} />}
      {steps.length > 0 && <List title="Next steps" items={steps} />}
      {docs.length > 0 && (
        <ul className="mt-2 space-y-1 border-t border-line pt-2">
          {docs.map((d) => (
            <li key={d.id}>
              <span className="font-medium">{d.title}</span> <span className="text-muted">{d.decision}</span>
            </li>
          ))}
        </ul>
      )}
      {type === 'critic' && ((data.verdicts ?? []) as Verdict[]).filter((v) => v.label === 'Unsupported').map((v) => (
        <p key={v.claim} className="mt-1 text-muted">Rejected a claim: {v.reason}</p>
      ))}
    </li>
  )
}

function List({ title, items }: { title: string; items: string[] }) {
  if (!items.length) return null
  return (
    <div className="mt-2">
      <span className="text-muted">{title}</span>
      <ul className="list-disc pl-5">{[...new Set(items)].map((i) => <li key={i}>{i}</li>)}</ul>
    </div>
  )
}

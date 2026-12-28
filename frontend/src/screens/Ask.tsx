import { useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { useOptions, useQuota, useSessions, useStart, type ResearchRequest } from '../api/client'
import { Button, Card, Loading, Problem, StatusTag } from '../components/ui'

const EXAMPLES = [
  "Why did Infosys's operating cash flow fall in FY2023 while revenue grew?",
  'Give an overview of TCS for FY2023',
  'Compare revenue growth at TCS, Infosys and Wipro in FY2023',
]

export function Ask() {
  const navigate = useNavigate()
  const options = useOptions()
  const start = useStart()
  const [question, setQuestion] = useState('')
  const [companies, setCompanies] = useState<string[]>([])
  const [periods, setPeriods] = useState<string[]>([])
  const [depth, setDepth] = useState<ResearchRequest['depth']>('standard')
  const toggle = (list: string[], item: string) => (list.includes(item) ? list.filter((i) => i !== item) : [...list, item])

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    start.mutate({ question: question.trim(), company_ids: companies, periods: [...periods].sort(), depth },
      { onSuccess: ({ id }) => navigate(`/run/${id}`) })
  }
  return (
    <div className="grid items-start gap-6 lg:grid-cols-[1fr_20rem]">
      <Card>
        <form onSubmit={submit} className="space-y-5">
          <div>
            <label htmlFor="question" className="mb-2 block text-lg font-semibold">What do you want to know about Infosys, TCS or Wipro?</label>
            <textarea id="question" rows={3} required minLength={5} maxLength={500} value={question} onChange={(e) => setQuestion(e.target.value)}
              className="w-full rounded-md border border-line bg-page p-3" />
            <ul className="mt-2 space-y-1 text-sm">
              {EXAMPLES.map((x) => (
                <li key={x}><button type="button" className="cursor-pointer text-left text-accent underline" onClick={() => setQuestion(x)}>{x}</button></li>
              ))}
            </ul>
          </div>
          {options.error ? <Problem error={options.error} retry={options.refetch} /> : !options.data ? <Loading what="companies" /> : (
            <div className="flex flex-wrap gap-x-10 gap-y-4">
              <Checks title="Companies (optional)" items={options.data.companies.map((c) => [c.id, c.name])} chosen={companies}
                change={(i) => setCompanies(toggle(companies, i))} />
              <Checks title="Fiscal years (optional)" items={options.data.periods.map((p) => [p, p])} chosen={periods}
                change={(i) => setPeriods(toggle(periods, i))} />
              <fieldset className="text-sm">
                <legend className="mb-1 font-medium">Depth</legend>
                {([['standard', 'Standard: reads filings when needed'], ['quick', 'Quick: one pass, no replanning']] as const).map(([value, name]) => (
                  <label key={value} className="flex gap-2 py-0.5">
                    <input type="radio" name="depth" checked={depth === value} onChange={() => setDepth(value)} />{name}
                  </label>
                ))}
              </fieldset>
            </div>
          )}
          {start.error && <Problem error={start.error} />}
          <Button primary type="submit" disabled={start.isPending || question.trim().length < 5}>
            {start.isPending ? 'Starting…' : 'Start research'}
          </Button>
        </form>
      </Card>
      <div className="space-y-6">
        <QuotaCard />
        <PastSessions />
      </div>
    </div>
  )
}

function Checks({ title, items, chosen, change }: { title: string; items: string[][]; chosen: string[]; change: (id: string) => void }) {
  return (
    <fieldset className="text-sm">
      <legend className="mb-1 font-medium">{title}</legend>
      {items.map(([id, name]) => (
        <label key={id} className="flex gap-2 py-0.5"><input type="checkbox" checked={chosen.includes(id)} onChange={() => change(id)} />{name}</label>
      ))}
    </fieldset>
  )
}

function QuotaCard() {
  const { data, error, refetch } = useQuota()
  return (
    <Card title="Model calls left today">
      {error ? <Problem error={error} retry={refetch} /> : !data ? <Loading what="quota" /> : (
        <ul className="space-y-1 text-sm">
          {Object.entries(data).map(([model, q]) => (
            <li key={model} className="flex justify-between gap-3">
              <span className="min-w-0 break-words text-muted">{model}</span><span>{q.requests_left.toLocaleString('en-US')}</span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

function PastSessions() {
  const { data, error, refetch } = useSessions()
  return (
    <Card title="Past sessions">
      {error ? <Problem error={error} retry={refetch} /> : !data ? <Loading what="sessions" />
        : data.length === 0 ? <p className="text-sm text-muted">Your questions will be listed here.</p> : (
          <ul className="space-y-3 text-sm">
            {data.map((s) => (
              <li key={s.id}>
                <Link className="text-accent underline" to={s.status === 'done' ? `/report/${s.id}` : `/run/${s.id}`}>{s.question}</Link>
                <div className="mt-1 flex items-center gap-2 text-xs text-muted">
                  <StatusTag status={s.status} />{new Date(s.created_at).toLocaleString()}
                </div>
              </li>
            ))}
          </ul>
        )}
    </Card>
  )
}

import { Link, useNavigate, useParams } from 'react-router'
import { useCompany, useStart } from '../api/client'
import { Button, Card, Loading, Problem, SessionList } from '../components/ui'
import { WarningCard, WatchButton } from './Warnings'

export function Company() {
  const id = useParams().id!
  const navigate = useNavigate()
  const { data, error, refetch } = useCompany(id)
  const start = useStart()
  if (error) return <Problem error={error} retry={refetch} />
  if (!data) return <Loading what="this company" />
  const plans = () => start.mutate({ question: `What did ${data.name} plan, and did it happen?`, company_ids: [id], periods: [], depth: 'standard' },
    { onSuccess: ({ goto }) => navigate(goto) })
  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div><h1 className="text-2xl font-semibold">{data.name}</h1><p className="text-sm text-muted">{data.industry}</p></div>
        <div className="flex flex-wrap items-start gap-3">
          <Button disabled={start.isPending} onClick={plans}>Check past plans</Button>
          <WatchButton id={id} on={data.watched} />
        </div>
      </header>
      {start.error && <Problem error={start.error} />}
      <div className="grid items-start gap-6 lg:grid-cols-[1fr_20rem]">
        <div className="space-y-4">
          <h2 className="text-lg font-semibold">Warnings by year</h2>
          {data.years.length === 0 && <p className="text-sm text-muted">The last scan has no warning for this company. If there was no scan yet, <Link className="text-accent underline" to="/warnings">start one</Link>.</p>}
          {data.years.map((y) => <WarningCard key={y.period} row={y} showYear />)}
        </div>
        <Card title="Cases and questions">
          {data.sessions.length ? <SessionList sessions={data.sessions} /> : <p className="text-sm text-muted">Nothing has been asked about this company yet.</p>}
        </Card>
      </div>
    </div>
  )
}

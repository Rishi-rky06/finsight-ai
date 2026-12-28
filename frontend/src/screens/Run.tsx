import { useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'
import { useControl, useSession, type RunEvent } from '../api/client'
import { useEvents, useReplay } from '../api/useEvents'
import { Timeline } from '../components/Timeline'
import { Button, Card, Loading, Notice, Problem, StatusTag } from '../components/ui'

export function Run() {
  const id = useParams().id!
  return <RunOf key={id} id={id} />
}

function RunOf({ id }: { id: string }) {
  const replay = useSearchParams()[0].has('replay')
  const [attempt, setAttempt] = useState(0)
  const session = useSession(id)
  const { events: received, connection } = useEvents(id, attempt, () => session.refetch())
  const events = useReplay(received, replay)
  const resume = useControl(id, 'resume')
  const cancel = useControl(id, 'cancel')

  if (session.error) return <Problem error={session.error} retry={session.refetch} />
  if (!session.data) return <Loading what="this run" />
  const { question, budget, report, error } = session.data
  const status = latestStatus(events) ?? session.data.status
  const active = !replay && (status === 'queued' || status === 'running')
  const problem = cancel.error ?? resume.error
  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <h1 className="text-xl font-semibold">{question}</h1>
        {!replay && <StatusTag status={status} />}
      </header>
      {replay && <Notice><strong>Replay of a saved run.</strong> These steps were recorded earlier. No model is being called now.</Notice>}
      {!replay && status === 'paused' && (
        <Notice>
          <p>This run is paused{error ? `: ${error}` : ' because the server restarted'}. Finished steps are kept.</p>
          <div className="mt-3 flex gap-3">
            <Button primary disabled={resume.isPending} onClick={() => resume.mutate(undefined, { onSuccess: () => setAttempt(attempt + 1) })}>Resume</Button>
            {report && <Link className="self-center text-accent underline" to={`/report/${id}`}>See the partial report</Link>}
          </div>
        </Notice>
      )}
      {!replay && status === 'failed' && <Problem error={new Error(error ?? 'This run failed.')} />}
      {status === 'cancelled' && <Notice>This run was cancelled.</Notice>}
      {status === 'done' && (
        <Link to={`/report/${id}`} className="inline-block rounded-md bg-[#1b64be] px-4 py-2 text-sm font-medium text-white hover:bg-[#1757ac]">Open the report</Link>
      )}
      {problem && <Problem error={problem} />}
      <div className="grid items-start gap-6 lg:grid-cols-[1fr_18rem]">
        <div>
          {connection === 'failed' && <Problem error={new Error('Progress cannot be loaded.')} retry={() => setAttempt(attempt + 1)} />}
          {connection === 'reconnecting' && <p role="status" className="mb-3 text-sm text-muted">Connection lost. Reconnecting…</p>}
          {events.length === 0 && connection !== 'failed' && (connection === 'ended' && !replay
            ? <p className="text-sm text-muted">The steps of this run are no longer stored. They are kept for 30 days.</p> : <Loading what="steps" />)}
          <Timeline events={events} />
          {active && events.length > 0 && <p role="status" className="mt-3 text-sm text-muted">Working…</p>}
        </div>
        <Card title="Budget used">
          <Meter name="Model calls" used={calls(events).length} limit={budget.max_calls ?? 8} />
          <Meter name="Tokens" used={calls(events).reduce((n, e) => n + Number(e.data?.tokens ?? 0), 0)} limit={budget.max_tokens ?? 48000} />
          <Meter name="Tool calls" used={events.filter((e) => e.type === 'tool_start').length} limit={budget.max_tool_calls ?? 18} />
          <Meter name="Replans" used={events.filter((e) => e.type === 'replan').length} limit={budget.max_cycles ?? 2} />
          {active && <div className="mt-4"><Button disabled={cancel.isPending || cancel.isSuccess} onClick={() => cancel.mutate()}>
            {cancel.isSuccess ? 'Stopping after this step…' : 'Cancel'}</Button></div>}
        </Card>
      </div>
    </div>
  )
}

const calls = (events: RunEvent[]) => events.filter((e) => e.type === 'llm_attempt' && e.data?.ok)

function latestStatus(events: RunEvent[]) {
  const last = events.filter((e) => e.type === 'status' || e.type === 'queued').at(-1)
  return last?.type === 'queued' ? 'queued' : (last?.data?.status as string | undefined)
}

function Meter({ name, used, limit }: { name: string; used: number; limit: number }) {
  return (
    <div className="mb-3 text-sm">
      <div className="flex justify-between"><span>{name}</span><span className="text-muted">{used.toLocaleString('en-US')} of {limit.toLocaleString('en-US')}</span></div>
      <div role="meter" aria-label={name} aria-valuenow={used} aria-valuemin={0} aria-valuemax={limit} className="mt-1 h-2 rounded bg-accent-soft">
        <div className="h-2 rounded bg-(--up)" style={{ width: `${limit ? Math.min(100, (used / limit) * 100) : 0}%` }} />
      </div>
    </div>
  )
}

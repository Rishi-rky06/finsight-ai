import type { ReactNode } from 'react'
import { Link } from 'react-router'
import { ApiError, type SessionSummary } from '../api/client'

export function Card({ title, children, className = '' }: { title?: string; children: ReactNode; className?: string }) {
  return (
    <section className={`rounded-lg border border-line bg-card p-5 ${className}`}>
      {title && <h2 className="mb-3 text-base font-semibold">{title}</h2>}
      {children}
    </section>
  )
}

export function Button({ primary, ...props }: React.ButtonHTMLAttributes<HTMLButtonElement> & { primary?: boolean }) {
  const look = primary ? 'bg-[#1b64be] text-white hover:bg-[#1757ac]' : 'border border-line bg-card hover:bg-page'
  return <button type="button" {...props} className={`cursor-pointer rounded-md px-4 py-2 text-sm font-medium disabled:cursor-default disabled:opacity-50 ${look}`} />
}

export function Loading({ what }: { what: string }) {
  return <p role="status" className="py-6 text-sm text-muted">Loading {what}…</p>
}

export function Problem({ error, retry }: { error: Error; retry?: () => void }) {
  return (
    <div role="alert" className="rounded-md border border-bad p-4 text-sm">
      <p className="text-bad">{error.message}</p>
      {retry && (!(error instanceof ApiError) || error.retryable) && <div className="mt-3"><Button onClick={retry}>Try again</Button></div>}
    </div>
  )
}

const STATUS: Record<string, string> = {
  queued: 'Waiting', running: 'Running', paused: 'Paused', done: 'Finished', failed: 'Failed', cancelled: 'Cancelled',
}

export function StatusTag({ status }: { status: string }) {
  const look = status === 'failed' ? 'border-bad text-bad' : status === 'paused' ? 'border-notice-line bg-notice' : 'border-line text-muted'
  return <span className={`rounded border px-2 py-0.5 text-xs whitespace-nowrap ${look}`}>{STATUS[status] ?? status}</span>
}

export function Notice({ children }: { children: ReactNode }) {
  return <div role="status" className="rounded-md border border-notice-line bg-notice p-4 text-sm">{children}</div>
}

export function SessionList({ sessions }: { sessions: SessionSummary[] }) {
  return (
    <ul className="space-y-3 text-sm">
      {sessions.map((s) => (
        <li key={s.id}>
          <Link className="text-accent underline" to={s.status === 'done' ? `/report/${s.id}` : `/run/${s.id}`}>{s.question}</Link>
          <div className="mt-1 flex items-center gap-2 text-xs text-muted">
            <StatusTag status={s.status} />{new Date(s.created_at).toLocaleString()}
          </div>
        </li>
      ))}
    </ul>
  )
}

import { useEffect, useState } from 'react'
import type { RunEvent } from './client'

export type Connection = 'connecting' | 'live' | 'reconnecting' | 'ended' | 'failed'

/** Follows a session. The browser reconnects by itself and sends the last event ID, so nothing is lost. */
export function useEvents(id: string, attempt: number, onEnd: () => void) {
  const [events, setEvents] = useState<RunEvent[]>([])
  const [connection, setConnection] = useState<Connection>('connecting')

  useEffect(() => {
    const stream = new EventSource(`/api/research/${id}/events`)
    stream.onopen = () => setConnection('live')
    stream.addEventListener('step', (message) => {
      const event = JSON.parse(message.data) as RunEvent
      setEvents((old) => (old.length && old[old.length - 1].seq >= event.seq ? old : [...old, event]))
    })
    stream.addEventListener('end', () => {
      stream.close()
      setConnection('ended')
      onEnd()
    })
    stream.onerror = () => setConnection(stream.readyState === EventSource.CLOSED ? 'failed' : 'reconnecting')
    return () => stream.close()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, attempt])

  return { events, connection }
}

/** Shows saved events one after another, at a fixed pace. */
export function useReplay(events: RunEvent[], on: boolean) {
  const [shown, setShown] = useState(0)
  useEffect(() => {
    if (!on || shown >= events.length) return
    const timer = setTimeout(() => setShown(shown + 1), 450)
    return () => clearTimeout(timer)
  }, [on, shown, events.length])
  return on ? events.slice(0, shown) : events
}

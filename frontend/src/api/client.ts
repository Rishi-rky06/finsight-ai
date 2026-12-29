import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import type { components } from './schema'

type Schemas = components['schemas']
export type Session = Schemas['Session']
export type SessionSummary = Schemas['SessionSummary']
export type Report = Schemas['Report']
export type Source = Schemas['Source']
export type Evidence = Schemas['Evidence']
/** One event of the progress stream. OpenAPI does not describe streams, so this mirrors EventOut in api/models.py. */
export type RunEvent = { seq: number; ts: string; type: string; summary: string; data: Record<string, unknown> }
export type ResearchRequest = Schemas['ResearchRequest']
export type Warnings = Schemas['Warnings']
export type Flag = Schemas['Flag']

export class ApiError extends Error {
  retryable: boolean
  constructor(message: string, retryable: boolean) {
    super(message)
    this.retryable = retryable
  }
}

async function api<T>(path: string, body?: unknown, method = body === undefined ? 'GET' : 'POST'): Promise<T> {
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new ApiError('The backend cannot be reached.', true)
  }
  const data = await response.json().catch(() => null)
  if (!response.ok) throw new ApiError(data?.message ?? 'The backend is not running or did not answer.', data?.retryable ?? true)
  return data as T
}

type Quota = Record<string, { requests_left: number }>

export const useOptions = () =>
  useQuery({ queryKey: ['options'], queryFn: () => api<Schemas['Options']>('/options'), staleTime: Infinity })
/** Turns a company ID into its name, once the list has loaded. */
export function useCompanyName() {
  const { data } = useOptions()
  return (id: string) => data?.companies.find((c) => c.id === id)?.name ?? id.toUpperCase()
}
export const useQuota = () =>
  useQuery({ queryKey: ['quota'], queryFn: () => api<{ quota: Quota }>('/health').then((h) => h.quota) })
export const useSessions = () => useQuery({ queryKey: ['sessions'], queryFn: () => api<SessionSummary[]>('/research') })
export const useSession = (id: string) =>
  useQuery({ queryKey: ['session', id], queryFn: () => api<Session>(`/research/${id}`) })
export const useEvidence = (id: string, ref: string) =>
  useQuery({ queryKey: ['evidence', id, ref], queryFn: () => api<Evidence>(`/research/${id}/evidence/${ref}`) })

export const useStart = () =>
  useMutation({ mutationFn: (request: ResearchRequest) => api<Schemas['Started']>('/research', request) })

export const useWarnings = (filters: string) =>
  useQuery({
    queryKey: ['warnings', filters],
    queryFn: () => api<Schemas['WarningList']>(`/warnings?${filters.replace('watched=1', 'watched=true')}`),
    refetchInterval: (q) => (q.state.data?.scan?.status === 'running' ? 2000 : false),
  })
export const useCompany = (id: string) =>
  useQuery({ queryKey: ['company', id], queryFn: () => api<Schemas['CompanyPage']>(`/companies/${id}`) })
export const useOpenCase = () =>
  useMutation({ mutationFn: (body: Schemas['CaseStart']) => api<Schemas['Started']>('/cases', body) })

export function useScan() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: () => api('/scans', { investigate: 0 }),
    onSuccess: () => client.invalidateQueries({ queryKey: ['warnings'] }),
  })
}
export function useWatch(id: string) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (on: boolean) => api(`/watched/${id}`, undefined, on ? 'PUT' : 'DELETE'),
    onSuccess: () => Promise.all([client.invalidateQueries({ queryKey: ['company', id] }), client.invalidateQueries({ queryKey: ['warnings'] })]),
  })
}

export function useControl(id: string, action: 'resume' | 'cancel') {
  const client = useQueryClient()
  return useMutation({
    mutationFn: () => api(`/research/${id}/${action}`, undefined, 'POST'),
    onSuccess: () => client.invalidateQueries({ queryKey: ['session', id] }),
  })
}

import type { AddedPart, AppStatus, Geometry, Job, Review, ReviewSummary, RowState, Source, SourceDrawing, Upload } from './types'

async function call<T>(url: string, init?: RequestInit): Promise<{ status: number; body: T }> {
  const res = await fetch(url, init)
  let body: any = null
  try {
    body = await res.json()
  } catch {
    body = null
  }
  if (!res.ok) throw new Error(body?.error || `${res.status} ${res.statusText}`)
  return { status: res.status, body }
}

const json = (method: string, data: unknown): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(data),
})

export const api = {
  status: async () => (await call<AppStatus>('/api/status')).body,
  saveUser: async (user: string) => (await call<{ user: string }>('/api/settings', json('POST', { user }))).body,
  sources: async () => (await call<{ sources: Source[] }>('/api/sources')).body.sources,
  addSource: async (path: string) => (await call<{ source: Source }>('/api/sources', json('POST', { path }))).body.source,
  sourceDrawings: async (path: string) =>
    (await call<{ drawings: SourceDrawing[] }>(`/api/sources/drawings?path=${encodeURIComponent(path)}`)).body.drawings,
  reviews: async () => (await call<{ reviews: ReviewSummary[] }>('/api/reviews')).body.reviews,
  createReview: async (source: string, drawings: string[], title = '') =>
    (await call<{ id: string }>('/api/reviews', json('POST', { source, drawings, title }))).body.id,
  review: async (id: string) => (await call<Review>(`/api/reviews/${id}`)).body,
  renameReview: async (id: string, title: string) => call(`/api/reviews/${id}`, json('PATCH', { title })),
  removeReview: async (id: string) => call(`/api/reviews/${id}`, { method: 'DELETE' }),
  restoreReview: async (id: string) => call(`/api/reviews/${id}/restore`, { method: 'POST' }),
  decide: async (id: string, data: { drawing: string; pos: number; action: string; changes?: object; note?: string }) =>
    (await call<{ state: RowState }>(`/api/reviews/${id}/decisions`, json('POST', data))).body.state,
  addPart: async (id: string, data: { drawing: string; values: object; place: object | null }) =>
    (await call<{ added: AddedPart[] }>(`/api/reviews/${id}/added`, json('POST', data))).body.added,
  editPart: async (id: string, partId: string, data: { values?: object; place?: object | null }) =>
    (await call<{ added: AddedPart[] }>(`/api/reviews/${id}/added/${partId}`, json('PATCH', data))).body.added,
  removePart: async (id: string, partId: string) =>
    (await call<{ added: AddedPart[] }>(`/api/reviews/${id}/added/${partId}`, { method: 'DELETE' })).body.added,
  restorePart: async (id: string, partId: string) =>
    (await call<{ added: AddedPart[] }>(`/api/reviews/${id}/added/${partId}/restore`, { method: 'POST' })).body.added,
  geometry: async (id: string, index: number) => {
    const r = await call<Geometry>(`/api/reviews/${id}/drawings/${index}/geometry`)
    return r.body
  },
  pageUrl: (id: string, index: number, page: number, width: number) =>
    `/api/reviews/${id}/drawings/${index}/page/${page}.png?w=${width}`,
  regionUrl: (id: string, index: number, box: number[], width: number, page = 0) =>
    `/api/reviews/${id}/drawings/${index}/region.png?page=${page}&x0=${box[0].toFixed(1)}&y0=${box[1].toFixed(1)}&x1=${box[2].toFixed(1)}&y1=${box[3].toFixed(1)}&w=${Math.round(width)}`,
  exportUrl: (id: string) => `/api/reviews/${id}/export.xlsx`,
  upload: async (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return (await call<Upload>('/api/uploads', { method: 'POST', body: form })).body
  },
  check: async (uploadId: string) => (await call<{ job: string }>(`/api/uploads/${uploadId}/check`, { method: 'POST' })).body.job,
  read: async (uploadId: string, readings: number, readAnyway: boolean) =>
    (await call<{ job: string }>(`/api/uploads/${uploadId}/read`, json('POST', { confirm_send: true, readings, read_anyway: readAnyway }))).body.job,
  readAgent: async (uploadId: string) => (await call<{ job: string }>(`/api/uploads/${uploadId}/agent`, { method: 'POST' })).body.job,
  readRules: async (uploadId: string) => (await call<{ job: string }>(`/api/uploads/${uploadId}/rules`, { method: 'POST' })).body.job,
  job: async (jobId: string) => (await call<Job>(`/api/jobs/${jobId}`)).body,
}
